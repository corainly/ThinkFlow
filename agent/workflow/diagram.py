# -*- coding: utf-8 -*-
"""流程图渲染器：把工作流图画成 SVG。

theme="light"/"dark" 是静态配色（导出文档用）；"css" 把颜色写成 CSS 变量
引用（--wf-*），网页上切亮暗主题时 SVG 即时跟着变，不用重绘。
节点只画「卡片 + 类型色条 + 名称 + 一行状态」，长文本由前端放在图下面。"""
import math

NODE_W, NODE_H = 200, 56
BANNER_H = 58  # 顶部题目横幅占位高度

# 静态主题（用于导出独立SVG文档）
THEMES = {
    "light": {
        "bg": "#ffffff", "ink2": "#565d66", "accent": "#3b6cf6", "dots": "#e0e5ee",
        "node": {"llm": ("#f5f8ff", "#c9d7fb", "#1f2429", "#3b6cf6"),
                 "decision": ("#fffbeb", "#f2ddab", "#7c2d12", "#f59e0b"),
                 "tool": ("#f3faf6", "#c8e6d4", "#14532d", "#16a34a"),
                 "meta": ("#f7f8fa", "#e3e6ec", "#565d66", "#94a3b8")},
        "edge": "#b6bfce", "edge_label": "#565d66", "title": "#1f2429",
        "status": "#8b93a3", "banner": ("#f7f8fa", "#e7e9ee"),
        "pill": ("#ffffff", "#d9dee7"),
    },
    "dark": {
        "bg": "#14181d", "ink2": "#8ea0bd", "accent": "#6d8dff", "dots": "#232a33",
        "node": {"llm": ("#1a2438", "#2f3d5c", "#dbeafe", "#5b8cf7"),
                 "decision": ("#2a1f0e", "#57431f", "#fde68a", "#f59e0b"),
                 "tool": ("#12261a", "#274a34", "#bbf7d0", "#34d399"),
                 "meta": ("#1a2028", "#2f3742", "#a3aab4", "#64748b")},
        "edge": "#4a5464", "edge_label": "#a3aab4", "title": "#e8eaee",
        "status": "#8b95a3", "banner": ("#1a2028", "#2f3742"),
        "pill": ("#1c2129", "#2f3742"),
    },
}

# CSS变量主题（Web端用，跟随页面亮/暗色切换）
CSS_THEME = {
    "bg": "var(--wf-bg)", "ink2": "var(--wf-ink2)", "accent": "var(--accent)",
    "dots": "var(--wf-dot)",
    "node": {"llm": ("var(--wf-tint-llm)", "var(--wf-card-line)", "var(--wf-ink)", "#3b6cf6"),
             "decision": ("var(--wf-tint-decision)", "var(--wf-card-line)", "var(--wf-ink)", "#f59e0b"),
             "tool": ("var(--wf-tint-tool)", "var(--wf-card-line)", "var(--wf-ink)", "#16a34a"),
             "meta": ("var(--wf-banner)", "var(--wf-banner-line)", "var(--wf-ink2)", "#c9cdd4")},
    "edge": "var(--wf-edge)", "edge_label": "var(--wf-ink2)",
    "title": "var(--wf-ink)", "status": "var(--wf-status)",
    "banner": ("var(--wf-banner)", "var(--wf-banner-line)"),
    "pill": ("var(--wf-card)", "var(--wf-banner-line)"),
}


