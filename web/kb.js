/* 课本知识索引 —— 内嵌在 ThinkFlow 的「课本」页
 * 数据：GET /api/kb（textbooks/知识索引/knowledge.json + pdfUrl）
 * 渲染：PDF.js 直接解原始 PDF，取文本层坐标做整句高亮
 * 交互：悬浮卡片 / 点击跳转 / 检索 / 缩放拖拽
 */
(function () {
  'use strict';

  var $ = function (s, r) { return (r || document).querySelector(s); };
  var esc = function (s) {
    return String(s == null ? '' : s)
      .replace(/&/g, '&amp;').replace(/</g, '&lt;')
      .replace(/>/g, '&gt;').replace(/"/g, '&quot;');
  };
  var norm = function (s) { return String(s || '').replace(/[\s\u00a0\u2003]+/g, ''); };
  // 展示用：去掉脚注序号与英文注释（PDF 原文里的「①（masspoint）」这类），读起来干净
  var cleanDef = function (s) {
    return String(s == null ? '' : s)
      .replace(/[\u2460-\u2473]/g, '')
      // 英文注释既可能是半角也可能是数学书的全角拉丁（ｅｌｅｍｅｎｔ）
      .replace(/\uff08[A-Za-z\uFF21-\uFF3A\uFF41-\uFF5A\s.\-]{2,}\uff09/g, '')
      .replace(/\([A-Za-z\uFF21-\uFF3A\uFF41-\uFF5A\s.\-]{2,}\)/g, '')
      .replace(/\s{2,}/g, ' ')
      .trim();
  };

  var S = {
    data: null, doc: null,
    pdfPage: 1, pageTotal: 0, page: null, viewport: null,
    base: null, scale: 1, renderScale: 1, fit: 'width',
    cur: null, hlText: '', anchorText: '',
    rendering: false, pendingRender: null,
    zoomTimer: 0, zoomRaf: 0, pendingZoom: null,
    booted: false, docLoading: false, visible: false, shown: false
  };

  var secById = {}, ptById = {}, ptsByPage = {};

  /* ---------------- 启动 ---------------- */
  function init() {
    if (S.booted) return Promise.resolve();
    S.booted = true;
    var view = $('#textView');
    if (!view) return Promise.resolve();

    view.innerHTML = VIEW_HTML;
    bindUI();

    var want = '';
    try {
      want = new URLSearchParams(location.search).get('book') ||
        localStorage.getItem('tf-kb-book') || '';
    } catch (e) { want = ''; }

    return fetch('/api/kb' + (want ? '?book=' + encodeURIComponent(want) : ''),
      { cache: 'no-store' })
      .then(function (r) {
        if (!r.ok) throw new Error('HTTP ' + r.status);
        return r.json();
      })
      .then(function (d) {
        if (d.error) throw new Error(d.error);
        applyData(d);
        $('#kbTotal').textContent = d.pageCount || '—';
        loadDoc();
      })
      .catch(function (e) {
        showHint('知识库读取失败：' + esc(e.message) +
          '<br><span style="color:var(--ink3);font-size:12px">请先运行 textbooks/知识索引/工具/build_knowledge.py 生成知识库</span>');
      });
  }

  /* 把一份课本数据挂上去：重建索引、目录与课本选择器 */
  function applyData(d) {
    S.data = d;
    indexData();
    buildTree();
    fillBookSel(d);
  }

  /* ---------------- 课本切换器（自绘下拉，不用原生 select） ----------------
   * 原生下拉的样式和动画都受浏览器管制，跟工具条的质感对不上；
   * 这里全部自绘：按钮 + 浮层菜单 + 完整键盘操作。 */
  var bookPick = { open: false, hover: 0, ids: [] };

  function fillBookSel(d) {
    var pick = $('#kbBookPick');
    if (!pick) return;
    var books = d.books || [];
    bookPick.ids = books.map(function (b) { return b.id; });
    var curI = -1;
    books.forEach(function (b, i) { if (b.id === d.bookId) curI = i; });

    var btn = $('#kbBookBtn');
    var cur = books[curI] || books[0];
    $('#kbBookName').textContent = cur ? (cur.label || cur.title || cur.id) : '未找到课本';
    btn.title = cur ? (cur.title || cur.label || '') : '';
    btn.disabled = books.length < 2;      // 单本书不弹菜单，按钮变纯展示
    setBookOpen(false);

    var menu = $('#kbBookMenu');
    var html = '';
    books.forEach(function (b, i) {
      var on = i === curI;
      // 学科徽标：取学科首字（物/数），没有学科信息就退回课本名首字
      var subj = String(b.subject || b.label || b.title || b.id || '书');
      var meta = [];
      if (b.points) meta.push(b.points + ' 个知识点');
      if (b.pages) meta.push(b.pages + ' 页');
      html += '<button class="kb-bookopt' + (on ? ' on' : '') + '" type="button" role="option"' +
        ' aria-selected="' + (on ? 'true' : 'false') + '" data-i="' + i + '" title="' +
        esc(b.title || b.label || '') + '">' +
        '<span class="kb-bico" data-s="' + esc(subj) + '">' + esc(subj.charAt(0)) + '</span>' +
        '<span class="kb-bmeta"><b>' + esc(b.label || b.title || b.id) + '</b>' +
        (meta.length ? '<i>' + esc(meta.join(' · ')) + '</i>' : '') + '</span>' +
        '<svg class="tick" width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.6" stroke-linecap="round" stroke-linejoin="round"><polyline points="20 6 9 17 4 12"/></svg>' +
        '</button>';
    });
    menu.innerHTML = html;
  }

  function setBookOpen(v) {
    var pick = $('#kbBookPick');
    var btn = $('#kbBookBtn');
    var menu = $('#kbBookMenu');
    if (!pick || !btn || !menu) return;
    if (btn.disabled) v = false;
    bookPick.open = v;
    pick.classList.toggle('open', v);
    menu.classList.toggle('on', v);          // 菜单本身的显隐由 .on 控制
    btn.setAttribute('aria-expanded', v ? 'true' : 'false');
    if (v) {
      // 打开时把光标停在当前课本上
      var curI = -1, books = (S.data && S.data.books) || [];
      books.forEach(function (b, i) { if (b.id === S.data.bookId) curI = i; });
      bookPick.hover = Math.max(0, curI);
      syncBookHover();
    }
  }

  function syncBookHover() {
    var opts = document.querySelectorAll('#kbBookMenu .kb-bookopt');
    for (var i = 0; i < opts.length; i++) {
      opts[i].classList.toggle('hover', i === bookPick.hover);
    }
    if (opts[bookPick.hover]) opts[bookPick.hover].scrollIntoView({ block: 'nearest' });
  }

  function bindBookPick() {
    var pick = $('#kbBookPick');
    if (!pick) return;
    var btn = $('#kbBookBtn');
    var menu = $('#kbBookMenu');

    btn.addEventListener('click', function () { setBookOpen(!bookPick.open); });
    menu.addEventListener('click', function (e) {
      var b = e.target.closest('.kb-bookopt');
      if (!b) return;
      pickBook(+b.getAttribute('data-i'));
    });
    // 点到组件外：收起
    document.addEventListener('click', function (e) {
      if (bookPick.open && !e.target.closest('#kbBookPick')) setBookOpen(false);
    });
    // 键盘：↑↓ 移动、Enter/空格 选书、Esc/Home/End 与原生列表框一致
    pick.addEventListener('keydown', function (e) {
      var n = bookPick.ids.length;
      if (!n) return;
      if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
        e.preventDefault();
        if (!bookPick.open) { setBookOpen(true); return; }
        var step = e.key === 'ArrowDown' ? 1 : -1;
        bookPick.hover = (bookPick.hover + step + n) % n;
        syncBookHover();
      } else if (e.key === 'Enter' || e.key === ' ') {
        if (bookPick.open) { e.preventDefault(); pickBook(bookPick.hover); }
      } else if (e.key === 'Escape') {
        if (bookPick.open) { e.preventDefault(); setBookOpen(false); }
      } else if (e.key === 'Home') {
        if (bookPick.open) { e.preventDefault(); bookPick.hover = 0; syncBookHover(); }
      } else if (e.key === 'End') {
        if (bookPick.open) { e.preventDefault(); bookPick.hover = n - 1; syncBookHover(); }
      }
    });
  }

  function pickBook(i) {
    var id = bookPick.ids[i];
    setBookOpen(false);
    if (id && S.data && S.data.bookId !== id) switchBook(id);
  }

  /* 切换课本：清掉旧书的渲染状态与索引，重新拉数据与 PDF */
  function switchBook(id) {
    if (!id || (S.data && S.data.bookId === id)) return;
    fetch('/api/kb?book=' + encodeURIComponent(id), { cache: 'no-store' })
      .then(function (r) {
        if (!r.ok) throw new Error('HTTP ' + r.status);
        return r.json();
      })
      .then(function (d) {
        if (d.error) throw new Error(d.error);
        try { localStorage.setItem('tf-kb-book', id); } catch (e) {}
        if (S.doc) { try { S.doc.destroy(); } catch (e) {} S.doc = null; }
        S.docLoading = false;
        S.page = null; S.pageTotal = 0; S.pdfPage = 1;
        S.base = null; S.shown = false;
        S.cur = null; S.hlText = ''; S.anchorText = '';
        S.pendingPoint = null; S.pendingPage = null;
        var hl = $('#kbHl'); if (hl) hl.innerHTML = '';
        hideTip(); hideResults();
        applyData(d);
        $('#kbTotal').textContent = d.pageCount || '—';
        $('#kbBookPage').textContent = '课本 —';
        loadDoc();
      })
      .catch(function (e) {
        showHint('课本切换失败：' + esc(e.message));
      });
  }

  function indexData() {
    var d = S.data;
    secById = {};
    ptById = {};
    ptsByPage = {};
    (d.chapters || []).forEach(function (c) {
      (c.sections || []).forEach(function (s) { secById[s.id] = s; });
    });
    (d.points || []).forEach(function (p) {
      ptById[p.id] = p;
      (ptsByPage[p.pdfPage] = ptsByPage[p.pdfPage] || []).push(p);
    });
    // 默认落到第一个知识点所在的页：既有内容可看，也能立刻看到本页知识点条
    var first = 0;
    (d.points || []).forEach(function (p) {
      if (p.pdfPage && (!first || p.pdfPage < first)) first = p.pdfPage;
    });
    if (!first) first = (d.chapters && d.chapters[0] && d.chapters[0].pdfPage) || 1;
    S.pdfPage = first;
  }

  function showHint(html) {
    var h = $('#kbHint');
    if (!h) return;
    h.classList.remove('hide');
    h.innerHTML = '<div>' + html + '</div>';
  }

  /* ---------------- PDF 加载 ---------------- */
  function loadPdfJs() {
    if (window.pdfjsLib) return Promise.resolve();
    return new Promise(function (res, rej) {
      var s = document.createElement('script');
      s.src = '/vendor/pdfjs/pdf.min.js';
      s.onload = res;
      s.onerror = function () { rej(new Error('PDF 组件加载失败')); };
      document.head.appendChild(s);
    });
  }

  /* 等课本页可见且 PDF 就绪（首次载入 13MB 需要几秒，期间给个上限） */
  function waitReady() {
    return new Promise(function (resolve) {
      var t0 = Date.now();
      (function tick() {
        if ((S.visible && S.doc) || Date.now() - t0 > 60000) return resolve(!!S.doc);
        setTimeout(tick, 200);
      })();
    });
  }

  /* 从报告等处跳进来：定位到某个知识点（含高亮与右侧解析） */
  function openPoint(id) {
    return init().then(function () {
      if (!ptById[id]) return false;
      S.pendingPoint = id;
      return waitReady().then(function () {
        if (!S.visible) return false;
        S.shown = true;
        var pid = S.pendingPoint || id;
        S.pendingPoint = null;
        selectPoint(pid);
        return true;
      });
    }).catch(function () { return false; });
  }

  /* 只翻到某一页（小节级入口用） */
  function openPage(n) {
    return init().then(function () {
      S.pendingPage = Math.max(1, n | 0);
      return waitReady().then(function () {
        if (!S.visible) return false;
        S.shown = true;
        var pg = S.pendingPage;
        S.pendingPage = null;
        S.cur = null;
        S.hlText = '';
        renderPage(pg);
        return true;
      });
    }).catch(function () { return false; });
  }

  function loadDoc() {
    if (S.docLoading || S.doc) return;
    S.docLoading = true;
    var url = (S.data && S.data.pdfUrl) || '';
    if (!url) {
      showHint('没有找到这本课本的 PDF。<br><span style="color:var(--ink3);font-size:12px">把 PDF 放到 textbooks/知识索引/books/ 或 textbooks/ 目录下即可。</span>');
      return;
    }
    loadPdfJs().then(function () {
      pdfjsLib.GlobalWorkerOptions.workerSrc = '/vendor/pdfjs/pdf.worker.min.js';
      return fetchPdf(url);
    }).then(function (buf) {
      showHint('正在解析电子课本…');
      return pdfjsLib.getDocument({
        data: buf,
        cMapUrl: '/vendor/pdfjs/cmaps/',
        cMapPacked: true,
        standardFontDataUrl: '/vendor/pdfjs/standard_fonts/'
      }).promise;
    }).then(function (doc) {
      S.doc = doc;
      S.pageTotal = doc.numPages;
      $('#kbTotal').textContent = S.pageTotal;
      $('#kbHint').classList.add('hide');
      if (!S.visible) return;
      S.shown = true;
      // 报告里点了知识点再进来：一次就画到目标页，不要先闪一下旧页
      if (S.pendingPoint && ptById[S.pendingPoint]) {
        var pid = S.pendingPoint;
        S.pendingPoint = null;
        selectPoint(pid);
        return;
      }
      if (S.pendingPage) {
        var pg = S.pendingPage;
        S.pendingPage = null;
        renderPage(pg);
        return;
      }
      renderPage(S.pdfPage);
    }).catch(function (e) {
      showHint('电子课本加载失败：' + esc(e && e.message || e));
    });
  }

  function fetchPdf(url) {
    var hint = $('#kbHint');
    hint.classList.remove('hide');
    hint.innerHTML = '<div>正在载入电子课本…<div class="bar"><i></i></div>' +
      '<div style="margin-top:8px;font-size:12px;color:var(--ink3)">首次打开需读入原始 PDF，之后走浏览器缓存</div></div>';
    var bar = hint.querySelector('.bar i');
    return fetch(url, { cache: 'force-cache' }).then(function (res) {
      if (!res.ok) throw new Error('HTTP ' + res.status);
      var total = +(res.headers.get('content-length') || 0);
      if (!res.body || !total) return res.arrayBuffer();
      var reader = res.body.getReader();
      var chunks = [], got = 0;
      function pump() {
        return reader.read().then(function (r) {
          if (r.done) {
            var all = new Uint8Array(got), off = 0;
            chunks.forEach(function (c) { all.set(c, off); off += c.length; });
            return all.buffer;
          }
          chunks.push(r.value);
          got += r.value.length;
          if (bar) bar.style.width = Math.min(100, got / total * 100).toFixed(1) + '%';
          var label = hint.querySelector('div');
          if (label && label.firstChild) {
            label.firstChild.nodeValue = '正在载入电子课本… ' +
              (got / 1048576).toFixed(1) + ' / ' + (total / 1048576).toFixed(1) + ' MB';
          }
          return pump();
        });
      }
      return pump();
    });
  }

  /* ---------------- 渲染 ---------------- */
  function computeScale(vp1) {
    var wrap = $('#kbWrap');
    var availW = Math.max(280, wrap.clientWidth - 44);
    var availH = Math.max(280, wrap.clientHeight - 44);
    if (S.fit === 'width') return availW / vp1.width;
    if (S.fit === 'page') return Math.min(availW / vp1.width, availH / vp1.height);
    return S.scale;
  }

  function renderPage(n, opts) {
    opts = opts || {};
    if (!S.doc || !S.visible) return Promise.resolve();
    if (S.rendering) { S.pendingRender = { n: n, opts: opts }; return Promise.resolve(); }
    n = Math.max(1, Math.min(S.pageTotal, n | 0));
    S.rendering = true;

    var wrap = $('#kbWrap'), box = $('#kbBox');
    var keep = opts.keepView ? { sl: wrap.scrollLeft, st: wrap.scrollTop } : null;
    var prevPage = S.pdfPage;

    function done() {
      S.rendering = false;
      if (S.pendingRender) {
        var p = S.pendingRender;
        S.pendingRender = null;
        renderPage(p.n, p.opts);
      }
    }

    return S.doc.getPage(n).then(function (page) {
      S.page = page;
      S.pdfPage = n;

      var vp1 = page.getViewport({ scale: 1 });
      S.base = { w: vp1.width, h: vp1.height };
      if (S.fit === 'page' || S.fit === 'width') S.scale = computeScale(vp1);

      var cssW = S.base.w * S.scale, cssH = S.base.h * S.scale;

      // 位图分辨率跟随缩放，同时限制总像素，避免高倍时卡顿
      var dpr = Math.min(2, window.devicePixelRatio || 1);
      var area = S.base.w * S.base.h;
      var bs = S.scale * dpr;
      var maxPx = 15e6;
      if (area * bs * bs > maxPx) bs = Math.sqrt(maxPx / area);

      var vpRender = page.getViewport({ scale: bs });
      var cv = $('#kbCanvas');
      cv.width = Math.max(1, Math.round(vpRender.width));
      cv.height = Math.max(1, Math.round(vpRender.height));
      cv.style.width = cssW + 'px';
      cv.style.height = cssH + 'px';
      box.style.width = cssW + 'px';
      box.style.height = cssH + 'px';

      var ctx = cv.getContext('2d');
      ctx.setTransform(1, 0, 0, 1, 0, 0);
      ctx.fillStyle = '#fff';
      ctx.fillRect(0, 0, cv.width, cv.height);

      return page.render({ canvasContext: ctx, viewport: vpRender }).promise;
    }).then(function () {
      S.renderScale = S.scale;
      S.viewport = S.page.getViewport({ scale: S.scale });   // 高亮坐标用 CSS 像素

      var hl = $('#kbHl');
      hl.style.transform = '';
      hl.innerHTML = '';

      updateChrome(S.pdfPage);
      buildChips(S.pdfPage, true);

      var anchor = opts.anchor || '';
      if (anchor) highlight(anchor, { scroll: opts.scroll !== false, fallback: S.anchorText });
      else if (!opts.silent) syncPageContext();

      var wrap2 = $('#kbWrap');
      if (keep) {
        wrap2.scrollLeft = keep.sl;
        wrap2.scrollTop = keep.st;
      } else if (!anchor) {
        wrap2.scrollTo({ top: 0, left: 0, behavior: 'auto' });
      }
      if (prevPage !== S.pdfPage && !opts.silent) {
        var box2 = $('#kbBox');
        box2.style.animation = 'none';
        void box2.offsetWidth;
        box2.style.animation = '';
      }
    }).catch(function (e) {
      if (!e || e.name !== 'RenderingCancelledException') console.warn('[kb]', e);
    }).then(done, done);
  }

  function updateChrome(n) {
    $('#kbPage').value = n;
    $('#kbPrev').disabled = n <= 1;
    $('#kbNext').disabled = n >= S.pageTotal;
    var row = pageRow(n);
    var book = row && row.book;
    $('#kbBookPage').textContent = book ? '课本 P.' + book : ((row && row.label) || '前置页');
    $('#kbPgMark').textContent = book ? '课本 P.' + book + ' · PDF ' + n : 'PDF ' + n;
    $('#kbZoomPct').textContent = Math.round(S.scale * 100) + '%';
    $('#kbFitPage').classList.toggle('on', S.fit === 'page');
  }

  function pointsOnPage(pdf) {
    return (ptsByPage[pdf] || []).slice().sort(function (a, b) {
      return String(a.id).localeCompare(String(b.id));
    });
  }

  /* 当前页所在的小节：取"起始页不大于本页"的最后一个 */
  function nearestSection(pdf) {
    var list = (S.data && S.data.sections) || [];
    var best = null;
    for (var i = 0; i < list.length; i++) {
      if (list[i].pdfPage <= pdf) {
        if (!best || list[i].pdfPage >= best.pdfPage) best = list[i];
      }
    }
    return best || list[0] || null;
  }

  function nearestPoint(pdf) {
    var list = (S.data && S.data.points) || [];
    var after = null, before = null;
    for (var i = 0; i < list.length; i++) {
      if (list[i].pdfPage >= pdf) {
        if (!after || list[i].pdfPage < after.pdfPage) after = list[i];
      }
      if (!before || list[i].pdfPage > before.pdfPage) before = list[i];
    }
    return after || before;
  }

  /* 这页没有登记知识点时，别让右侧停在上一页的内容上 */
  function renderEmptyPagePanel(pdf) {
    var panel = $('#kbPanel');
    if (!panel) return;
    var row = pageRow(pdf);
    var book = row && row.book;
    var sec = nearestSection(pdf);
    var near = nearestPoint(pdf);
    var ch = {};
    (S.data.chapters || []).forEach(function (c) { if (sec && c.id === sec.chapterId) ch = c; });

    panel.innerHTML = '<div class="kb-phead">' +
        '<div class="kb-crumb">' + esc(ch.title || '电子课本') + ' <b>›</b> 本页</div>' +
        '<h1 class="kb-title">这一页没有登记知识点</h1>' +
        '<div class="kb-meta"><span class="kb-tag">PDF 第 ' + pdf + ' 页</span>' +
          (book ? '<span class="kb-tag pg">课本 P.' + book + '</span>' : '') +
        '</div></div>' +
      '<div class="kb-pbody">' +
        '<div class="kb-block"><div class="kb-lab">说明</div>' +
          '<div class="kb-def sub">教材里的图表页、例题页通常不单独登记知识点。' +
          '可以用左侧目录或顶部检索跳到相关知识点，也可以继续翻页。</div></div>' +
        (sec ? '<div class="kb-block"><div class="kb-lab">本页所属</div>' +
          '<div class="kb-loc">' + esc(sec.title) +
          '（课本 P.' + (sec.bookPage == null ? '—' : sec.bookPage) + '）</div></div>' : '') +
        (near ? '<div class="kb-block"><div class="kb-lab">附近的知识点</div>' +
          '<button class="kb-sib" data-kbid="' + near.id + '" data-tip="right">' +
          '<span>' + esc(near.title) + '</span><span class="pp">P.' +
          (near.bookPage == null ? '—' : near.bookPage) + '</span></button></div>' : '') +
      '</div>';
    panel.classList.remove('kb-in');
    void panel.offsetWidth;
    panel.classList.add('kb-in');
  }

  /* 翻页/换页后同步三处：本页 chips、右侧解析、左侧目录高亮 */
  function syncPageContext() {
    var pdf = S.pdfPage;
    buildChips(pdf, true);
    var list = pointsOnPage(pdf);

    if (!list.length) {
      S.cur = null;
      S.hlText = '';
      S.anchorText = '';
      markActive(null);
      renderEmptyPagePanel(pdf);
      return;
    }
    var keep = S.cur ? list.filter(function (x) { return x.id === S.cur.id; })[0] : null;
    var p = keep || list[0];
    S.cur = p;
    S.hlText = p.textbookText || p.quote || p.anchor || '';
    S.anchorText = p.anchor || '';
    renderPanel(p);
    markActive(p.id);
    if (S.hlText) highlight(S.hlText, { scroll: true, fallback: S.anchorText });
  }

  function pageRow(pdf) {
    var rows = (S.data && S.data.pageMap) || [];
    for (var i = 0; i < rows.length; i++) if (rows[i].pdf === pdf) return rows[i];
    return null;
  }

  /* ---------------- 高亮：精确到字 ----------------
   * 旧版“黄带位置不准”的三个根子，这里逐个解决：
   * 1) 匹配层：PDF 文本层与抽取原文的字形并不总一致（全角/半角数字、
   *    私用区装饰字形、脚注错位），数学书尤其严重；命中率一低就退化成
   *    “一回退吞三段”的兜底大块。两侧先做「折叠」归一（全角→半角、
   *    剔除 PUA 装饰字形）再匹配；仍不中就做带双向跳跃预算的逐字对齐。
   * 2) 横向：item 内字符宽度并非均分（中文里夹的数字、斜体字母只有
   *    半宽），按字符数均分会越切越歪。改用 canvas 度量每字真实宽度，
   *    等比映射到 item.width 上，起止位置就是真实字形位置。
   * 3) 纵向：旧版一律取「基线−字高 到 基线」。物理书的常规字体墨迹在
   *    [−0.85h, +0.06h]，数学书的子集字体 ascent 只有 0.709、descent
   *    0.241，墨迹整体下移，黄带普遍偏高小半个字高。改用 PDF.js 给出
   *    的该字体真实 ascent/descent 定带，两本书都能贴合。 */

  var SPACE_RE = /[\s\u00a0\u2000-\u200b]/;
  /* 全角→半角折叠表：只折宽度会变的常用字符，严格一对一，索引才能回溯 */
  var FW_SYM = { '（': '(', '）': ')', '＋': '+', '－': '-',
                 '＝': '=', '＜': '<', '＞': '>', '．': '.', '｜': '|' };
  /* 数学书斜体拉丁字母在 PDF 文本层里是 CJK 区的生僻字（犪=a、狀=n、槡=√）。
     映射严格一对一，target 与文本层同规则折叠，高亮下标仍可回溯。 */
  var MATH_GLYPH = {
    '狓': 'x', '狔': 'y', '狕': 'z', '犪': 'a', '犫': 'b', '犮': 'c', '犱': 'd',
    '犲': 'e', '犳': 'f', '犵': 'g', '犺': 'h', '犻': 'i', '犼': 'j', '犽': 'k',
    '犾': 'l', '犿': 'm', '狀': 'n', '狅': 'o', '狆': 'p', '狇': 'q', '狉': 'r',
    '狊': 's', '狋': 't', '狌': 'u', '狏': 'v', '狑': 'w', '犃': 'A', '犅': 'B',
    '犆': 'C', '犇': 'D', '犈': 'E', '犉': 'F', '犌': 'G', '犎': 'H', '犐': 'I',
    '犑': 'J', '犓': 'K', '犔': 'L', '犕': 'M', '犖': 'N', '犗': 'O', '犘': 'P',
    '犙': 'Q', '犚': 'R', '犛': 'S', '犜': 'T', '犝': 'U', '犞': 'V', '犠': 'W',
    '犡': 'X', '犢': 'Y', '犣': 'Z', '槡': '√'
  };

  function foldChar(ch) {
    var c = ch.charCodeAt(0);
    if (c >= 0xE000 && c <= 0xF8FF) return null;    // 私用区装饰字形：文本层剔除
    if ((c >= 0xFF10 && c <= 0xFF19) || (c >= 0xFF21 && c <= 0xFF3A) ||
        (c >= 0xFF41 && c <= 0xFF5A)) {
      return String.fromCharCode(c - 0xFEE0);       // 全角数字/字母 → 半角
    }
    if (MATH_GLYPH[ch]) return MATH_GLYPH[ch];      // 数学斜体字形 → 普通字母
    return FW_SYM[ch] || ch;
  }

  /* 匹配用归一：去空白 + 折叠（两侧同规则，含 PUA 剔除）。
     数学页文本层里夹着 C0/C1 控制符与零宽字符，必须一起丢掉，
     否则 exact 必然失败、只能退化成模糊高亮。 */
  function normFor(s) {
    s = String(s == null ? '' : s);
    var out = '';
    for (var i = 0; i < s.length; i++) {
      var ch = s.charAt(i), c = ch.charCodeAt(0);
      if (SPACE_RE.test(ch)) continue;
      if (c < 0x20 || (c >= 0x7f && c <= 0x9f) || c === 0xfeff ||
          (c >= 0x200b && c <= 0x200f)) continue;
      var f = foldChar(ch);
      if (f === null) continue;
      out += f;
    }
    return out;
  }

  /* 文本层索引：text 是归一串；toks 记录每个归一字来自哪个 item、以及
   * 它在 item 干净子串 sub（保留原字形，只去空白与 PUA）里的下标 */
  function buildLayer(tc) {
    var text = '', toks = [], items = [];
    tc.items.forEach(function (it, idx) {
      if (!it.str || !it.transform) { items.push(null); return; }
      var sub = '', map = [];
      for (var k = 0; k < it.str.length; k++) {
        var ch = it.str.charAt(k);
        if (SPACE_RE.test(ch)) { map.push(-1); continue; }
        var f = foldChar(ch);
        if (f === null) { map.push(-1); continue; }
        map.push(sub.length);
        sub += ch;
        toks.push({ i: idx, s: text.length, m: sub.length - 1 });
        text += f;
      }
      items.push({ it: it, sub: sub, map: map });
    });
    return { text: text, toks: toks, items: items };
  }

  /* 双向模糊对齐：文本层多出的字（脚注/别处理）跳层，目标多出的字跳目标，
   * 各有预算；两侧都花光才认输 */
  function alignFrom(full, target, start, headLen) {
    var budgetF = Math.min(14, Math.max(4, Math.round(target.length * 0.18)));
    var budgetT = Math.min(10, Math.max(3, Math.round(target.length * 0.12)));
    var p = start + headLen, t = headLen, sf = 0, st = 0;
    while (t < target.length && p < full.length) {
      if (full.charAt(p) === target.charAt(t)) { p++; t++; continue; }
      if (sf < budgetF && full.charAt(p + 1) === target.charAt(t)) { sf++; p++; continue; }
      if (st < budgetT && full.charAt(p) === target.charAt(t + 1)) { st++; t++; continue; }
      if (sf < budgetF) { sf++; p++; continue; }
      if (st < budgetT) { st++; t++; continue; }
      break;
    }
    if (t >= target.length * 0.92) return { start: start, end: p };
    return null;
  }

  /* 定位：精确 indexOf 优先；失败按多档头长做模糊对齐，层内每个出现处都试 */
  function locate(full, target) {
    var i = full.indexOf(target);
    if (i >= 0) return { start: i, end: i + target.length, exact: true };
    if (target.length < 6) return null;
    var heads = [18, 12, 8, 6, 4];
    for (var h = 0; h < heads.length; h++) {
      var head = target.slice(0, heads[h]);
      var from = 0, at;
      while ((at = full.indexOf(head, from)) >= 0) {
        var span = alignFrom(full, target, at, heads[h]);
        if (span) return span;
        from = at + 1;
      }
    }
    return null;
  }

  /* 句末判定：全角句读直接算；折叠出的 '.' 若夹在数字/字母之间按小数点跳过 */
  function isTerm(full, k) {
    var ch = full.charAt(k);
    if ('。！？；'.indexOf(ch) >= 0) return true;
    if (ch === '.') {
      var d = /[0-9A-Za-z]/;
      var prev = k > 0 ? full.charAt(k - 1) : '';
      var next = k + 1 < full.length ? full.charAt(k + 1) : '';
      return !(d.test(prev) && d.test(next));
    }
    return false;
  }

  /* 锚点兜底句：向两侧扩到句子边界。旧版一回退能吞掉三段文字，这里收紧到一句 */
  function sentenceAt(full, at, len, wantLen) {
    var start = at, minStart = Math.max(0, at - 48);
    while (start > minStart && !isTerm(full, start - 1)) start--;
    var end = Math.min(full.length, at + Math.max(len, 1));
    var cap = Math.min(48, Math.round((wantLen || 24) * 0.8));
    if ((wantLen || 0) > 80) cap = Math.min(cap, 32);
    var maxEnd = Math.min(full.length, end + Math.max(cap, 12));
    while (end < maxEnd && !isTerm(full, end - 1)) end++;
    return { start: start, end: end };
  }

  /* canvas 度量器：惰性建一个，同页多次切片共用，只需量出横向占比 */
  var mctx = null;
  function measureCtx() {
    if (!mctx) mctx = document.createElement('canvas').getContext('2d');
    return mctx;
  }

  /* 满宽字符判定：CJK、全角形式、CJK 标点等（原字判定，不看折叠结果） */
  function isFullW(c) {
    return (c >= 0x2E80 && c <= 0x9FFF) || (c >= 0xF900 && c <= 0xFAFF) ||
           (c >= 0xFF01 && c <= 0xFF60) || (c >= 0x3000 && c <= 0x303F) ||
           (c >= 0xFE30 && c <= 0xFE4F) || (c >= 0x2018 && c <= 0x201D);
  }

  /* 逐字体标定「视觉字号 / 文本矩阵字高」比例：
   * 取该字体下满宽串的步进宽 ÷ 字高，页面内取中位，稳；
   * 没有满宽串的字体退回页面级中位（常规教材是 1，数学书约 0.5）。 */
  function calFontRatio(tc, scale) {
    var byFont = {}, ratios = [];
    tc.items.forEach(function (it) {
      if (!it.str || !it.transform || it.width <= 0) return;
      var clean = '', full = true;
      for (var k = 0; k < it.str.length; k++) {
        var ch = it.str.charAt(k);
        if (SPACE_RE.test(ch)) { full = false; break; }   // 标定样本要求无空白
        var c = ch.charCodeAt(0);
        if (!isFullW(c)) { full = false; break; }
        clean += ch;
      }
      if (!full || clean.length < 2) return;
      var t = pdfjsLib.Util.transform([scale, 0, 0, -scale, 0, 0], it.transform);
      var h = Math.hypot(t[2], t[3]);
      if (!h) return;
      var per = it.width * scale / clean.length;         // 满宽步进 = 视觉字号
      var r = per / h;
      if (!(r > 0.2 && r < 1.6)) return;                  // 明显异常的样本丢弃
      (byFont[it.fontName] = byFont[it.fontName] || []).push(r);
    });
    var med = function (arr) {
      arr = arr.slice().sort(function (a, b) { return a - b; });
      return arr.length ? arr[arr.length >> 1] : 1;
    };
    Object.keys(byFont).forEach(function (f) {
      // 单样本字体的中位不可信（公式字体常只有一个 item），退回页面级比例
      if (byFont[f].length >= 2) ratios.push(med(byFont[f]));
    });
    var pageK = med(ratios);
    // 正文视觉字高：全角样本（长度≥3）的中位，用来钳制公式字体的色带高度
    var bodyH = med(tc.items.filter(function (it) {
      return it.str && it.transform && it.str.length >= 3;
    }).map(function (it) {
      var t = pdfjsLib.Util.transform([scale, 0, 0, -scale, 0, 0], it.transform);
      return Math.hypot(t[2], t[3]);
    }).filter(function (h) { return h > 0; }));
    return {
      bodyH: bodyH || 0,
      ratio: function (fontName) {
        return (byFont[fontName] && byFont[fontName].length >= 2 &&
                med(byFont[fontName])) || pageK;
      }
    };
  }

  /* 锚点可能在页内出现多次：优先选「上下文带定义提示词」的那一处，
     避免把高亮标到目录、页眉或随口一提的位置。 */
  function bestAnchorAt(full, fb, wantLen) {
    if (!fb) return -1;
    var cues = /一般地|如果|设|对于|叫做|称为|规定|定义|性质|公式|定理|这就是说/;
    var ats = [], from = 0, at;
    while ((at = full.indexOf(fb, from)) >= 0) {
      ats.push(at);
      from = at + 1;
      if (ats.length >= 8) break;
    }
    if (!ats.length) return -1;
    var best = ats[0], bestScore = -1e9;
    for (var i = 0; i < ats.length; i++) {
      var a = ats[i];
      var win = full.slice(Math.max(0, a - 60), a + fb.length + 80);
      var s = cues.test(win) ? 4 : 0;
      if (wantLen) {
        // 跨度越接近目标句子长度越可信（±60 归一）
        var est = fb.length + Math.min(48, Math.round(wantLen * 0.8));
        s -= Math.min(2, Math.abs(est - wantLen) / 60);
      }
      s -= i * 0.05;   // 同分时靠前的优先
      if (s > bestScore) { bestScore = s; best = a; }
    }
    return best;
  }

  function highlight(text, o) {
    o = o || {};
    if (!S.page || !S.viewport) return false;
    // 原文里带脚注「①（masspoint）」时，PDF 文本层往往把它排到别处，
    // 因此再准备一份去掉脚注/英文注释的匹配串，两个都试。
    var target = normFor(text);
    var alt = normFor(cleanDef(text));

    return S.page.getTextContent().then(function (tc) {
      var ly = buildLayer(tc);
      var span = null, mode = 'none';
      if (target && (span = locate(ly.text, target))) mode = span.exact ? 'exact' : 'fuzzy';
      if (!span && alt && alt !== target && (span = locate(ly.text, alt))) {
        mode = span.exact ? 'exact' : 'fuzzy';
      }
      if (!span) {
        // 仍不中：用锚点兜底，只在真正有上下文的出现处扩成一句
        var fb = normFor(o.fallback || '');
        var at = fb.length >= 6 ? bestAnchorAt(ly.text, fb, target.length) : -1;
        if (at < 0 && fb && fb.length >= 6) {
          var fz = locate(ly.text, fb);
          at = fz ? fz.start : -1;
        }
        if (at >= 0) { span = sentenceAt(ly.text, at, fb.length, target.length); mode = 'anchor'; }
      }
      S.hlInfo = { mode: mode, hit: span ? (Math.min(span.end, ly.text.length) - span.start) : 0,
                   target: target.length };
      if (!span) return false;
      var idx = span.start, end = Math.min(span.end, ly.text.length);
      var vp = S.viewport;

      // 归一字区间 → 每个 item 被覆盖的 sub（干净原字串）下标区间
      var byItem = {};
      for (var ti = 0; ti < ly.toks.length; ti++) {
        var tok = ly.toks[ti];
        if (tok.s < idx || tok.s >= end) continue;
        var rec = byItem[tok.i];
        if (!rec) {
          byItem[tok.i] = { a: tok.m, b: tok.m + 1 };
        } else {
          if (tok.m < rec.a) rec.a = tok.m;
          if (tok.m + 1 > rec.b) rec.b = tok.m + 1;
        }
      }

      /* 纵向标尺标定：视觉字号 v ≈ 满宽字符的步进宽。
       * 数学书的子集字体 FontMatrix 把字形轮廓缩了一半，文本矩阵的 h
       * 有“水分”（33.7px 的矩阵只画出 ~17px 的字），但步进宽不受影响；
       * 物理书的常规字体 v == h。逐字体测一次比例，两种教材都贴得住。 */
      var fontRatio = calFontRatio(tc, vp.scale);

      var m = measureCtx();
      var rects = [];
      Object.keys(byItem).forEach(function (key) {
        var ent = ly.items[key];
        if (!ent || !ent.it.transform) return;
        var it = ent.it;
        var t = pdfjsLib.Util.transform(vp.transform, it.transform);
        var h = Math.hypot(t[2], t[3]);
        var W = it.width * vp.scale;
        if (!W || !h) return;
        var rec = byItem[key];
        // 横向：canvas 量出子串真实宽度占比，再映射到 item.width 上
        m.font = Math.max(1, Math.round(h)) + 'px sans-serif';
        var total = m.measureText(ent.sub).width;
        var f0, f1;
        if (!total) {                                   // 度量失败退化为均匀切分
          f0 = rec.a / Math.max(1, ent.sub.length);
          f1 = rec.b / Math.max(1, ent.sub.length);
        } else {
          f0 = m.measureText(ent.sub.slice(0, rec.a)).width / total;
          f1 = m.measureText(ent.sub.slice(0, rec.b)).width / total;
        }
        // 纵向：CJK 墨迹大致占 [基线−0.82v, 基线+0.10v]，v 为标定出的视觉字号
        var v = fontRatio.ratio(it.fontName) * h;
        if (fontRatio.bodyH) {
          v = Math.max(fontRatio.bodyH * 0.75,
                       Math.min(fontRatio.bodyH * 1.35, v));
        }
        rects.push({
          left: t[4] + f0 * W,
          top: t[5] - 0.82 * v - 1,
          width: Math.max(1.5, (f1 - f0) * W),
          height: 0.92 * v + 2
        });
      });
      if (!rects.length) return false;

      /* 两阶段合并，避免一行被拆成几条互相重叠的带（半透明叠色会出接缝）：
       * ① 先按纵向重叠聚类成“行”——公式的上下标、括号里的英文注释基线
       *    常与正文差 2~5px，直接按 top 排序会在行中间断链；
       * ② 行内按 x 合并，段间空隙小于 1.9 倍行高就视作同一段。 */
      rects.sort(function (x, y) { return x.top - y.top || x.left - y.left; });
      var rows = [];
      rects.forEach(function (r) {
        for (var i = 0; i < rows.length; i++) {
          var o = rows[i];
          var ov = Math.min(r.top + r.height, o.bottom) - Math.max(r.top, o.top);
          if (ov > Math.min(r.height, o.bottom - o.top) * 0.42) {
            o.top = Math.min(o.top, r.top);
            o.bottom = Math.max(o.bottom, r.top + r.height);
            o.rs.push(r);
            return;
          }
        }
        rows.push({ top: r.top, bottom: r.top + r.height, rs: [r] });
      });
      var lines = [];
      rows.forEach(function (row) {
        var rs = row.rs.slice().sort(function (a, b) { return a.left - b.left; });
        var tol = Math.max(6, (row.bottom - row.top) * 1.9);
        var seg = null;
        rs.forEach(function (r) {
          if (seg && r.left - seg.right <= tol) {
            seg.right = Math.max(seg.right, r.left + r.width);
            seg.top = Math.min(seg.top, r.top);
            seg.bottom = Math.max(seg.bottom, r.top + r.height);
          } else {
            if (seg) lines.push(seg);
            seg = { left: r.left, right: r.left + r.width, top: r.top, bottom: r.top + r.height };
          }
        });
        if (seg) lines.push(seg);
      });
      lines.sort(function (a, b) { return a.top - b.top || a.left - b.left; });

      var layer = $('#kbHl');
      layer.innerHTML = '';
      var minTop = null, maxBottom = null;
      lines.forEach(function (l, i) {
        var d = document.createElement('div');
        d.className = 'kb-hl';
        d.style.left = (l.left - 2) + 'px';
        d.style.top = (l.top - 1) + 'px';
        d.style.width = (l.right - l.left + 4) + 'px';
        d.style.height = (l.bottom - l.top + 2) + 'px';
        d.style.animationDelay = Math.min(i * 45, 360) + 'ms';
        layer.appendChild(d);
        if (minTop === null || l.top < minTop) minTop = l.top;
        if (maxBottom === null || l.bottom > maxBottom) maxBottom = l.bottom;
      });

      var wrap = $('#kbWrap');
      if (o.scroll !== false && minTop !== null) {
        // 用高亮包围盒判断：长句/公式块不能只把顶部滚进视口
        var vh = wrap.clientHeight;
        if (minTop < wrap.scrollTop + 20 || maxBottom > wrap.scrollTop + vh - 24) {
          var top = (maxBottom - minTop) > vh - 140
            ? Math.max(0, minTop - 32)              // 高亮比视口还高：先露顶部
            : Math.max(0, minTop - 90);
          wrap.scrollTo({ top: top, behavior: 'smooth' });
        }
      }
      return true;
    });
  }

  /* ---------------- 目录树 ---------------- */
  function buildTree() {
    var tree = $('#kbTree');
    tree.innerHTML = '';
    (S.data.chapters || []).forEach(function (ch) {
      var box = document.createElement('div');
      box.className = 'kb-chap open';

      var head = document.createElement('button');
      head.className = 'kb-chaphead';
      head.innerHTML = '<svg class="chev" width="11" height="11" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.6" stroke-linecap="round" stroke-linejoin="round"><polyline points="9 6 15 12 9 18"/></svg>' +
        '<span class="ct">' + esc(ch.title) + '</span><span class="cn">' + (ch.pointCount || 0) + '</span>';
      head.addEventListener('click', function () { box.classList.toggle('open'); });

      var body = document.createElement('div');
      body.className = 'kb-chapbody';

      (ch.sections || []).forEach(function (sec) {
        var sb = document.createElement('div');
        sb.className = 'kb-sec';

        var sh = document.createElement('button');
        sh.className = 'kb-sechead';
        sh.innerHTML = '<span class="st">' + esc(sec.title) + '</span><span class="cnt">' + (sec.pointCount || 0) + '</span>';
        sh.addEventListener('click', function () {
          sb.classList.toggle('open');
          gotoSection(sec);
        });

        var pts = document.createElement('div');
        pts.className = 'kb-pts';
        (S.data.points || []).filter(function (p) { return p.section === sec.id; })
          .sort(function (a, b) { return a.pdfPage - b.pdfPage || a.id.localeCompare(b.id); })
          .forEach(function (p) {
            var b = document.createElement('button');
            b.className = 'kb-ptlink';
            b.dataset.kbid = p.id;
            b.dataset.tip = 'right';
            b.innerHTML = '<span class="pt">' + esc(p.title) + '</span><span class="pp">P.' + (p.bookPage == null ? '—' : p.bookPage) + '</span>';
            b.addEventListener('click', function () { selectPoint(p.id); });
            pts.appendChild(b);
          });

        sb.appendChild(sh);
        sb.appendChild(pts);
        body.appendChild(sb);
      });

      box.appendChild(head);
      box.appendChild(body);
      tree.appendChild(box);
    });
  }

  function markActive(id) {
    var all = document.querySelectorAll('#kbTree .kb-ptlink');
    for (var i = 0; i < all.length; i++) all[i].classList.toggle('active', all[i].dataset.kbid === id);
    if (!id) return;
    var n = document.querySelector('#kbTree .kb-ptlink[data-kbid="' + id + '"]');
    if (!n) return;
    var chap = n.closest('.kb-chap'), sec = n.closest('.kb-sec');
    if (chap && !chap.classList.contains('open')) chap.classList.add('open');
    if (sec && !sec.classList.contains('open')) sec.classList.add('open');
    var r = n.getBoundingClientRect(), t = $('#kbTree').getBoundingClientRect();
    if (r.top < t.top + 30 || r.bottom > t.bottom - 16) n.scrollIntoView({ block: 'center' });
  }

  /* ---------------- 本页知识点 chips ---------------- */
  function buildChips(pdf, silent) {
    var bar = $('#kbChips');
    if (!bar) return;
    var list = (ptsByPage[pdf] || []).slice().sort(function (a, b) {
      return a.id.localeCompare(b.id);
    });
    if (!list.length) {
      bar.innerHTML = '<span class="lab">本页知识点</span><span class="none">这一页没有登记知识点，可翻页或从左侧目录检索</span>';
      return;
    }
    var html = '<span class="lab">本页知识点</span>';
    list.forEach(function (p) {
      html += '<button class="kb-chip' + (S.cur && S.cur.id === p.id ? ' on' : '') +
        '" data-kbid="' + p.id + '" data-tip="up">' +
        '<span>' + esc(p.title) + '</span></button>';
    });
    bar.innerHTML = html;
    if (!silent) {
      var first = bar.querySelector('.kb-chip');
      if (first) first.scrollIntoView({ block: 'nearest', inline: 'nearest' });
    }
  }

  /* ---------------- 跳转 ---------------- */
  function jumpToPoint(p) {
    S.hlText = p.textbookText || p.quote || p.anchor || '';
    S.anchorText = p.anchor || '';
    if (p.pdfPage === S.pdfPage && S.page) {
      // 同页：不重渲染，只重涂高亮，转场更轻
      $('#kbHl').innerHTML = '';
      highlight(S.hlText, { fallback: S.anchorText });
      return;
    }
    renderPage(p.pdfPage, { anchor: S.hlText });
  }

  function selectPoint(id) {
    var p = ptById[id];
    if (!p) return;
    S.cur = p;
    jumpToPoint(p);
    renderPanel(p);
    markActive(id);
    buildChips(S.pdfPage, true);
  }

  function gotoSection(sec) {
    S.cur = null;
    S.hlText = '';
    markActive(null);
    renderPage(sec.pdfPage);
    renderSectionPanel(sec);
  }

  /* ---------------- 解析面板 ---------------- */
  function chapterOf(p) {
    var cs = S.data.chapters || [];
    for (var i = 0; i < cs.length; i++) if (cs[i].id === p.chapter) return cs[i];
    return {};
  }

  function renderPanel(p) {
    var ch = chapterOf(p), sec = secById[p.section] || {};
    var sibs = (S.data.points || []).filter(function (x) { return x.section === p.section; })
      .sort(function (a, b) { return a.pdfPage - b.pdfPage || a.id.localeCompare(b.id); });
    var at = sibs.findIndex(function (x) { return x.id === p.id; });
    var prev = sibs[at - 1], next = sibs[at + 1];
    var src = p.textbookSource === 'quote' ? '课本定义（原文节选）' : '课本定义（原文）';

    var html = '' +
      '<div class="kb-phead">' +
        '<div class="kb-crumb">' + esc(ch.title || '') + ' <b>›</b> ' + esc(sec.title || '') + '</div>' +
        '<h1 class="kb-title">' + esc(p.title) + '</h1>' +
        '<div class="kb-meta">' +
          '<span class="kb-tag pg">课本 P.' + (p.bookPage == null ? '—' : p.bookPage) + '</span>' +
          '<span class="kb-tag">PDF 第 ' + p.pdfPage + ' 页</span>' +
          (p.tags || []).map(function (t) { return '<span class="kb-tag">' + esc(t) + '</span>'; }).join('') +
        '</div>' +
      '</div>' +
      '<div class="kb-pbody">' +
        '<div class="kb-block">' +
          '<div class="kb-lab">' + src + '</div>' +
          '<div class="kb-def">' + esc(cleanDef(p.defText || p.quote || p.textbookText || '')) + '</div>' +
          (p.formula ? '<div class="kb-formula">' + esc(p.formula) + '</div>' : '') +
        '</div>';

    if ((p.keyPoints || []).length) {
      html += '<div class="kb-block"><div class="kb-lab">要点</div><ul class="kb-ul">' +
        p.keyPoints.map(function (x) { return '<li>' + esc(x) + '</li>'; }).join('') + '</ul></div>';
    }
    if ((p.pitfalls || []).length) {
      html += '<div class="kb-block"><div class="kb-lab">易错提醒</div><ul class="kb-ul warn">' +
        p.pitfalls.map(function (x) { return '<li>' + esc(x) + '</li>'; }).join('') + '</ul></div>';
    }
    if (p.definition) {
      html += '<div class="kb-block"><div class="kb-lab">解读</div>' +
        '<div class="kb-def sub">' + esc(p.definition) + '</div></div>';
    }
    html += '<div class="kb-block"><div class="kb-lab">课本定位</div>' +
      '<div class="kb-loc">' + esc(p.location || '') + '<br>课本第 ' + (p.bookPage == null ? '—' : p.bookPage) +
      ' 页 · PDF 第 ' + p.pdfPage + ' 页</div>' +
      // 展示优先用 displayText（已把字形清洗成正常字母）；高亮匹配仍走 textbookText
      (p.textbookText ? '<div class="kb-quote">' + esc(p.displayText || cleanDef(p.textbookText)) + '</div>' : '') +
      '</div>';

    if (p.exam) {
      html += '<div class="kb-block"><div class="kb-lab">考查方式</div>' +
        '<div class="kb-exam"><b>常见考查</b>' + esc(p.exam) + '</div></div>';
    }

    html += '<div class="kb-acts">' +
      '<button class="quiet2" id="kbReJump">在课本中定位</button>' +
      '<button class="quiet2" id="kbPrevPt"' + (prev ? '' : ' disabled') + '>上一知识点</button>' +
      '<button class="quiet2" id="kbNextPt"' + (next ? '' : ' disabled') + '>下一知识点</button>' +
      '</div>';

    html += '<div class="kb-sibs"><div class="kb-sibhead">本节知识点</div>' +
      sibs.map(function (x) {
        return '<button class="kb-sib' + (x.id === p.id ? ' on' : '') + '" data-kbid="' + x.id + '" data-tip="right">' +
          '<span>' + esc(x.title) + '</span><span class="pp">P.' + (x.bookPage == null ? '—' : x.bookPage) + '</span></button>';
      }).join('') + '</div>';

    var panel = $('#kbPanel');
    panel.innerHTML = html;
    panel.scrollTop = 0;
    panel.classList.remove('kb-in');
    void panel.offsetWidth;
    panel.classList.add('kb-in');

    var jump = $('#kbReJump');
    if (jump) jump.addEventListener('click', function () { jumpToPoint(p); });
    var prevBtn = $('#kbPrevPt'), nextBtn = $('#kbNextPt');
    if (prevBtn && prev) prevBtn.addEventListener('click', function () { selectPoint(prev.id); });
    if (nextBtn && next) nextBtn.addEventListener('click', function () { selectPoint(next.id); });
  }

  function renderSectionPanel(sec) {
    var ch = {};
    (S.data.chapters || []).forEach(function (c) { if (c.id === sec.chapterId) ch = c; });
    var pts = (S.data.points || []).filter(function (p) { return p.section === sec.id; })
      .sort(function (a, b) { return a.pdfPage - b.pdfPage || a.id.localeCompare(b.id); });
    var panel = $('#kbPanel');
    panel.innerHTML = '<div class="kb-phead">' +
        '<div class="kb-crumb">' + esc(ch.title || '') + ' <b>›</b> 小节</div>' +
        '<h1 class="kb-title">' + esc(sec.title) + '</h1>' +
        '<div class="kb-meta"><span class="kb-tag pg">课本 P.' + (sec.bookPage == null ? '—' : sec.bookPage) + '</span>' +
        '<span class="kb-tag">' + pts.length + ' 个知识点</span></div></div>' +
      '<div class="kb-pbody"><div class="kb-lab">本节知识点</div>' +
        (pts.length ? pts.map(function (p) {
          return '<button class="kb-sib" data-kbid="' + p.id + '" data-tip="right">' +
            '<span>' + esc(p.title) + '</span><span class="pp">P.' + (p.bookPage == null ? '—' : p.bookPage) + '</span></button>';
        }).join('') : '<div class="kb-loc">本节暂无知识点</div>') +
      '</div>';
    panel.classList.remove('kb-in');
    void panel.offsetWidth;
    panel.classList.add('kb-in');
  }

  /* ---------------- 检索 ---------------- */
  function scoreOf(p, k) {
    var s = 0;
    var t = String(p.title || '').toLowerCase();
    if (t === k) s = 100;
    else if (t.indexOf(k) === 0) s = 82;
    else if (t.indexOf(k) >= 0) s = 64;
    (p.aliases || []).forEach(function (a) {
      var x = String(a).toLowerCase();
      if (x === k) s = Math.max(s, 92);
      else if (x.indexOf(k) >= 0) s = Math.max(s, 56);
    });
    (p.keyPoints || []).forEach(function (kp) { if (String(kp).toLowerCase().indexOf(k) >= 0) s = Math.max(s, 34); });
    if (String(p.definition || '').toLowerCase().indexOf(k) >= 0) s = Math.max(s, 28);
    if (String(p.formula || '').toLowerCase().indexOf(k) >= 0) s = Math.max(s, 26);
    if (String(p.textbookText || '').toLowerCase().indexOf(k) >= 0) s = Math.max(s, 20);
    if ((p.tags || []).join(' ').toLowerCase().indexOf(k) >= 0) s = Math.max(s, 18);
    var sec = secById[p.section];
    if (sec && String(sec.title).toLowerCase().indexOf(k) >= 0) s = Math.max(s, 14);
    return s;
  }

  function search(q) {
    var raw = q.trim().toLowerCase();
    if (!raw) return [];
    var tokens = raw.split(/\s+/).filter(Boolean);
    var out = [];
    (S.data.points || []).forEach(function (p) {
      var best = 0;
      tokens.forEach(function (k) { best = Math.max(best, scoreOf(p, k)); });
      if (tokens.length > 1) {
        var hay = [p.title, (p.aliases || []).join(' '), (p.keyPoints || []).join(' '),
                   p.definition, (p.tags || []).join(' ')].join(' ').toLowerCase();
        var all = tokens.every(function (t) { return hay.indexOf(t) >= 0; });
        if (!all) best = Math.min(best, 10);
      }
      if (best > 0) out.push({ p: p, s: best });
    });
    return out.sort(function (a, b) { return b.s - a.s || a.p.pdfPage - b.p.pdfPage; })
      .slice(0, 40).map(function (x) { return x.p; });
  }

  var resList = [], resIdx = -1;

  function renderResults(list, q) {
    var box = $('#kbResults');
    resList = list;
    resIdx = list.length ? 0 : -1;
    if (!list.length) {
      box.innerHTML = '<div class="kb-rempty">没有匹配的知识点。换个更短的关键词，或直接翻目录。</div>';
      box.classList.add('on');
      return;
    }
    var k = q.trim();
    var re = new RegExp(k.replace(/[.*+?^${}()|[\]\\]/g, '\\$&'), 'ig');
    box.innerHTML = list.map(function (p, i) {
      var sec = secById[p.section] || {};
      var t = esc(p.title).replace(re, function (m) { return '<mark>' + m + '</mark>'; });
      return '<div class="kb-ritem' + (i === 0 ? ' on' : '') + '" data-i="' + i + '" data-kbid="' + p.id + '" data-tip="right">' +
        '<span class="t">' + t + '</span><span class="p">' + esc(sec.title || '') +
        ' · P.' + (p.bookPage == null ? '—' : p.bookPage) + '</span></div>';
    }).join('');
    box.classList.add('on');
    var items = box.querySelectorAll('.kb-ritem');
    for (var i = 0; i < items.length; i++) {
      items[i].style.animationDelay = Math.min(i * 16, 200) + 'ms';
      items[i].addEventListener('click', function () { pick(+this.dataset.i); });
      items[i].addEventListener('mousemove', function () { setResIdx(+this.dataset.i); });
    }
  }

  function setResIdx(i) {
    resIdx = i;
    var items = document.querySelectorAll('#kbResults .kb-ritem');
    for (var j = 0; j < items.length; j++) items[j].classList.toggle('on', j === i);
  }

  function pick(i) {
    var p = resList[i];
    if (!p) return;
    hideResults();
    $('#kbQ').blur();
    selectPoint(p.id);
    hideTip();
  }

  function hideResults() {
    $('#kbResults').classList.remove('on');
    resIdx = -1;
  }

  /* ---------------- 缩放 / 拖拽 ---------------- */
  function queueZoom(factor, cx, cy) {
    if (S.pendingZoom) {
      S.pendingZoom.factor *= factor;
      S.pendingZoom.cx = cx; S.pendingZoom.cy = cy;
    } else {
      S.pendingZoom = { factor: factor, cx: cx, cy: cy };
    }
    if (S.zoomRaf) return;
    S.zoomRaf = requestAnimationFrame(function () {
      S.zoomRaf = 0;
      var p = S.pendingZoom;
      S.pendingZoom = null;
      if (p) zoomAt(p.factor, p.cx, p.cy);
    });
  }

  function zoomAt(factor, cx, cy) {
    var wrap = $('#kbWrap'), box = $('#kbBox');
    if (!S.base) return;
    var old = S.scale;
    var next = Math.max(0.2, Math.min(8, old * factor));
    if (Math.abs(next - old) < 0.002) return;

    var r1 = box.getBoundingClientRect();
    var rx = (cx - r1.left) / Math.max(1, r1.width);
    var ry = (cy - r1.top) / Math.max(1, r1.height);

    S.scale = next;
    S.fit = 'none';
    var w = S.base.w * next, h = S.base.h * next;
    box.style.width = w + 'px';
    box.style.height = h + 'px';
    var cv = $('#kbCanvas');
    cv.style.width = w + 'px';
    cv.style.height = h + 'px';

    var hl = $('#kbHl');
    hl.style.transformOrigin = '0 0';
    hl.style.transform = S.renderScale ? 'scale(' + (next / S.renderScale) + ')' : '';

    var r2 = box.getBoundingClientRect();
    wrap.scrollLeft += (r2.left + rx * r2.width) - cx;
    wrap.scrollTop += (r2.top + ry * r2.height) - cy;

    updateChrome(S.pdfPage);
    scheduleRezoom();
  }

  function scheduleRezoom() {
    clearTimeout(S.zoomTimer);
    S.zoomTimer = setTimeout(function () {
      if (!S.doc) return;
      if (Math.abs(S.scale - S.renderScale) / (S.renderScale || 1) < 0.03) return;
      renderPage(S.pdfPage, {
        anchor: S.cur ? S.hlText : '',
        keepView: true, silent: true, scroll: false
      });
    }, 260);
  }

  function setFit(mode) {
    S.fit = mode;
    updateChrome(S.pdfPage);
    renderPage(S.pdfPage, { anchor: S.cur ? S.hlText : '' });
  }

  function zoomCenter(factor) {
    var r = $('#kbWrap').getBoundingClientRect();
    queueZoom(factor, r.left + r.width / 2, r.top + r.height / 2);
  }

  function bindPanZoom() {
    var wrap = $('#kbWrap');
    var drag = null, raf = 0, mx = 0, my = 0;

    wrap.addEventListener('pointerdown', function (e) {
      if (e.button !== 0 && e.button !== 1) return;
      if (e.target.closest('button, a, input')) return;
      var wr = wrap.getBoundingClientRect();
      if (e.clientX - wr.left > wrap.clientWidth || e.clientY - wr.top > wrap.clientHeight) return;
      drag = { x: e.clientX, y: e.clientY, sl: wrap.scrollLeft, st: wrap.scrollTop, id: e.pointerId };
      mx = e.clientX; my = e.clientY;
      wrap.classList.add('grabbing');
      try { wrap.setPointerCapture(e.pointerId); } catch (err) {}
      e.preventDefault();
    });

    wrap.addEventListener('pointermove', function (e) {
      if (!drag || e.pointerId !== drag.id) return;
      mx = e.clientX; my = e.clientY;
      if (!raf) {
        raf = requestAnimationFrame(function () {
          raf = 0;
          if (!drag) return;
          wrap.scrollLeft = drag.sl - (mx - drag.x);
          wrap.scrollTop = drag.st - (my - drag.y);
        });
      }
    }, { passive: true });

    function end() {
      if (!drag) return;
      drag = null;
      wrap.classList.remove('grabbing');
      if (raf) { cancelAnimationFrame(raf); raf = 0; }
    }
    wrap.addEventListener('pointerup', end);
    wrap.addEventListener('pointercancel', end);
    wrap.addEventListener('lostpointercapture', end);

    wrap.addEventListener('wheel', function (e) {
      if (e.shiftKey && !e.ctrlKey) return;
      e.preventDefault();
      var unit = e.deltaMode === 1 ? 16 : e.deltaMode === 2 ? wrap.clientHeight : 1;
      var factor = Math.exp(-e.deltaY * unit * 0.0012);
      queueZoom(Math.max(0.5, Math.min(2, factor)), e.clientX, e.clientY);
    }, { passive: false });

    wrap.addEventListener('dblclick', function () { setFit(S.fit === 'page' ? 'width' : 'page'); });
  }

  /* ---------------- hover 卡片 ---------------- */
  var tipEl = null, tipTimer = 0, tipHideTimer = 0, tipFor = null;

  function ensureTip() {
    if (tipEl) return tipEl;
    tipEl = document.createElement('div');
    tipEl.className = 'kb-tip';
    tipEl.innerHTML = '<div class="kb-tip-in"></div>';
    document.body.appendChild(tipEl);

    // 鼠标移进卡片时不要收：这是"从知识点移到卡片继续看"的关键一步
    tipEl.addEventListener('mouseenter', function () {
      clearTimeout(tipTimer);
      clearTimeout(tipHideTimer);
    });
    tipEl.addEventListener('mouseleave', function () {
      clearTimeout(tipHideTimer);
      tipHideTimer = setTimeout(hideTip, 140);
    });
    // 卡片本身可点：等同于点知识点
    tipEl.addEventListener('click', function (e) {
      var id = tipEl.dataset.kbid;
      if (!id) return;
      if (e.target.closest('.kb-tip-nav')) return;
      hideTip();
      selectPoint(id);
    });
    return tipEl;
  }

  function tipHTML(p) {
    var sec = secById[p.section] || {};
    var ch = chapterOf(p);
    // defText 已清洗；缺它时优先用 displayText（数学书字形映射版），避免卡片出现犪/槡 等字形
    var def = cleanDef(p.defText || p.displayText || p.quote || p.textbookText || '');
    var short = def.length > 104 ? def.slice(0, 104) + '…' : def;
    var formula = String(p.formula || '').split('\n')[0];
    return '<div class="kb-tip-head"><b>' + esc(p.title) + '</b>' +
        '<span class="p">P.' + (p.bookPage == null ? '—' : p.bookPage) + '</span></div>' +
      (short ? '<div class="kb-tip-def">' + esc(short) + '</div>' : '') +
      (formula ? '<div class="kb-tip-formula">' + esc(formula) + '</div>' : '') +
      '<div class="kb-tip-foot">' + esc(ch.title || '') + ' <span>›</span> ' + esc(sec.title || '') +
        '<span class="r">点击定位 ›</span></div>';
  }

  function showTip(anchor, id) {
    var p = ptById[id];
    if (!p) return;
    var tip = ensureTip();
    var changed = tipFor !== id;
    if (changed) {
      tip.firstChild.innerHTML = tipHTML(p);
      tipFor = id;
    }
    tip.dataset.kbid = id;
    // 先量尺寸再定位，避免在左上角闪一下
    var tw = tip.offsetWidth, th = tip.offsetHeight;
    var r = anchor.getBoundingClientRect();
    var x, y;
    if (anchor.dataset.tip === 'up') {
      x = r.left + r.width / 2 - tw / 2;
      y = r.top - th - 10;
      if (y < 8) y = r.bottom + 10;
    } else {
      x = r.right + 10;
      y = r.top;
      if (x + tw > window.innerWidth - 10) x = r.left - tw - 10;
    }
    x = Math.max(8, Math.min(x, window.innerWidth - tw - 8));
    y = Math.max(8, Math.min(y, window.innerHeight - th - 8));
    tip.style.transform = 'translate(' + Math.round(x) + 'px,' + Math.round(y) + 'px)';
    if (!tip.classList.contains('on')) {
      requestAnimationFrame(function () { tip.classList.add('on'); });
    }
  }

  function hideTip() {
    clearTimeout(tipTimer);
    clearTimeout(tipHideTimer);
    tipFor = null;
    if (tipEl) tipEl.classList.remove('on');
  }

  function bindTip() {
    var view = $('#textView');
    view.addEventListener('mouseover', function (e) {
      var a = e.target.closest('[data-kbid]');
      if (!a) return;
      if (a === tipFor) { clearTimeout(tipHideTimer); return; }
      clearTimeout(tipTimer);
      // 取消上一个条目排队中的隐藏，否则快速划过时卡片会闪一下就没
      clearTimeout(tipHideTimer);
      var id = a.dataset.kbid;
      tipTimer = setTimeout(function () { showTip(a, id); }, 120);
    });
    view.addEventListener('mouseout', function (e) {
      var a = e.target.closest('[data-kbid]');
      if (!a) return;
      var to = e.relatedTarget;
      if (to && to.closest) {
        if (to.closest('[data-kbid]') === a) return;   // 还在同一个知识点内移动
        if (to.closest('.kb-tip')) return;             // 正移向卡片
      }
      clearTimeout(tipTimer);
      clearTimeout(tipHideTimer);
      // 留一点时间给"从知识点挪到卡片"这段空隙，太急会闪一下就没了
      tipHideTimer = setTimeout(hideTip, 220);
    });
    // 滚动/翻页时卡片会飘，直接收掉
    $('#kbWrap').addEventListener('scroll', hideTip, { passive: true });
    $('#kbTree').addEventListener('scroll', hideTip, { passive: true });
  }

  /* ---------------- 目录 / 解析 折叠 ----------------
   * 之前的问题：①把子项 display:none 掉，栅格剩下的子项会错位到别的列（中间栏被挤成一条）；
   * ②列宽动画 220ms，却在 240ms 才重算缩放，经常量到动画中间值，页面大小忽大忽小。
   * 现在：列宽过渡 + 保留占位，等 transitionend（或兜底 340ms）后再按最终宽度重绘一次。 */
  function togglePane(which, btn) {
    var body = $('.kb-body');
    if (!body) return;
    var cls = which === 'side' ? 'no-side' : 'no-panel';
    var hidden = body.classList.toggle(cls);
    var name = which === 'side' ? '目录' : '解析';
    btn.classList.toggle('on', !hidden);
    btn.title = hidden ? (name + '已隐藏，点击显示') : (name + '显示中，点击隐藏');
    relayoutForPane();
  }

  var paneTimer = 0;
  function relayoutForPane() {
    var body = $('.kb-body');
    if (!body) return;
    clearTimeout(paneTimer);
    var done = false;
    var fire = function () {
      if (done) return;
      done = true;
      body.removeEventListener('transitionend', onEnd);
      if (S.doc && S.visible) {
        renderPage(S.pdfPage, { anchor: S.cur ? S.hlText : '', keepView: true });
      }
    };
    var onEnd = function (e) {
      if (e.target === body && e.propertyName === 'grid-template-columns') fire();
    };
    body.addEventListener('transitionend', onEnd);
    // 系统开了"减少动效"或值没变化时 transitionend 不触发，兜底一次
    paneTimer = setTimeout(fire, 340);
  }

  function syncPaneButtons() {
    var body = $('.kb-body');
    if (!body) return;
    var pairs = [['#kbToggleSide', 'no-side', '目录'], ['#kbTogglePanel', 'no-panel', '解析']];
    pairs.forEach(function (it) {
      var btn = $(it[0]);
      if (!btn) return;
      var hidden = body.classList.contains(it[1]);
      btn.classList.toggle('on', !hidden);
      btn.title = hidden ? (it[2] + '已隐藏，点击显示') : (it[2] + '显示中，点击隐藏');
    });
  }

  /* ---------------- 事件绑定 ---------------- */
  function bindUI() {
    bindPanZoom();
    bindTip();
    bindBookPick();
    syncPaneButtons();

    // 本页知识点条 / 面板里的知识点按钮：内容会随翻页重绘，用事件委托
    $('#kbChips').addEventListener('click', function (e) {
      var b = e.target.closest('.kb-chip');
      if (b && b.dataset.kbid) selectPoint(b.dataset.kbid);
    });
    $('#kbPanel').addEventListener('click', function (e) {
      var b = e.target.closest('.kb-sib');
      if (b && b.dataset.kbid) selectPoint(b.dataset.kbid);
    });

    var q = $('#kbQ'), timer = 0;
    q.addEventListener('input', function () {
      clearTimeout(timer);
      timer = setTimeout(function () {
        var v = q.value;
        if (!v.trim()) { hideResults(); return; }
        renderResults(search(v), v);
      }, 90);
    });
    q.addEventListener('keydown', function (e) {
      if (e.key === 'ArrowDown') {
        e.preventDefault();
        if (resList.length) setResIdx(Math.min(resList.length - 1, resIdx + 1));
      } else if (e.key === 'ArrowUp') {
        e.preventDefault();
        if (resList.length) setResIdx(Math.max(0, resIdx - 1));
      } else if (e.key === 'Enter') {
        e.preventDefault();
        pick(resIdx < 0 ? 0 : resIdx);
      } else if (e.key === 'Escape') {
        hideResults();
        q.blur();
      }
    });
    q.addEventListener('focus', function () {
      if (q.value.trim() && resList.length) $('#kbResults').classList.add('on');
    });
    document.addEventListener('click', function (e) {
      if (!e.target.closest('.kb-search')) hideResults();
    });

    $('#kbPrev').addEventListener('click', function () { renderPage(S.pdfPage - 1); });
    $('#kbNext').addEventListener('click', function () { renderPage(S.pdfPage + 1); });
    $('#kbPage').addEventListener('keydown', function (e) {
      if (e.key !== 'Enter') return;
      var n = parseInt(e.target.value, 10);
      if (n >= 1 && n <= S.pageTotal) renderPage(n);
      else e.target.value = S.pdfPage;
    });
    $('#kbPage').addEventListener('blur', function (e) { e.target.value = S.pdfPage; });

    $('#kbZoomIn').addEventListener('click', function () { zoomCenter(1.25); });
    $('#kbZoomOut').addEventListener('click', function () { zoomCenter(1 / 1.25); });
    $('#kbFitPage').addEventListener('click', function () { setFit('page'); });

    $('#kbToggleSide').addEventListener('click', function () { togglePane('side', this); });
    $('#kbTogglePanel').addEventListener('click', function () { togglePane('panel', this); });

    $('#kbToggleAll').addEventListener('click', function () {
      var chaps = document.querySelectorAll('.kb-chap');
      var anyClosed = false;
      for (var i = 0; i < chaps.length; i++) if (!chaps[i].classList.contains('open')) anyClosed = true;
      for (var j = 0; j < chaps.length; j++) chaps[j].classList.toggle('open', anyClosed);
      this.textContent = anyClosed ? '收起全部' : '展开全部';
    });

    document.addEventListener('keydown', function (e) {
      if (!S.visible) return;
      var tag = (document.activeElement && document.activeElement.tagName) || '';
      var inField = /^(INPUT|TEXTAREA)$/.test(tag);
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'k') {
        e.preventDefault();
        $('#kbQ').focus();
        $('#kbQ').select();
        return;
      }
      if (inField) return;
      if (bookPick.open) return;        // 切换菜单开着时不响应翻页/缩放快捷键
      if (e.key === 'ArrowLeft') renderPage(S.pdfPage - 1);
      else if (e.key === 'ArrowRight') renderPage(S.pdfPage + 1);
      else if (e.key === '+' || e.key === '=') zoomCenter(1.25);
      else if (e.key === '-') zoomCenter(1 / 1.25);
    });

    var rt = 0;
    window.addEventListener('resize', function () {
      clearTimeout(rt);
      rt = setTimeout(function () {
        if (!S.doc || !S.visible) return;
        if (S.fit === 'none') return;
        renderPage(S.pdfPage, { anchor: S.cur ? S.hlText : '', keepView: true });
      }, 180);
    });
  }

  /* ---------------- 页面骨架 ---------------- */
  var VIEW_HTML = '' +
    '<div class="kb-bar">' +
      '<div class="kb-search">' +
        '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><circle cx="11" cy="11" r="7"/><line x1="16.5" y1="16.5" x2="21" y2="21"/></svg>' +
        '<input id="kbQ" type="text" autocomplete="off" spellcheck="false" placeholder="检索知识点：名称 / 别名 / 关键词，如「加速度」「胡克定律」">' +
        '<kbd>Ctrl K</kbd>' +
        '<div class="kb-results" id="kbResults"></div>' +
      '</div>' +
      '<div class="kb-bookpick" id="kbBookPick">' +
        '<button class="kb-bookbtn" id="kbBookBtn" type="button" title="切换课本" aria-haspopup="listbox" aria-expanded="false">' +
          '<svg class="bk" width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M4 19.5A2.5 2.5 0 0 1 6.5 17H20"/><path d="M6.5 2H20v20H6.5A2.5 2.5 0 0 1 4 19.5v-15A2.5 2.5 0 0 1 6.5 2z"/></svg>' +
          '<span class="kb-bookname" id="kbBookName">加载中…</span>' +
          '<svg class="chev" width="10" height="10" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.6" stroke-linecap="round" stroke-linejoin="round"><polyline points="6 9 12 15 18 9"/></svg>' +
        '</button>' +
        '<div class="kb-bookmenu" id="kbBookMenu" role="listbox" aria-label="选择课本"></div>' +
      '</div>' +
      '<span class="kb-spacer"></span>' +
      '<button class="kb-btn" id="kbPrev" title="上一页（←）">‹</button>' +
      '<input class="kb-pgin" id="kbPage" value="1" inputmode="numeric">' +
      '<span class="kb-pgtot">/ <b id="kbTotal">—</b></span>' +
      '<button class="kb-btn" id="kbNext" title="下一页（→）">›</button>' +
      '<span class="kb-pagebadge" id="kbBookPage">课本 —</span>' +
      '<span class="kb-zoom">' +
        '<button class="kb-btn" id="kbZoomOut" title="缩小（-）">−</button>' +
        '<em id="kbZoomPct">100%</em>' +
        '<button class="kb-btn" id="kbZoomIn" title="放大（+）">＋</button>' +
        '<button class="kb-btn" id="kbFitPage" title="整页适应（双击页面切换）">适页</button>' +
      '</span>' +
      '<button class="kb-btn kb-toggle" id="kbToggleSide" title="显示/隐藏目录">目录</button>' +
      '<button class="kb-btn kb-toggle" id="kbTogglePanel" title="显示/隐藏解析">解析</button>' +
    '</div>' +
    '<div class="kb-body">' +
      '<aside class="kb-side">' +
        '<div class="kb-side-head"><span>知识点目录</span><button id="kbToggleAll">收起全部</button></div>' +
        '<div class="kb-tree" id="kbTree"></div>' +
      '</aside>' +
      '<div class="kb-stage">' +
        '<div class="kb-canvaswrap" id="kbWrap">' +
          '<div class="kb-pagebox" id="kbBox">' +
            '<canvas id="kbCanvas"></canvas>' +
            '<div class="kb-hlclip"><div class="kb-hllayer" id="kbHl"></div></div>' +
            '<div class="kb-pgmark" id="kbPgMark">P.1</div>' +
          '</div>' +
          '<div class="kb-hint" id="kbHint">正在准备电子课本…</div>' +
        '</div>' +
        '<div class="kb-chips" id="kbChips"><span class="lab">本页知识点</span></div>' +
      '</div>' +
      '<aside class="kb-panel" id="kbPanel">' +
        '<div class="kb-empty"><b>选一个知识点开始</b>' +
        '左侧按「章 → 节 → 知识点」组织；<br>顶部检索支持别名与关键词，回车直达对应页；<br>' +
        '鼠标停在知识点上可先看简要卡片，点击跳到课本原文。</div>' +
      '</aside>' +
    '</div>';

  /* ---------------- 对外接口 ---------------- */
  window.ThinkFlowKB = {
    _s: S,
    _locate: locate,
    _norm: norm,
    _clean: cleanDef,
    init: init,
    openPoint: openPoint,
    openPage: openPage,
    onShow: function () {
      S.visible = true;
      if (S.doc && !S.shown) {
        S.shown = true;
        renderPage(S.pdfPage);
      }
    },
    onHide: function () {
      S.visible = false;
      hideTip();
      hideResults();
    }
  };
})();
