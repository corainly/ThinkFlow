// 启思 ThinkFlow 前端
const $ = (s) => document.querySelector(s);
let runId = null;
let polling = null;
let lastSeq = 0;
let busy = false;
let seqNo = 0;
let imageData = null; // {mime, data(dataURL)}
const notes = {};     // nodeId -> 最近产出，回看用

const STRATEGY_NAME = { direct: "直接求解", stepwise: "分步推理", tool_assisted: "工具辅助" };
const VERDICT_NAME = { pass: "通过", fix: "修复后通过", fail: "未通过" };
const TYPE_NAME = { llm: "LLM节点", decision: "LLM判断节点", tool: "工具节点", meta: "节点" };

// 首屏入场动画只播一次：1.2s 后摘掉 booting，
// 之后从错题本/设置切回首页不会重放整页动画，页眉更是从头到尾不动
document.body.classList.add("booting");
setTimeout(() => document.body.classList.remove("booting"), 1250);

// 按钮点击水波，从指针位置扩散
document.addEventListener("pointerdown", (e) => {
  const btn = e.target && e.target.closest ? e.target.closest(".go") : null;
  if (!btn || btn.disabled) return;
  const r = btn.getBoundingClientRect();
  btn.style.setProperty("--rx", (e.clientX - r.left) + "px");
  btn.style.setProperty("--ry", (e.clientY - r.top) + "px");
  btn.classList.remove("rip");
  void btn.offsetWidth;               // 强制重排，让动画可重复触发
  btn.classList.add("rip");
}, true);

function openModal(el) {
  if (!el) return;
  el.classList.remove("hidden", "modal-out");
}
function closeModal(el) {
  if (!el || el.classList.contains("hidden") || el.classList.contains("modal-out")) return;
  el.classList.add("modal-out");
  setTimeout(() => { el.classList.add("hidden"); el.classList.remove("modal-out"); }, 180);
}

// 通用确认弹窗，代替原生 confirm，返回 Promise
const cfmModal = $("#cfmModal");
let cfmResolve = null;

function askConfirm(opts) {
  opts = opts || {};
  $("#cfmTitle").textContent = opts.title || "确认操作";
  $("#cfmText").textContent = opts.text || "";
  const ok = $("#cfmOk");
  ok.textContent = opts.okText || "确定";
  ok.classList.toggle("danger", !!opts.danger);
  openModal(cfmModal);
  setTimeout(function () { ok.focus(); }, 80);
  return new Promise(function (resolve) { cfmResolve = resolve; });
}

function settleConfirm(val) {
  const r = cfmResolve;
  cfmResolve = null;
  closeModal(cfmModal);
  if (r) r(val);
}

$("#cfmOk").onclick = function () { settleConfirm(true); };
$("#cfmCancel").onclick = function () { settleConfirm(false); };
$("#cfmClose").onclick = function () { settleConfirm(false); };
cfmModal.addEventListener("click", function (e) {
  if (e.target === cfmModal) settleConfirm(false);
});

const lbBox = $("#lightbox"), lbImg = $("#lbImg"), lbStage = $("#lbStage"), lbScale = $("#lbScale");
let lbZoom = 1, lbX = 0, lbY = 0, lbDrag = null;

function lbApply() {
  lbImg.style.transform = "translate(" + lbX + "px, " + lbY + "px) scale(" + lbZoom + ")";
  lbScale.textContent = Math.round(lbZoom * 100) + "%";
}

function openLightbox(src, alt) {
  if (!src) return;
  lbImg.src = src;
  lbImg.alt = alt || "图片预览";
  lbZoom = 1; lbX = 0; lbY = 0;
  lbBox.classList.remove("hidden");
  lbBox.setAttribute("aria-hidden", "false");
  document.body.classList.add("lb-open");
  requestAnimationFrame(lbApply);
}

function closeLightbox() {
  if (lbBox.classList.contains("hidden")) return;
  lbBox.classList.add("hidden");
  lbBox.setAttribute("aria-hidden", "true");
  document.body.classList.remove("lb-open");
  setTimeout(function () { if (lbBox.classList.contains("hidden")) lbImg.removeAttribute("src"); }, 200);
}

// 以鼠标位置为锚点缩放，不跑偏
function lbZoomAt(ratio, cx, cy) {
  const prev = lbZoom;
  lbZoom = Math.min(6, Math.max(0.6, lbZoom * ratio));
  const k = lbZoom / prev;
  const rect = lbStage.getBoundingClientRect();
  const ox = cx - (rect.left + rect.width / 2);
  const oy = cy - (rect.top + rect.height / 2);
  lbX = ox - (ox - lbX) * k;
  lbY = oy - (oy - lbY) * k;
  lbApply();
}

lbStage.addEventListener("wheel", function (e) {
  e.preventDefault();
  lbZoomAt(e.deltaY < 0 ? 1.12 : 1 / 1.12, e.clientX, e.clientY);
}, { passive: false });

lbStage.addEventListener("pointerdown", function (e) {
  if (e.button !== 0) return;
  lbDrag = { x: e.clientX, y: e.clientY, ox: lbX, oy: lbY };
  lbStage.classList.add("dragging");
  try { lbStage.setPointerCapture(e.pointerId); } catch (err) {}
});
lbStage.addEventListener("pointermove", function (e) {
  if (!lbDrag) return;
  lbX = lbDrag.ox + (e.clientX - lbDrag.x);
  lbY = lbDrag.oy + (e.clientY - lbDrag.y);
  lbApply();
});
function lbEndDrag() {
  if (!lbDrag) return;
  lbDrag = null;
  lbStage.classList.remove("dragging");
}
lbStage.addEventListener("pointerup", lbEndDrag);
lbStage.addEventListener("pointercancel", lbEndDrag);
lbStage.addEventListener("dblclick", function () { lbZoom = 1; lbX = 0; lbY = 0; lbApply(); });
$("#lbClose").onclick = closeLightbox;
lbBox.addEventListener("click", function (e) {
  if (e.target === lbBox || e.target === lbStage) closeLightbox();
});

// 页面里任何内容图片点击就预览
document.addEventListener("click", function (e) {
  const img = e.target && e.target.closest ? e.target.closest("img") : null;
  if (!img || img.id === "lbImg" || img.dataset.nozoom === "1") return;
  e.preventDefault();
  e.stopPropagation();
  openLightbox(img.getAttribute("src"), img.getAttribute("alt"));
}, true);


function applyTheme(t) {
  document.body.classList.toggle("dark", t === "dark");
  const st = $("#setThemeTxt");
  if (st) st.textContent = t === "dark" ? "切换到亮色" : "切换到暗色";
}

const REDUCE_MOTION = window.matchMedia("(prefers-reduced-motion: reduce)");

// —— 无 View Transitions 浏览器的降级圆形揭示 ——
// 老内核（< Chromium 111）浏览器上 startViewTransition 不存在，
// 原先只能看到按钮上的小波纹圈 + 瞬间换色，看起来就是“圆盖不住整页”。
// 这里用一层固定定位圆形遮罩模拟同样的“从按钮扩散铺满整页”效果：
// 遮罩色 = 新主题页面底色，圆盖满时换真实主题，再淡出遮罩。
function themeBgColor(dark) {
  // 预读目标主题的底色：同步挂类→读计算样式→立刻还原，中间不会发生绘制
  const had = document.body.classList.contains("dark");
  document.body.classList.toggle("dark", dark);
  const c = getComputedStyle(document.body).backgroundColor;
  document.body.classList.toggle("dark", had);
  return c || (dark ? "#12161c" : "#f5f6f8");
}

function fallbackCircleReveal(btn, flip) {
  const r = btn.getBoundingClientRect();
  const cx = r.left + r.width / 2;
  const cy = r.top + r.height / 2;
  // 与 VT 路径同款“最远角”半径：圆心到四个视口角的最大距离 + 冗余
  const vw = window.innerWidth, vh = window.innerHeight;
  const radius = Math.ceil(
    Math.hypot(Math.max(cx, vw - cx), Math.max(cy, vh - cy)) + 40);
  const dark = !document.body.classList.contains("dark");
  const burst = document.createElement("div");
  burst.className = "theme-burst";
  burst.style.left = cx + "px";
  burst.style.top = cy + "px";
  burst.style.width = burst.style.height = radius * 2 + "px";
  burst.style.marginLeft = burst.style.marginTop = -radius + "px";
  burst.style.background = themeBgColor(dark);
  document.body.appendChild(burst);
  // 双 rAF：先把初始 scale(0) 样式落定，再加 .go 才能触发过渡
  requestAnimationFrame(function () {
    requestAnimationFrame(function () { burst.classList.add("go"); });
  });
  // 圆已盖满全屏的瞬间换真实主题（遮罩色 = 新底色，接缝无缝）
  setTimeout(flip, 430);
  setTimeout(function () { burst.classList.add("fade"); }, 500);
  setTimeout(function () { burst.remove(); }, 900);
}

