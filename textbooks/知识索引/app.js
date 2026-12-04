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

  /* ---------------- 启动 ---------------- */
  async function boot() {
    applyTheme();
    $('#themeBtn').onclick = toggleTheme;

    try {
      const r = await fetch('knowledge.json', { cache: 'no-store' });
      if (!r.ok) throw new Error('HTTP ' + r.status);
      S.data = await r.json();
    } catch (e) {
      showHint('无法读取 <code>knowledge.json</code>。请用 <code>启动知识索引.bat</code> 启动本地服务后访问本页（浏览器直接打开本地文件会拦截数据读取）。');
      return;
    }

    S.data.chapters.forEach(c => (c.sections || []).forEach(s => { secById[s.id] = s; }));
    S.data.points.forEach(p => { ptById[p.id] = p; });

    $('#bookName').textContent = S.data.book.title || '';
    $('#bookName').title = S.data.book.title || '';
    $('#statBadge').textContent = `${S.data.stats.points} 个知识点 · ${S.data.stats.sections} 节`;
    $('#pageTotal').textContent = S.data.pageCount;
    document.title = `${S.data.book.title || '教材'} · 知识索引`;

    buildTree();
    bindUI();
    loadPdf();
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
  async function loadPdf() {
    if (!window.pdfjsLib) {
      showHint('PDF 渲染组件未加载（<code>vendor/pdfjs/pdf.min.js</code> 缺失）。');
      return;
    }
    pdfjsLib.GlobalWorkerOptions.workerSrc = 'vendor/pdfjs/pdf.worker.min.js';

    const rel = (S.data.book.pdfRelative || '').trim();
    const fname = rel.split('/').pop();
    const candidates = [
      fname ? '_pdf/' + encodeURIComponent(fname) : '',
      rel,
      '_pdf/' + encodeURIComponent('普通高中教科书·物理必修 第一册-2.pdf'),
      '../普通高中教科书·物理必修 第一册-2.pdf',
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
      '<div style="margin-top:8px;font-size:12px;color:var(--ink3)">首次打开需读入约 13 MB 的原始 PDF，之后会走缓存</div></div>';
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
      if (anchor) await highlight(anchor, { scroll: opts.scroll !== false });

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

  /* ---------------- 原文高亮（整句，含公式） ---------------- */
  async function highlight(text, o = {}) {
    const target = norm(text);
    if (!target || !S.page) return false;
    let tc;
    try { tc = await S.page.getTextContent(); } catch (e) { return false; }

    const items = [];
    let full = '';
    for (const it of tc.items) {
      const s = norm(it.str);
      if (!s) continue;
      items.push({ it, start: full.length, len: s.length });
      full += s;
    }
    let idx = full.indexOf(target);
    if (idx < 0 && target.length > 24) {
      const head = target.slice(0, 24);
      const j = full.indexOf(head);
      if (j >= 0) { idx = j; }
    }
    if (idx < 0) return false;
    const end = idx + Math.min(target.length, full.length - idx);

    const rects = [];
    for (const m of items) {
      if (m.start + m.len <= idx || m.start >= end) continue;
      const t = pdfjsLib.Util.transform(S.viewport.transform, m.it.transform);
      const h = Math.hypot(t[2], t[3]);
      const w = m.it.width * S.viewport.scale;
      if (w < 3 || h < 3) continue;
      rects.push({ left: t[4], top: t[5] - h, width: w, height: h * 1.08 });
    }
    if (!rects.length) return false;

    rects.sort((a, b) => a.top - b.top || a.left - b.left);
    // 按“行”合并：同一行（纵向有重叠）的碎片并成一条，避免公式上下标碎成小方块
    const merged = [];
    for (const r of rects) {
      const line = merged.find(l => r.top < l.bottom - 2 && l.top < r.top + r.height - 2);
      if (line) {
        line.left = Math.min(line.left, r.left);
        line.right = Math.max(line.right, r.left + r.width);
        line.top = Math.min(line.top, r.top);
        line.bottom = Math.max(line.bottom, r.top + r.height);
      } else {
        merged.push({ left: r.left, right: r.left + r.width, top: r.top, bottom: r.top + r.height });
      }
    }

    const layer = $('#hlLayer');
    layer.innerHTML = '';
    let first = null;
    merged.forEach((l, i) => {
      const d = el('div', 'hl');
      d.style.left = (l.left - 2) + 'px';
      d.style.top = (l.top - 1) + 'px';
      d.style.width = (l.right - l.left + 4) + 'px';
      d.style.height = (l.bottom - l.top + 2) + 'px';
      d.style.animationDelay = Math.min(i * 45, 400) + 'ms';
      layer.appendChild(d);
      if (!first || l.top < first.top) first = { top: l.top };
    });

    if (!first) return false;
    const wrap = $('#canvaswrap');
    const y = first.top;
    if (o.scroll !== false && (y < wrap.scrollTop + 24 || y > wrap.scrollTop + wrap.clientHeight - 80)) {
      wrap.scrollTo({ top: Math.max(0, y - 100), behavior: 'smooth' });
    }
    return true;
  }

  /* ---------------- 跳转 ---------------- */
  function jumpToPoint(p) {
    S.hlText = p.textbookText || p.anchor || '';
    renderPage(p.pdfPage, { anchor: S.hlText });
  }
  function jumpToSection(sec) {
    S.cur = null;
    S.hlText = '';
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
          <div class="quote">${esc(p.textbookText || '')}</div>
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
    renderPage(S.pdfPage, { anchor: S.cur ? S.hlText : '' });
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
      setTimeout(() => { if (S.doc) renderPage(S.pdfPage, { anchor: S.cur ? S.hlText : '' }); }, 260);
    };
    $('#togglePanel').onclick = () => {
      document.querySelector('.shell').classList.toggle('no-panel');
      $('#togglePanel').classList.toggle('on', document.querySelector('.shell').classList.contains('no-panel'));
      setTimeout(() => { if (S.doc) renderPage(S.pdfPage, { anchor: S.cur ? S.hlText : '' }); }, 260);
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
        renderPage(S.pdfPage, { anchor: S.cur ? S.hlText : '' });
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
