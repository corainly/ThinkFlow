/* 启思 ThinkFlow · 报告配图渲染器
   报告里的 ```plot JSON``` 由后端转成 .plotbox[data-plot]，
   这里画成 SVG 坐标图：网格、坐标轴、曲线、关键点。
   interactive=true 时指针悬停会吸附最近的数据点，
   在光标一侧浮出该点坐标——把图当数轴用。 */
(function (global) {
  "use strict";

  // —— 表达式编译：白名单校验后 new Function，只放行算术 ——
  // 记号替换法：先把函数名/常量换成占位符再插隐式乘号，互不打架。
  var FNS = [
    ["log10", "Math.log10"], ["sqrt", "Math.sqrt"],
    ["sin", "Math.sin"], ["cos", "Math.cos"], ["tan", "Math.tan"],
    ["abs", "Math.abs"], ["exp", "Math.exp"],
    ["log", "Math.log"], ["ln", "Math.log"], ["pi", "Math.PI"]
  ];

  function compile(expr) {
    var s = String(expr || "").replace(/\s+/g, "");
    if (!s || s.length > 90 || !/^[0-9a-zA-Z+\-*/^().,]+$/.test(s)) return null;
    // 函数与常量 → 占位记号（␁A␁），字母占位符不吃隐式乘法
    FNS.forEach(function (pair, idx) {
      var re = new RegExp("\\b" + pair[0] + "\\b", "g");
      s = s.replace(re, "\u0001" + String.fromCharCode(65 + idx) + "\u0001");
    });
    // 隐式乘法：3x 2( x( )( )( 3sin → 3*…
    s = s.replace(/([0-9x\u0001])(?=[0-9x(\u0001])/g, "$1*")
         .replace(/\)(?=[0-9x(\u0001])/g, ")*");
    s = s.replace(/\^/g, "**");
    // 还原占位符
    s = s.replace(/\u0001([A-J])\u0001/g, function (m, ch) {
      return FNS[ch.charCodeAt(0) - 65][1];
    });
    // 语法白名单：数字、x、算符括号、Math.* 调用，别的进不来
    if (!/^(?:Math\.(?:sin|cos|tan|sqrt|abs|exp|log|log10|PI)|[0-9x+\-*/()., ])+$/.test(s)) return null;
    var depth = 0;
    for (var i = 0; i < s.length; i++) {
      if (s[i] === "(") depth++;
      else if (s[i] === ")") { depth--; if (depth < 0) return null; }
    }
    if (depth !== 0) return null;
    try {
      var f = new Function("x", "return (" + s + ");");
      if (typeof f(1) !== "number") return null;
      return f;
    } catch (e) { return null; }
  }

  function sample(f, x0, x1, n) {
    var pts = [];
    for (var i = 0; i <= n; i++) {
      var x = x0 + (x1 - x0) * i / n;
      var y = f(x);
      if (isFinite(y) && Math.abs(y) < 1e7) pts.push([x, y]);
      else pts.push(null);
    }
    return pts;
  }

  function fmtNum(v) {
    if (Math.abs(v) >= 1000) return v.toFixed(0);
    var s = v.toFixed(2).replace(/\.?0+$/, "");
    return s === "-0" ? "0" : s;
  }

  function niceStep(span) {
    var raw = span / 6;
    var mag = Math.pow(10, Math.floor(Math.log10(Math.abs(raw) || 1)));
    var norm = raw / mag;
    var mult = norm >= 5 ? 10 : norm >= 2 ? 5 : norm >= 1 ? 2 : 1;
    return mult * mag;
  }

  function svgEl(tag, attrs) {
    var el = document.createElementNS("http://www.w3.org/2000/svg", tag);
    for (var k in attrs) el.setAttribute(k, attrs[k]);
    return el;
  }

  function themeVar(name, fallback) {
    var v = getComputedStyle(document.body).getPropertyValue(name);
    v = v && v.trim();
    return v || fallback;
  }

  function buildChart(box, spec, interactive) {
    var W = 560, H = 330;
    var M = { l: 52, r: 18, t: 30, b: 42 };
    var dom = spec.domain;
    var xmin, xmax;
    if (dom && dom.length === 2 && isFinite(+dom[0]) && isFinite(+dom[1]) && +dom[0] < +dom[1]) {
      xmin = +dom[0]; xmax = +dom[1];
    } else { xmin = -5; xmax = 5; }

    var colors = ["--accent", "--amber", "--ok", "--ink2"];
    var curves = [];
    (spec.curves || []).forEach(function (c, ci) {
      if (c.expr) {
        var f = compile(c.expr);
        if (f) curves.push({ pts: sample(f, xmin, xmax, 300), f: f,
                             label: c.label || "", dashed: !!c.dashed, ci: ci });
      } else if (c.points && c.points.length >= 2) {
        var pts = c.points.map(function (p) { return [+p[0], +p[1]]; })
          .filter(function (p) { return isFinite(p[0]) && isFinite(p[1]); });
        if (pts.length >= 2) curves.push({ pts: pts, label: c.label || "", dashed: !!c.dashed, ci: ci });
      }
    });
    var kps = (spec.points || []).map(function (p) {
      return { x: +p.x, y: +p.y, label: p.label || "" };
    }).filter(function (p) { return isFinite(p.x) && isFinite(p.y); });

    if (!curves.length && !kps.length) { box.innerHTML = ""; return; }

    // y 范围：所有曲线与关键点都得装得下
    var ymin = Infinity, ymax = -Infinity;
    function see(y) { if (isFinite(y)) { if (y < ymin) ymin = y; if (y > ymax) ymax = y; } }
    curves.forEach(function (c) { c.pts.forEach(function (p) { if (p) see(p[1]); }); });
    kps.forEach(function (p) { see(p.y); });
    if (!isFinite(ymin)) { ymin = -1; ymax = 1; }
    if (ymax - ymin < 1e-9) { ymax += 1; ymin -= 1; }
    var padY = (ymax - ymin) * 0.1;
    ymin -= padY; ymax += padY;

    var sx = function (x) { return M.l + (x - xmin) / (xmax - xmin) * (W - M.l - M.r); };
    var sy = function (y) { return H - M.b - (y - ymin) / (ymax - ymin) * (H - M.t - M.b); };
    var ix = function (px) { return xmin + (px - M.l) / (W - M.l - M.r) * (xmax - xmin); };

    var ink = themeVar("--ink", "#1a1d21"), ink2 = themeVar("--ink2", "#7a8087");
    var ink3 = themeVar("--ink3", "#9aa1ab"), line = themeVar("--line", "#e7e9ee");
    var card = themeVar("--card", "#ffffff");
    var palette = colors.map(function (c) { return themeVar(c, "#3b6cf6"); });

    box.innerHTML = "";
    if (spec.title) {
      var t = document.createElement("div");
      t.className = "plot-title";
      t.textContent = spec.title;
      box.appendChild(t);
    }

    var svg = svgEl("svg", { viewBox: "0 0 " + W + " " + H,
                             class: "plot-svg", "aria-label": spec.title || "坐标图" });
    box.appendChild(svg);

    // 网格与刻度
    var xStep = niceStep(xmax - xmin), yStep = niceStep(ymax - ymin);
    function ticks(from, to, step) {
      var out = [], eps = step / 1e6;
      var start = Math.ceil((from - eps) / step) * step;
      for (var v = start; v <= to + eps; v += step) out.push(+v.toFixed(10));
      return out;
    }
    ticks(xmin, xmax, xStep).forEach(function (x) {
      svg.appendChild(svgEl("line", { x1: sx(x), y1: M.t, x2: sx(x), y2: H - M.b,
        stroke: line, "stroke-width": 1, opacity: Math.abs(x) < 1e-9 ? 0 : .55 }));
      if (Math.abs(x) > 1e-9) {
        var tx = svgEl("text", { x: sx(x), y: H - M.b + 17, "text-anchor": "middle" });
        tx.textContent = fmtNum(x); tx.setAttribute("class", "pt");
        svg.appendChild(tx);
      }
    });
    ticks(ymin, ymax, yStep).forEach(function (y) {
      svg.appendChild(svgEl("line", { x1: M.l, y1: sy(y), x2: W - M.r, y2: sy(y),
        stroke: line, "stroke-width": 1, opacity: Math.abs(y) < 1e-9 ? 0 : .55 }));
      if (Math.abs(y) > 1e-9) {
        var ty = svgEl("text", { x: M.l - 8, y: sy(y) + 4, "text-anchor": "end" });
        ty.textContent = fmtNum(y); ty.setAttribute("class", "pt");
        svg.appendChild(ty);
      }
    });

    // 坐标轴（0 在范围内就画在 0，否则贴边）
    var axY = (ymin <= 0 && ymax >= 0) ? sy(0) : H - M.b;
    var axX = (xmin <= 0 && xmax >= 0) ? sx(0) : M.l;
    svg.appendChild(svgEl("line", { x1: M.l - 4, y1: axY, x2: W - M.r + 6, y2: axY,
      stroke: ink3, "stroke-width": 1.4 }));
    svg.appendChild(svgEl("line", { x1: axX, y1: H - M.b + 4, x2: axX, y2: M.t - 6,
      stroke: ink3, "stroke-width": 1.4 }));
    // 轴箭头
    svg.appendChild(svgEl("path", { d: "M" + (W - M.r + 6) + "," + axY + " l-7,-3.5 l0,7 z", fill: ink3 }));
    svg.appendChild(svgEl("path", { d: "M" + axX + "," + (M.t - 6) + " l-3.5,7 l7,0 z", fill: ink3 }));
    // 轴标签 + 原点
    var lx = svgEl("text", { x: W - M.r + 4, y: axY - 8, "text-anchor": "end" });
    lx.textContent = spec.xLabel || "x"; lx.setAttribute("class", "pt");
    svg.appendChild(lx);
    var ly = svgEl("text", { x: axX + 8, y: M.t - 8 });
    ly.textContent = spec.yLabel || "y"; ly.setAttribute("class", "pt");
    svg.appendChild(ly);
    if ((ymin <= 0 && ymax >= 0) && (xmin <= 0 && xmax >= 0)) {
      var o = svgEl("text", { x: axX - 8, y: axY + 14, "text-anchor": "end" });
      o.textContent = "O"; o.setAttribute("class", "pt");
      svg.appendChild(o);
    }

    // 曲线
    curves.forEach(function (c) {
      var d = "", pen = false;
      c.pts.forEach(function (p) {
        if (!p) { pen = false; return; }
        var X = sx(p[0]), Y = sy(p[1]);
        d += (pen ? "L" : "M") + X.toFixed(1) + "," + Y.toFixed(1);
        pen = true;
      });
      if (d) svg.appendChild(svgEl("path", { d: d, fill: "none",
        stroke: palette[c.ci % palette.length], "stroke-width": 2,
        "stroke-linejoin": "round", "stroke-linecap": "round",
        "stroke-dasharray": c.dashed ? "7 5" : "" }));
    });

    // 图例（多于一条有名字的曲线才需要）
    var legends = curves.filter(function (c) { return c.label; });
    if (legends.length > 1) {
      legends.forEach(function (c, i) {
        var y = M.t + 4 + i * 18, x = W - M.r - 8;
        var w = Math.min(170, 10 + c.label.length * 12);
        svg.appendChild(svgEl("rect", { x: x - w, y: y - 11, width: w, height: 16,
          rx: 4, fill: card, opacity: .82 }));
        svg.appendChild(svgEl("line", { x1: x - w + 8, y1: y - 3, x2: x - w + 26, y2: y - 3,
          stroke: palette[c.ci % palette.length], "stroke-width": 2.2 }));
        var lg = svgEl("text", { x: x - w + 32, y: y + 1 });
        lg.textContent = c.label; lg.setAttribute("class", "pt");
        svg.appendChild(lg);
      });
    }

    // 关键点
    var kgroup = svgEl("g", {});
    kps.forEach(function (p) {
      var X = sx(p.x), Y = sy(p.y);
      if (X < M.l - 6 || X > W - M.r + 6) return;
      kgroup.appendChild(svgEl("circle", { cx: X, cy: Y, r: 4.5,
        fill: palette[0], stroke: card, "stroke-width": 2 }));
      if (p.label) {
        var anchor = X > W - M.r - 110 ? "end" : "start";
        var tx = svgEl("text", { x: X + (anchor === "end" ? -8 : 8), y: Y - 9,
          "text-anchor": anchor });
        tx.textContent = p.label; tx.setAttribute("class", "pt kp");
        kgroup.appendChild(tx);
      }
      // 命中区域放宽一点，好点上去
      kgroup.appendChild(svgEl("circle", { cx: X, cy: Y, r: 11,
        fill: "transparent", "data-kp": "1", "data-x": fmtNum(p.x),
        "data-y": fmtNum(p.y), "data-label": p.label || "" }));
    });
    svg.appendChild(kgroup);

    if (spec.caption) {
      var cap = document.createElement("div");
      cap.className = "plot-cap";
      cap.textContent = spec.caption;
      box.appendChild(cap);
    }

    // —— 动态演示：沿第一条曲线播放动点，读数跟着走 ——
    // 只认 spec.anim=true；导出 Word/PDF 时是静态图，这里是网页版专属。
    if (spec.anim && curves.length && typeof setInterval === "function") {
      var c0 = curves[0];
      var tracer = svgEl("g", { opacity: "0", style: "pointer-events:none" });
      var dot = svgEl("circle", { r: 5.5, fill: palette[0], stroke: card, "stroke-width": 2 });
      tracer.appendChild(dot);
      svg.appendChild(tracer);

      var bar = document.createElement("div");
      bar.className = "plot-animbar";
      var play = document.createElement("button");
      play.type = "button";
      play.className = "plot-play";
      play.textContent = "▶ 动态演示";
      var read = document.createElement("span");
      read.className = "plot-read";
      bar.appendChild(play);
      bar.appendChild(read);
      box.appendChild(bar);

      var timer = 0;
      play.addEventListener("click", function () {
        if (timer) { clearInterval(timer); timer = 0; play.textContent = "▶ 动态演示"; return; }
        var raw = c0.pts.filter(Boolean);
        if (raw.length < 2) return;
        // 折线示意图常常只有两三个顶点，直接按顶点播会「闪一下就没了」：
        // 先按段插值成细路径，再压到 ~240 帧，任何图播放节奏都一致。
        var walk = raw;
        if (raw.length < 60) {
          walk = [];
          var per = Math.max(2, Math.round(180 / (raw.length - 1)));
          for (var k = 0; k + 1 < raw.length; k++) {
            var a = raw[k], b = raw[k + 1];
            for (var j = 0; j < per; j++) {
              var u = j / per;
              walk.push([a[0] + (b[0] - a[0]) * u, a[1] + (b[1] - a[1]) * u]);
            }
          }
          walk.push(raw[raw.length - 1]);
        }
        var step = Math.max(1, Math.ceil(walk.length / 240));
        var frames = [];
        for (var q = 0; q < walk.length; q += step) frames.push(walk[q]);
        frames.push(walk[walk.length - 1]);

        var i = 0;
        play.textContent = "■ 停止";
        tracer.setAttribute("opacity", "1");
        timer = setInterval(function () {
          if (i >= frames.length) {
            clearInterval(timer); timer = 0;
            tracer.setAttribute("opacity", "0");
            play.textContent = "▶ 动态演示";
            return;
          }
          var p = frames[i++];
          dot.setAttribute("cx", sx(p[0]).toFixed(1));
          dot.setAttribute("cy", sy(p[1]).toFixed(1));
          read.textContent = (spec.xLabel || "x") + " = " + fmtNum(p[0]) +
            "　" + (spec.yLabel || "y") + " = " + fmtNum(p[1]);
        }, 30);
      });
    }

    // —— 悬停交互：十字线 + 最近点吸附 + 光标侧坐标气泡 ——
    if (!interactive) return;
    var cross = svgEl("g", { style: "pointer-events:none", opacity: "0" });
    var vline = svgEl("line", { y1: M.t, y2: H - M.b, stroke: ink3,
      "stroke-width": 1, "stroke-dasharray": "3 4" });
    var hline = svgEl("line", { x1: M.l, x2: W - M.r, stroke: ink3,
      "stroke-width": 1, "stroke-dasharray": "3 4" });
    var dot = svgEl("circle", { r: 5.5, fill: palette[0], stroke: card, "stroke-width": 2 });
    cross.appendChild(vline); cross.appendChild(hline); cross.appendChild(dot);
    svg.appendChild(cross);

    var tip = document.createElement("div");
    tip.className = "plot-tip";
    box.appendChild(tip);
    var tipTimer = null;
    var snap = null;        // 当前吸附住的关键点（滞回用）
    var tipSide = "right";  // 气泡当前在光标的哪一侧（滞回用）

    var overlay = svgEl("rect", { x: M.l, y: M.t, width: W - M.l - M.r,
      height: H - M.t - M.b, fill: "transparent", style: "cursor:crosshair" });
    svg.appendChild(overlay);

    function placeTip(clientX, clientY, html) {
      tip.innerHTML = html;
      var br = box.getBoundingClientRect();
      var top = clientY - br.top - 14;
      var rightLeft = clientX - br.left + 16;                   // 放右侧的 x
      var leftLeft = clientX - br.left - tip.offsetWidth - 16;  // 放左侧的 x
      var over = rightLeft + tip.offsetWidth - (br.width - 6);  // 右侧溢出量
      // 翻侧滞回：右侧溢出才翻左；翻回右侧要留 14px 富余，
      // 防止内容宽度变化时气泡在光标两侧来回跳（闪烁主因之一）
      if (tipSide === "right" && over > 0) tipSide = "left";
      else if (tipSide === "left" && over < -14) tipSide = "right";
      if (top < 4) top = 4;
      tip.style.left = (tipSide === "left" ? leftLeft : rightLeft) + "px";
      tip.style.top = top + "px";
    }

    overlay.addEventListener("pointermove", function (ev) {
      var r = svg.getBoundingClientRect();
      var px = (ev.clientX - r.left) * (W / r.width);
      var py = (ev.clientY - r.top) * (H / r.height);
      if (px < M.l || px > W - M.r || py < M.t || py > H - M.b) return hide();

      // 1) 关键点吸附：进入半径 13px；一旦吸住，离开要超出 22px才放
      //    （滞回：在边界附近抖动时提示内容不会来回切换闪烁）
      var s2 = (W / r.width) * (W / r.width);
      var enterD = 13 * 13 * s2, keepD = 22 * 22 * s2;
      var best = null, bestD = Infinity;
      kps.forEach(function (p) {
        var X = sx(p.x), Y = sy(p.y);
        var d = (X - px) * (X - px) + (Y - py) * (Y - py);
        var limit = p === snap ? keepD : enterD;
        if (d < limit && d < bestD) {
          bestD = d;
          best = { X: X, Y: Y, x: p.x, y: p.y, label: p.label, ref: p };
        }
      });
      // 2) 没碰上关键点就沿曲线取当前 x 的函数值
      if (!best && curves.length) {
        var x = ix(px), y = null, ci = 0;
        for (var k = 0; k < curves.length; k++) {
          var c = curves[k];
          if (c.f) { var v = c.f(x); if (isFinite(v)) { y = v; ci = k; break; } }
          else if (x >= c.pts[0][0] && x <= c.pts[c.pts.length - 1][0]) {
            // 折线：找最近采样点
            for (var j = 0; j < c.pts.length; j++) {
              if (Math.abs(c.pts[j][0] - x) < (xmax - xmin) / 240) { y = c.pts[j][1]; ci = k; break; }
            }
            if (y != null) break;
          }
        }
        if (y != null) best = { X: sx(x), Y: sy(y), x: x, y: y, label: curves[ci].label || "" };
      }
      if (!best) return hide();
      snap = best.ref || null;

      cross.setAttribute("opacity", "1");
      vline.setAttribute("x1", best.X); vline.setAttribute("x2", best.X);
      hline.setAttribute("y1", best.Y); hline.setAttribute("y2", best.Y);
      dot.setAttribute("cx", best.X); dot.setAttribute("cy", best.Y);
      dot.setAttribute("fill", palette[0]);
      placeTip(ev.clientX, ev.clientY,
        (best.label ? "<i>" + best.label + "</i>" : "") +
        "<b>(" + fmtNum(best.x) + ", " + fmtNum(best.y) + ")</b>");
      tip.classList.add("show");
      clearTimeout(tipTimer);
    });

    function hide() {
      // 延迟 160ms 再真正隐藏：指针掠过数据间隙/出界时，
      // 提示不会一闪一闪地消失又冒出来
      clearTimeout(tipTimer);
      tipTimer = setTimeout(function () {
        cross.setAttribute("opacity", "0");
        tip.classList.remove("show");
        snap = null;          // 释放吸附，下次按 13px 进入半径
        tipSide = "right";
      }, 160);
    }
    overlay.addEventListener("pointerleave", hide);
  }

  function render(root, opts) {
    opts = opts || {};
    var boxes = root.querySelectorAll(".plotbox[data-plot]");
    Array.prototype.forEach.call(boxes, function (box) {
      if (box.dataset.done) return;   // 幂等：同一元素只画一次
      box.dataset.done = "1";
      var spec = null;
      try { spec = JSON.parse(box.dataset.plot); } catch (e) { return; }
      try { buildChart(box, spec, opts.interactive !== false); }
      catch (e) { box.innerHTML = ""; }   // 画废了就撤，别挡报告
    });
  }

  global.ThinkFlowPlot = { render: render, compile: compile };
})(window);