function toggleTheme(origin) {
  const btn = origin || $("#themeBtn");
  const t = document.body.classList.contains("dark") ? "light" : "dark";
  try { localStorage.setItem("qisi-theme", t); } catch (e) {}

  // 图标旋转反馈
  btn.classList.remove("spin");
  void btn.offsetWidth;
  btn.classList.add("spin");

  const flip = () => applyTheme(t);

  // 首选 View Transitions：浏览器截屏做新旧快照交叉揭示，
  // 真实 DOM 一次性换色（一次样式重算），动画全在合成器线程，
  // 几百节点的 SVG 流程图也不会逐帧重绘 → 平滑不卡顿
  if (!REDUCE_MOTION.matches && typeof document.startViewTransition === "function") {
    const root = document.documentElement;
    const r = btn.getBoundingClientRect();
    const cx = r.left + r.width / 2;
    const cy = r.top + r.height / 2;
    // 半径同时罩住「视口四角」和「文档坐标系下的可见区四角」：
    // 不同浏览器/版本对 VT 伪元素坐标原点的约定不同（视口系/文档系），
    // 两种都按最大距离取值，再加 40px 冗余吸收滚动条与取整误差，
    // 保证圆形一定铺满整页、与页面边缘不留缝隙
    const vw = window.innerWidth, vh = window.innerHeight;
    const sx0 = window.scrollX || 0, sy0 = window.scrollY || 0;
    let radius = 0;
    [[0, 0], [vw, 0], [0, vh], [vw, vh],
     [sx0, sy0], [sx0 + vw, sy0], [sx0, sy0 + vh], [sx0 + vw, sy0 + vh]]
      .forEach(([x, y]) => {
        radius = Math.max(radius, Math.hypot(x - cx, y - cy));
      });
    radius = Math.ceil(radius + 40);
    root.style.setProperty("--vt-cx", cx.toFixed(1) + "px");
    root.style.setProperty("--vt-cy", cy.toFixed(1) + "px");
    root.style.setProperty("--vt-r", radius + "px");
    root.dataset.vtTheme = "";
    try {
      const vt = document.startViewTransition(flip);
      const done = () => { delete root.dataset.vtTheme; };
      if (vt.finished && vt.finished.finally) vt.finished.finally(done);
      else setTimeout(done, 900);
    } catch (err) {
      delete root.dataset.vtTheme;
      flip();
    }
    return;
  }

  // 降级 A（不支持 VT 的浏览器）：JS 圆形遮罩模拟同样的整页圆扩散
  if (!REDUCE_MOTION.matches) {
    try { fallbackCircleReveal(btn, flip); return; } catch (err) {}
  }

  // 降级 B（减少动态效果 / 极老浏览器）：只给文本层挂颜色过渡，
  // 大流程图（#graph）不参与——SVG fill/stroke 逐帧重绘是卡顿主源
  document.body.classList.add("theme-anim");
  flip();
  clearTimeout(applyTheme._t);
  applyTheme._t = setTimeout(() => document.body.classList.remove("theme-anim"), 300);
}
$("#themeBtn").onclick = (e) => { toggleTheme(e.currentTarget); };
try { applyTheme(localStorage.getItem("qisi-theme") || "light"); } catch (e) { applyTheme("light"); }

function setCfgStatus(text, cls) {
  const el = $("#cfgStatus");
  el.textContent = text;
  el.className = "set-status" + (cls ? " " + cls : "");
}

function updateBadge(mode, model) {
  const badge = $("#modeBadge");
  badge.classList.remove("online", "mock");
  badge.classList.add(mode === "online" ? "online" : "mock");
  badge.querySelector("em").textContent =
    mode === "online" ? (model || "在线模型") : "演示模式";
  $("#modeHint").textContent = mode === "online" ? "" : "演示模式 · 内置示例数据";
}

// —— 设置页（独立页面）：进入时回填当前配置 ——
function loadSettings() {
  const meta = $("#setMeta");
  fetch("/api/config").then((r) => r.json()).then((c) => {
    $("#cfgBase").value = c.base_url || "";
    $("#cfgModel").value = c.model || "";
    $("#cfgKey").value = c.api_key || "";
    updateBadge(c.mode, c.model);
    if (meta) meta.textContent = c.mode === "online"
      ? "运行模式：在线 · " + (c.model || "已配置模型")
      : "运行模式：离线演示（内置示例数据）";
  }).catch(() => {
    if (meta) meta.textContent = "运行状态读取失败，稍后再试。";
  });
}
$("#setThemeBtn").onclick = (e) => { toggleTheme(e.currentTarget); };

$("#cfgSave").onclick = async () => {
  setCfgStatus("保存中…");
  try {
    const res = await fetch("/api/config", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        base_url: $("#cfgBase").value.trim(),
        model: $("#cfgModel").value.trim(),
        api_key: $("#cfgKey").value.trim(),
      }),
    });
    const d = await res.json();
    updateBadge(d.mode, d.model);
    const meta = $("#setMeta");
    if (meta) meta.textContent = d.mode === "online"
      ? "运行模式：在线 · " + (d.model || "已配置模型")
      : "运行模式：离线演示（内置示例数据）";
    if (d.mode === "online") {
      setCfgStatus("已保存，当前模式：在线 · " + d.model, "ok");
    } else {
      setCfgStatus("已保存，当前模式：离线演示（未配置完整 API 信息）", "ok");
    }
  } catch (e) {
    setCfgStatus("保存失败：" + e.message, "err");
  }
};

$("#cfgTest").onclick = async () => {
  const btn = $("#cfgTest");
  btn.disabled = true;
  setCfgStatus("正在测试连接…");
  try {
    const res = await fetch("/api/test-config", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        base_url: $("#cfgBase").value.trim(),
        model: $("#cfgModel").value.trim(),
        api_key: $("#cfgKey").value.trim(),
      }),
    });
    const d = await res.json();
    if (d.ok) setCfgStatus(`连接成功 · ${d.ms}ms · 模型回复：${d.reply || "OK"}`, "ok");
    else setCfgStatus("连接失败：" + (d.error || "未知错误"), "err");
  } catch (e) {
    setCfgStatus("测试失败：" + e.message, "err");
  }
  btn.disabled = false;
};

// 图片上传 / Ctrl+V 粘贴 / 拖入，太大的自动压缩
function setImage(mime, dataURL) {
  imageData = { mime, data: dataURL };
  $("#previewImg").src = dataURL;
  $("#imgPreview").classList.add("show");
}
function clearImage() {
  imageData = null;
  $("#previewImg").src = "";
  $("#imgPreview").classList.remove("show");
}
function handleFile(file) {
  if (!file || !file.type.startsWith("image/")) return;
  if (file.size < 300 * 1024 && file.type !== "image/gif") {
    const reader = new FileReader();
    reader.onload = () => setImage(file.type, reader.result);
    reader.readAsDataURL(file);
    return;
  }
  const url = URL.createObjectURL(file);
  const img = new Image();
  img.onload = () => {
    const scale = Math.min(1, 1280 / Math.max(img.width, img.height));
    const canvas = document.createElement("canvas");
    canvas.width = Math.round(img.width * scale);
    canvas.height = Math.round(img.height * scale);
    canvas.getContext("2d").drawImage(img, 0, 0, canvas.width, canvas.height);
    setImage("image/jpeg", canvas.toDataURL("image/jpeg", 0.85));
    URL.revokeObjectURL(url);
  };
  img.src = url;
}
$("#uploadBtn").onclick = () => $("#fileInput").click();
$("#fileInput").onchange = (e) => handleFile(e.target.files[0]);
$("#removeImg").onclick = clearImage;
document.addEventListener("paste", (e) => {
  for (const item of e.clipboardData.items) {
    if (item.type.startsWith("image/")) { handleFile(item.getAsFile()); break; }
  }
});
const ta = $("#question");
["dragover", "dragenter"].forEach((ev) => ta.addEventListener(ev, (e) => e.preventDefault()));
ta.addEventListener("drop", (e) => { e.preventDefault(); handleFile(e.dataTransfer.files[0]); });
// 题目长了自动撑高，最多 8 行
function autoGrow() {
  ta.style.height = "auto";
  ta.style.height = Math.min(ta.scrollHeight, 200) + "px";
}
ta.addEventListener("input", autoGrow);

async function init() {
  try {
    const g = await (await fetch("/api/graph")).json();
    const gbox = $("#graph");
    gbox.innerHTML = g.svg;
    fetch("/api/health").then((r) => r.json()).then((h) => {
      if (!h.ok) toast(h.warning || "离线渲染资源缺失，公式/课本可能显示异常");
    }).catch(() => {});
    // 顺序下标，首次入场时依次浮现
    document.querySelectorAll(".wf-node").forEach((n, i) => n.style.setProperty("--i", Math.min(i, 24)));
    document.querySelectorAll(".wf-edge").forEach((p, i) => p.style.setProperty("--ei", Math.min(i, 20)));
    gbox.classList.add("intro");
    setTimeout(() => gbox.classList.remove("intro"), 1700);
    initView();
    // 节点点击统一在 bindGestures 的 pointerup 里命中判定：
    // 画布的 setPointerCapture 会把原生 click 重定向到 #graph，节点监听器收不到
    const badge = $("#modeBadge");
    badge.classList.add(g.mode === "online" ? "online" : "mock");
    badge.querySelector("em").textContent =
      g.mode === "online" ? g.model : "演示模式";
    if (g.mode !== "online") {
      badge.title = "未配置大模型API，当前为内置演示数据；在 config.json 填入 api_key/base_url/model 后即为真实求解";
      $("#modeHint").textContent = "演示模式 · 内置示例数据";
    }
    const p = await (await fetch("/api/presets")).json();
    const box = $("#presets");
    (p.items || []).slice(0, 3).forEach((it, i) => {
      const btn = document.createElement("button");
      btn.textContent = it.question || "";
      btn.title = it.label || "";
      btn.style.setProperty("--i", i);
      btn.onclick = () => { $("#question").value = it.question || ""; ta.focus(); };
      box.appendChild(btn);
    });
  } catch (e) {
    $("#nodeDetail").textContent = "流程图加载失败：" + e.message;
  }
}

function graphNode(id) { return document.querySelector(`[data-id="${id}"]`); }

// 视口：JS 算出精确终点，平滑过渡交给 CSS transition，页面被节流也能收敛
let view = { s: 1, x: 0, y: 0 };  // s=缩放倍率(相对自然尺寸), x/y=画布平移px
let panMoved = false;             // 拖拽后抑制误触节点点击
let userAdjusted = false;         // 手动调过就不再自动适配

function naturalW() {
  const svg = $("#graph svg");
  return svg ? (parseFloat(svg.getAttribute("width")) || 930) : 930;
}
function naturalH() {
  const svg = $("#graph svg");
  return svg ? (parseFloat(svg.getAttribute("height")) || 1042) : 1042;
}
const clampS = (s) => Math.max(0.3, Math.min(3, s));

function applyView() {
  const svg = $("#graph svg");
  if (svg) svg.style.transform =
    `translate(${view.x}px, ${view.y}px) scale(${view.s})`;
  $("#zoomPct").textContent = Math.round(view.s * 100) + "%";
}

// 图别整个拖出去，至少留 60px
function clampView() {
  const box = $("#graph");
  const w = naturalW() * view.s, h = naturalH() * view.s;
  view.x = Math.min(Math.max(view.x, 60 - w), box.clientWidth - 60);
  view.y = Math.min(Math.max(view.y, 60 - h), box.clientHeight - 60);
}

