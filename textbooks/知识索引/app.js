/* 启思 · 教材知识索引 —— 交互逻辑
 * 依赖：vendor/pdfjs/pdf.min.js（本地化，无需联网）
 * 数据：knowledge.json（由 工具/build_knowledge.py 生成）
 */
(() => {
  'use strict';

  const $ = (s, r = document) => r.querySelector(s);
  const el = (tag, cls, html) => {
    const n = document.createElement(tag);
    if (cls) n.className = cls;
    if (html != null) n.innerHTML = html;
    return n;
  };
  const esc = s => String(s == null ? '' : s)
    .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');
  const norm = s => String(s || '').replace(/[\s\u00a0\u2003]+/g, '');

  const S = {
    data: null,
    books: [],         // 知识库/index.json 里的课本清单
    doc: null,
    pdfPage: 1,
    pageTotal: 0,
    page: null,
    viewport: null,
    scale: 1,          // 当前视觉缩放（CSS px / PDF pt）
    renderScale: 1,    // 当前位图的渲染缩放
    base: null,        // {w,h} 页面在 scale=1 时的尺寸
    fit: 'page',       // page | width | none
    cur: null,
    results: [],
    ridx: -1,
    renderTask: null,
    rendering: false,
    pendingRender: null,
    zoomTimer: null,
    zoomRaf: 0,
    pendingZoom: null,
    hlText: '',
    anchorText: '',      // 兜底锚点：整句匹配不上时按锚点扩句
    hlInfo: null,        // 调试/回归用：本次高亮的命中方式
  };

  const secById = {};
  const ptById = {};

  /* ---------------- 主题 ---------------- */
  function applyTheme() {
    const saved = localStorage.getItem('tf-index-theme');
    const dark = saved ? saved === 'dark' : true;
    document.body.classList.toggle('light', !dark);
  }
  function toggleTheme() {
    const light = !document.body.classList.contains('light');
    document.body.classList.toggle('light', light);
    localStorage.setItem('tf-index-theme', light ? 'light' : 'dark');
  }

  /* ---------------- 启动 / 课本切换 ---------------- */
  async function fetchJson(url) {
    const r = await fetch(url, { cache: 'no-store' });
    if (!r.ok) throw new Error('HTTP ' + r.status + ' ' + url);
    return await r.json();
  }

  async function boot() {
    applyTheme();
    $('#themeBtn').onclick = toggleTheme;
    bindUI();

    try {
      const idx = await fetchJson('知识库/index.json');
      S.books = idx.books || [];
      populateBooks(S.books);
      const want = new URLSearchParams(location.search).get('book') ||
        localStorage.getItem('tf-index-book') || idx.default ||
        (S.books[0] && S.books[0].id);
      await switchBook(want, { first: true });
    } catch (e) {
      // 兼容旧版单书数据（只有 knowledge.json 的情况）
      try {
        const data = await fetchJson('knowledge.json');
        S.books = [{ id: 'legacy', file: 'knowledge.json',
                     label: data.book.title || '教材' }];
        populateBooks(S.books);
        applyBook(data, null);
        loadPdf({ honorHash: true });
      } catch (e2) {
        showHint('无法读取 <code>知识库/index.json</code>。请用 <code>启动知识索引.bat</code> 启动本地服务后访问本页（浏览器直接打开本地文件会拦截数据读取）。');
      }
    }
  }

  /* ---------------- 课本切换器（自绘下拉，不用原生 select） ----------------
   * 与主程序课本页同一套交互：按钮 + 浮层菜单 + 完整键盘操作 */
  const bookPick = { open: false, hover: 0, ids: [] };

  function populateBooks(books) {
    bookPick.ids = books.map(b => b.id);
    $('#bookBtn').disabled = books.length < 2;   // 单本书：按钮纯展示
    syncBookButton();
    const menu = $('#bookMenu');
    menu.innerHTML = books.map((b, i) => {
      const subj = String(b.subject || b.label || b.title || b.id || '书');
      const meta = [];
      if (b.points) meta.push(b.points + ' 个知识点');
      if (b.pages) meta.push(b.pages + ' 页');
      return `<button class="bookopt" type="button" role="option" data-i="${i}"
                 aria-selected="false"
                                  title="${esc(b.title || b.label || '')}">
        <span class="bico" data-s="${esc(subj)}">${esc(subj.charAt(0))}</span>
        <span class="bmeta"><b>${esc(b.label || b.title || b.id)}</b>${
          meta.length ? `<i>${esc(meta.join(' · '))}</i>` : ''}</span>
        <svg class="tick" width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.6" stroke-linecap="round" stroke-linejoin="round"><polyline points="20 6 9 17 4 12"/></svg>
      </button>`;
    }).join('');
    // 当前书信息要等 switchBook 拉到数据后才知道，先按 bookCurIndex 打状态
    [...menu.querySelectorAll('.bookopt')].forEach((n, i) => {
      n.classList.toggle('on', i === bookCurIndex());
    });
    setBookOpen(false);
  }

  /* 当前书下标；取不到时落在第一本 */
  function bookCurIndex() {
    const books = S.books || [];
    let i = books.findIndex(b => b.id === (S.curBookId || (books[0] && books[0].id)));
    if (i < 0) i = 0;
    return books.length ? i : -1;
  }

  function syncBookButton() {
    const b = (S.books || [])[bookCurIndex()];
    $('#bookName').textContent = b ? (b.label || b.title || b.id) : '未找到课本';
    $('#bookBtn').title = b ? (b.title || b.label || '') : '';
    const cur = bookCurIndex();
    [...document.querySelectorAll('#bookMenu .bookopt')].forEach((n, i) => {
      n.classList.toggle('on', i === cur);
      n.setAttribute('aria-selected', i === cur ? 'true' : 'false');
    });
  }

  function setBookOpen(v) {
    const pick = $('#bookPick');
    const btn = $('#bookBtn');
    const menu = $('#bookMenu');
    if (!pick || !btn || !menu) return;
    if (btn.disabled) v = false;
    bookPick.open = v;
    pick.classList.toggle('open', v);
    menu.classList.toggle('on', v);        // 菜单显隐由 .on 控制
    btn.setAttribute('aria-expanded', v ? 'true' : 'false');
    if (v) {
      bookPick.hover = Math.max(0, bookCurIndex());
      syncBookHover();
    }
  }

  function syncBookHover() {
    const opts = document.querySelectorAll('#bookMenu .bookopt');
    opts.forEach((n, i) => n.classList.toggle('hover', i === bookPick.hover));
    if (opts[bookPick.hover]) opts[bookPick.hover].scrollIntoView({ block: 'nearest' });
  }

  function pickBook(i) {
    const id = bookPick.ids[i];
    setBookOpen(false);
    if (id && id !== (S.books || [])[bookCurIndex()]?.id) {
      switchBook(id).catch(err => showHint('课本切换失败：' + esc(err.message)));
    }
  }

  function bindBookPick() {
    const pick = $('#bookPick');
    if (!pick) return;
    $('#bookBtn').addEventListener('click', () => setBookOpen(!bookPick.open));
    $('#bookMenu').addEventListener('click', e => {
      const b = e.target.closest('.bookopt');
      if (b) pickBook(+b.dataset.i);
    });
    document.addEventListener('click', e => {
      if (bookPick.open && !e.target.closest('#bookPick')) setBookOpen(false);
    });
    // 键盘：↑↓ 移动、Enter/空格 选书、Esc/Home/End 与原生列表框一致
    pick.addEventListener('keydown', e => {
      const n = bookPick.ids.length;
      if (!n) return;
      if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
        e.preventDefault();
        if (!bookPick.open) { setBookOpen(true); return; }
        const step = e.key === 'ArrowDown' ? 1 : -1;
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

  /* 换书：清掉旧书的渲染/检索/面板状态，再载入新书数据与 PDF */
  async function switchBook(id, o = {}) {
    let meta = (S.books || []).find(b => b.id === id);
    if (!meta && S.books && S.books.length) meta = S.books[0];
    const data = meta ? await fetchJson('知识库/' + meta.file)
                      : await fetchJson('knowledge.json');
    resetBookState(!o.first);
    S.curBookId = meta ? meta.id : 'legacy';
    applyBook(data, meta);
    try { localStorage.setItem('tf-index-book', meta ? meta.id : 'legacy'); } catch (err) {}
    syncBookButton();
    loadPdf({ honorHash: !!o.first });
  }

  function resetBookState(clearHash = true) {
    S.doc = null; S.page = null; S.pdfPage = 1; S.pageTotal = 0;
    S.base = null; S.viewport = null; S.scale = 1; S.renderScale = 1;
    S.cur = null; S.results = []; S.ridx = -1; S.hlText = ''; S.anchorText = ''; S.hlInfo = null;
    S.renderTask = null; S.rendering = false; S.pendingRender = null;
    $('#hlLayer').innerHTML = '';
    $('#results').classList.remove('on');
    $('#q').value = '';
    $('#panel').innerHTML = defaultPanelHtml();
    $('#hint').classList.remove('hide');
    $('#hint').innerHTML = '<div>正在加载电子课本…</div>';
    $('#pageTotal').textContent = '—';
    $('#bookPageBadge').textContent = '课本 —';
    $('#pgmark').textContent = 'P.1';
    // 首次带 #pt= 深链接进来时保留 hash，交给 loadPdf 处理；换书时才清掉
    if (clearHash && location.hash) {
      try { history.replaceState(null, '', location.pathname); } catch (e) {}
    }
  }

  function defaultPanelHtml() {
    return `<div class="empty"><b>选一个知识点开始</b>
      左侧目录按「章 → 节 → 知识点」组织；<br>
      顶部检索支持别名与关键词，回车直达对应页面；<br>
      跳转后课本会自动高亮该知识点所在段落。</div>`;
  }

  function applyBook(data, meta) {
    S.data = data;
    Object.keys(secById).forEach(k => delete secById[k]);
    Object.keys(ptById).forEach(k => delete ptById[k]);
    data.chapters.forEach(c => (c.sections || []).forEach(s => { secById[s.id] = s; }));
    data.points.forEach(p => { ptById[p.id] = p; });

    const title = (meta && meta.title) || data.book.title || '教材';
    $('#statBadge').textContent = `${data.stats.points} 个知识点 · ${data.stats.sections} 节`;
    $('#pageTotal').textContent = data.pageCount;
    $('#pageInput').value = 1;
    document.title = `${title} · 知识索引`;
    buildTree();
  }

  function showHint(html) {
    const h = $('#hint');
    h.classList.remove('hide');
    h.innerHTML = `<div>${html}</div>`;
  }

  /* ---------------- 目录树 ---------------- */
  function buildTree() {
    const tree = $('#tree');
    tree.innerHTML = '';
    S.data.chapters.forEach(ch => {
      const box = el('div', 'chap open');
      const head = el('button', 'chaphead',
        `<svg class="chev" width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round"><polyline points="9 6 15 12 9 18"/></svg>
         <span class="ct">${esc(ch.title)}</span><span class="cn">${ch.pointCount || 0}</span>`);
      head.onclick = () => box.classList.toggle('open');
      const body = el('div', 'chapbody');

      (ch.sections || []).forEach(sec => {
        const sb = el('div', 'sec');
        const sh = el('button', 'sechead',
          `<span class="st">${esc(sec.title)}</span><span class="cnt">${sec.pointCount || 0}</span>`);
        sh.onclick = () => {
          sb.classList.toggle('open');
          jumpToSection(sec);
        };
        const pts = el('div', 'pts');
        S.data.points.filter(p => p.section === sec.id)
          .sort((a, b) => a.pdfPage - b.pdfPage || a.id.localeCompare(b.id))
          .forEach(p => {
            const b = el('button', 'ptlink',
              `<span class="pt">${esc(p.title)}</span><span class="pp">P.${p.bookPage ?? '—'}</span>`);
            b.dataset.pt = p.id;
            b.onclick = e => { e.stopPropagation(); selectPoint(p.id); };
            pts.appendChild(b);
          });
        sb.append(sh, pts);
        body.appendChild(sb);
      });
      box.append(head, body);
      tree.appendChild(box);
    });
  }

  function markActive(id) {
    document.querySelectorAll('.ptlink.active').forEach(n => n.classList.remove('active'));
    if (!id) return;
    const n = document.querySelector(`.ptlink[data-pt="${id}"]`);
    if (!n) return;
    n.classList.add('active');
    const chap = n.closest('.chap');
    if (chap && !chap.classList.contains('open')) chap.classList.add('open');
    const sec = n.closest('.sec');
    if (sec && !sec.classList.contains('open')) sec.classList.add('open');
    const r = n.getBoundingClientRect(), t = $('#tree').getBoundingClientRect();
    if (r.top < t.top + 40 || r.bottom > t.bottom - 20) {
      n.scrollIntoView({ block: 'center', behavior: 'smooth' });
    }
  }

  /* ---------------- PDF 加载 ---------------- */
  async function loadPdf(opts = {}) {
    if (!window.pdfjsLib) {
      showHint('PDF 渲染组件未加载（<code>vendor/pdfjs/pdf.min.js</code> 缺失）。');
      return;
    }
    // 换书时先把上一本销毁，26MB 的教科书不该同时占两份内存
    if (S.doc) {
      try { await S.doc.destroy(); } catch (e) {}
      S.doc = null;
    }
    pdfjsLib.GlobalWorkerOptions.workerSrc = 'vendor/pdfjs/pdf.worker.min.js';

    const rel = (S.data.book.pdfRelative || '').trim();
    const fname = rel.split('/').pop();
    const candidates = [
      fname ? '_pdf/' + encodeURIComponent(fname) : '',
      rel,
      rel ? encodeURI(rel) : '',
    ].filter(Boolean);

    let lastErr = null;
    for (const url of candidates) {
      try {
        const buf = await fetchPdf(url);
        if (!buf || !buf.byteLength) throw new Error('empty');
        S.doc = await pdfjsLib.getDocument({
          data: buf,
          cMapUrl: new URL('vendor/pdfjs/cmaps/', location.href).href,
          cMapPacked: true,
          standardFontDataUrl: new URL('vendor/pdfjs/standard_fonts/', location.href).href,
        }).promise;
        break;
      } catch (e) { lastErr = e; }
    }
    if (!S.doc) {
      showHint(`电子课本加载失败：<code>${esc(rel || '未配置')}</code><br>
        请确认 PDF 与本目录的相对位置，或用 <code>启动知识索引.bat</code> 启动服务。<br>
        <span style="color:var(--ink3);font-size:12px">${esc(lastErr && lastErr.message || '')}</span>`);
      return;
    }
    S.pageTotal = S.doc.numPages;
    $('#pageTotal').textContent = S.pageTotal;
    $('#hint').classList.add('hide');

    const deep = location.hash.match(/#pt=([\w-]+)/);
    if (deep && ptById[deep[1]]) { selectPoint(deep[1]); return; }
    await renderPage(1);
  }


  /* 下载 PDF（单次请求 + 进度提示），再交给 PDF.js 解析 */
  async function fetchPdf(url) {
    const hint = $('#hint');
    hint.classList.remove('hide');
    hint.innerHTML = '<div>正在载入电子课本…<div class="bar"><i></i></div>' +
      '<div style="margin-top:8px;font-size:12px;color:var(--ink3)">首次打开需把整本 PDF 读入内存，之后走浏览器缓存</div></div>';
    const bar = hint.querySelector('.bar i');
    const res = await fetch(url, { cache: 'force-cache' });
    if (!res.ok) throw new Error('HTTP ' + res.status);
    const total = +(res.headers.get('content-length') || 0);
    if (!res.body || !total) return await res.arrayBuffer();

    const reader = res.body.getReader();
    const chunks = [];
    let got = 0;
    for (;;) {
      const { done, value } = await reader.read();
      if (done) break;
      chunks.push(value);
      got += value.length;
      if (bar) bar.style.width = Math.min(100, (got / total) * 100).toFixed(1) + '%';
      if (got % (1024 * 1024) < value.length) {
        hint.querySelector('div').firstChild.nodeValue =
          `正在载入电子课本… ${(got / 1048576).toFixed(1)} / ${(total / 1048576).toFixed(1)} MB`;
      }
    }
    const all = new Uint8Array(got);
    let off = 0;
    for (const c of chunks) { all.set(c, off); off += c.length; }
    return all.buffer;
  }

  /* ---------------- 渲染 ---------------- */
  function computeScale(vp1) {
    const wrap = $('#canvaswrap');
    const availW = Math.max(320, wrap.clientWidth - 48);
    const availH = Math.max(320, wrap.clientHeight - 48);
    if (S.fit === 'width') return availW / vp1.width;
    if (S.fit === 'page') return Math.min(availW / vp1.width, availH / vp1.height);
    return S.scale;
  }

  async function renderPage(n, opts = {}) {
    if (!S.doc) return;
    if (S.rendering) { S.pendingRender = { n, opts }; return; }
    n = Math.max(1, Math.min(S.pageTotal, n | 0));
    S.rendering = true;

    const wrap = $('#canvaswrap');
    const box = $('#pagebox');
    const keep = opts.keepView ? { sl: wrap.scrollLeft, st: wrap.scrollTop } : null;
    const prevPage = S.pdfPage;

    try {
      if (S.renderTask) { try { S.renderTask.cancel(); } catch (e) {} S.renderTask = null; }

      const page = await S.doc.getPage(n);
      S.page = page;
      S.pdfPage = n;

      const vp1 = page.getViewport({ scale: 1 });
      S.base = { w: vp1.width, h: vp1.height };
      if (S.fit === 'page' || S.fit === 'width') S.scale = computeScale(vp1);

      const cssW = S.base.w * S.scale;
      const cssH = S.base.h * S.scale;

      /* 位图分辨率跟随缩放，同时限制总像素，避免超高倍时卡顿 */
      const dpr = Math.min(2, window.devicePixelRatio || 1);
      const area = S.base.w * S.base.h;
      let bs = S.scale * dpr;
      const maxPx = 16e6;
      if (area * bs * bs > maxPx) bs = Math.sqrt(maxPx / area);

      const vpRender = page.getViewport({ scale: bs });
      const cv = $('#cv');
      cv.width = Math.max(1, Math.round(vpRender.width));
      cv.height = Math.max(1, Math.round(vpRender.height));
      cv.style.width = cssW + 'px';
      cv.style.height = cssH + 'px';

      box.style.width = cssW + 'px';
      box.style.height = cssH + 'px';

      const ctx = cv.getContext('2d');
      ctx.setTransform(1, 0, 0, 1, 0, 0);
      ctx.fillStyle = '#fff';
      ctx.fillRect(0, 0, cv.width, cv.height);

      S.renderTask = page.render({ canvasContext: ctx, viewport: vpRender });
      await S.renderTask.promise;
      S.renderTask = null;

      S.renderScale = S.scale;
      S.viewport = page.getViewport({ scale: S.scale }); // 高亮坐标以 CSS 像素计

      const hl = $('#hlLayer');
      hl.style.transform = '';
      hl.innerHTML = '';

      updatePageChrome(n);

      const anchor = opts.anchor || '';
      if (anchor) await highlight(anchor, { scroll: opts.scroll !== false, fallback: opts.fallback || '' });

      if (keep) {
        wrap.scrollLeft = keep.sl;
        wrap.scrollTop = keep.st;
      } else if (!anchor) {
        wrap.scrollTo({ top: 0, left: 0, behavior: 'auto' });
      }

      if (prevPage !== n && !opts.silent) {
        box.classList.remove('page-in');
        void box.offsetWidth;
        box.classList.add('page-in');
      }
      updateZoomUI();
    } catch (e) {
      if (e && e.name !== 'RenderingCancelledException') console.warn(e);
    } finally {
      S.rendering = false;
      if (S.pendingRender) {
        const p = S.pendingRender;
        S.pendingRender = null;
        renderPage(p.n, p.opts);
      }
    }
  }

  function updateZoomUI() {
    $('#zoomLabel').textContent = Math.round(S.scale * 100) + '%';
    $('#fitPage').classList.toggle('on', S.fit === 'page');
    $('#fitWidth').classList.toggle('on', S.fit === 'width');
  }

  function bookPageOf(pdf) {
    const row = (S.data.pageMap || []).find(r => r.pdf === pdf);
    return row ? row.book : null;
  }
  function labelOf(pdf) {
    const row = (S.data.pageMap || []).find(r => r.pdf === pdf);
    return row && row.label ? row.label : '';
  }

  function updatePageChrome(n) {
    $('#pageInput').value = n;
    $('#prevPage').disabled = n <= 1;
    $('#nextPage').disabled = n >= S.pageTotal;
    const b = bookPageOf(n);
    $('#bookPageBadge').textContent = b ? `课本 P.${b}` : (labelOf(n) || '前置页');
    $('#pgmark').textContent = b ? `课本 P.${b} · PDF ${n}` : `PDF ${n}`;
  }

  /* ---------------- 原文高亮（精确到字） ----------------
   * 与主程序课本页（web/kb.js）同一套算法，三个精度点：
   * 1) 匹配层：PDF 文本层与抽取原文常有全角/半角、私用区装饰字形、
   *    脚注错位等差异；两侧做同样的「折叠归一」后匹配，不中再做
   *    双向跳跃预算的逐字对齐，最后才退到锚点扩句（只扩一句）。
   * 2) 横向：item 内字符并非等宽，用 canvas 度量每字真实宽度，
   *    等比映射到 item.width，起止位置即真实字形位置。
   * 3) 纵向：用 PDF.js 给出的字体 ascent/descent 定带。数学书子集
   *    字体 ascent 仅 0.709，旧的「基线−字高」模型会让黄带整体偏高。 */
  const SPACE_RE = /[\s\u00a0\u2000-\u200b]/;
  const FW_SYM = { '（': '(', '）': ')', '＋': '+', '－': '-',
                   '＝': '=', '＜': '<', '＞': '>', '．': '.', '｜': '|' };
  /* 数学书斜体拉丁字母在文本层里是 CJK 区的生僻字（犪=a、狀=n、槡=√）；
     一对一折叠，target 与文本层同规则，索引仍可回溯。 */
  const MATH_GLYPH = {
    '狓': 'x', '狔': 'y', '狕': 'z', '犪': 'a', '犫': 'b', '犮': 'c', '犱': 'd',
    '犲': 'e', '犳': 'f', '犵': 'g', '犺': 'h', '犻': 'i', '犼': 'j', '犽': 'k',
    '犾': 'l', '犿': 'm', '狀': 'n', '狅': 'o', '狆': 'p', '狇': 'q', '狉': 'r',
    '狊': 's', '狋': 't', '狌': 'u', '狏': 'v', '狑': 'w', '犃': 'A', '犅': 'B',
    '犆': 'C', '犇': 'D', '犈': 'E', '犉': 'F', '犌': 'G', '犎': 'H', '犐': 'I',
    '犑': 'J', '犓': 'K', '犔': 'L', '犕': 'M', '犖': 'N', '犗': 'O', '犘': 'P',
    '犙': 'Q', '犚': 'R', '犛': 'S', '犜': 'T', '犝': 'U', '犞': 'V', '犠': 'W',
    '犡': 'X', '犢': 'Y', '犣': 'Z', '槡': '√',
  };

  const foldChar = ch => {
    const c = ch.charCodeAt(0);
    if (c >= 0xE000 && c <= 0xF8FF) return null;      // 私用区装饰字形剔除
    if ((c >= 0xFF10 && c <= 0xFF19) || (c >= 0xFF21 && c <= 0xFF3A) ||
        (c >= 0xFF41 && c <= 0xFF5A)) return String.fromCharCode(c - 0xFEE0);
    if (MATH_GLYPH[ch]) return MATH_GLYPH[ch];
    return FW_SYM[ch] || ch;
  };

  /* 匹配用归一：去空白 + 折叠 + 剔除 PUA/控制符（两侧同规则） */
  const normFor = s => {
    let out = '';
    for (const ch of String(s == null ? '' : s)) {
      if (SPACE_RE.test(ch)) continue;
      const c = ch.charCodeAt(0);
      if (c < 0x20 || (c >= 0x7f && c <= 0x9f) || c === 0xfeff ||
          (c >= 0x200b && c <= 0x200f)) continue;
      const f = foldChar(ch);
      if (f === null) continue;
      out += f;
    }
    return out;
  };

  /* 文本层索引：text 为归一串；toks 记每个归一字来自哪个 item、
   * 以及它在 item 干净子串 sub（保留原字形）里的下标 */
  const buildLayer = tc => {
    let text = '';
    const toks = [], items = [];
    tc.items.forEach((it, idx) => {
      if (!it.str || !it.transform) { items.push(null); return; }
      let sub = '';
      const map = [];
      for (let k = 0; k < it.str.length; k++) {
        const ch = it.str.charAt(k);
        if (SPACE_RE.test(ch)) { map.push(-1); continue; }
        const f = foldChar(ch);
        if (f === null) { map.push(-1); continue; }
        map.push(sub.length);
        sub += ch;
        toks.push({ i: idx, s: text.length, m: sub.length - 1 });
        text += f;
      }
      items.push({ it, sub, map });
    });
    return { text, toks, items };
  };

  /* 双向模糊对齐：层多字跳层、目标多字跳目标，各有预算 */
  const alignFrom = (full, target, start, headLen) => {
    const budgetF = Math.min(14, Math.max(4, Math.round(target.length * 0.18)));
    const budgetT = Math.min(10, Math.max(3, Math.round(target.length * 0.12)));
    let p = start + headLen, t = headLen, sf = 0, st = 0;
    while (t < target.length && p < full.length) {
      if (full.charAt(p) === target.charAt(t)) { p++; t++; continue; }
      if (sf < budgetF && full.charAt(p + 1) === target.charAt(t)) { sf++; p++; continue; }
      if (st < budgetT && full.charAt(p) === target.charAt(t + 1)) { st++; t++; continue; }
      if (sf < budgetF) { sf++; p++; continue; }
      if (st < budgetT) { st++; t++; continue; }
      break;
    }
    return t >= target.length * 0.92 ? { start, end: p, exact: false } : null;
  };

  /* 定位：精确优先；失败按多档头长模糊对齐，每个出现处都试 */
  const locate = (full, target) => {
    const i = full.indexOf(target);
    if (i >= 0) return { start: i, end: i + target.length, exact: true };
    if (target.length < 6) return null;
    for (const headLen of [18, 12, 8, 6, 4]) {
      const head = target.slice(0, headLen);
      let from = 0, at;
      while ((at = full.indexOf(head, from)) >= 0) {
        const span = alignFrom(full, target, at, headLen);
        if (span) return span;
        from = at + 1;
      }
    }
    return null;
  };

  /* 句末判定：全角句读直接算；折叠出的 '.' 夹在数字/字母之间按小数点跳过 */
  const isTerm = (full, k) => {
    const ch = full.charAt(k);
    if ('。！？；'.includes(ch)) return true;
    if (ch === '.') {
      const d = /[0-9A-Za-z]/;
      const prev = k > 0 ? full.charAt(k - 1) : '';
      const next = k + 1 < full.length ? full.charAt(k + 1) : '';
      return !(d.test(prev) && d.test(next));
    }
    return false;
  };

  /* 锚点兜底句：只扩到锚点所在句，不再吞整段 */
  const sentenceAt = (full, at, len, wantLen) => {
    let start = at;
    const minStart = Math.max(0, at - 48);
    while (start > minStart && !isTerm(full, start - 1)) start--;
    let end = Math.min(full.length, at + Math.max(len, 1));
    let cap = Math.min(48, Math.round((wantLen || 24) * 0.8));
    if ((wantLen || 0) > 80) cap = Math.min(cap, 32);
    const maxEnd = Math.min(full.length, end + Math.max(cap, 12));
    while (end < maxEnd && !isTerm(full, end - 1)) end++;
    return { start, end };
  };

  /* 锚点多次出现时，优先选上下文带定义提示词的位置 */
  const bestAnchorAt = (full, fb, wantLen) => {
    if (!fb) return -1;
    const cues = /一般地|如果|设|对于|叫做|称为|规定|定义|性质|公式|定理|这就是说/;
    const ats = [];
    let from = 0, at;
    while ((at = full.indexOf(fb, from)) >= 0) {
      ats.push(at);
      from = at + 1;
      if (ats.length >= 8) break;
    }
    if (!ats.length) return -1;
    let best = ats[0], bestScore = -1e9;
    ats.forEach((a, i) => {
      const win = full.slice(Math.max(0, a - 60), a + fb.length + 80);
      let s = cues.test(win) ? 4 : 0;
      if (wantLen) {
        const est = fb.length + Math.min(48, Math.round(wantLen * 0.8));
        s -= Math.min(2, Math.abs(est - wantLen) / 60);
      }
      s -= i * 0.05;
      if (s > bestScore) { bestScore = s; best = a; }
    });
    return best;
  };

  /* canvas 度量器：惰性建一个共用，量横向占比即可 */
  let mctx = null;
  const measureCtx = () => mctx || (mctx = document.createElement('canvas').getContext('2d'));

  /* 满宽字符判定：CJK、全角形式、CJK 标点等（原字判定，不看折叠结果） */
  const isFullW = c =>
    (c >= 0x2E80 && c <= 0x9FFF) || (c >= 0xF900 && c <= 0xFAFF) ||
    (c >= 0xFF01 && c <= 0xFF60) || (c >= 0x3000 && c <= 0x303F) ||
    (c >= 0xFE30 && c <= 0xFE4F) || (c >= 0x2018 && c <= 0x201D);

  /* 逐字体标定「视觉字号 / 文本矩阵字高」：
   * 数学书的子集字体 FontMatrix 把字形轮廓缩了一半，矩阵字高 h 有水分，
   * 但满宽字符步进宽不受影响；物理书常规字体两者相等。
   * 逐字体取满宽串「步进宽 ÷ 字高」的中位，两种教材都贴得住。 */
  const calFontRatio = (tc, scale) => {
    const byFont = {};
    const ratios = [];
    tc.items.forEach(it => {
      if (!it.str || !it.transform || it.width <= 0) return;
      let clean = '', full = true;
      for (let k = 0; k < it.str.length; k++) {
        const ch = it.str.charAt(k);
        if (SPACE_RE.test(ch)) { full = false; break; }   // 标定样本要求无空白
        if (!isFullW(ch.charCodeAt(0))) { full = false; break; }
        clean += ch;
      }
      if (!full || clean.length < 2) return;
      const t = pdfjsLib.Util.transform([scale, 0, 0, -scale, 0, 0], it.transform);
      const h = Math.hypot(t[2], t[3]);
      if (!h) return;
      const r = it.width * scale / clean.length / h;
      if (!(r > 0.2 && r < 1.6)) return;
      (byFont[it.fontName] = byFont[it.fontName] || []).push(r);
    });
    const med = arr => {
      arr = arr.slice().sort((a, b) => a - b);
      return arr.length ? arr[arr.length >> 1] : 1;
    };
    Object.keys(byFont).forEach(f => {
      if (byFont[f].length >= 2) ratios.push(med(byFont[f]));
    });
    const pageK = med(ratios);
    const bodyH = med(tc.items.filter(it => it.str && it.transform && it.str.length >= 3)
      .map(it => {
        const t = pdfjsLib.Util.transform([scale, 0, 0, -scale, 0, 0], it.transform);
        return Math.hypot(t[2], t[3]);
      }).filter(h => h > 0));
    return {
      bodyH: bodyH || 0,
      ratio: fontName =>
        (byFont[fontName] && byFont[fontName].length >= 2 && med(byFont[fontName])) || pageK,
    };
  };

  /* 原文里带脚注「①（masspoint）」时 PDF 文本层常把它排到别处，
   * 准备一份去掉脚注/英文注释的匹配串，两个都试 */
  const cleanDef = t => String(t == null ? '' : t)
    .replace(/[\u2460-\u2473]/g, '')
    .replace(/\uff08[A-Za-z\uFF21-\uFF3A\uFF41-\uFF5A\s.\-]{2,}\uff09/g, '')
    .replace(/\([A-Za-z\uFF21-\uFF3A\uFF41-\uFF5A\s.\-]{2,}\)/g, '')
    .replace(/\s{2,}/g, ' ')
    .trim();

  async function highlight(text, o = {}) {
    if (!S.page || !S.viewport) return false;
    const target = normFor(text);
    const alt = normFor(cleanDef(text));
    let tc;
    try { tc = await S.page.getTextContent(); } catch (e) { return false; }
    const ly = buildLayer(tc);

    let span = null, mode = 'none';
    if (target && (span = locate(ly.text, target))) mode = span.exact ? 'exact' : 'fuzzy';
    if (!span && alt && alt !== target && (span = locate(ly.text, alt))) {
      mode = span.exact ? 'exact' : 'fuzzy';
    }
    if (!span) {
      const fb = normFor(o.fallback || '');
      let at = fb.length >= 6 ? bestAnchorAt(ly.text, fb, target.length) : -1;
      if (at < 0 && fb && fb.length >= 6) {
        const fz = locate(ly.text, fb);
        at = fz ? fz.start : -1;
      }
      if (at >= 0) { span = sentenceAt(ly.text, at, fb.length, target.length); mode = 'anchor'; }
    }
    S.hlInfo = {
      mode,
      hit: span ? Math.min(span.end, ly.text.length) - span.start : 0,
      target: target.length,
    };
    if (!span) return false;
    const idx = span.start, end = Math.min(span.end, ly.text.length);
    const vp = S.viewport;

    // 归一字区间 → 每个 item 被覆盖的 sub 下标区间
    const byItem = new Map();
    for (const tok of ly.toks) {
      if (tok.s < idx || tok.s >= end) continue;
      const rec = byItem.get(tok.i);
      if (!rec) byItem.set(tok.i, { a: tok.m, b: tok.m + 1 });
      else { if (tok.m < rec.a) rec.a = tok.m; if (tok.m + 1 > rec.b) rec.b = tok.m + 1; }
    }

    /* 纵向标尺按满宽步进标定（见 calFontRatio 注释） */
    const fontRatio = calFontRatio(tc, vp.scale);

    const m = measureCtx();
    const rects = [];
    byItem.forEach((rec, key) => {
      const ent = ly.items[key];
      if (!ent || !ent.it.transform) return;
      const it = ent.it;
      const t = pdfjsLib.Util.transform(vp.transform, it.transform);
      const h = Math.hypot(t[2], t[3]);
      const W = it.width * vp.scale;
      if (!W || !h) return;
      m.font = Math.max(1, Math.round(h)) + 'px sans-serif';
      const total = m.measureText(ent.sub).width;
      let f0, f1;
      if (!total) {                                   // 度量失败退化为均匀切分
        f0 = rec.a / Math.max(1, ent.sub.length);
        f1 = rec.b / Math.max(1, ent.sub.length);
      } else {
        f0 = m.measureText(ent.sub.slice(0, rec.a)).width / total;
        f1 = m.measureText(ent.sub.slice(0, rec.b)).width / total;
      }
      // 纵向：CJK 墨迹大致占 [基线−0.82v, 基线+0.10v]，v 为标定出的视觉字号
      let v = fontRatio.ratio(it.fontName) * h;
      if (fontRatio.bodyH) {
        v = Math.max(fontRatio.bodyH * 0.75, Math.min(fontRatio.bodyH * 1.35, v));
      }
      rects.push({
        left: t[4] + f0 * W,
        top: t[5] - 0.82 * v - 1,
        width: Math.max(1.5, (f1 - f0) * W),
        height: 0.92 * v + 2,
      });
    });
    if (!rects.length) return false;

    /* 两阶段合并，避免一行被拆成几条互相重叠的带（半透明叠色会出接缝）：
     * ① 先按纵向重叠聚类成“行”——公式的上下标、括号里的英文注释基线
     *    常与正文差 2~5px，直接按 top 排序会在行中间断链；
     * ② 行内按 x 合并，段间空隙小于 1.6 倍行高就视作同一段。 */
    rects.sort((a, b) => a.top - b.top || a.left - b.left);
    const rows = [];
    for (const r of rects) {
      const row = rows.find(o =>
        Math.min(r.top + r.height, o.bottom) - Math.max(r.top, o.top) >
        Math.min(r.height, o.bottom - o.top) * 0.42);
      if (row) {
        row.top = Math.min(row.top, r.top);
        row.bottom = Math.max(row.bottom, r.top + r.height);
        row.rs.push(r);
      } else {
        rows.push({ top: r.top, bottom: r.top + r.height, rs: [r] });
      }
    }
    const merged = [];
    for (const row of rows) {
      const rs = row.rs.slice().sort((a, b) => a.left - b.left);
      const tol = Math.max(6, (row.bottom - row.top) * 1.9);
      let seg = null;
      for (const r of rs) {
        if (seg && r.left - seg.right <= tol) {
          seg.right = Math.max(seg.right, r.left + r.width);
          seg.top = Math.min(seg.top, r.top);
          seg.bottom = Math.max(seg.bottom, r.top + r.height);
        } else {
          if (seg) merged.push(seg);
          seg = { left: r.left, right: r.left + r.width, top: r.top, bottom: r.top + r.height };
        }
      }
      if (seg) merged.push(seg);
    }
    merged.sort((a, b) => a.top - b.top || a.left - b.left);

    const layer = $('#hlLayer');
    layer.innerHTML = '';
    let minTop = null, maxBottom = null;
    merged.forEach((l, i) => {
      const d = el('div', 'hl');
      d.style.left = (l.left - 2) + 'px';
      d.style.top = (l.top - 1) + 'px';
      d.style.width = (l.right - l.left + 4) + 'px';
      d.style.height = (l.bottom - l.top + 2) + 'px';
      d.style.animationDelay = Math.min(i * 45, 400) + 'ms';
      layer.appendChild(d);
      if (minTop === null || l.top < minTop) minTop = l.top;
      if (maxBottom === null || l.bottom > maxBottom) maxBottom = l.bottom;
    });

    if (minTop === null) return false;
    const wrap = $('#canvaswrap');
    if (o.scroll !== false) {
      const vh = wrap.clientHeight;
      if (minTop < wrap.scrollTop + 24 || maxBottom > wrap.scrollTop + vh - 24) {
        const top = (maxBottom - minTop) > vh - 140
          ? Math.max(0, minTop - 32)
          : Math.max(0, minTop - 100);
        wrap.scrollTo({ top, behavior: 'smooth' });
      }
    }
    return true;
  }

  /* ---------------- 跳转 ---------------- */
  function jumpToPoint(p) {
    S.hlText = p.textbookText || p.anchor || '';
    S.anchorText = p.anchor || '';
    renderPage(p.pdfPage, { anchor: S.hlText, fallback: S.anchorText });
  }
  function jumpToSection(sec) {
    S.cur = null;
    S.hlText = '';
    S.anchorText = '';
    markActive(null);
    renderPage(sec.pdfPage);
    renderSectionPanel(sec);
  }
  function selectPoint(id) {
    const p = ptById[id];
    if (!p) return;
    S.cur = p;
    jumpToPoint(p);
    renderPointPanel(p);
    markActive(id);
    try { history.replaceState(null, '', '#pt=' + id); } catch (e) {}
  }

  /* ---------------- 检索 ---------------- */
  function scorePoint(p, k) {
    let s = 0;
    const t = (p.title || '').toLowerCase();
    if (t === k) s = 100;
    else if (t.startsWith(k)) s = 82;
    else if (t.includes(k)) s = 64;
    for (const a of p.aliases || []) {
      const x = a.toLowerCase();
      if (x === k) s = Math.max(s, 92);
      else if (x.includes(k)) s = Math.max(s, 56);
    }
    for (const kp of p.keyPoints || []) if (kp.toLowerCase().includes(k)) s = Math.max(s, 34);
    if ((p.definition || '').toLowerCase().includes(k)) s = Math.max(s, 28);
    if ((p.formula || '').toLowerCase().includes(k)) s = Math.max(s, 26);
    if ((p.quote || '').toLowerCase().includes(k)) s = Math.max(s, 20);
    if ((p.tags || []).join(' ').toLowerCase().includes(k)) s = Math.max(s, 18);
    const sec = secById[p.section];
    if (sec && sec.title.toLowerCase().includes(k)) s = Math.max(s, 14);
    return s;
  }

  function search(q) {
    const raw = q.trim().toLowerCase();
    if (!raw) return [];
    const tokens = raw.split(/\s+/).filter(Boolean);
    const out = [];
    for (const p of S.data.points) {
      let best = 0;
      for (const k of tokens) best = Math.max(best, scorePoint(p, k));
      if (tokens.length > 1) {
        const hay = [p.title, (p.aliases || []).join(' '), (p.keyPoints || []).join(' '),
          p.definition, (p.tags || []).join(' ')].join(' ').toLowerCase();
        if (!tokens.every(t => hay.includes(t))) best = Math.min(best, 10);
      }
      if (best > 0) out.push({ p, s: best });
    }
    return out.sort((a, b) => b.s - a.s || a.p.pdfPage - b.p.pdfPage)
      .slice(0, 40).map(x => x.p);
  }

  function renderResults(list, q) {
    const box = $('#results');
    box.innerHTML = '';
    S.results = list;
    S.ridx = list.length ? 0 : -1;
    if (!list.length) {
      box.innerHTML = `<div class="rempty">没有匹配的知识点。试试更短的关键词，或直接翻目录。</div>`;
      box.classList.add('on');
      return;
    }
    const k = q.trim();
    list.forEach((p, i) => {
      const sec = secById[p.section];
      const t = esc(p.title).replace(new RegExp(escapeRe(k), 'ig'), m => `<mark>${m}</mark>`);
      const row = el('div', 'ritem' + (i === 0 ? ' active' : ''),
        `<span class="rt">${t}</span><span class="rs">${esc(sec ? sec.title : '')} · P.${p.bookPage ?? '—'}</span>`);
      row.style.animationDelay = Math.min(i * 18, 220) + 'ms';
      row.onclick = () => pickResult(i);
      row.onmousemove = () => setRidx(i);
      box.appendChild(row);
    });
    box.classList.add('on');
  }

  function escapeRe(s) { return s.replace(/[.*+?^${}()|[\]\\]/g, '\\$&'); }

  function setRidx(i) {
    S.ridx = i;
    document.querySelectorAll('.ritem').forEach((n, j) => n.classList.toggle('active', j === i));
    const n = document.querySelectorAll('.ritem')[i];
    if (n) n.scrollIntoView({ block: 'nearest' });
  }

  function pickResult(i) {
    const p = S.results[i];
    if (!p) return;
    hideResults();
    $('#q').blur();
    selectPoint(p.id);
  }

  function hideResults() {
    $('#results').classList.remove('on');
    S.ridx = -1;
  }

  /* ---------------- 解析面板 ---------------- */
  function chapterOf(p) { return S.data.chapters.find(c => c.id === p.chapter) || {}; }
  function sectionOf(p) { return secById[p.section] || {}; }

  function renderPointPanel(p) {
    const ch = chapterOf(p), sec = sectionOf(p);
    const sibs = S.data.points.filter(x => x.section === p.section)
      .sort((a, b) => a.pdfPage - b.pdfPage || a.id.localeCompare(b.id));
    const idx = sibs.findIndex(x => x.id === p.id);
    const prev = sibs[idx - 1], next = sibs[idx + 1];
    const srcLabel = p.textbookSource === 'quote' ? '课本定义（原文节选）' : '课本定义（原文）';

    const panel = $('#panel');
    panel.innerHTML = `
      <div class="phead">
        <div class="crumb">${esc(ch.title || '')} <b>›</b> ${esc(sec.title || '')}</div>
        <h1 class="ptitle">${esc(p.title)}</h1>
        <div class="meta">
          <span class="chip pg">课本 P.${p.bookPage ?? '—'}</span>
          <span class="chip pdf">PDF 第 ${p.pdfPage} 页</span>
          ${(p.tags || []).map(t => `<span class="chip">${esc(t)}</span>`).join('')}
        </div>
      </div>
      <div class="pbody">
        <div class="actions">
          <button class="btn primary" id="reJump">
            <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><circle cx="11" cy="11" r="7"/><line x1="16.5" y1="16.5" x2="21" y2="21"/></svg>
            在课本中定位
          </button>
          <button class="btn ghost" id="copyCite">复制出处</button>
        </div>

        <div class="block">
          <div class="blabel">${srcLabel}</div>
          <div class="def">${esc(p.defText || p.quote || p.textbookText)}</div>
          ${p.formula ? `<div class="formula">${esc(p.formula)}</div>` : ''}
        </div>

        ${(p.keyPoints || []).length ? `
        <div class="block">
          <div class="blabel">要点</div>
          <ul class="kp">${p.keyPoints.map(x => `<li>${esc(x)}</li>`).join('')}</ul>
        </div>` : ''}

        ${(p.pitfalls || []).length ? `
        <div class="block">
          <div class="blabel">易错提醒</div>
          <ul class="warn">${p.pitfalls.map(x => `<li>${esc(x)}</li>`).join('')}</ul>
        </div>` : ''}

        <div class="block">
          <div class="blabel">解读</div>
          <div class="def sub">${esc(p.definition)}</div>
        </div>

        <div class="block">
          <div class="blabel">课本定位</div>
          <div class="loc">${esc(p.location || '')}<br>课本第 ${p.bookPage ?? '—'} 页 · PDF 第 ${p.pdfPage} 页</div>
          <div class="quote">${esc(p.displayText || p.textbookText || '')}</div>
        </div>

        ${p.exam ? `
        <div class="block">
          <div class="blabel">考查方式</div>
          <div class="exam"><b>常见考查</b>${esc(p.exam)}</div>
        </div>` : ''}

        <div class="navpts">
          <button class="btn ghost" id="prevPt" ${prev ? '' : 'disabled'}>‹ 上一知识点</button>
          <button class="btn ghost" id="nextPt" ${next ? '' : 'disabled'}>下一知识点 ›</button>
        </div>

        <div class="sib">
          <div class="sibhead">本节知识点</div>
          ${sibs.map(x => `<button class="sibitem ${x.id === p.id ? 'active' : ''}" data-pt="${x.id}">
              <span>${esc(x.title)}</span><span class="pp">P.${x.bookPage ?? '—'}</span></button>`).join('')}
        </div>
      </div>`;

    panel.classList.remove('panel-in');
    void panel.offsetWidth;
    panel.classList.add('panel-in');

    $('#reJump').onclick = () => { jumpToPoint(p); };
    $('#copyCite').onclick = () => copyCite(p);
    if (prev) $('#prevPt').onclick = () => selectPoint(prev.id);
    if (next) $('#nextPt').onclick = () => selectPoint(next.id);
    panel.querySelectorAll('.sibitem').forEach(n => {
      n.onclick = () => selectPoint(n.dataset.pt);
    });
    panel.scrollTop = 0;
  }

  function renderSectionPanel(sec) {
    const ch = S.data.chapters.find(c => c.id === sec.chapterId) || {};
    const pts = S.data.points.filter(p => p.section === sec.id)
      .sort((a, b) => a.pdfPage - b.pdfPage || a.id.localeCompare(b.id));
    const panel = $('#panel');
    panel.innerHTML = `
      <div class="phead">
        <div class="crumb">${esc(ch.title || '')} <b>›</b> 小节</div>
        <h1 class="ptitle">${esc(sec.title)}</h1>
        <div class="meta">
          <span class="chip pg">课本 P.${sec.bookPage ?? '—'}</span>
          <span class="chip pdf">PDF 第 ${sec.pdfPage} 页</span>
          <span class="chip">${pts.length} 个知识点</span>
        </div>
      </div>
      <div class="pbody">
        <div class="blabel">本节知识点</div>
        ${pts.map(p => `<button class="sibitem" data-pt="${p.id}">
            <span>${esc(p.title)}</span><span class="pp">P.${p.bookPage ?? '—'}</span></button>`).join('') || '<div class="empty">本节暂无知识点</div>'}
      </div>`;
    panel.classList.remove('panel-in');
    void panel.offsetWidth;
    panel.classList.add('panel-in');
    panel.querySelectorAll('.sibitem').forEach(n => {
      n.onclick = () => selectPoint(n.dataset.pt);
    });
  }

  async function copyCite(p) {
    const txt = `《${S.data.book.title}》${chapterOf(p).title} ${sectionOf(p).title}，课本第${p.bookPage}页（PDF第${p.pdfPage}页）：${p.title}`;
    try {
      await navigator.clipboard.writeText(txt);
      const b = $('#copyCite');
      const old = b.textContent;
      b.textContent = '已复制';
      setTimeout(() => { b.textContent = old; }, 1200);
    } catch (e) { alert(txt); }
  }

  /* ---------------- 缩放 / 平移 ---------------- */
  function setFit(mode) {
    S.fit = mode;
    updateZoomUI();
    renderPage(S.pdfPage, { anchor: S.cur ? S.hlText : '', fallback: S.anchorText });
  }

  function zoomCenter(factor) {
    const w = $('#canvaswrap').getBoundingClientRect();
    queueZoom(factor, w.left + w.width / 2, w.top + w.height / 2);
  }

  /* 同一帧内的多次滚轮合并成一次几何更新，保证顺滑 */
  function queueZoom(factor, cx, cy) {
    if (S.pendingZoom) {
      S.pendingZoom.factor *= factor;
      S.pendingZoom.cx = cx;
      S.pendingZoom.cy = cy;
    } else {
      S.pendingZoom = { factor, cx, cy };
    }
    if (S.zoomRaf) return;
    S.zoomRaf = requestAnimationFrame(() => {
      S.zoomRaf = 0;
      const p = S.pendingZoom;
      S.pendingZoom = null;
      if (p) zoomAt(p.factor, p.cx, p.cy);
    });
  }

  /* 立即改布局尺寸（滚动区域随之变化），位图先拉伸显示，静止后再高清重绘 */
  function zoomAt(factor, cx, cy) {
    const wrap = $('#canvaswrap');
    const box = $('#pagebox');
    if (!S.base) return;

    const old = S.scale;
    const next = Math.max(0.2, Math.min(8, old * factor));
    if (Math.abs(next - old) < 0.002) return;

    const r1 = box.getBoundingClientRect();
    const rx = (cx - r1.left) / Math.max(1, r1.width);
    const ry = (cy - r1.top) / Math.max(1, r1.height);

    S.scale = next;
    S.fit = 'none';

    const w = S.base.w * next;
    const h = S.base.h * next;
    box.style.width = w + 'px';
    box.style.height = h + 'px';
    const cv = $('#cv');
    cv.style.width = w + 'px';
    cv.style.height = h + 'px';

    // 高亮层按比例跟手（重绘时会重建精确坐标）
    const hl = $('#hlLayer');
    hl.style.transformOrigin = '0 0';
    hl.style.transform = S.renderScale ? `scale(${next / S.renderScale})` : '';

    // 让鼠标下的那一点保持不动
    const r2 = box.getBoundingClientRect();
    wrap.scrollLeft += (r2.left + rx * r2.width) - cx;
    wrap.scrollTop += (r2.top + ry * r2.height) - cy;

    updateZoomUI();
    scheduleRezoom();
  }

  function scheduleRezoom() {
    clearTimeout(S.zoomTimer);
    S.zoomTimer = setTimeout(() => {
      if (!S.doc) return;
      // 比例变化很小就不必重绘，避免连续微调时反复打断
      if (Math.abs(S.scale - S.renderScale) / (S.renderScale || 1) < 0.03) return;
      renderPage(S.pdfPage, {
        anchor: S.cur ? S.hlText : '',
        keepView: true,
        silent: true,
        scroll: false,
      });
    }, 260);
  }

  function bindPanZoom() {
    const wrap = $('#canvaswrap');
    let drag = null, raf = 0, mx = 0, my = 0;

    const flush = () => {
      raf = 0;
      if (!drag) return;
      wrap.scrollLeft = drag.sl - (mx - drag.x);
      wrap.scrollTop = drag.st - (my - drag.y);
    };

    wrap.addEventListener('pointerdown', e => {
      if (e.button !== 0 && e.button !== 1) return;
      if (e.target.closest('button, a, input, .hint')) return;
      // 点在滚动条上不触发拖拽
      const wr = wrap.getBoundingClientRect();
      if (e.clientX - wr.left > wrap.clientWidth || e.clientY - wr.top > wrap.clientHeight) return;
      drag = { x: e.clientX, y: e.clientY, sl: wrap.scrollLeft, st: wrap.scrollTop, id: e.pointerId };
      mx = e.clientX; my = e.clientY;
      wrap.classList.add('grabbing');
      try { wrap.setPointerCapture(e.pointerId); } catch (err) {}
      e.preventDefault();
    });

    wrap.addEventListener('pointermove', e => {
      if (!drag || e.pointerId !== drag.id) return;
      mx = e.clientX; my = e.clientY;
      if (!raf) raf = requestAnimationFrame(flush);
      e.preventDefault();
    }, { passive: false });

    const end = () => {
      if (!drag) return;
      drag = null;
      wrap.classList.remove('grabbing');
      if (raf) { cancelAnimationFrame(raf); raf = 0; }
    };
    wrap.addEventListener('pointerup', end);
    wrap.addEventListener('pointercancel', end);
    wrap.addEventListener('lostpointercapture', end);

    wrap.addEventListener('wheel', e => {
      if (e.shiftKey && !e.ctrlKey) return;      // Shift+滚轮 = 原生横/纵滚动
      e.preventDefault();
      const unit = e.deltaMode === 1 ? 16 : e.deltaMode === 2 ? wrap.clientHeight : 1;
      const dy = e.deltaY * unit;
      const factor = Math.exp(-dy * 0.0012);
      queueZoom(Math.max(0.5, Math.min(2, factor)), e.clientX, e.clientY);
    }, { passive: false });

    wrap.addEventListener('dblclick', () => setFit(S.fit === 'page' ? 'width' : 'page'));

    let pinch = null;
    wrap.addEventListener('touchstart', e => {
      if (e.touches.length === 2) {
        const [a, b] = e.touches;
        pinch = { d: Math.hypot(a.clientX - b.clientX, a.clientY - b.clientY) };
      }
    }, { passive: true });
    wrap.addEventListener('touchmove', e => {
      if (e.touches.length === 2 && pinch) {
        const [a, b] = e.touches;
        const d = Math.hypot(a.clientX - b.clientX, a.clientY - b.clientY);
        if (pinch.d > 0) queueZoom(d / pinch.d, (a.clientX + b.clientX) / 2, (a.clientY + b.clientY) / 2);
        pinch.d = d;
        e.preventDefault();
      }
    }, { passive: false });
    wrap.addEventListener('touchend', () => { pinch = null; });
  }

  /* ---------------- 交互绑定 ---------------- */
  function bindUI() {
    bindBookPick();
    const q = $('#q');
    let timer = null;
    q.addEventListener('input', () => {
      clearTimeout(timer);
      timer = setTimeout(() => {
        const v = q.value;
        if (!v.trim()) { hideResults(); return; }
        renderResults(search(v), v);
      }, 90);
    });
    q.addEventListener('keydown', e => {
      if (e.key === 'ArrowDown') { e.preventDefault(); if (S.results.length) setRidx(Math.min(S.results.length - 1, S.ridx + 1)); }
      else if (e.key === 'ArrowUp') { e.preventDefault(); if (S.results.length) setRidx(Math.max(0, S.ridx - 1)); }
      else if (e.key === 'Enter') { e.preventDefault(); const i = S.ridx < 0 ? 0 : S.ridx; if (S.results[i]) pickResult(i); }
      else if (e.key === 'Escape') { hideResults(); q.blur(); }
    });
    q.addEventListener('focus', () => { if (q.value.trim() && S.results.length) $('#results').classList.add('on'); });
    document.addEventListener('click', e => {
      if (!e.target.closest('.searchwrap')) hideResults();
    });

    $('#prevPage').onclick = () => renderPage(S.pdfPage - 1);
    $('#nextPage').onclick = () => renderPage(S.pdfPage + 1);
    $('#pageInput').addEventListener('keydown', e => {
      if (e.key === 'Enter') {
        const n = parseInt(e.target.value, 10);
        if (n >= 1 && n <= S.pageTotal) renderPage(n);
        else e.target.value = S.pdfPage;
      }
    });
    $('#pageInput').addEventListener('blur', e => { e.target.value = S.pdfPage; });

    $('#zoomIn').onclick = () => zoomCenter(1.25);
    $('#zoomOut').onclick = () => zoomCenter(1 / 1.25);
    $('#toggleSide').onclick = () => {
      document.querySelector('.shell').classList.toggle('no-side');
      $('#toggleSide').classList.toggle('on', document.querySelector('.shell').classList.contains('no-side'));
      setTimeout(() => { if (S.doc) renderPage(S.pdfPage, { anchor: S.cur ? S.hlText : '', fallback: S.anchorText }); }, 260);
    };
    $('#togglePanel').onclick = () => {
      document.querySelector('.shell').classList.toggle('no-panel');
      $('#togglePanel').classList.toggle('on', document.querySelector('.shell').classList.contains('no-panel'));
      setTimeout(() => { if (S.doc) renderPage(S.pdfPage, { anchor: S.cur ? S.hlText : '', fallback: S.anchorText }); }, 260);
    };
    $('#fitPage').onclick = () => setFit('page');
    $('#fitWidth').onclick = () => setFit('width');

    $('#toggleAll').onclick = () => {
      const anyClosed = [...document.querySelectorAll('.chap')].some(c => !c.classList.contains('open'));
      document.querySelectorAll('.chap').forEach(c => c.classList.toggle('open', anyClosed));
      $('#toggleAll').textContent = anyClosed ? '收起全部' : '展开全部';
    };

    document.addEventListener('keydown', e => {
      const inField = /^(INPUT|TEXTAREA)$/.test(document.activeElement.tagName);
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'k') {
        e.preventDefault(); q.focus(); q.select(); return;
      }
      if (inField) return;
      if (bookPick.open) return;        // 切换菜单开着时不响应翻页/缩放快捷键
      if (e.key === 'ArrowLeft') renderPage(S.pdfPage - 1);
      if (e.key === 'ArrowRight') renderPage(S.pdfPage + 1);
      if (e.key === '+' || e.key === '=') $('#zoomIn').click();
      if (e.key === '-') $('#zoomOut').click();
      if (e.key === 'Escape') hideResults();
    });

    bindPanZoom();

    let rt = null;
    window.addEventListener('resize', () => {
      clearTimeout(rt);
      rt = setTimeout(() => {
        if (!S.doc || S.rendering) return;
        renderPage(S.pdfPage, { anchor: S.cur ? S.hlText : '', fallback: S.anchorText });
      }, 160);
    });

    // 深链接：首次由 loadPdf 处理；后续修改 hash 时直接跳转
    window.addEventListener('hashchange', () => {
      const m = location.hash.match(/#pt=([\w-]+)/);
      if (m && ptById[m[1]] && S.doc) selectPoint(m[1]);
    });
  }

  window.__TF = S;
  boot();
})();
