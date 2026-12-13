/* 知识点挂件：把「学习报告」里出现的知识点名字接回电子课本。
 *
 * 用法：给元素加 data-kp-name="知识点名"（或调用 ThinkFlowKP.mark(el, name)），
 * 然后 ThinkFlowKP.decorate(root)。加载 /api/kb 后自动匹配课本条目：
 *   - 命中 → 加 .kp-on（可悬停、可点击）
 *   - 未命中 → 保持原样，不制造"能点但点不动"的假象
 * 悬停出卡片（定义 + 课本页码 + 所属小节），点击跳到课本对应页并高亮。
 */
(function () {
  'use strict';

  var S = {
    data: null,
    promise: null,
    loaded: false,
    points: [],
    sections: [],
    tip: null,
    tipFor: '',
    timer: 0,
    hideTimer: 0,
    curEl: null,
  };

  /* ---------------- 工具 ---------------- */

  function norm(s) {
    return String(s == null ? '' : s)
      .replace(/（[^）]{0,24}）/g, '')      // 括注常是别名或译名，比对时先摘掉
      .replace(/\([^)]{0,24}\)/g, '')
      .toLowerCase()
      .replace(/[\s\u00a0·・\-—_/\\、，。；：,.;:!?！？"'“”‘’()（）\[\]【】]/g, '');
  }

  function clean(text) {
    return String(text == null ? '' : text)
      .replace(/[\u2460-\u2473]/g, '')
      .replace(/（[A-Za-z\s.\-]{2,}）/g, '')
      .replace(/\([A-Za-z\s.\-]{2,}\)/g, '')
      .replace(/\s{2,}/g, ' ')
      .trim();
  }

  function esc(s) {
    return String(s == null ? '' : s)
      .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;').replace(/'/g, '&#39;');
  }

  function clip(s, n) {
    s = String(s || '');
    return s.length > n ? s.slice(0, n) + '…' : s;
  }

  /* 知识点名字里常带 \(...\) 公式（如「核素符号 \(_{Z}^{A}\mathrm{X}\) 的含义」）。
     胶囊里不能塞 KaTeX 的整块 DOM——它自带 strut/多行容器，会把胶囊撑成
     一个巨大的椭圆。这里转成纯文本 + <sub>/<sup>，紧凑且不破坏行内布局。 */
  var TEX_WORD = /\\(?:mathrm|text|mathbf|mathit|mathsf|operatorname)\s*\{([^{}]*)\}/g;

  // 常见的符号命令：名字里有公式时直接换成可读字符，比留一串 \xxx 好看
  var SYMBOLS = {
    alpha: 'α', beta: 'β', gamma: 'γ', delta: 'δ', epsilon: 'ε',
    varepsilon: 'ε', zeta: 'ζ', eta: 'η', theta: 'θ', iota: 'ι',
    kappa: 'κ', lambda: 'λ', mu: 'μ', nu: 'ν', xi: 'ξ', pi: 'π',
    rho: 'ρ', sigma: 'σ', tau: 'τ', upsilon: 'υ', phi: 'φ',
    varphi: 'φ', chi: 'χ', psi: 'ψ', omega: 'ω', infty: '∞',
    Delta: 'Δ', Theta: 'Θ', Lambda: 'Λ', Xi: 'Ξ', Pi: 'Π',
    Sigma: 'Σ', Phi: 'Φ', Psi: 'Ψ', Omega: 'Ω', Gamma: 'Γ',
    times: '×', cdot: '·', div: '÷', pm: '±', mp: '∓',
    le: '≤', leq: '≤', ge: '≥', geq: '≥', ne: '≠', neq: '≠',
    approx: '≈', sim: '∼', propto: '∝', perp: '⊥', parallel: '∥',
    angle: '∠', triangle: '△', circ: '°', degree: '°',
    rightarrow: '→', to: '→', leftarrow: '←', Rightarrow: '⇒',
    leftrightarrow: '↔', Leftrightarrow: '⇔', partial: '∂',
  };

  function fmtName(s) {
    var out = esc(String(s == null ? '' : s).trim());
    out = out.replace(TEX_WORD, '$1');                       // \mathrm{X} → X
    out = out.replace(/\\sqrt\s*\{([^{}]*)\}/g, '√($1)');
    out = out.replace(/\\frac\s*\{([^{}]*)\}\s*\{([^{}]*)\}/g, '$1/$2');
    out = out.replace(/_\{([^{}]{0,20})\}/g, '<sub>$1</sub>');
    out = out.replace(/\^\{([^{}]{0,20})\}/g, '<sup>$1</sup>');
    out = out.replace(/_([A-Za-z0-9+\-])/g, '<sub>$1</sub>');
    out = out.replace(/\^([A-Za-z0-9+\-])/g, '<sup>$1</sup>');
    out = out.replace(/\\([A-Za-z]+)/g, function (m, name) {
      return SYMBOLS.hasOwnProperty(name) ? SYMBOLS[name] : '';
    });
    out = out.replace(/\\[()\[\]$]/g, '');                   // 定界符 \( \) \[ \] \$
    out = out.replace(/\\[,;! ]/g, '');                      // 间距命令
    return out.replace(/\s{2,}/g, ' ').trim();
  }

  /* ---------------- 数据 ---------------- */

  function load() {
    if (S.loaded) return Promise.resolve(S.data);
    if (S.promise) return S.promise;
    S.promise = fetch('/api/kb', { cache: 'force-cache' })
      .then(function (r) {
        if (!r.ok) throw new Error('HTTP ' + r.status);
        return r.json();
      })
      .then(function (d) {
        if (d.error) throw new Error(d.error);
        S.data = d;
        S.points = d.points || [];
        var secs = [];
        (d.chapters || []).forEach(function (c) {
          (c.sections || []).forEach(function (s) {
            s._chapter = c.title;
            secs.push(s);
          });
        });
        S.sections = secs;
        S.loaded = true;
        return d;
      })
      .catch(function (e) {
        S.promise = null;
        throw e;
      });
    return S.promise;
  }

  function ratio(a, b) {
    return Math.min(a.length, b.length) / Math.max(a.length, b.length);
  }

  // 名称 → 知识点：先精确、再包含，取分数最高者；阈值以下宁可不认
  function lookup(name) {
    var n = norm(name);
    if (!n) return null;
    var best = null, bs = 0;
    S.points.forEach(function (p) {
      var cands = [p.title].concat(p.aliases || []);
      for (var i = 0; i < cands.length; i++) {
        var c = norm(cands[i]);
        if (!c) continue;
        var sc = 0;
        if (c === n) sc = 100;
        else if (c.indexOf(n) >= 0 || n.indexOf(c) >= 0) sc = 58 + ratio(c, n) * 34;
        if (sc > bs) { bs = sc; best = p; }
      }
    });
    if (best && bs >= 64) return { type: 'point', point: best, score: bs };

    var bsec = null, bss = 0;
    S.sections.forEach(function (s) {
      var c = norm(s.title);
      if (!c) return;
      var sc = 0;
      if (c === n) sc = 100;
      else if (c.indexOf(n) >= 0 || n.indexOf(c) >= 0) sc = 58 + ratio(c, n) * 34;
      if (sc > bss) { bss = sc; bsec = s; }
    });
    if (bsec && bss >= 64) return { type: 'section', section: bsec, score: bss };
    return null;
  }

  function sectionOf(p) {
    for (var i = 0; i < S.sections.length; i++) {
      if (S.sections[i].id === p.section) return S.sections[i];
    }
    return null;
  }

  /* ---------------- 悬浮卡片 ---------------- */

  function ensureTip() {
    if (S.tip) return S.tip;
    var t = document.createElement('div');
    t.className = 'kp-tip';
    t.id = 'kpTip';
    t.innerHTML = '<div class="kp-tip-in"></div>';
    document.body.appendChild(t);

    // 指针移进卡片时不要收，否则「移到卡片上看/点」这一步永远做不到
    t.addEventListener('mouseenter', function () {
      clearTimeout(S.timer);
      clearTimeout(S.hideTimer);
    });
    t.addEventListener('mouseleave', function () {
      clearTimeout(S.hideTimer);
      S.hideTimer = setTimeout(hideTip, 140);
    });
    t.addEventListener('click', function () {
      if (S.curEl) jump(S.curEl);
    });
    S.tip = t;
    return t;
  }

  function tipHTML(hit) {
    if (hit.type === 'section') {
      var sec = hit.section;
      return '<div class="kp-tip-head"><b>' + esc(sec.title) + '</b>' +
        '<span class="kp-tip-pg">课本 P.' + (sec.bookPage == null ? '—' : sec.bookPage) + '</span></div>' +
        '<div class="kp-tip-sec">' + esc(sec._chapter || '') + ' <i>›</i> 小节导览</div>' +
        '<div class="kp-tip-def">课本这一节的起始页，点开可翻到该节并检索本页知识点。</div>' +
        '<div class="kp-tip-foot">点击跳到课本第 ' + (sec.bookPage == null ? '—' : sec.bookPage) + ' 页 <i>›</i></div>';
    }
    var p = hit.point, s = sectionOf(p);
    // defText 已清洗；缺它时优先用 displayText（数学书的字形映射版），避免卡片出现犪/槡 等字形
    var def = clean(p.defText || p.displayText || p.quote || p.textbookText || '');
    return '<div class="kp-tip-head"><b>' + esc(p.title) + '</b>' +
      '<span class="kp-tip-pg">课本 P.' + (p.bookPage == null ? '—' : p.bookPage) + '</span></div>' +
      '<div class="kp-tip-sec">' + esc((s && s._chapter) || '') +
      (s ? ' <i>›</i> ' + esc(s.title) : '') + '</div>' +
      '<div class="kp-tip-def">' + esc(clip(def, 116)) + '</div>' +
      (p.formula ? '<div class="kp-tip-fx">' + esc(p.formula) + '</div>' : '') +
      '<div class="kp-tip-foot">点击跳到课本第 ' + (p.bookPage == null ? '—' : p.bookPage) + ' 页 <i>›</i></div>';
  }

  function place(el, tip) {
    var r = el.getBoundingClientRect();
    var tw = tip.offsetWidth, th = tip.offsetHeight;
    var x = r.left + r.width / 2 - tw / 2;
    var y = r.bottom + 10;
    if (y + th > window.innerHeight - 8) y = r.top - th - 10;
    if (y < 8) y = 8;
    x = Math.max(8, Math.min(x, window.innerWidth - tw - 8));
    tip.style.transform = 'translate(' + Math.round(x) + 'px,' + Math.round(y) + 'px)';
  }

  function showTip(el) {
    var key = el.dataset.kpId || ('s' + el.dataset.kpSec);
    var hit = el.dataset.kpId
      ? { type: 'point', point: byId(el.dataset.kpId) }
      : { type: 'section', section: bySec(el.dataset.kpSec) };
    if (hit.type === 'point' && !hit.point) return;
    if (hit.type === 'section' && !hit.section) return;

    var tip = ensureTip();
    S.curEl = el;
    if (S.tipFor !== key) {
      tip.firstChild.innerHTML = tipHTML(hit);
      S.tipFor = key;
    }
    tip.classList.remove('on');
    tip.style.transform = 'translate(-9999px,-9999px)';
    tip.style.display = 'block';
    place(el, tip);
    requestAnimationFrame(function () { tip.classList.add('on'); });
  }

  function hideTip() {
    clearTimeout(S.hideTimer);
    if (S.tip) S.tip.classList.remove('on');
  }

  function byId(id) {
    for (var i = 0; i < S.points.length; i++) if (S.points[i].id === id) return S.points[i];
    return null;
  }

  function bySec(id) {
    for (var i = 0; i < S.sections.length; i++) if (S.sections[i].id === id) return S.sections[i];
    return null;
  }

  /* ---------------- 跳转 ---------------- */

  function jump(el) {
    if (!window.ThinkFlowKB) return;
    var id = el.dataset.kpId, sec = el.dataset.kpSec;
    hideTip();
    if (window.ThinkFlowKPJump) { window.ThinkFlowKPJump(id, sec); return; }
    // 兜底：直接进课本页
    location.hash = id ? ('#pt=' + id) : '';
  }

  /* ---------------- 挂载 ---------------- */

  function mark(el, name) {
    if (!el || !name) return el;
    el.dataset.kpName = String(name).trim();
    return el;
  }

  function resolve(root) {
    var list = root.querySelectorAll('[data-kp-name]');
    for (var i = 0; i < list.length; i++) {
      var el = list[i];
      if (el.dataset.kpDone) continue;
      el.dataset.kpDone = '1';
      var hit = lookup(el.dataset.kpName);
      if (!hit) {
        // 没收录就明确告诉一句，免得用户以为是坏了
        el.classList.add('kp-miss');
        el.title = '课本暂未收录该知识点';
        continue;
      }
      el.classList.add('kp-on');
      if (hit.type === 'point') {
        el.dataset.kpId = hit.point.id;
        el.title = '课本 P.' + (hit.point.bookPage == null ? '—' : hit.point.bookPage) + ' · 点击定位';
      } else {
        el.dataset.kpSec = hit.section.id;
        el.title = '课本 P.' + (hit.section.bookPage == null ? '—' : hit.section.bookPage) + ' · 点击翻到本节';
      }
    }
  }

  function decorate(root) {
    root = root || document;
    return load().then(function () { resolve(root); }).catch(function () {});
  }

  /* 报告里的「考查知识点：A、B、C」是渲染出来的纯文本，这里按「、」拆开逐个挂 */
  function wrapPointLine(root) {
    var ps = root.querySelectorAll('p');
    for (var i = 0; i < ps.length; i++) {
      var p = ps[i];
      if (p.dataset.kpWrapped) continue;
      if (p.textContent.indexOf('考查知识点') !== 0) continue;
      var strong = p.querySelector('strong');
      if (!strong) continue;
      var text = p.textContent.slice(strong.textContent.length).replace(/^[:：]\s*/, '');
      var names = text.split(/[、,，;；]/).map(function (x) { return x.trim(); }).filter(Boolean);
      if (!names.length) continue;
      p.dataset.kpWrapped = '1';
      p.innerHTML = '<strong>' + esc(strong.textContent) + '</strong>：' +
        names.map(function (n) {
          return '<span class="kp-name" data-kp-name="' + esc(n) + '">' +
            fmtName(n) + '</span>';
        }).join('<span class="kp-sep">、</span>');
    }
  }

  /* 「### 知识卡片 · 牛顿第二定律」这种标题，把标题本身做成入口 */
  function markCardTitles(root) {
    var hs = root.querySelectorAll('h3, h4');
    for (var i = 0; i < hs.length; i++) {
      var h = hs[i];
      if (h.dataset.kpDone) continue;
      var m = h.textContent.match(/^知识卡片\s*[·・:：]\s*(.+)$/);
      if (!m) continue;
      mark(h, m[1].trim());
      h.classList.add('kp-title');
    }
  }

  document.addEventListener('mouseover', function (e) {
    var el = e.target.closest && e.target.closest('.kp-on');
    if (!el) return;
    clearTimeout(S.timer);
    // 关键：上一个知识点排队中的「隐藏」必须一起取消。
    // 否则快速从一个知识点移到下一个时，新卡片刚亮起就会被旧定时器关掉（闪一下就消失）。
    clearTimeout(S.hideTimer);
    S.timer = setTimeout(function () { showTip(el); }, 90);
  });
  document.addEventListener('mouseout', function (e) {
    var el = e.target.closest && e.target.closest('.kp-on');
    if (!el) return;
    var to = e.relatedTarget;
    if (to && to.closest) {
      if (to.closest('.kp-on') === el) return;   // 同一个知识点内部移动
      if (to.closest('.kp-tip')) return;         // 正移向卡片
    }
    clearTimeout(S.timer);
    clearTimeout(S.hideTimer);
    S.hideTimer = setTimeout(hideTip, 220);      // 给"挪到卡片"留出时间
  });
  document.addEventListener('click', function (e) {
    var el = e.target.closest && e.target.closest('.kp-on');
    if (!el) return;
    e.preventDefault();
    jump(el);
  });
  window.addEventListener('scroll', hideTip, true);
  window.addEventListener('resize', hideTip);

  window.ThinkFlowKP = {
    load: load,
    hide: hideTip,
    decorate: decorate,
    mark: mark,
    fmtName: fmtName,
    wrapPointLine: wrapPointLine,
    markCardTitles: markCardTitles,
    lookup: function (name) { return S.loaded ? lookup(name) : null; },
  };
})();