// 默认横向居中，图比面板矮时纵向也居中
function fitViewValues() {
  const box = $("#graph");
  const s = clampS((box.clientWidth - 28) / naturalW());
  const w = naturalW() * s, h = naturalH() * s;
  return {
    s,
    x: Math.max(14, (box.clientWidth - w) / 2),
    y: h <= box.clientHeight - 28 ? Math.max(14, (box.clientHeight - h) / 2) : 14,
  };
}

// 无动画直接设视图
function setViewNow(v) {
  view = { ...v };
  clampView();
  applyView();
}

// 缩放平移都即时生效；rAF 缓动在隐藏面板里会冻结、滚轮不跟手，所以去掉了
function zoomTo(targetS, anchor) {
  const s = clampS(targetS);
  if (anchor) {
    const br = $("#graph").getBoundingClientRect();
    const ax = anchor.x - br.left, ay = anchor.y - br.top;
    const cx = (ax - view.x) / view.s;
    const cy = (ay - view.y) / view.s;
    view.s = s;
    view.x = ax - cx * s;
    view.y = ay - cy * s;
  } else {
    view.s = s;
  }
  clampView();
  applyView();
}



function zoomFit() {
  userAdjusted = false;   // 回到"自动适配"模式
  setViewNow(fitViewValues());
}

$("#zoomIn").onclick = () => {
  userAdjusted = true;
  const br = $("#graph").getBoundingClientRect();
  zoomTo(view.s * 1.2, { x: br.left + br.width / 2, y: br.top + br.height / 2 });
};
$("#zoomOut").onclick = () => {
  userAdjusted = true;
  const br = $("#graph").getBoundingClientRect();
  zoomTo(view.s / 1.2, { x: br.left + br.width / 2, y: br.top + br.height / 2 });
};
$("#zoomFit").onclick = () => zoomFit();

// 滚轮直接缩放（以光标为锚点）；拖拽负责平移
$("#graph").addEventListener("wheel", (e) => {
  e.preventDefault();
  if (!$("#graph svg")) return;
  userAdjusted = true;
  zoomTo(view.s * (e.deltaY < 0 ? 1.12 : 1 / 1.12),
         { x: e.clientX, y: e.clientY });
}, { passive: false });

// 平移/缩放手势：鼠标+触控统一走 Pointer Events（单指拖拽、双指捏合）
(function bindGestures() {
  const box = $("#graph");

  // 原地抬起 = 点了某个节点：详情 + 报告联动翻章
  function tapNodeAt(cx, cy) {
    if (cx == null || cy == null) return;
    const el = document.elementFromPoint(cx, cy);
    const node = el && el.closest ? el.closest(".wf-node") : null;
    if (!node) return;
    showNodeDetail(node.dataset.id);
    revealReportSection(node.dataset.id);
  }
  const ptrs = new Map();       // pointerId -> {x, y}
  let panBase = null;           // 单指拖拽基准 {sx, sy, vx, vy}
  let pinch = null;             // 双指捏合基准 {d0, s0, cx, cy}

  const dist = (a, b) => Math.hypot(a.x - b.x, a.y - b.y);

  box.addEventListener("pointerdown", (e) => {
    if (!$("#graph svg")) return;
    if (e.pointerType === "mouse") e.preventDefault();   // 鼠标拖拽=平移，禁选文字
    if (e.pointerType === "mouse" && e.button !== 0) return;
    try { box.setPointerCapture(e.pointerId); } catch (err) {}
    ptrs.set(e.pointerId, { x: e.clientX, y: e.clientY });
    if (ptrs.size === 1) {
          panMoved = false;
      panBase = { sx: e.clientX, sy: e.clientY, vx: view.x, vy: view.y };
      box.classList.add("panning");
    } else if (ptrs.size === 2) {
      panBase = null;
      const [p1, p2] = [...ptrs.values()];
      const br = box.getBoundingClientRect();
      const mid = { x: (p1.x + p2.x) / 2, y: (p1.y + p2.y) / 2 };
      pinch = {
        d0: Math.max(1, dist(p1, p2)), s0: view.s,
        cx: (mid.x - br.left - view.x) / view.s,   // 捏合锚点的内容坐标
        cy: (mid.y - br.top - view.y) / view.s,
      };
      panMoved = true;   // 双指操作不触发节点点击
    }
  });

  box.addEventListener("pointermove", (e) => {
    if (!ptrs.has(e.pointerId)) return;
    ptrs.set(e.pointerId, { x: e.clientX, y: e.clientY });
    if (ptrs.size === 2 && pinch) {
      const [p1, p2] = [...ptrs.values()];
      const br = box.getBoundingClientRect();
      const mid = { x: (p1.x + p2.x) / 2, y: (p1.y + p2.y) / 2 };
      const s = clampS(pinch.s0 * dist(p1, p2) / pinch.d0);
      view.s = s;
      view.x = (mid.x - br.left) - pinch.cx * s;   // 两指中点下的内容保持不动
      view.y = (mid.y - br.top) - pinch.cy * s;
      userAdjusted = true;
      clampView();
      applyView();
    } else if (ptrs.size === 1 && panBase) {
      const dx = e.clientX - panBase.sx, dy = e.clientY - panBase.sy;
      if (Math.abs(dx) + Math.abs(dy) > 5) { panMoved = true; userAdjusted = true; }
      view.x = panBase.vx + dx;
      view.y = panBase.vy + dy;
      clampView();
      applyView();
    }
  });

  const endPtr = (e) => {
    if (!ptrs.has(e.pointerId)) return;
    ptrs.delete(e.pointerId);
    if (ptrs.size === 1) {
      // 双指→单指：以剩余手指为新的平移基准，避免跳变
      const [p] = [...ptrs.values()];
      pinch = null;
      panBase = { sx: p.x, sy: p.y, vx: view.x, vy: view.y };
    } else if (ptrs.size === 0) {
      pinch = null;
      panBase = null;
      box.classList.remove("panning");
      if (panMoved) userAdjusted = true;
      else tapNodeAt(e.clientX, e.clientY);      // 没拖动就是点击节点
      setTimeout(() => { panMoved = false; }, 0);
    }
  };
  box.addEventListener("pointerup", endPtr);
  box.addEventListener("pointercancel", endPtr);
})();

// 面板尺寸变了：没手动调过就重新适配，调过就只保证图不丢出视野
new ResizeObserver(() => {
  if (!$("#graph svg")) return;
  if (userAdjusted) {
    clampView();
    applyView();
  } else {
    setViewNow(fitViewValues());
  }
}).observe($("#graph"));

function initView() {
  const svg = $("#graph svg");
  if (!svg) return;
  svg.style.width = naturalW() + "px";   // 固定自然尺寸，缩放交给transform（矢量无损）
  svg.style.height = "auto";
  view = fitViewValues();
  applyView();
}

function followNode(el) {
  const box = $("#graph"), br = box.getBoundingClientRect();
  const nr = el.getBoundingClientRect();
  const cx = (nr.left + nr.width / 2 - br.left - view.x) / view.s;
  const cy = (nr.top + nr.height / 2 - br.top - view.y) / view.s;
  view.x = br.width / 2 - cx * view.s;
  view.y = Math.max(20, br.height / 2 - cy * view.s);
  clampView();
  applyView();
}

function trunc(s, n) {
  s = String(s || "");
  return s.length > n ? s.slice(0, n) + "…" : s;
}
function fmtDur(ms) {
  if (ms == null) return "";
  return ms >= 1000 ? (ms / 1000).toFixed(1) + "s" : ms + "ms";
}

function setQuestionBanner(q) {
  const g = graphNode("__question__");
  if (!g) return;
  const full = (q && q.trim()) ? q.trim() : "（图片题目，AI识图求解）";
  const tspan = g.querySelector(".q-text");
  if (tspan) tspan.textContent = trunc(full, 56);
  const title = g.querySelector("title");
  if (title) title.textContent = full;
}

function setNodeStatus(nodeId, text, cls) {
  const g = graphNode(nodeId);
  if (!g) return;
  g.classList.remove("running", "done", "error");
  if (cls) g.classList.add(cls);
  const st = g.querySelector(".wf-status");
  if (st && text != null) st.textContent = text;
  if (cls === "done" || cls === "error") {
    // 完成时弹一下
    g.classList.remove("pop");
    void g.getBoundingClientRect();
    g.classList.add("pop");
  }
}

// 详情条：运行时自动跟随，点节点可回看
function setDetail(html) {
  const el = $("#nodeDetail");
  if (el.innerHTML === html) return;
  el.innerHTML = html;
  el.classList.remove("flash");
  void el.offsetWidth;
  el.classList.add("flash");
}

function showNodeDetail(id) {
  const g = graphNode(id);
  if (!g) return;
  const nameEl = g.querySelector("text");
  const name = nameEl ? nameEl.textContent.replace("★ ", "") : id;
  const desc = g.querySelector("title") ? g.querySelector("title").textContent : "";
  const note = notes[id];
  setDetail(
    `<b>${esc(name)}</b>（${TYPE_NAME[g.dataset.ntype] || ""}）` +
    (note ? `：${esc(trunc(note, 80))}` : "") +
    (desc ? `<span style="color:var(--ink3)">　— ${esc(desc)}</span>` : ""));
}

// 走过的边高亮，同源没走的分支灰掉
function markEdgeTaken(src, dst) {
  const mine = document.querySelectorAll(`path[data-src="${src}"]`);
  let taken = null;
  mine.forEach((p) => {
    if (p.dataset.dst === dst) { p.classList.add("active"); taken = p; }
    else { p.classList.add("pruned"); }
  });
  document.querySelectorAll(`text.wf-elabel[data-src="${src}"]`).forEach((l) => {
    l.classList.add(l.dataset.dst === dst ? "active" : "pruned");
  });
  mine.forEach((p) => {
    if (p !== taken && p.dataset.dst !== "__END__") {
      const tgt = graphNode(p.dataset.dst);
      if (tgt && !tgt.classList.contains("done")) tgt.classList.add("skipped");
    }
  });
}