def _esc(s: str) -> str:
    return (s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;"))


def _rounded_path(pts, r=9):
    """把轴对齐折线转为带圆角的SVG路径（Q曲线过渡拐角）。"""
    if len(pts) == 2:
        (x1, y1), (x2, y2) = pts
        return f"M {x1:.0f} {y1:.0f} L {x2:.0f} {y2:.0f}"
    d = [f"M {pts[0][0]:.0f} {pts[0][1]:.0f}"]
    for i in range(1, len(pts) - 1):
        x0, y0 = pts[i - 1]
        x1, y1 = pts[i]
        x2, y2 = pts[i + 1]
        l1 = math.hypot(x1 - x0, y1 - y0) or 1
        l2 = math.hypot(x2 - x1, y2 - y1) or 1
        ux1, uy1 = (x1 - x0) / l1, (y1 - y0) / l1
        ux2, uy2 = (x2 - x1) / l2, (y2 - y1) / l2
        rr = min(r, l1 / 2, l2 / 2)
        d.append(f"L {x1 - ux1 * rr:.0f} {y1 - uy1 * rr:.0f} "
                 f"Q {x1:.0f} {y1:.0f} {x1 + ux2 * rr:.0f} {y1 + uy2 * rr:.0f}")
    d.append(f"L {pts[-1][0]:.0f} {pts[-1][1]:.0f}")
    return " ".join(d)


def _vline_blocked(x, y1, y2, all_nodes, exclude, off=0):
    """检查竖直线段 (x, y1→y2) 是否会穿过其他节点矩形（坐标含off偏移）。"""
    for n in all_nodes:
        if n.node_id in exclude:
            continue
        nx, ny = n.pos[0], n.pos[1] + off
        if nx < x < nx + NODE_W and ny < y2 and ny + NODE_H > y1:
            return True
    return False


def _route_edge(src, dst, all_nodes, pair_offset, fan_in=False, off=0,
                slot_x=None):
    """计算一条边的折线顶点与类型（坐标 = 节点位置 + off）。

    返回 (points, kind, side_off)，kind: straight / curve / elbow / side / bypass。
    汇合场景（fan_in）走正交母线：先垂直下行到目标上方，再横向对齐落点汇入；
    slot_x 是这条边在目标顶边分到的落点，三支箭头不会叠在同一个点上。
    """
    sx, sy = src.pos[0], src.pos[1] + off
    dx, dy = dst.pos[0], dst.pos[1] + off
    s_cx, s_cy = sx + NODE_W / 2, sy + NODE_H / 2
    d_cx, d_cy = dx + NODE_W / 2, dy + NODE_H / 2
    s_bot, d_top = sy + NODE_H, dy

    same_row = abs(sy - dy) < 4
    # 同排互连（审查⇄修复环回对）：左右侧边水平连接，往返错开±8px
    if same_row:
        off = pair_offset
        y = s_cy + off
        if dx < sx:
            return [(sx, y), (dx + NODE_W, y)], "side", off
        return [(sx + NODE_W, y), (dx, y)], "side", off

    # 同列且目标在下：竖直直线（若会穿过中间节点，改走右侧旁路）
    if s_cx == d_cx and d_top >= s_bot:
        if not _vline_blocked(s_cx, s_bot, d_top, all_nodes,
                              {src.node_id, dst.node_id}, off=off):
            return [(s_cx, s_bot), (d_cx, d_top)], "straight", 0
        bx = max(n.pos[0] + NODE_W for n in all_nodes) + 24
        return ([(sx + NODE_W, s_cy), (bx, s_cy), (bx, d_cy), (dx + NODE_W, d_cy)],
                "bypass", 0)

    # 目标在下：汇合场景走正交母线（清晰分离），扇出场景走平滑贝塞尔曲线
    if d_top >= s_bot:
        if fan_in:
            tx = d_cx if slot_x is None else max(dx + 34, min(dx + NODE_W - 34, slot_x))
            bus = max(s_bot + 12, d_top - 22)   # 母线：目标上方，给箭头留出落线长度
            if abs(s_cx - tx) < 1:
                return [(s_cx, s_bot), (tx, d_top)], "straight", 0
            return [(s_cx, s_bot), (s_cx, bus), (tx, bus), (tx, d_top)], "elbow", 0
        k = max(24, min(72, (d_top - s_bot) * 0.75))
        return ([(s_cx, s_bot), (s_cx, s_bot + k), (d_cx, d_top - k), (d_cx, d_top)],
                "curve", 0)

    # 跨层兜底：右侧旁路，不穿过任何节点
    bx = max(n.pos[0] + NODE_W for n in all_nodes) + 24
    return ([(sx + NODE_W, s_cy), (bx, s_cy), (bx, d_cy), (dx + NODE_W, d_cy)],
            "bypass", 0)


def render_svg(workflow, theme="css", question=None) -> str:
    """把 Workflow 渲染为 SVG 字符串。question 非空时直接写入题目横幅。"""
    t = CSS_THEME if theme == "css" else THEMES.get(theme, THEMES["light"])
    nodes = workflow.node_list()
    if not nodes:
        return "<svg xmlns='http://www.w3.org/2000/svg'></svg>"

    off = BANNER_H
    pairs = {(e.src, e.dst) for edges in workflow.edges.values() for e in edges}
    # 入度：汇合目标（如"自动验算"有3条来源）走正交母线，避免扁平曲线误读
    in_deg = {}
    for edges in workflow.edges.values():
        for e in edges:
            if e.dst in workflow.nodes:
                in_deg[e.dst] = in_deg.get(e.dst, 0) + 1

    end_node = None
    for edges in workflow.edges.values():
        for e in edges:
            if e.dst == "__END__" and e.src in workflow.nodes:
                # 可能有多条指向结束的边（如"输入无效"短路直达结束），
                # 结束标记只从最下面那个节点引出，避免箭头从半空斜插过来
                if end_node is None or workflow.nodes[e.src].pos[1] > end_node.pos[1]:
                    end_node = workflow.nodes[e.src]

    # 汇合目标的落点分配：按来源从左到右，在目标顶边均匀取几个点。
    # 否则三条边都汇到顶边正中，会叠出一团箭头，显得很脏。
    slots = {}
    for dst_id, deg in in_deg.items():
        if deg <= 1 or dst_id not in workflow.nodes:
            continue
        srcs = [s for s, edges in workflow.edges.items()
                if s in workflow.nodes and any(e.dst == dst_id for e in edges)]
        srcs.sort(key=lambda s: workflow.nodes[s].pos[0])
        dn = workflow.nodes[dst_id]
        cx = dn.pos[0] + NODE_W / 2
        step = 46 if len(srcs) >= 3 else 40
        for i, s_id in enumerate(srcs):
            slots[(s_id, dst_id)] = cx + (i - (len(srcs) - 1) / 2) * step

    max_x = max(n.pos[0] for n in nodes) + NODE_W
    max_y = max(n.pos[1] for n in nodes) + NODE_H
    m = 30
    W = int(max_x + m)
    H = int(max_y + off + m)
    if end_node is not None:
        H = int(max(H, end_node.pos[1] + off + NODE_H + 44))
    arrow_id = f"arr_{theme}"
    arrow_active_id = f"arr_{theme}_a"
    shadow_id = f"nshadow_{theme}"

    parts = [
        f"<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 {W} {H}' "
        f"width='{W}' height='{H}' font-family='Microsoft YaHei, PingFang SC, sans-serif'>",
        f"<rect width='{W}' height='{H}' rx='12' style='fill:{t['bg']}'/>",
        # 点阵画布底纹（n8n / Dify 工作流编辑器的标志性外观）
        f"<defs>"
        f"<pattern id='dots_{theme}' width='22' height='22' patternUnits='userSpaceOnUse'>"
        f"<circle cx='2' cy='2' r='1.4' style='fill:{t['dots']}'/></pattern>"
        # 箭头：细长小三角 + 圆角接头。必须用 markerUnits='userSpaceOnUse'，
        # 否则默认按 stroke-width 缩放（stroke-width=2 时 8 单位会变成 16px 的胖三角），
        # 且激活状态描边加粗时箭头还会跟着变大。
        f"<marker id='{arrow_id}' viewBox='0 0 12 12' refX='10.2' refY='6' "
        f"markerWidth='9' markerHeight='9' markerUnits='userSpaceOnUse' "
        f"orient='auto-start-reverse'>"
        f"<path d='M 2.6 2.8 L 10.2 6 L 2.6 9.2 Z' style='fill:{t['edge']}' "
        f"stroke-linejoin='round' stroke-width='1.4' stroke='{t['edge']}'/></marker>"
        f"<marker id='{arrow_active_id}' viewBox='0 0 12 12' refX='10.2' refY='6' "
        f"markerWidth='9' markerHeight='9' markerUnits='userSpaceOnUse' "
        f"orient='auto-start-reverse'>"
        f"<path d='M 2.6 2.8 L 10.2 6 L 2.6 9.2 Z' style='fill:{t['accent']}' "
        f"stroke-linejoin='round' stroke-width='1.4' stroke='{t['accent']}'/></marker>"
        f"<filter id='{shadow_id}' x='-20%' y='-20%' width='140%' height='140%'>"
        f"<feDropShadow dx='0' dy='1' stdDeviation='1.6' flood-color='#0f172a' "
        f"flood-opacity='0.07'/></filter></defs>",
        # 点阵底纹覆盖层
        f"<rect width='{W}' height='{H}' rx='12' style='fill:url(#dots_{theme})'/>",
    ]

    # 题目横幅：前端把当前问题写进 tspan.q-text
    q_text = str(question or "").strip() or "（待输入）"
    disp = q_text if len(q_text) <= 56 else q_text[:56] + "…"
    parts.append(
        f"<g data-id='__question__'>"
        f"<rect x='24' y='12' width='{W - 48}' height='38' rx='10' "
        f"style='fill:{t['banner'][0]};stroke:{t['banner'][1]}' stroke-width='1.2'/>"
        f"<text x='40' y='36' font-size='13'>"
        f"<tspan style='fill:{t['edge_label']}' font-weight='bold'>题目　</tspan>"
        f"<tspan class='q-text' style='fill:{t['title']}'>{_esc(disp)}</tspan>"
        f"<title>{_esc(q_text)}</title></text></g>")

    # 边画在节点下层：连线 + 端点 + 标签
    edge_counter = 0
    ports = set()   # 同一坐标只画一个端口点（多条边共起点时不叠成黑块）
    for src_id, edges in workflow.edges.items():
        src = workflow.nodes.get(src_id)
        if src is None:
            continue
        for e in edges:
            if e.dst not in workflow.nodes:
                continue  # __END__ 的短线由结束标记绘制
            dst = workflow.nodes[e.dst]
            edge_counter += 1
            eid = f"e{edge_counter}_{e.src}_{e.dst}"

            reverse_exists = (e.dst, e.src) in pairs
            pair_offset = -8 if reverse_exists and e.src < e.dst else \
                (8 if reverse_exists else 0)

            pts, kind, side_off = _route_edge(src, dst, nodes, pair_offset,
                                              fan_in=in_deg.get(e.dst, 0) > 1,
                                              off=off,
                                              slot_x=slots.get((e.src, e.dst)))
            cls = "wf-edge bypass" if kind == "bypass" else "wf-edge"
            # 旁路（如「输入无效」直通报告）绕行距离长，线再粗就会像画布边框，
            # 这里收细一档 + 稀疏虚线，让它明显退到第二层。
            dash = " stroke-dasharray='6 6'" if kind == "bypass" else ""
            sw = "1.6" if kind == "bypass" else "2"
            op = "0.75" if kind == "bypass" else "0.95"
            if kind == "curve":   # 贝塞尔曲线：P0 + 3P1 + 3P2 + P3
                d = (f"M {pts[0][0]:.0f} {pts[0][1]:.0f} "
                     f"C {pts[1][0]:.0f} {pts[1][1]:.0f} "
                     f"{pts[2][0]:.0f} {pts[2][1]:.0f} "
                     f"{pts[3][0]:.0f} {pts[3][1]:.0f}")
            else:
                d = _rounded_path(pts, r=12)
            parts.append(
                f"<path id='{eid}' class='{cls}' data-src='{e.src}' data-dst='{e.dst}' "
                f"d='{d}' fill='none' style='stroke:{t['edge']}' "
                f"stroke-width='{sw}'{dash} marker-end='url(#{arrow_id})' opacity='{op}'/>")
            # 端口圆点：让连线的起点在视觉上"长"在节点上（同点只画一次）
            sxp, syp = pts[0]
            key = (round(sxp), round(syp))
            if kind != "bypass" and key not in ports:
                ports.add(key)
                parts.append(
                    f"<circle class='wf-port' cx='{sxp:.0f}' cy='{syp:.0f}' r='2.4' "
                    f"style='fill:{t['edge']}' opacity='0.9'/>")

            if not e.label:
                continue
            if kind == "straight":
                lx, ly, anchor = pts[0][0] + 12, (pts[0][1] + pts[1][1]) / 2, "start"
            elif kind == "elbow":
                lx, ly, anchor = (pts[1][0] + pts[2][0]) / 2, pts[1][1] - 2, "middle"
            elif kind == "curve":
                # 贴着目标节点的上方落款：与直连边的标签排成一行，
                # 不再压在曲线中段上（压在线上会把线"切"成两段）。
                lx, ly, anchor = pts[-1][0] + 12, pts[-1][1] - 18, "start"
            elif kind == "side":
                lx = (pts[0][0] + pts[1][0]) / 2
                ly = pts[0][1] + (-4 if side_off < 0 else 22)
                anchor = "middle"
            else:
                lx, ly, anchor = pts[0][0] + 52, pts[0][1] - 12, "start"
            # 标签胶囊：带底色的圆角小标签，避免与连线交叠、提升"连接感"
            label = _esc(e.label)
            cjk = sum(1 for ch in e.label if ord(ch) > 0x2E80)
            pw = cjk * 11.5 + (len(e.label) - cjk) * 6.2 + 16
            if anchor == "start":
                rx0, ry0 = lx - 8, ly - 10
            else:
                rx0, ry0 = lx - pw / 2, ly - 10
            parts.append(
                f"<g class='wf-elabel-g' data-src='{e.src}' data-dst='{e.dst}'>"
                f"<rect class='wf-elabel-bg' x='{rx0:.0f}' y='{ry0:.0f}' width='{pw:.0f}' "
                f"height='20' rx='6' style='fill:{t['pill'][0]};stroke:{t['pill'][1]}' "
                f"stroke-width='1'/>"
                f"<text class='wf-elabel' data-src='{e.src}' data-dst='{e.dst}' "
                f"x='{lx:.0f}' y='{ly + 4:.0f}' text-anchor='{anchor}' "
                f"font-size='11' font-weight='500' style='fill:{t['edge_label']}'>{label}</text>"
                f"</g>")

    # 起止标记
    start_node = workflow.nodes.get(workflow.start)
    if start_node is not None:
        cx = start_node.pos[0] + NODE_W / 2
        cy = start_node.pos[1] + off - 24
        parts.append(
            f"<g data-id='__start__'>"
            f"<ellipse cx='{cx:.0f}' cy='{cy:.0f}' rx='34' ry='14' "
            f"style='fill:{t['banner'][0]};stroke:{t['banner'][1]}' stroke-width='1.4'/>"
            f"<text x='{cx:.0f}' y='{cy + 4:.0f}' text-anchor='middle' font-size='12' "
            f"style='fill:{t['ink2']}'>开始</text></g>")
        parts.append(
            f"<path class='wf-edge' data-src='__START__' data-dst='{start_node.node_id}' "
            f"d='M {cx:.0f} {cy + 14:.0f} L {cx:.0f} {start_node.pos[1] + off:.0f}' fill='none' "
            f"style='stroke:{t['edge']}' stroke-width='2' marker-end='url(#{arrow_id})' opacity='0.95'/>")
    if end_node is not None:
        cx = end_node.pos[0] + NODE_W / 2
        cy = end_node.pos[1] + off + NODE_H + 20
        parts.append(
            f"<path class='wf-edge' data-src='{end_node.node_id}' data-dst='__END__' "
            f"d='M {cx:.0f} {end_node.pos[1] + off + NODE_H:.0f} L {cx:.0f} {cy - 14:.0f}' fill='none' "
            f"style='stroke:{t['edge']}' stroke-width='2' marker-end='url(#{arrow_id})' opacity='0.95'/>")
        parts.append(
            f"<g data-id='__end__'>"
            f"<ellipse cx='{cx:.0f}' cy='{cy:.0f}' rx='34' ry='14' "
            f"style='fill:{t['banner'][0]};stroke:{t['banner'][1]}' stroke-width='1.4'/>"
            f"<text x='{cx:.0f}' y='{cy + 4:.0f}' text-anchor='middle' font-size='12' "
            f"style='fill:{t['ink2']}'>结束</text></g>")

    # 节点：卡片 + 色条 + 名称 + 状态行
    for n in nodes:
        fill, stroke, txt, bar = t["node"].get(n.ntype, t["node"]["meta"])
        x, y = n.pos[0], n.pos[1] + off
        star = "★ " if n.ntype == "decision" else ""
        parts.append(
            f"<g class='wf-node' data-id='{n.node_id}' data-ntype='{n.ntype}'>"
            f"<rect class='card' x='{x}' y='{y}' width='{NODE_W}' height='{NODE_H}' rx='12' "
            f"style='fill:{fill};stroke:{stroke}' stroke-width='1.4' filter='url(#{shadow_id})'/>"
            f"<rect class='bar' x='{x + 13}' y='{y + 12}' width='4.5' height='{NODE_H - 24}' "
            f"rx='2.2' style='fill:{bar}'/>"
            f"<text x='{x + 28 + (NODE_W - 28) / 2}' y='{y + 23}' text-anchor='middle' "
            f"font-size='14' font-weight='bold' style='fill:{txt}'>{star}{_esc(n.name)}</text>"
            f"<text class='wf-status' x='{x + 28 + (NODE_W - 28) / 2}' y='{y + 41}' "
            f"text-anchor='middle' font-size='11' style='fill:{t['status']}'>等待</text>"
            f"<title>{_esc(n.desc)}</title></g>")

    parts.append("</svg>")
    return "".join(parts)