function resetGraph(q) {
  // 回到未执行状态，撤掉灰化
  $("#graph").classList.remove("executing");
  // 新求解自动回到适应视图
  setViewNow(fitViewValues());
  userAdjusted = false;
  Object.keys(notes).forEach((k) => delete notes[k]);
  document.querySelectorAll(".wf-node").forEach((n) => {
    n.classList.remove("running", "done", "error", "skipped", "pop");
    const st = n.querySelector(".wf-status");
    if (st) st.textContent = "等待";
  });
  document.querySelectorAll(".wf-edge").forEach((p) => p.classList.remove("active", "pruned"));
  document.querySelectorAll("text.wf-elabel").forEach((l) => l.classList.remove("active", "pruned"));
  setQuestionBanner(q);
  setDetail("运行时自动跟随当前节点；点击节点可查看详情");
}

async function run(simulateFail) {
  if (busy) return;
  const q = $("#question").value.trim();
  if (!q && !imageData) { ta.focus(); return; }
  busy = true;
  seqNo = 0;
  setBusy(true);
  resetGraph(q);
  resetForRun();
  // 一开始整图灰化，跑到哪点亮哪
  $("#graph").classList.add("executing");
  try {
    const res = await fetch("/api/run", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        question: q,
        simulate_fail: simulateFail,
        // 错题本带过来的上下文，后端会把错因注入讲解
        mistake_id: solveFocus ? solveFocus.id : null,
        image: imageData ? { mime: imageData.mime, data: imageData.data } : null,
      }),
    });
    const data = await res.json();
    if (data.error) { fail(data.error); return; }
    runId = data.run_id;
    lastSeq = 0;
    setDetail("正在启动工作流…");
    polling = setInterval(poll, 600);
  } catch (e) {
    fail("请求失败：" + e.message);
  }
}

async function poll() {
  try {
    const s = await (await fetch(`/api/status?run_id=${runId}&after=${lastSeq}`)).json();
    if (s.error) { stop(); fail(s.error); return; }
    lastSeq += (s.events || []).length;
    (s.events || []).forEach(handleEvent);
    if (s.done) { stop(); busy = false; setBusy(false); if (s.result) showResult(s.result); }
  } catch (e) { /* 网络抖动，等下一轮 */ }
}
function stop() { if (polling) { clearInterval(polling); polling = null; } }

function renderMath(el) {
  // KaTeX 渲染报告里的公式
  if (window.renderMathInElement) {
    try {
      window.renderMathInElement(el, {
        delimiters: [
          { left: "$$", right: "$$", display: true },
          { left: "\\[", right: "\\]", display: true },
          { left: "\\(", right: "\\)", display: false },
          { left: "$", right: "$", display: false },
        ],
        // 知识点胶囊里只有纯文本/上下标：整块 KaTeX DOM 会把胶囊撑变形
        ignoredClasses: ["kp-name", "kp-tip", "kp-tip-def", "katex"],
        throwOnError: false,
      });
    } catch (err) { /* 公式渲染失败不阻断 */ }
  }
}

// 报告增量渲染：先把整份 HTML 按章节分组再逐块对比——
// 没变的章节原地不动（折叠状态也保留），新章节才播入场动画。
function streamReport(html) {
  const report = $("#report");
  const st = report.scrollTop;
  const box = document.createElement("div");
  box.innerHTML = html || "";
  groupSections(box);                          // 服务器 HTML → 章节卡片（带 _raw）
  decorateSections(box, { forceOpen: true });  // 流式阶段全展开，内容边长边看得见
  const next = Array.from(box.children);
  const oldRaw = report._raw || [];
  const tip = report.querySelector(".runstatus");
  const cur = Array.from(report.children)
    .filter((el) => !el.classList.contains("runstatus"));

  next.forEach((el, i) => {
    const raw = el._raw != null ? el._raw : el.outerHTML;
    if (i < oldRaw.length && oldRaw[i] === raw) return;   // 内容没变不碰，防闪烁
    if (i < cur.length) {
      if (cur[i].classList.contains("open")) el.classList.add("open");
      cur[i].replaceWith(el);
    } else {
      el.classList.add("blk-in");
      report.insertBefore(el, tip || null);
    }
  });
  for (let i = next.length; i < cur.length; i++) cur[i].remove();

  if (!tip) {
    const t = document.createElement("div");
    t.className = "runstatus";
    t.innerHTML = '<span class="dot"></span>报告生成中…随工作流节点完成逐步更新';
    report.appendChild(t);
  }
  report._raw = next.map((el) => (el._raw != null ? el._raw : el.outerHTML));
  report.scrollTop = st;
}

function handleEvent(e) {
  if (e.type === "report") {
    // 每完成一个节点，报告就长出对应章节
    if (!busy) return;
    streamReport(e.html || "");
    return;
  }
  if (e.type === "node") {
    const el = graphNode(e.id);
    if (e.status === "running") {
      setNodeStatus(e.id, "运行中…", "running");
      setDetail(`<b>${esc(e.name)}</b>${e.ntype === "decision" ? "（智能决策）" : ""} 执行中…`);
      if (el) followNode(el);
    } else {
      setNodeStatus(e.id, e.status === "error" ? "✕ 失败" : `✓ ${fmtDur(e.dur_ms)}`,
                    e.status === "error" ? "error" : "done");
      if (e.status === "done") {
        notes[e.id] = e.note || "";
        setDetail(`<b>${esc(e.name)}</b>：${esc(trunc(e.note || "", 90))}`);
      } else if (e.status === "error") {
        notes[e.id] = "✕ " + (e.note || "");
        setDetail(`<b>${esc(e.name)}</b>：✕ ${esc(trunc(e.note || "", 80))}`);
      }
      addTraceRow(e);
    }
  } else if (e.type === "edge") {
    markEdgeTaken(e.src, e.dst);
  }
}

function addTraceRow(e) {
  const box = $("#trace");
  const empty = box.querySelector(".trace-empty");
  if (empty) empty.remove();
  seqNo += 1;
  $("#traceCount").textContent = `（${seqNo}）`;
  const row = document.createElement("div");
  row.className = "trow " + e.status + (e.ntype === "decision" ? " decision" : "");
  row.innerHTML =
    `<span class="idx">${String(seqNo).padStart(2, "0")}</span>` +
    `<span class="tnode">${esc(e.name)}</span>` +
    `<span class="tnote">${esc(e.note || "")}</span>` +
    (e.dur_ms != null ? `<span class="tdur">${fmtDur(e.dur_ms)}</span>` : "");
  box.appendChild(row);
  box.scrollTop = box.scrollHeight;
}

// 选择题选项拆成一行一个；得先确认像选择题，不然正文里的 A. 会被误切
function formatStem(text) {
  var t = String(text || "").replace(/\r/g, "").trim();
  if (!t) return "";
  if (!/A[.．、]/.test(t) || !/B[.．、]/.test(t)) return t;
  t = t.replace(/([）)　\s，,；;：:])([A-D])[.．、]\s*/g, function (m, pre, l) {
    return pre + "\n" + l + ". ";
  });
  t = t.replace(/^([A-D])[.．、]\s*/, "$1. ");
  return t.replace(/\n{2,}/g, "\n").trim();
}

// 加入错题本：先问一句错因（可不填）再收录
const reasonModal = $("#reasonModal");
let reasonTarget = null;   // {btn, r}：正在收录的那条结果

function askReason(btn, r) {
  reasonTarget = { btn: btn, r: r };
  const stem = r.question ? formatStem(r.question) : "";
  $("#rqQuote").textContent = stem || "（这道题没有题面文字，可能是图片题）";
  const ta = $("#rqTa");
  ta.value = "";
  $("#rqSave").disabled = false;
  $("#rqSkip").disabled = false;
  openModal(reasonModal);
  setTimeout(function () { ta.focus(); }, 90);
}

function dismissReason() {
  reasonTarget = null;
  closeModal(reasonModal);
}

// withText=false 就是不填直接收录
function submitReason(withText) {
  const t = reasonTarget;
  if (!t) return;
  reasonTarget = null;
  const reason = withText ? $("#rqTa").value.trim() : "";
  closeModal(reasonModal);
  addToMistakes(t.btn, t.r, reason);
}

function addToMistakes(btn, r, reason) {
  btn.disabled = true;
  btn.textContent = "加入中…";
  var steps = (r.steps || []).map(function (s, i) { return (i + 1) + ". " + s; }).join("；");
  var payload = {
    subject: r.subject || "未分类",
    topic: r.topic || "综合",
    question: r.question || "",
    answer: r.answer || "",
    approach: r.approach || "",
    steps_summary: steps,
    key_points: r.key_points || [],
    reason: reason || "",
    report_path: (r.saved_files && r.saved_files[0]) || "",
    strategy: STRATEGY_NAME[r.strategy] || "",
    image: imageData ? { mime: imageData.mime, b64: imageData.data.split(",")[1] } : null,
  };
  fetch("/api/mistakes/add", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  })
    .then(function (res) { return res.json(); })
    .then(function (d) {
      btn.textContent = "已加入 ✓";
      btn.dataset.mid = d.id;
      setTimeout(function () { btn.textContent = "加入错题本"; }, 1800);
    })
    .catch(function () {
      btn.textContent = "加入失败";
      setTimeout(function () { btn.textContent = "加入错题本"; }, 1800);
    });
}

$("#rqSave").onclick = function () { submitReason(true); };
$("#rqSkip").onclick = function () { submitReason(false); };
$("#rqClose").onclick = dismissReason;
reasonModal.addEventListener("click", function (e) {
  if (e.target === reasonModal) dismissReason();      // 点遮罩关闭
});
$("#rqTa").addEventListener("keydown", function (e) {
  if ((e.ctrlKey || e.metaKey) && e.key === "Enter") { e.preventDefault(); submitReason(true); }
});
document.addEventListener("keydown", function (e) {
  if (e.key !== "Escape") return;
  if (!lbBox.classList.contains("hidden")) { closeLightbox(); return; }
  if (cfmResolve) { settleConfirm(false); return; }
  if (!reasonModal.classList.contains("hidden")) dismissReason();
});

// 错题本：学科 → 知识点 → 画廊 → 详情
let bookData = null;
let bookPath = { subject: null, topic: null, id: null };
let bookNote = "";   // 下次渲染完要弹的提示
// 从错题本带过来重解的上下文
let solveFocus = null;

// 底部轻提示
let toastTimer = null;
function toast(msg) {
  const el = $("#toast");
  if (!el) return;
  el.textContent = msg;
  el.classList.add("show");
  clearTimeout(toastTimer);
  toastTimer = setTimeout(function () { el.classList.remove("show"); }, 2800);
}

const FOLDER_SVG = '<svg class="folder-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"><path d="M22 19a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h5l2 3h9a2 2 0 0 1 2 2z"/></svg>';

// —— 页面切换：页眉常驻不动，内容区纯渐变（只动透明度，没有位移弹跳）——
const PAGES = {
  home: document.querySelector("main"),
  textbook: $("#textView"),
  book: $("#bookView"),
  set: $("#setView"),
};
let curPage = "home";

function setNav(name) {
  document.querySelectorAll(".hnav .nv").forEach((b) => {
    b.classList.toggle("active", b.dataset.page === name);
  });
}

function gotoPage(name, prep) {
  if (!PAGES[name] || name === curPage) return;
  const next = PAGES[name], cur = PAGES[curPage];
  const enter = function () {
    if (curPage === "textbook" && window.ThinkFlowKB) window.ThinkFlowKB.onHide();
    cur.classList.add("hidden");
    next.classList.remove("hidden");
    next.classList.remove("page-fade");
    void next.offsetWidth;              // 重启动画
    next.classList.add("page-fade");
    curPage = name;
    setNav(name);
    window.scrollTo(0, 0);
    // 课本页要把 PDF 画到真实尺寸，必须等容器可见后再渲染
    if (name === "textbook" && window.ThinkFlowKB) window.ThinkFlowKB.onShow();
    if (window.ThinkFlowKP) window.ThinkFlowKP.hide();   // 切页时收起残留的知识点卡片
  };
  if (prep) return Promise.resolve(prep()).catch(() => {}).then(enter);
  enter();
  return Promise.resolve();
}

document.querySelectorAll(".hnav .nv").forEach((btn) => {
  btn.addEventListener("click", () => {
    const p = btn.dataset.page;
    if (p === "textbook") {
      gotoPage("textbook", function () {
        return window.ThinkFlowKB ? window.ThinkFlowKB.init() : null;
      });
    } else if (p === "book") {
      gotoPage("book", function () {
        bookPath = { subject: null, topic: null, id: null };  // 每次进入都从头浏览
        return refreshBook();
      });
    } else if (p === "set") {
      gotoPage("set", loadSettings);
    } else {
      gotoPage("home");
    }
  });
});

/* ---------------- 报告里的知识点 → 课本 ----------------
 * 报告中的知识点只带名字，跳转前要先把它对上课本条目（kp.js 已做好匹配），
 * 这里负责切页 + 等课本就绪 + 定位，避免在隐藏容器里渲染出错误尺寸。 */
function openKnowledge(id, secPage) {
  if (!window.ThinkFlowKB) return;
  const run = function () {
    return id ? window.ThinkFlowKB.openPoint(id) : window.ThinkFlowKB.openPage(secPage);
  };
  if (curPage === "textbook") { run(); return; }
  const chain = gotoPage("textbook", function () {
    return window.ThinkFlowKB.init();
  });
  Promise.resolve(chain).then(run).catch(function () {});
}
window.ThinkFlowKPJump = openKnowledge;

/* 报告渲染完成后，把知识点名字接回课本：悬停出卡片、点击跳位置 */
function decorateKnowledge(scope, hero) {
  if (!window.ThinkFlowKP) return;
  try {
    if (scope) {
      ThinkFlowKP.wrapPointLine(scope);     // 「考查知识点：A、B、C」逐个拆开
      ThinkFlowKP.markCardTitles(scope);    // 「知识卡片 · xxx」标题也做成入口
      ThinkFlowKP.decorate(scope);
    }
    if (hero) ThinkFlowKP.decorate(hero);
  } catch (e) { /* 挂件失败不影响报告本身 */ }
}

function refreshBook() {
  return fetch("/api/mistakes")
    .then(function(r){ return r.json(); })
    .then(function(d){
      bookData = d.groups || [];
      renderBook();
    })
    .catch(function(e){
      $("#bookContent").textContent = "加载失败：" + e.message;
    });
}

// 分组是现算的：题删光了，入口也没了，路径还指着会卡在空目录里出不来。
// 所以渲染前先把路径收敛到还存在的层级，顺便返回要弹的提示。
function pruneBookPath() {
  var groups = bookData || [];
  if (!bookPath.subject) return null;

  var subj = bookPath.subject;
  var g = groups.filter(function (x) { return x.subject === subj; })[0];
  if (!g) {                                   // 整个学科都空了 → 回首页
    bookPath = { subject: null, topic: null, id: null };
    return "「" + subj + "」已经没有错题了，已返回错题本首页";
  }
  if (!bookPath.topic) return null;

  var topic = bookPath.topic;
  var t = g.topics.filter(function (x) {
    return x.topic === topic && x.items.length;
  })[0];
  if (!t) {                                   // 知识点空了 → 退出到学科分类
    bookPath.topic = null;
    bookPath.id = null;
    return "「" + topic + "」已经没有错题了，已返回分类列表";
  }
  if (bookPath.id && !t.items.some(function (x) { return x.id === bookPath.id; })) {
    bookPath.id = null;                       // 详情页那道题被删了 → 回到题目列表
  }
  return null;
}

function renderBook() {
  var crumb = $("#bookCrumb");
  var box = $("#bookContent");
  var note = pruneBookPath() || bookNote;
  bookNote = "";
  var path = bookPath;
  if (note) toast(note);

  if (!path.subject) {
    var total = (bookData || []).reduce(function(n, g){ return n + g.topics.reduce(function(m, t){ return m + t.items.length; }, 0); }, 0);
    crumb.innerHTML = "<b>错题本</b> <span class='sep'>·</span> <span class='book-total'>共 " + total + " 题</span>";
    renderFolders(box, bookData);
  } else if (!path.topic) {
    crumb.innerHTML = '<span class="crumb-link" data-go="root">错题本</span>' +
                      ' <span class="sep">/</span> <b>' + esc(path.subject) + '</b>';
    var g = bookData.find(function(x){ return x.subject === path.subject; }) || { topics: [] };
    renderTopicFolders(box, g.topics, path.subject);
  } else if (path.id) {
    var g = bookData.find(function(x){ return x.subject === path.subject; }) || { topics: [] };
    var t = g.topics.filter(function(x){ return x.topic === path.topic; })[0] || { items: [] };
    var item = t.items.filter(function(x){ return x.id === path.id; })[0] || null;
    var shortQ = item ? formatStem(item.question).split("\n")[0] : "错题详情";
    crumb.innerHTML = '<span class="crumb-link" data-go="root">错题本</span> <span class="sep">/</span> ' +
                      '<span class="crumb-link" data-go="subject">' + esc(path.subject) + '</span>' +
                      ' <span class="sep">/</span> ' +
                      '<span class="crumb-link" data-go="topic">' + esc(path.topic) + '</span>' +
                      ' <span class="sep">/</span> <b class="crumb-q">' + esc(trunc(shortQ, 22)) + '</b>';
    renderMistakeDetail(box, path.id);
  } else {
    crumb.innerHTML = '<span class="crumb-link" data-go="root">错题本</span> <span class="sep">/</span> ' +
                      '<span class="crumb-link" data-go="subject">' + esc(path.subject) + '</span>' +
                      ' <span class="sep">/</span> <b>' + esc(path.topic) + '</b>';
    var g = bookData.find(function(x){ return x.subject === path.subject; }) || { topics: [] };
    var t = g.topics.filter(function(x){ return x.topic === path.topic; })[0] || { items: [] };
    renderGallery(box, t.items);
  }
  crumb.querySelectorAll(".crumb-link").forEach(function(link) {
    link.onclick = function() {
      var go = link.dataset.go;
      if (go === "root") { bookPath = { subject: null, topic: null, id: null }; }
      else if (go === "subject") { bookPath.topic = null; bookPath.id = null; }
      else { bookPath.id = null; }
      renderBook();
    };
  });
}

function renderFolders(box, subjects) {
  box.innerHTML = "";
  if (!subjects.length) {
    box.innerHTML = '<div class="book-empty">错题本还是空的——求解完成后点「加入错题本」即可收录。</div>';
    return;
  }
  var grid = document.createElement("div");
  grid.className = "folder-grid";
  subjects.forEach(function(g, i) {
    var count = g.topics.reduce(function(n, t){ return n + t.items.length; }, 0);
    var card = document.createElement("div");
    card.className = "folder-card";
    card.style.setProperty("--i", Math.min(i, 12));
    card.innerHTML = FOLDER_SVG +
      '<div><div class="folder-name">' + esc(g.subject) + '</div>' +
      '<div class="folder-count">' + count + ' 题</div></div>';
    card.onclick = function(){ bookPath.subject = g.subject; renderBook(); };
    grid.appendChild(card);
  });
  box.appendChild(grid);
}

function renderTopicFolders(box, topics, subject) {
  box.innerHTML = "";
  var grid = document.createElement("div");
  grid.className = "folder-grid";
  topics.forEach(function(t, i) {
    var card = document.createElement("div");
    card.className = "folder-card";
    card.style.setProperty("--i", Math.min(i, 12));
    card.innerHTML = FOLDER_SVG +
      '<div><div class="folder-name">' + esc(t.topic) + '</div>' +
      '<div class="folder-count">' + t.items.length + ' 题</div></div>';
    card.onclick = function(){ bookPath.topic = t.topic; renderBook(); };
    grid.appendChild(card);
  });
  box.appendChild(grid);
}

function renderGallery(box, items) {
  box.innerHTML = "";
  if (!items.length) {                     // 分类还在但没题了
    box.innerHTML = '<div class="book-empty">这个分类下暂时没有错题了。' +
                    '<button class="backbtn">← 返回分类列表</button></div>';
    box.querySelector(".backbtn").onclick = function () {
      bookPath.topic = null;
      renderBook();
    };
    return;
  }
  var grid = document.createElement("div");
  grid.className = "card-grid";
  items.forEach(function(it, i) {
    var card = document.createElement("div");
    card.className = "mcard";
    card.style.setProperty("--i", Math.min(i, 12));
    var h = "";
    if (it.image_url) h += '<img class="mc-img" src="' + it.image_url + '" alt="题目图片">';
    h += '<div class="mc-q">' + esc(formatStem(it.question)) + '</div>';
    h += '<div class="mc-a">' + esc(it.answer || "（暂无参考答案）") + '</div>';
    if (it.reason) h += '<div class="mc-r"><i>错因</i>' + esc(it.reason) + '</div>';
    h += '<div class="mc-meta"><span>' + esc(it.time) + '</span>' +
         '<button class="mi-del" data-id="' + it.id + '">删除</button></div>';
    card.innerHTML = h;
    card.onclick = function(){ bookPath.id = it.id; renderBook(); };
    var del = card.querySelector(".mi-del");
    del.onclick = function(ev) {
      ev.stopPropagation();
      askConfirm({
        title: "删除这道错题",
        text: "「" + (it.question || "").slice(0, 40).replace(/\n/g, " ") +
              (String(it.question || "").length > 40 ? "…" : "") + "」\n删除后不可恢复。",
        okText: "删除",
        danger: true,
      }).then(function (yes) {
        if (!yes) return;
        del.disabled = true;
        del.textContent = "删除中";
        fetch("/api/mistakes/delete", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ id: it.id }),
        })
          .then(function () {
            card.classList.add("removing");   // 先退场再刷新
            bookNote = "已删除这道错题";
            setTimeout(refreshBook, 190);
          })
          .catch(function () {
            del.disabled = false;
            del.textContent = "删除";
            toast("删除失败，请稍后再试");
          });
      });
    };
    grid.appendChild(card);
  });
  box.appendChild(grid);
}

// 错题详情：整页视图，要点卡 + 完整报告
function renderMistakeDetail(box, id) {
  box.innerHTML = '<div class="book-empty"><span class="dot"></span> 正在打开错题…</div>';
  fetch("/api/mistake-report?id=" + id)
    .then(function (r) { return r.json(); })
    .then(function (d) {
      if (d.error) { box.innerHTML = '<div class="book-empty">' + esc(d.error) + '</div>'; return; }
      box.innerHTML = "";
      var wrap = document.createElement("div");
      wrap.className = "mdetail view-in";

      var top = document.createElement("div");
      top.className = "mdetail-top";
      var bk = document.createElement("button");
      bk.className = "backbtn";
      bk.innerHTML = "← 返回题目列表";
      bk.onclick = function () { bookPath.id = null; renderBook(); };
      var meta = document.createElement("span");
      meta.className = "mdetail-meta";
      meta.textContent = [d.subject, d.topic, d.time].filter(Boolean).join(" · ");
      top.append(bk, meta);
      wrap.appendChild(top);

      // 要点卡
      var hero = document.createElement("div");
      hero.className = "mhero";
      var addCard = function (cls, label, node) {
        var c = document.createElement("div");
        c.className = "hcard " + cls;
        c.style.setProperty("--hi", hero.children.length);
        var k = document.createElement("div");
        k.className = "hcard-k";
        k.textContent = label;
        var v = document.createElement("div");
        v.className = "hcard-v";
        v.appendChild(node);
        c.append(k, v);
        hero.appendChild(c);
        return c;
      };

      var qBox = document.createElement("div");
      if (d.image_url) {
        var im = document.createElement("img");
        im.className = "hcard-img";
        im.src = d.image_url;
        im.alt = "题目图片";
        qBox.appendChild(im);
      }
      var qp = document.createElement("div");
      qp.className = "stem";
      qp.textContent = formatStem(d.question) || "（无题面记录）";
      qBox.appendChild(qp);
      addCard("is-q", "题目", qBox);

      // 答案 + 知识点并排：没有知识点时答案独占整行
      var hasPoints = (d.key_points || []).length > 0;
      if (d.answer) {
        var ap = document.createElement("div");
        ap.className = "hcard-ans";
        ap.textContent = d.answer;
        addCard("is-a" + (hasPoints ? "" : " full"), "答案", ap);
      }
      if (hasPoints) {
        var chips = document.createElement("div");
        chips.className = "hcard-chips";
        d.key_points.forEach(function (p) {
          var s = document.createElement("span");
          s.textContent = p;
          chips.appendChild(s);
        });
        addCard("is-k", "知识点", chips);
      }

      var stepList = (d.steps_summary || "").split(/[；;]\s*(?=\d+[.、]\s*)/).filter(Boolean);
      var sNode = null;
      if (d.approach || stepList.length) {
        var sBox = document.createElement("div");
        if (d.approach) {
          var pp = document.createElement("p");
          pp.className = "hcard-app";
          pp.textContent = d.approach;
          sBox.appendChild(pp);
        }
        if (stepList.length) {
          var ol = document.createElement("ol");
          ol.className = "hcard-steps";
          stepList.forEach(function (s) {
            var li = document.createElement("li");
            li.textContent = s.replace(/^\d+[.、]\s*/, "");
            ol.appendChild(li);
          });
          sBox.appendChild(ol);
        }
        sNode = sBox;
      } else if (d.html) {
        // 老数据没解析字段，从报告里摘讲解那章
        sNode = extractSection(d.html, "解题讲解");
      }
      if (sNode) addCard("is-s", "解析", sNode);

      // 错因可以现场改，保存后同步到列表
      var rBox = document.createElement("div");
      rBox.className = "hcard-reason";
      var paintReason = function (text) {
        rBox.innerHTML = "";
        if (text) {
          var t = document.createElement("div");
          t.className = "hcard-reason-text";
          t.textContent = text;
          rBox.appendChild(t);
        } else {
          var em = document.createElement("div");
          em.className = "hcard-reason-empty";
          em.textContent = "还没有记录错因。记下来，下次求解时智能体会针对这一点讲。";
          rBox.appendChild(em);
        }
        var ed = document.createElement("button");
        ed.className = "mini-btn";
        ed.textContent = text ? "修改" : "填写错因";
        ed.onclick = function () {
          rBox.innerHTML = "";
          var ta = document.createElement("textarea");
          ta.className = "reason-ta";
          ta.rows = 2;
          ta.value = text || "";
          ta.placeholder = "例如：没看清「不正确的是」；摩擦力方向和相对运动方向搞反了；移项漏负号";
          var row = document.createElement("div");
          row.className = "reason-row";
          var cancel = document.createElement("button");
          cancel.className = "quiet2";
          cancel.textContent = "取消";
          var save = document.createElement("button");
          save.className = "go";
          save.textContent = "保存错因";
          row.append(cancel, save);
          rBox.append(ta, row);
          ta.focus();
          cancel.onclick = function () { paintReason(text); };
          save.onclick = function () {
            var v = ta.value.trim();
            save.disabled = true;
            save.textContent = "保存中…";
            fetch("/api/mistakes/reason", {
              method: "POST",
              headers: { "Content-Type": "application/json" },
              body: JSON.stringify({ id: d.id, reason: v }),
            })
              .then(function (r) { return r.json(); })
              .then(function (res) {
                if (!res.ok) { save.textContent = "保存失败"; return; }
                d.reason = v;
                syncBookItem(d.id, { reason: v });
                paintReason(v);
              })
              .catch(function () { save.textContent = "保存失败"; });
          };
        };
        rBox.appendChild(ed);
      };
      paintReason(d.reason || "");
      addCard("is-r", "错因", rBox);

      wrap.appendChild(hero);

      var acts = document.createElement("div");
      acts.className = "mdetail-actions";
      var retry = document.createElement("button");
      retry.className = "go";
      retry.textContent = d.reason ? "带着这个错因重新求解" : "重新求解这道题";
      retry.onclick = function () { retryMistake(d); };
      var del = document.createElement("button");
      del.className = "quiet2";
      del.textContent = "删除这道错题";
      del.onclick = function () {
        askConfirm({
          title: "删除这道错题",
          text: "删除后不可恢复，确定删除吗？",
          okText: "删除",
          danger: true,
        }).then(function (yes) {
          if (!yes) return;
          fetch("/api/mistakes/delete", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ id: d.id }),
          }).then(function () {
            bookPath.id = null;
            bookNote = "已删除这道错题";
            refreshBook();
          });
        });
      };
      acts.append(retry, del);
      wrap.appendChild(acts);

      if (d.html) {
        var rep = document.createElement("div");
        rep.className = "mdetail-report";
        var rt = document.createElement("div");
        rt.className = "mdetail-rep-t";
        rt.textContent = "完整解题报告";
        var body = document.createElement("div");
        body.className = "report-body";
        body.innerHTML = d.html;
        groupSections(body);
        decorateSections(body, {});
        rep.append(rt, body);
        wrap.appendChild(rep);
      }

      // 底部再放个返回，省得往上滚
      var foot = document.createElement("div");
      foot.className = "mdetail-foot";
      var fbk = document.createElement("button");
      fbk.className = "backbtn";
      fbk.textContent = "← 返回题目列表";
      fbk.onclick = function () { bookPath.id = null; renderBook(); };
      foot.appendChild(fbk);
      wrap.appendChild(foot);

      box.appendChild(wrap);
      renderMath(wrap);
    })
    .catch(function (e) {
      box.innerHTML = '<div class="book-empty">加载失败：' + esc(e.message) + '</div>';
    });
}

// 从报告 HTML 里摘标题含 keyword 的章节
function extractSection(html, keyword) {
  var tmp = document.createElement("div");
  tmp.innerHTML = html || "";
  var heads = tmp.querySelectorAll("h2, h3");
  for (var i = 0; i < heads.length; i++) {
    if (heads[i].textContent.indexOf(keyword) < 0) continue;
    var frag = document.createDocumentFragment();
    var n = heads[i].nextElementSibling;
    while (n && !/^H[23]$/.test(n.tagName)) {
      frag.appendChild(n.cloneNode(true));
      n = n.nextElementSibling;
    }
    if (frag.childNodes.length) return frag;
  }
  return null;
}

// 本地同步字段，免得刷新列表把当前视图丢了
function syncBookItem(id, patch) {
  (bookData || []).forEach(function (g) {
    g.topics.forEach(function (t) {
      t.items.forEach(function (it) {
        if (it.id === id) Object.keys(patch).forEach(function (k) { it[k] = patch[k]; });
      });
    });
  });
}

function showFocusBar() {
  var bar = $("#focusBar");
  if (!solveFocus) {
    bar.classList.add("hidden");
    bar.innerHTML = "";
    return;
  }
  var reason = (solveFocus.reason || "").trim();
  bar.className = "focusbar" + (reason ? "" : " weak");
  bar.innerHTML =
    '<span class="fb-tag">' + (reason ? "错因" : "错题") + '</span>' +
    '<span class="fb-txt">' + esc(reason || "这道错题没有记录错因，本次只带题目重解") + '</span>' +
    '<button class="fb-x" title="不再参考这道错题">&times;</button>';
  bar.querySelector(".fb-x").onclick = function () {
    solveFocus = null;
    showFocusBar();
  };
}

function retryMistake(d) {
  solveFocus = {
    id: d.id,
    question: d.question || "",
    reason: d.reason || "",
    subject: d.subject || "",
    topic: d.topic || "",
  };
  var ta = $("#question");
  ta.value = formatStem(d.question) || "";
  showFocusBar();
  gotoPage("home");
  // 等视图切回来（元素可见）再撑高，否则 scrollHeight 量不到
  setTimeout(function () {
    ta.dispatchEvent(new Event("input", { bubbles: true }));
    ta.focus();
  }, 380);
}

$("#bookClose").onclick = () => gotoPage("home");   // 导航栏之外顺手的一个返回入口
// 导出错题本：按当前浏览范围（全部 / 学科 / 知识点）打包成 PDF 或 Word
$("#bookExportPdf").onclick = function () { exportBook(this, "pdf"); };
$("#bookExportDocx").onclick = function () { exportBook(this, "docx"); };

// 按 ## 章节把正文切成卡片；顺带记下每个章节的原始 HTML（增量对比用）
function groupSections(root) {
  const nodes = Array.from(root.children);
  if (!nodes.length) return;
  const frag = document.createDocumentFragment();
  let box = null, rawParts = [];
  nodes.forEach((el) => {
    if (el.tagName === "H3") {          // md 的 ## 渲染后是 h3
      if (box) box._raw = rawParts.join("");
      box = document.createElement("section");
      box.className = "sec";
      rawParts = [];
      frag.appendChild(box);
      box.appendChild(el);
      rawParts.push(el.outerHTML);
    } else if (box) {
      box.appendChild(el);
      rawParts.push(el.outerHTML);
    } else {
      frag.appendChild(el);             // 第一个章节之前：报告标题等
    }
  });
  if (box) box._raw = rawParts.join("");
  root.appendChild(frag);
}

// —— 报告章节：可折叠卡片，并与流程图节点联动 ——
const SEC_KEY = [
  ["考点与知识", "knowledge"], ["错因回顾", "review"], ["错题本回顾", "review"],
  ["解题讲解", "solve"], ["最终答案", "answer"],
  ["变式练习", "variants"], ["变式参考答案", "answers2"],
];
// 流程图节点 → 报告章节，点节点直接翻过去
const NODE_SEC = {
  preprocess: "knowledge", understand: "knowledge", knowledge: "knowledge",
  mistake_review: "review", route: "solve",
  solve_direct: "solve", solve_stepwise: "solve", solve_tool: "solve",
  verify: "solve", review: "solve", repair: "solve",
  generalize: "variants", report: null,
};
// 收尾后的默认折叠：讲解/答案展开，变式收起，报告一眼能读完
const DEFAULT_OPEN = { knowledge: true, review: true, solve: true,
                       answer: true, variants: false, answers2: false };

function decorateSection(sec, forceOpen) {
  if (sec.dataset.dec) return;
  const h = sec.querySelector(":scope > h3");
  if (!h) return;
  sec.dataset.dec = "1";
  const title = h.textContent.trim();
  let key = "";
  SEC_KEY.forEach(function (pair) {
    if (!key && title.indexOf(pair[0]) >= 0) key = pair[1];
  });
  if (key) sec.dataset.k = key;
  const rest = Array.from(sec.children).filter((c) => c !== h);
  const head = document.createElement("div");
  head.className = "sec-head";
  head.appendChild(h);
  const chev = document.createElement("i");
  chev.className = "chev";
  chev.setAttribute("aria-hidden", "true");
  head.appendChild(chev);
  const body = document.createElement("div");
  body.className = "sec-body";
  const inner = document.createElement("div");
  inner.className = "sec-inner";
  rest.forEach((c) => inner.appendChild(c));
  body.appendChild(inner);
  sec.append(head, body);
  const open = forceOpen ? true : (key ? DEFAULT_OPEN[key] !== false : true);
  sec.classList.toggle("open", open);
  head.addEventListener("click", () => sec.classList.toggle("open"));
  renderMath(sec);
  if (window.ThinkFlowPlot) ThinkFlowPlot.render(sec, { interactive: true });
}

function decorateSections(root, opts) {
  (opts = opts || {});
  root.querySelectorAll("section.sec").forEach((sec) => {
    decorateSection(sec, !!opts.forceOpen);
  });
}

// 点击流程图节点：报告翻到对应章节、展开并闪一下定位
function revealReportSection(nodeId) {
  const key = NODE_SEC[nodeId];
  const report = $("#report");
  if (!key) {
    report.scrollIntoView({ behavior: "smooth", block: "start" });
    return;
  }
  const sec = report.querySelector('.sec[data-k="' + key + '"]');
  if (!sec) {
    report.scrollIntoView({ behavior: "smooth", block: "start" });
    return;
  }
  sec.classList.add("open");
  sec.scrollIntoView({ behavior: "smooth", block: "start" });
  sec.classList.remove("flash-sec");
  void sec.offsetWidth;
  sec.classList.add("flash-sec");
}

// 从课本/PDF 里复制来的题目常是裸上下标（_{91}^{233}Pa），没有 \(...\) 定界符，
// KaTeX 不会认，屏幕上就露出生 TeX。这里给这些片段补上定界符与空基座
// （{}_{91}^{233}\mathrm{Pa}），按核素符号正常排版。
const BARE_MATH = /(?:[_^](?:\{[^{}]{1,12}\}|[0-9A-Za-z+\-])){1,2}[A-Za-z]{0,3}/g;

function fixBareMath(text) {
  const s = String(text == null ? "" : text);
  if (s.indexOf("_") < 0 && s.indexOf("^") < 0) return s;
  // 已经有公式段的位置原样留着，只处理公式段以外的裸 TeX；否则会套娃
  return s.split(/(\\\([\s\S]*?\\\)|\\\[[\s\S]*?\\\])/).map((part, i) => {
    if (i % 2) return part;
    return part.replace(BARE_MATH, (m) => {
      if (!/[0-9]/.test(m)) return m;          // 没有数字的多半不是核素/上下标
      const head = m.match(/^((?:[_^](?:\{[^{}]{1,12}\}|[0-9A-Za-z+\-])){1,2})/)[1];
      const tail = m.slice(head.length);
      return "\\(" + "{}" + head + (tail ? "\\mathrm{" + tail + "}" : "") + "\\)";
    });
  }).join("");
}

// 正文是服务端渲染的 HTML，题目原文常带裸上下标；KaTeX 只认 \(...\) 定界符，
// 所以在渲染公式前扫一遍文本节点，给裸 TeX 补上定界符（不碰已渲染的公式/胶囊）。
function wrapBareMathNodes(root) {
  if (!root || !document.createTreeWalker) return;
  const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT, null);
  const jobs = [];
  while (walker.nextNode()) {
    const node = walker.currentNode;
    const text = node.nodeValue;
    if (!text || (text.indexOf("_") < 0 && text.indexOf("^") < 0)) continue;
    const host = node.parentElement;
    if (host && host.closest && host.closest(".katex, .kp-name, .kp-tip, code, pre")) continue;
    const fixed = fixBareMath(text);
    if (fixed !== text) jobs.push([node, fixed]);
  }
  jobs.forEach(([node, text]) => { node.nodeValue = text; });
}

// 要点卡：把题目/答案/讲解/知识点拎出来
function buildHero(r) {
  const q = fixBareMath((r.question || "").trim());
  const a = fixBareMath((r.answer || "").trim());
  const steps = (r.steps || []).filter(Boolean).map(fixBareMath);
  const points = (r.key_points || []).filter(Boolean);
  if (!q && !a && !steps.length && !points.length) return null;

  const wrap = document.createElement("section");
  wrap.className = "hero";
  let idx = 0;

  const card = (cls, label, content) => {
    const c = document.createElement("div");
    c.className = "hero-card " + cls;
    c.style.setProperty("--hi", idx++);
    const k = document.createElement("div");
    k.className = "hero-k";
    k.textContent = label;
    const v = document.createElement("div");
    v.className = "hero-v";
    if (typeof content === "string") v.textContent = content;
    else v.appendChild(content);
    c.append(k, v);
    return c;
  };

  if (q) wrap.appendChild(card("is-q", "题目", q));
  if (a) wrap.appendChild(card("is-a", "最终答案", a));
  if (steps.length || r.approach) {
    const box = document.createElement("div");
    if (r.approach) {
      const p = document.createElement("p");
      p.className = "hero-approach";
      p.textContent = fixBareMath(r.approach);
      box.appendChild(p);
    }
    if (steps.length) {
      const ol = document.createElement("ol");
      ol.className = "hero-steps";
      steps.forEach((s) => {
        const li = document.createElement("li");
        li.textContent = s;
        ol.appendChild(li);
      });
      box.appendChild(ol);
    }
    wrap.appendChild(card("is-s", "解题讲解", box));
  }
  if (points.length) {
    const box = document.createElement("div");
    box.className = "hero-chips";
    points.forEach((p) => {
      const s = document.createElement("span");
      // 胶囊里用纯文本 + 上下标排版（fmtName），不塞 KaTeX DOM，免得撑破胶囊
      s.innerHTML = (window.ThinkFlowKP && ThinkFlowKP.fmtName)
        ? ThinkFlowKP.fmtName(p) : esc(p);
      if (window.ThinkFlowKP) {
        s.className = "kp-name";
        ThinkFlowKP.mark(s, p);
      }
      box.appendChild(s);
    });
    wrap.appendChild(card("is-k", "知识点", box));
  }
  return wrap;
}

// 报告头：标题/副标题随题目变化；动作按钮集中在这一行
function buildReportHead(r) {
  const head = document.createElement("div");
  head.className = "rp-head blk-in";
  const subject = r.subject || "";
  const topic = (r.topic || "").trim();
  const q = (r.question || "").replace(/\s+/g, " ").trim();
  const title = q.length <= 22 ? q : (topic || "求解报告");
  const subBits = [
    topic && q.length <= 22 ? topic : "",
    STRATEGY_NAME[r.strategy] || r.strategy || "",
    r.repair_count ? "修复 " + r.repair_count + " 次" : "",
    ((r.total_ms || 0) / 1000).toFixed(1) + " s",
  ].filter(Boolean);
  head.innerHTML =
    '<div class="rp-kicker">' + esc(subject ? subject + " · 学习报告" : "学习报告") + "</div>" +
    '<h2 class="rp-title">' + esc(title) + "</h2>" +
    (subBits.length ? '<p class="rp-sub">' + subBits.map(esc).join(" · ") + "</p>" : "");

  const acts = document.createElement("div");
  acts.className = "rp-acts";
  const mkBtn = function (act, text, title) {
    const b = document.createElement("button");
    b.className = "copy";
    b.dataset.act = act;
    b.textContent = text;
    if (title) b.title = title;
    return b;
  };
  acts.append(
    mkBtn("mistake", "加入错题本", "收录到错题本，下次针对错因重点讲"),
    mkBtn("copy", "复制报告"),
    mkBtn("pdf", "导出PDF"),
    mkBtn("docx", "导出Word", "导出为 .docx：公式为 Word 原生公式，坐标图嵌入文档"),
    mkBtn("toggle", "全部展开"));
  head.appendChild(acts);
  return head;
}

function downloadB64(b64, filename, mime) {
  const bin = atob(b64);
  const bytes = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i);
  const a = document.createElement("a");
  a.href = URL.createObjectURL(new Blob([bytes], { type: mime }));
  a.download = filename;
  a.click();
  URL.revokeObjectURL(a.href);
}

// 导出错题本：后端按「学科 → 知识点」范围整理成 Markdown，
// PDF 走无头浏览器打印，Word 走手写 OOXML（公式均为原生格式）
function exportBook(btn, kind) {
  var label = kind === "pdf" ? "PDF" : "Word";
  var mime = kind === "pdf" ? "application/pdf"
    : "application/vnd.openxmlformats-officedocument.wordprocessingml.document";
  var withAnswers = $("#bookAnswers") ? $("#bookAnswers").checked : true;
  var old = btn.textContent;
  btn.disabled = true;
  btn.textContent = "生成" + label + "…";
  fetch("/api/mistakes/export", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      format: kind,
      subject: bookPath.subject || "",
      topic: bookPath.topic || "",
      answers: withAnswers,
    }),
  })
    .then(function (res) { return res.json(); })
    .then(function (d) {
      if (!d.b64) throw new Error(d.error || "导出失败");
      downloadB64(d.b64, d.filename || ("错题本." + kind), d.mime || mime);
      toast("已导出 " + d.count + " 题（" + d.scope +
            (withAnswers ? "" : " · 练习版") + "）");
      btn.textContent = "已下载";
      setTimeout(function () { btn.textContent = old; btn.disabled = false; }, 1200);
    })
    .catch(function (e) {
      btn.textContent = "导出失败";
      toast("导出失败：" + e.message);
      setTimeout(function () { btn.textContent = old; btn.disabled = false; }, 1800);
    });
}

// 导出报告：PDF 走无头浏览器渲染；Word 由服务端直接拼 OOXML
function exportReport(btn, r, kind) {
  const api = kind === "pdf" ? "/api/export-pdf" : "/api/export-docx";
  const label = kind === "pdf" ? "PDF" : "Word";
  const mime = kind === "pdf" ? "application/pdf"
    : "application/vnd.openxmlformats-officedocument.wordprocessingml.document";
  btn.disabled = true;
  btn.textContent = "生成" + label + "…";
  fetch(api, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ md: r.report_md || "", subject: r.subject || "", topic: r.topic || "" }),
  })
    .then((res) => res.json())
    .then((d) => {
      if (d.error) throw new Error(d.error);
      downloadB64(d.b64, d.filename || "启思学习报告." + kind, mime);
      btn.textContent = "已下载";
      setTimeout(() => { btn.textContent = "导出" + label; }, 1500);
    })
    .catch((e) => {
      btn.textContent = "导出失败";
      setDetail(label + "导出失败：" + e.message);
      setTimeout(() => { btn.textContent = "导出" + label; }, 1500);
    })
    .finally(() => { btn.disabled = false; });
}

function showResult(r) {
  // 不是题目：流程短路，不生成报告
  if (r.rejected) { showRejected(r); return; }
  // 结束后回到适应视图
  setViewNow(fitViewValues());
  userAdjusted = false;
  setDetail(
    `完成：策略 <b>${esc(STRATEGY_NAME[r.strategy] || r.strategy || "-")}</b> · ` +
    `审查 <b>${esc(VERDICT_NAME[r.verdict] || r.verdict || "-")}</b>` +
    (r.repair_count ? ` · 修复 ${r.repair_count} 次` : "") +
    ` · 总耗时 ${fmtDur(r.total_ms)}`);

  const report = $("#report");
  report.innerHTML = "";
  report.dataset.blocks = "0";
  report._raw = [];

  report.appendChild(buildReportHead(r));

  const body = document.createElement("div");
  body.className = "report-body blk-in";
  body.innerHTML = r.report_html || "";
  groupSections(body);
  decorateSections(body, {});     // 收尾用默认折叠：讲解/答案展开，变式收起
  wrapBareMathNodes(body);        // 题目原文里的裸上下标 → 补定界符
  renderMath(body);
  report.appendChild(body);

  // 要点卡（题目/答案/讲解/知识点）放正文前，关键信息一眼拿到
  const hero = buildHero(r);
  if (hero) {
    report.insertBefore(hero, body);
    renderMath(hero);
  }
  decorateKnowledge(body, hero);

  // 报告头动作
  report.querySelectorAll(".rp-acts .copy").forEach((btn) => {
    const act = btn.dataset.act;
    if (act === "mistake") {
      btn.onclick = () => askReason(btn, r);
    } else if (act === "copy") {
      btn.onclick = () => {
        navigator.clipboard.writeText(r.report_md || "").then(() => {
          btn.textContent = "已复制";
          setTimeout(() => (btn.textContent = "复制报告"), 1500);
        });
      };
    } else if (act === "pdf" || act === "docx") {
      btn.onclick = () => exportReport(btn, r, act);
    } else if (act === "toggle") {
      const secs = Array.from(report.querySelectorAll(".sec"));
      const refresh = () => {
        btn.textContent = secs.some((s) => !s.classList.contains("open"))
          ? "全部展开" : "全部折叠";
      };
      refresh();                       // 按钮文字=点击后会做的事
      btn.onclick = () => {
        if (!secs.length) return;
        const anyClosed = secs.some((s) => !s.classList.contains("open"));
        secs.forEach((s) => s.classList.toggle("open", anyClosed));
        refresh();
      };
    }
  });

  report.dataset.blocks = String(report.children.length);
  if ((r.error_notes || []).length) {
    const warn = document.createElement("div");
    warn.className = "runstatus blk-in";
    warn.style.color = "var(--bad)";
    warn.textContent = "运行异常：" + r.error_notes.join("；");
    report.prepend(warn);
  }
}

function fail(msg) {
  busy = false;
  setBusy(false);
  setDetail("出错了");
  const report = $("#report");
  report.dataset.blocks = "0";
  report.innerHTML = `<div class="welcome"><h1>出错了</h1><p>${esc(msg)}</p></div>`;
}

// 不是题目：直接结束，提示重新输入
function showRejected(r) {
  const q = (r.question || "").slice(0, 24);
  const why = r.reject_reason || "没看出来这是一道题";
  setDetail("未执行：输入不是一道题目");
  resetGraph(r.question || "");
  $("#graph").classList.remove("executing");
  setDetail("未执行：输入不是一道题目");

  const report = $("#report");
  report.dataset.blocks = "0";
  report._raw = [];
  report.innerHTML = "";
  const card = document.createElement("div");
  card.className = "reject-card blk-in";
  card.innerHTML =
    '<div class="rj-ic">?</div>' +
    '<b>这看起来不是一道题目</b>' +
    '<p>' + (q ? '你输入的是「' + esc(q) + '」，' : "") + esc(why) + '，' +
      '所以我没有往下跑，也没有生成报告。</p>' +
    '<div class="rj-tip">把题目文字贴进来，或者上传一张题目照片，我就能开始了。' +
      '<span>例如：已知函数 f(x) = x² - 4x + 3，求它在区间 [0, 3] 上的最大值和最小值。</span></div>';
  report.appendChild(card);
  const back = document.createElement("button");
  back.className = "quiet2 rj-back";
  back.textContent = "重新输入";
  back.onclick = function () {
    const ta = $("#question");
    ta.focus();
    ta.select();
  };
  report.appendChild(back);
}

function resetForRun() {
  lastSeq = 0;
  seqNo = 0;
  $("#traceCount").textContent = "";
  $("#trace").innerHTML = '<div class="trace-empty">等待运行…</div>';
  $("#traceWrap").open = true;  // 运行时展开轨迹，结束后保留可回看
  const report = $("#report");
  report.dataset.blocks = "0";
  report._raw = [];
  report.innerHTML =
    '<div class="runstatus" style="padding:26px 6px"><span class="dot"></span>工作流执行中…</div>';
}
function setBusy(disabled) {
  const btn = $("#runBtn");
  btn.disabled = disabled;
  btn.classList.toggle("loading", disabled);
  btn.textContent = disabled ? "求解中" : "开始求解";
}
function esc(s) {
  return String(s).replace(/[&<>"']/g,
    (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}

$("#runBtn").onclick = () => run(false);
ta.addEventListener("keydown", (ev) => {
  if ((ev.ctrlKey || ev.metaKey) && ev.key === "Enter") run(false);
});
init();
