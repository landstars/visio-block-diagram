# -*- coding: utf-8 -*-
"""布局：列/行网格 + 文字驱动尺寸 + 分组包围盒 + 页面定尺。

策略（对应需求 1/2/6）：
  * 主方向 LR：列为阶段（左→右），行为通道（上→下）；TB 则相反。
  * 列位置由「列内最宽节点」决定，列间距自适应跨列连线标签宽度。
  * 行位置用全局通道中心线对齐，跨列同一通道的模块严格水平对齐。
  * 同列同通道冲突时自动向下顺排，绝不重叠。
  * 未指定 col/row 时：col 取拓扑最长路径层号，row 用重心法（barycenter）
    迭代 4 轮，减少连线交叉。
  * 节点尺寸由文字度量推出（不溢出），也允许 spec 显式指定 w/h。
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

from . import style as S
from .geom import Box
from .model import GroupSpec, NodeSpec, Spec
from .text import block_height_in, est_min_box, fit_text, text_width_in

# 默认样式令牌
DEFAULTS = {
    "node_w": 1.50,
    "node_h": 0.56,
    "node_w_min": 0.92,
    "node_w_max": 2.30,
    "gap_x": 0.50,
    "gap_y": 0.26,
    "margin_x": 0.40,
    "margin_top": 0.60,
    "margin_bottom": 0.44,
    "font_size": S.SIZE_NODE,
    "sub_size": S.SIZE_NODE_SUB,
    "edge_size": S.SIZE_EDGE,
    "group_pad": 0.14,
    "group_title_h": 0.22,
    "group_title_inside": True,
    "frame_pad": 0.16,
    "pad_x": 0.24,          # 节点文字左右合计留白
    "pad_y": 0.12,
    # 字号令牌（缩放时同步缩放；渲染统一从这里取）
    "group_size": S.SIZE_GROUP,
    # 等长等高：同列模块统一宽高（"col"）；"all" 全图统一；None 关闭
    "uniform_size": "col",
    "bus_gap": 0.22,        # 两个容器型分组之间"宽箭头"所在的缝宽（箭头居中，两端空腔等长）
}


@dataclass
class LayoutResult:
    page_w: float
    page_h: float
    nodes: dict[str, Box]
    groups: list[dict]          # {id,title,box,kind,dashed,depth}
    col_x: list[float]          # 每列左边 x
    col_w: list[float]
    row_y: list[float]          # 每行上边 y
    row_h: list[float]
    style: dict
    warnings: list[str] = field(default_factory=list)
    legend_rect: tuple | None = None
    frame: dict | None = None


def _merge_style(spec: Spec) -> dict:
    st = dict(DEFAULTS)
    st.update(spec.style or {})
    # 分组内边距至少要容得下"贴节点放置的连线标签"：标签画在节点外侧 0.07in 处、高约
    # lh+0.04，若 group_pad 比这个带子小，标签必然骑到分组框线上（soc_media/bms_board 等
    # 35 处标签压框的根因）。按 edge_size 推出下限，只抬不降。
    from .text import line_height_pt as _lh
    _band = 0.07 + _lh(float(st.get("edge_size", S.SIZE_EDGE))) / 72.0 + 0.04 + 0.02
    # 封顶 0.16：再大页宽膨胀、A4 可读性掉（fpga_transceiver 曾掉到 6.0pt）；残余的少数
    # 贴框标签由 _place_labels 的网格兜底收尾。
    st["group_pad"] = max(float(st.get("group_pad", 0.14)), min(_band, 0.16))
    return st


# ---------------------------------------------------------------------------
# 1. 拓扑分层（col）
# ---------------------------------------------------------------------------
def _assign_cols(spec: Spec, st: dict) -> dict[str, int]:
    explicit = {n.id: n.col for n in spec.nodes if n.col is not None and not n.span}
    ids = [n.id for n in spec.nodes if not n.span]
    span_ids = {n.id for n in spec.nodes if n.span}
    succ = {i: [] for i in ids}
    for e in spec.edges:
        if e.src != e.dst and e.src not in span_ids and e.dst not in span_ids:
            if e.src in succ and e.dst in succ:     # 分组端点（g_card ↔ g_srv）不参与分层
                succ[e.src].append(e.dst)

    col: dict[str, int] = {}
    if len(explicit) == len(ids):
        return dict(explicit)

    # 只对未指定者做最长路径分层；已指定者作为锚点
    memo: dict[str, int] = {}

    def depth(nid: str, stack: tuple = ()) -> int:
        if nid in explicit:
            return explicit[nid]
        if nid in memo:
            return memo[nid]
        if nid in stack:  # 有环：就地断开
            return 0
        preds = [e.src for e in spec.edges if e.dst == nid and e.src != nid and e.src not in span_ids]
        if not preds:
            d = 0
        else:
            d = 1 + max(depth(p, stack + (nid,)) for p in preds)
        memo[nid] = d
        return d

    for nid in ids:
        col[nid] = explicit.get(nid, depth(nid))
    # 锚点约束：后继至少比锚点大 1（迭代 2 轮即可收敛）
    for _ in range(2):
        for e in spec.edges:
            if e.src in span_ids or e.dst in span_ids:
                continue
            if e.src not in col or e.dst not in col:
                continue
            if e.src in explicit or e.dst in explicit:
                if col[e.dst] <= col[e.src]:
                    col[e.dst] = col[e.src] + 1
    # 归一到 0 起
    mn = min(col.values())
    return {k: v - mn for k, v in col.items()}


# ---------------------------------------------------------------------------
# 2. 通道排序（row）
# ---------------------------------------------------------------------------
def _assign_rows(spec: Spec, col: dict[str, int]) -> dict[str, float]:
    explicit = {n.id: n.row for n in spec.nodes if n.row is not None and not n.span}
    by_col: dict[int, list[str]] = {}
    for n in spec.nodes:
        if n.span:
            continue
        by_col.setdefault(col[n.id], []).append(n.id)

    # 初始顺序：按声明顺序
    order: dict[int, list[str]] = {c: list(v) for c, v in by_col.items()}
    cols = sorted(by_col)

    # 重心法迭代：只在未显式指定 row 的节点间重排
    for _ in range(4):
        changed = False
        for c in cols:
            ids = order[c]
            cur = {nid: i for i, nid in enumerate(ids)}
            score = {}
            for nid in ids:
                if nid in explicit:
                    score[nid] = explicit[nid]
                    continue
                nb = []
                for e in spec.edges:
                    if e.src in span_ids or e.dst in span_ids:
                        continue
                    if e.src not in col or e.dst not in col:
                        continue
                    if e.src == nid and col[e.dst] != c:
                        nb.append(cur.get(e.dst, 0))
                    elif e.dst == nid and col[e.src] != c:
                        nb.append(cur.get(e.src, 0))
                score[nid] = sum(nb) / len(nb) if nb else cur[nid]
            new_order = sorted(ids, key=lambda x: (score[x], cur[x]))
            if new_order != ids:
                order[c] = new_order
                changed = True
        if not changed:
            break

    row: dict[str, float] = {}
    for c in cols:
        for i, nid in enumerate(order[c]):
            row[nid] = float(explicit[nid]) if nid in explicit else float(i)

    # 显式 row 可能有小数（半行偏移），保持原值；冲突由布局阶段顺排解决
    return row



# ---------------------------------------------------------------------------
# 2b. 分组行带（lane）：把带 lane 的分组独占在一个行区间里，防止多分组
#     竖直方向互相侵占导致分组框交叠（E11）/ 连线交叉（E1）。
# ---------------------------------------------------------------------------
def _apply_group_lanes(spec: Spec, col: dict[str, int], row: dict[str, float]) -> tuple[dict[str, float], list[str]]:
    """返回 (修正后的 row, warnings)。

    * 带 `lane:[r0,r1]` 的分组：其全部成员（含嵌套子分组的成员）的行号被折叠/重排到
      [r0, r1] 内的整数行（按原顺序自上而下排；装不下时同带内多成员共行）。
    * 不属于任何行带分组的节点若落进了别人的行带，整体挪到所有行带之后（保持相对次序）。
    """
    lanes = {g.id: (min(g.lane), max(g.lane)) for g in spec.groups if g.lane}
    if not lanes:
        return row, []
    parent_of = {g.id: g.parent for g in spec.groups}

    def owner(gid):
        cur, guard = gid, 0
        while cur and guard < 20:
            if cur in lanes:
                return cur
            cur = parent_of.get(cur)
            guard += 1
        return None

    row = dict(row)
    warns: list[str] = []
    members: dict[str, list] = {}
    others: list = []
    for n in spec.nodes:
        if n.span:
            continue
        g = owner(n.group)
        if g is None:
            others.append(n)
        else:
            members.setdefault(g, []).append(n)

    for gid, ns in members.items():
        lo, hi = lanes[gid]
        k = int(math.floor(hi - lo + 1e-6)) + 1
        inside = all(lo - 1e-6 <= row[n.id] <= hi + 1e-6 for n in ns)
        if inside:
            continue
        seq = sorted(ns, key=lambda n: (row[n.id], col[n.id], n.id))
        if len(seq) <= k:
            for i, n in enumerate(seq):
                row[n.id] = float(lo + i)
        else:
            for i, n in enumerate(seq):
                row[n.id] = float(lo + int(i * k / len(seq)))
            warns.append("分组 %s 的行带 [%g,%g] 只有 %d 行却塞了 %d 个模块，已多模块共行"
                         % (gid, lo, hi, k, len(seq)))

    if others:
        coll = [n for n in others
                if any(lo - 1e-6 <= row[n.id] <= hi + 1e-6 for lo, hi in lanes.values())]
        if coll:
            end = float(math.floor(max(hi for _lo, hi in lanes.values())) + 1)
            used = [row[n.id] for n in others if n not in coll]
            base = max([end] + [r + 1 for r in used if r >= end - 1e-6])
            for i, n in enumerate(sorted(coll, key=lambda n: (row[n.id], n.id))):
                row[n.id] = base + i
    return row, warns

# ---------------------------------------------------------------------------
# 3. 节点尺寸（文字驱动）
# ---------------------------------------------------------------------------
def _node_text(spec_node: NodeSpec, st: dict, palette: S.Palette) -> tuple[str, str, float, float]:
    """返回 (主文本, 副文本, 主字号, 副字号)。"""
    size = spec_node.size or st["font_size"]
    subsize = max(size - 1.5, 6.0) if spec_node.sub else 0.0
    return spec_node.text, spec_node.sub, size, subsize


def _measure_node(n: NodeSpec, st: dict) -> tuple[float, float]:
    title, sub, size, subsize = _node_text(n, st, S.APPLE_FLAT)
    if n.shape == "circle":
        d = n.w or n.h or max(0.62, min(1.0, 0.42 + 0.10 * max(len(title), 2)))
        return (n.w or d), (n.h or d)
    if n.shape == "diamond":
        w = n.w or max(0.95, min(1.5, 0.30 + 0.16 * len(title)))
        h = n.h or max(0.55, min(0.95, 0.28 + 0.11 * len(title)))
        return w, h
    if n.shape in ("block_arrow", "container"):
        # 宽箭头 / 容器框是手工定尺元素：宽高必须显式给出（缺省给保守值）；
        # 竖向宽箭头：w = 带宽厚度、h = 长（None 时按缝高自动填满，在定位段算）
        if n.shape == "block_arrow" and (n.data or {}).get("vertical"):
            return (n.w or 0.34), (n.h if n.h is not None else 0.24)
        return (n.w or 0.80), (n.h or 0.30)
    # 文本所需宽度
    # +0.06in：渲染时左右各留 pad_x/2+0.02，Visio 的度量略宽于估算，少留就会折行
    # ×WIDTH_SAFE：Visio 实测宽度比字符表估算宽 4~6%（含 → – × 等符号），不乘就会在
    # Visio 端折行/溢出（电调输出 1–2、VRM 12 V → Vcore 曾各多折一行）。
    from .text import WIDTH_SAFE as _WS
    w_need_title = text_width_in(title, size) * _WS + st["pad_x"] + 0.10
    w_need_sub = text_width_in(sub, subsize) * _WS + st["pad_x"] + 0.10 if sub else 0.0
    w_need = max(w_need_title, w_need_sub, 0.5)
    w = n.w or max(st["node_w_min"], min(st["node_w_max"], max(st["node_w"], w_need)))
    w = max(w, min(w_need, st["node_w_max"] + 0.4)) if n.w is None else w
    # 折行后高度（可用宽度按 Visio 内部实际：w - pad_x - 0.04，再用保守宽度算）
    _pad = st["pad_x"] + 0.04
    lines_t = fit_text(title, w, 10.0, size, pad_x_in=_pad, pad_y_in=st["pad_y"])[1]
    lines_s = fit_text(sub, w, 10.0, subsize, pad_x_in=_pad, pad_y_in=st["pad_y"])[1] if sub else []
    h_need = (block_height_in(lines_t, size, 1.16) + block_height_in(lines_s, subsize, 1.14) +
              st["pad_y"])
    h = n.h or max(st["node_h"], h_need)
    return w, h


# ---------------------------------------------------------------------------
# 4. 主布局
# ---------------------------------------------------------------------------
def layout(spec: Spec) -> LayoutResult:
    # 字体统一在这里生效：先复位到默认，再由 spec.fonts / style.font_* 覆盖，
    # 这样同一进程里连续渲染多张图时，上一张的字体不会污染下一张。
    S.reset_fonts()
    if spec.fonts:
        if spec.fonts.get("ascii") or spec.fonts.get("latin") or spec.fonts.get("western"):
            S.FONT_ASCII = spec.fonts.get("ascii") or spec.fonts.get("latin") or spec.fonts.get("western")
        if spec.fonts.get("cjk") or spec.fonts.get("zh") or spec.fonts.get("chinese"):
            S.FONT_CJK = spec.fonts.get("cjk") or spec.fonts.get("zh") or spec.fonts.get("chinese")
    if (spec.style or {}).get("font_ascii"):
        S.FONT_ASCII = spec.style["font_ascii"]
    if (spec.style or {}).get("font_cjk"):
        S.FONT_CJK = spec.style["font_cjk"]
    st = _merge_style(spec)
    palette = S.get_palette(spec.palette)
    warnings: list[str] = []
    lr = spec.direction != "TB"

    col = _assign_cols(spec, st)
    row = _assign_rows(spec, col)
    row, _lane_warns = _apply_group_lanes(spec, col, row)
    warnings.extend(_lane_warns)
    sizes = {n.id: _measure_node(n, st) for n in spec.nodes}

    # 等长等高：同列（或全局）模块统一为最大宽高。虚线/可选模块保持原尺寸。
    uniform = st.get("uniform_size")
    if uniform in ("col", "all", "group"):
        buckets: dict = {}
        for n in spec.nodes:
            if n.dashed or n.span:
                continue
            if uniform == "all":
                key = 0
            elif uniform == "group":
                key = n.group or ("__col%d" % col[n.id])
            else:
                key = col[n.id]
            cur = buckets.get(key)
            if cur is None:
                buckets[key] = [sizes[n.id][0], sizes[n.id][1]]
            else:
                cur[0] = max(cur[0], sizes[n.id][0])
                cur[1] = max(cur[1], sizes[n.id][1])
        for n in spec.nodes:
            if n.dashed or n.span:
                continue
            if uniform == "all":
                key = 0
            elif uniform == "group":
                key = n.group or ("__col%d" % col[n.id])
            else:
                key = col[n.id]
            sizes[n.id] = (buckets[key][0], buckets[key][1])

    span_ids = {n.id for n in spec.nodes if n.span}

    # ---- 扇出驱动的最小尺寸 ----
    # 同侧端口按 0.26in 等间距排布；端口数 × 0.26 超过边长时端口会挤成一团。
    # 按"该侧端口数"把节点长到能放下它们（左/右端口多 → 拉高；上/下端口多 → 拉宽）。
    try:
        from .route import _decide_sides as _dsides
    except Exception:
        _dsides = None
    _probe: dict[str, Box] = {}
    for n in spec.nodes:
        if n.span:
            continue
        _probe[n.id] = Box(x=float(col[n.id]) * 2.0, y=float(row.get(n.id, 0.0)) * 2.0,
                           w=0.8, h=0.4, name=n.id, kind=n.kind, text="", sub="")
    side_n: dict[tuple, int] = {}
    for e in spec.edges:
        if e.src in span_ids or e.dst in span_ids:
            continue
        if e.src not in _probe or e.dst not in _probe:
            continue
        if _dsides is not None:
            ex, en = _dsides(e, _probe[e.src], _probe[e.dst], True)
        else:
            cs, cd = col[e.src], col[e.dst]
            rs, rd = row.get(e.src, 0.0), row.get(e.dst, 0.0)
            if abs(cd - cs) >= 1 and abs(cd - cs) >= abs(rd - rs) * 0.5:
                ex, en = ("right", "left") if cd > cs else ("left", "right")
            else:
                ex, en = ("bottom", "top") if rd >= rs else ("top", "bottom")
        side_n[(e.src, ex)] = side_n.get((e.src, ex), 0) + 1
        side_n[(e.dst, en)] = side_n.get((e.dst, en), 0) + 1
    PORT_PITCH = 0.19
    PORT_MARGIN = 0.16
    PORT_GROW_MAX = 2.6      # 单侧扇出最多把边长拉到此倍，避免把整张图撑散
    for n in spec.nodes:
        if n.span or n.shape in ("block_arrow", "container", "circle", "diamond"):
            continue
        # 只用"自动端口"的扇出：显式 exit/enter/exit_at/enter_at 的边位置已由用户定，
        # 是否挤在一块由用户负责；这里只解决"自动等间距排不开"的问题。
        # 左/右是分别排布的（各自等间距、各自居中）→ 取两侧的较大值；
        # 上下同理。绝不能相加，否则节点会被两侧合计撑成巨框。
        nl = 0
        nt = 0
        for (nid, side), cnt in side_n.items():
            if nid != n.id:
                continue
            if side in ("left", "right"):
                nl = max(nl, cnt)
            else:
                nt = max(nt, cnt)
        if nl == 0 and nt == 0:
            continue
        w, h = sizes[n.id]
        if nl:
            h = min(max(h, nl * PORT_PITCH + PORT_MARGIN), max(h, h * PORT_GROW_MAX))
        if nt:
            w = min(max(w, nt * PORT_PITCH + PORT_MARGIN), max(w, w * PORT_GROW_MAX))
        # 核心处理器保底放大：FPGA/MCU/DSP 这类 kind=core 的框是"控制与数据的汇点"，
        # 多条控制/数据线从同侧汇入——挤在通用 node_h(0.38) 的小框上端口间距不足、线看着糊。
        # 只放大"枢纽"（度 ≥ 4 的 core 节点）；流水线里的 tile（如 capture_card 的 11 个
        # 小 DSP 块、度 1~3）不是枢纽，放大只会撑大整图。
        CORE_MIN_H = 0.95
        CORE_MIN_W = 1.35
        if n.kind == "core":
            _deg = sum(1 for e in spec.edges if e.src == n.id or e.dst == n.id)
            if _deg >= 4:
                h = max(h, CORE_MIN_H)
                w = max(w, CORE_MIN_W)
        sizes[n.id] = (w, h)

    # span 节点也可能落在最右/最下列之外，列数要把它覆盖的列算进去
    _max_c = max(col.values()) if col else 0
    for n in spec.nodes:
        if n.span and n.span.get("cols"):
            _max_c = max(_max_c, int(n.span["cols"][1]))
    ncols = _max_c + 1

    # ---- 列宽 = 列内最宽节点（span 节点、分组端点周边不占列宽） ----
    col_w = [0.0] * ncols
    for n in spec.nodes:
        if n.span or n.shape == "block_arrow":
            continue        # 宽箭头骑在容器缝里，不占列宽
        col_w[col[n.id]] = max(col_w[col[n.id]], sizes[n.id][0])
    for c in range(ncols):
        if col_w[c] <= 0:
            col_w[c] = st["node_w_min"]

    # ---- 列间距：由跨该列边界的连线标签决定 ----
    span_nodes = [n for n in spec.nodes if n.span]
    span_cols = {n.id: (int((n.span.get("cols") or [0, 0])[0]), int((n.span.get("cols") or [0, 0])[-1]))
                 for n in span_nodes}

    gspan_cols: dict[str, tuple[int, int]] = {}
    for g in spec.groups:
        if g.span and g.span.get("cols"):
            cs = g.span["cols"]
            ac = [v for v in cs if v is not None]
            if ac:
                gspan_cols[g.id] = (max(0, int(ac[0])), min(ncols - 1, int(ac[-1])))

    def _edge_col_range(e) -> tuple[int, int] | None:
        """一条边跨越的列区间（span 端点取它覆盖的列范围）。"""
        ca = span_cols.get(e.src) or gspan_cols.get(e.src) or (col.get(e.src), col.get(e.src))
        cb = span_cols.get(e.dst) or gspan_cols.get(e.dst) or (col.get(e.dst), col.get(e.dst))
        if ca[0] is None or cb[0] is None:
            return None
        a = (ca[0], ca[1])
        b = (cb[0], cb[1])
        if a[1] < b[0]:
            return (a[1], b[0])
        if b[1] < a[0]:
            return (b[1], a[0])
        return None   # 同列或区间重叠

    label_w = {}
    for e in spec.edges:
        rng = _edge_col_range(e)
        if rng is None:
            continue
        k0, k1 = rng
        w = text_width_in(e.label, st["edge_size"]) if e.label else 0.0
        n = k1 - k0
        # 长跨列边（n>1）的标签落在长长的一段线上，沿线任意位置都能放，
        # 不必把每一个列缝都撑到标签宽——把需求均摊到各缝（相邻列边仍按全宽留）。
        share = w / n if n > 1 else w
        for k in range(k0, k1):
            label_w[k] = max(label_w.get(k, 0.0), share)

    # 跨列间隙还要容纳「分组框边距」：只有分组在某列结束（右边框）或下一列开始（左边框）时
    # 才需要让出组内边距；同组内部的列间不需要，否则组内会凭空多出 0.4in 空白。
    grp_cols: dict[str, list] = {}
    for n in spec.nodes:
        if n.span:
            continue
        if not n.group:
            continue
        c = col[n.id]
        if n.group not in grp_cols:
            grp_cols[n.group] = [c, c]
        else:
            grp_cols[n.group][0] = min(grp_cols[n.group][0], c)
            grp_cols[n.group][1] = max(grp_cols[n.group][1], c)
    span_pad = {}
    for k in range(ncols - 1):
        right_pad = max([st["group_pad"] for gc in grp_cols.values() if gc[1] == k] or [0.0])
        left_pad = max([st["group_pad"] for gc in grp_cols.values() if gc[0] == k + 1] or [0.0])
        span_pad[k] = right_pad + left_pad

    # ---- 并行车道：同一列缝里"横向跨越"的线各占一条竖向车道 ----
    # 根因（蓝圈处 4 根线叠成一根）：FPGA 右侧 4 条控制线都要在 0.425in 的列缝里竖向错位
    # （出入口 y 不同 → 每条线各需一根竖线）。0.425in 只够放 1 根（进框端头 0.26in 占死），
    # 其余 3 根只能叠在同一 x 上。修法：列缝宽度按"横向跨缝的线数"给足：
    #   端头 0.26 + 车道 (cnt-1)*0.11 + 端头 0.16。
    bend_need: dict[int, int] = {}
    for e in spec.edges:
        if e.src in span_ids or e.dst in span_ids:
            continue
        if e.src not in col or e.dst not in col:
            continue
        cs, cd = col[e.src], col[e.dst]
        if cs == cd:
            continue
        k = min(cs, cd)                      # 该边跨越的列缝索引
        ex, en = _dsides(e, _probe[e.src], _probe[e.dst], True) if _dsides is not None else (None, None)
        if ex in ("left", "right") and en in ("left", "right"):
            # 同一通道（同 row）的左右直连线是 0 折水平线，不占竖向车道。
            # 该优化会让列缝变窄、改变既有示例的布线结果，故默认关闭；
            # spec 写 style.lane_smart:true 才启用（新图 som_carrier / usb_dock 已验证）。
            if st.get("lane_smart") and abs(row.get(e.src, 0.0) - row.get(e.dst, 0.0)) < 0.02 and \
               not e.exit_at and not e.enter_at:
                continue
            bend_need[k] = bend_need.get(k, 0) + 1
    for k, cnt in bend_need.items():
        if cnt >= 3:
            # 两端各留 0.26in 的进出框端头 + (cnt-1) 条 0.14in 间距的车道。
            # 仅对 ≥3 根并行加宽（2 根时 0.26+0.14+0.26=0.66 的缝已够）。
            # /0.88：图末按 aspect 缩小时最小 0.88×，缝会同比变窄，预先补足。
            need_lanes = (2 * 0.26 + (cnt - 1) * 0.14) / 0.88
            label_w[k] = max(label_w.get(k, 0.0), need_lanes - 0.22 - span_pad.get(k, 0.0))
    # 显式列缝最小宽度（style.col_gap = {"2": 0.95}）：用于"隔离带"这类需要呼吸空间
    # 的缝（如 SPI 隔离器件夹在两个功能域之间，缝里要放双向箭头 + 标签）。
    col_gap_min = st.get("col_gap") or {}
    gap_x = []
    for c in range(ncols - 1):
        g = max(st["gap_x"], label_w.get(c, 0.0) + 0.22 + span_pad.get(c, 0.0))
        g = max(g, float(col_gap_min.get(str(c), col_gap_min.get(c, 0.0)) or 0.0))
        gap_x.append(g)
    # 宽箭头列是"缝里的标记"：它自己不占列宽，也不该在页中间撑出一整列空白；
    # 但两侧仍要留出"控制/控制"这类双向短线标签的宽度（gap ≥ label_w+0.22）。
    arrow_cols = {col[n.id] for n in spec.nodes if n.shape == "block_arrow"}
    for c in sorted(arrow_cols):
        for k in (c - 1, c):
            if 0 <= k < ncols - 1:
                need = max(st["gap_x"], label_w.get(k, 0.0) + 0.22 + span_pad.get(k, 0.0))
                gap_x[k] = max(min(gap_x[k], need), st["gap_x"])

    # ---- 全局通道（row）中心线 ----
    rows_used = sorted({row[n.id] for n in spec.nodes if not n.span})
    # 仅对整数 row 建立通道高度；小数 row 视作相邻通道之间的偏移
    lane_h: dict[float, float] = {}
    for n in spec.nodes:
        if n.span:
            continue
        r = row[n.id]
        # 宽箭头不撑行高（它居中骑在两个容器之间的 bus_gap 里，不参与通道尺寸）
        if n.shape == "block_arrow":
            lane_h.setdefault(r, 0.0)      # 0 高 lane：缝由 _gap_between 的 arrow_rows 规则给出
            continue
        lane_h[r] = max(lane_h.get(r, 0.0), sizes[n.id][1])
    # span 节点覆盖的行区间里若有些行没有任何普通节点，给这些"虚拟行"建 lane
    # （否则跨行节点会找不到行坐标，落到 0）。
    span_rows: dict[str, list] = {}
    for n in spec.nodes:
        if not n.span:
            continue
        rs = (n.span.get("rows") or [])
        if len(rs) >= 1:
            r0, r1 = float(rs[0]), float(rs[-1] if len(rs) > 1 else rs[0])
            span_rows[n.id] = [r0, r1]
            h = n.h if n.h is not None else sizes[n.id][1]
            # 区间内整数行（含两端）若没有普通节点占位，建一个与 span 同高的虚拟 lane
            for r in range(int(math.floor(r0)), int(math.ceil(r1)) + 1):
                if float(r) not in lane_h:
                    lane_h[float(r)] = max(h, 0.30)

    # 宽箭头行：adjacent 行距取 bus_gap（容器底 → 容器顶），箭头居中骑在中线。
    # 竖排宽箭头（vertical=True，"两容器之间的竖连接线"）不参与行带算术：它骑在水平缝里，
    # 由下面的"宽箭头定位"按 between 的左右两容器位置决定 x/y。
    bus_gap = float(st.get("bus_gap", 0.22))
    arrow_rows = {row[n.id] for n in spec.nodes
                  if n.shape == "block_arrow" and n.id in row}

    # 若出现小数行，插入虚拟通道
    all_rows = sorted(set(lane_h) | set(rows_used))
    gap_y = st["gap_y"]
    row_top: dict[float, float] = {}
    row_h: dict[float, float] = {}

    # 分组边界加宽：相邻两行之间，只让「在此行结束/开始的分组边框」所需的边距，
    # 不再按"行里是否含分组"一刀切（否则同组内部的中间行会被莫名拉开 0.5in）。
    # 规则：上行结束的分组底边占 pad，下行开始的分组顶边占 pad+标题带；
    # 两者都需要时再加一点可视净空（0.10in）。同一分组横跨上下两行时互不限制。
    # 分组占据的行区间与列区间；只有「分组边框在水平方向压到相邻行节点」时，
    # 才需要在两行之间让出该分组的边距（否则组是空在旁边的，不产生纵向约束）。
    grp_span: dict[str, list] = {}     # gid -> [r0, r1, c0, c1]
    row_cols: dict[float, set] = {}
    for n in spec.nodes:
        if n.span:
            continue
        row_cols.setdefault(row[n.id], set()).add(col[n.id])
        g = n.group
        if not g:
            continue
        r, c = row[n.id], col[n.id]
        sp = grp_span.setdefault(g, [r, r, c, c])
        sp[0] = min(sp[0], r); sp[1] = max(sp[1], r)
        sp[2] = min(sp[2], c); sp[3] = max(sp[3], c)
    # span 节点（总线横条 / 纵向汇流框）也要计入其所属分组的行/列范围，
    # 否则分组的底边/顶边会被少算，导致与相邻分组框交叠（E11）。
    for n in span_nodes:
        g = n.group
        if not g:
            continue
        rs = n.span.get("rows") or []
        cs = n.span.get("cols") or []
        if not rs or not cs:
            continue
        r0s, r1s = float(rs[0]), float(rs[-1] if len(rs) > 1 else rs[0])
        c0s, c1s = int(cs[0]), int(cs[-1])
        sp = grp_span.setdefault(g, [r0s, r1s, c0s, c1s])
        sp[0] = min(sp[0], r0s); sp[1] = max(sp[1], r1s)
        sp[2] = min(sp[2], c0s); sp[3] = max(sp[3], c1s)
    gtitle = {g.id: g.title for g in spec.groups}

    def _span_overlap(a0, a1, b0, b1) -> bool:
        return not (a1 < b0 or b1 < a0)

    def _gap_between(r_up: float, r_dn: float) -> float:
        # 分组按行带「独占」：若上下两行分别属于不同分组（行带不同 lane），
        # 该缝就是两个分组的水平分界线——至少留 group_pad + group_title_h + 净空，
        # 避免分组框与标题带互相压上（E11）。同一行带内的相邻行不适用。
        def _lane_of_row(rr: float):
            for g in spec.groups:
                if g.lane and g.lane[0] - 1e-6 <= rr <= g.lane[1] + 1e-6:
                    return g.id
            return None
        _lu = _lane_of_row(r_up)
        _ld = _lane_of_row(r_dn)
        if _lu and _ld and _lu != _ld:
            # 两个不同分组区间之间的分隔缝：分组底边 pad + 标题带 + 净空
            lane_gap = st["group_pad"] * 2 + st["group_title_h"] + 0.10
            return max(gap_y, lane_gap)
        # 行带内既有"上一行带结尾"又有"下一行带开始"时（例如 g_mgmt 的末行后面紧跟
        # 叠行的小标题带），同样要给标题带留位。
        _rn = None
        for g in spec.groups:
            if g.lane and g.lane[0] - 1e-6 <= r_dn <= g.lane[1] + 1e-6:
                _rn = g.id
        if _lu and _ld is None and _rn and _lu != _rn:
            return max(gap_y, st["group_pad"] * 2 + st["group_title_h"] + 0.10)
        # 直落缝：上行或下行有 span 节点（总线横条/纵向汇流框），且与另一行的普通节点
        # 水平方向大面积重叠 → 连线会竖着直落进横条，缝只要小间距（0.30in），
        # 不套用"分组边框在水平方向压到"的大间距，避免为一条竖线空出一条通道。
        def _span_hit_row(rr):
            for _n in span_nodes:
                _rs = _n.span.get("rows") or []
                if not _rs:
                    continue
                _r0 = float(_rs[0]); _r1 = float(_rs[-1] if len(_rs) > 1 else _rs[0])
                if _r0 - 1e-6 <= rr <= _r1 + 1e-6:
                    _cs = _n.span.get("cols") or [0, 0]
                    return (int(_cs[0]), int(_cs[-1]))
            return None
        up_span = _span_hit_row(r_up)
        dn_span = _span_hit_row(r_dn)
        straight_g = 0.0
        if up_span or dn_span:
            span_c = up_span or dn_span
            other_r = r_dn if up_span else r_up
            for _n in spec.nodes:
                if _n.span or _n.shape == "block_arrow" or _n.id not in row:
                    continue
                if row[_n.id] == other_r and span_c[0] <= col[_n.id] <= span_c[1]:
                    straight_g = max(gap_y, min(st["gap_y"] + 0.08, 0.20))
                    break
        # 宽箭头行：箭头行高度为 0，骑在"上组底边 → 下组顶边"的 bus_gap 正中。
        # 上半缝 = 上组底边距（group_pad）+ bus_gap/2；下半缝 = bus_gap/2 + 下组顶边距（pad + 标题带）。
        if r_up in arrow_rows or r_dn in arrow_rows:
            if r_up in arrow_rows and r_dn in arrow_rows:
                return bus_gap
            g_side = 0.0
            if r_dn in arrow_rows:
                for _g, (_r0, _r1, _c0, _c1) in grp_span.items():
                    if _r1 == r_up:
                        g_side = max(g_side, st["group_pad"])
            else:
                for _g, (_r0, _r1, _c0, _c1) in grp_span.items():
                    if _r0 == r_dn:
                        g_side = max(g_side, st["group_pad"] + (st["group_title_h"] if gtitle.get(_g) else 0.0))
            return g_side + bus_gap / 2.0
        bot = 0.0
        top = 0.0
        # 上方各对象在 x 方向的占位：分组（整组列范围）与裸节点（各自列）
        up_items = []   # (c0, c1, kind, gid)
        dn_items = []
        for g, (r0, r1, c0, c1) in grp_span.items():
            # 组在该缝里「结束」→ 上侧（底边要 pad）；在该缝里「开始」→ 下侧（顶边要 pad+标题）。
            # 用区间判：中间夹了小数行（如 3.35）时 r1==r_up / r0==r_dn 不再精确相等。
            # 同一组若整体跨过这条缝（r0 <= r_up 且 r1 >= r_dn）则两侧都不算（组内无边界）。
            if r0 <= r_up + 1e-6 and r1 >= r_dn - 1e-6:
                continue
            # 组「结束」在这一缝：末行 r1 落在 [r_up, r_dn)（含 r_up）
            if r_up - 1e-6 <= r1 < r_dn - 1e-6:
                up_items.append((c0, c1, "group", g))
            # 组「开始」在这一缝：首行 r0 落在 (r_up, r_dn]（含 r_dn）
            elif r_up + 1e-6 < r0 <= r_dn + 1e-6:
                dn_items.append((c0, c1, "group", g))
        for n in spec.nodes:
            if n.group or n.span:
                continue
            if row[n.id] == r_up:
                up_items.append((col[n.id], col[n.id], "node", None))
            if row[n.id] == r_dn:
                dn_items.append((col[n.id], col[n.id], "node", None))
        # span 节点按其列区间占位（横贯全宽的总线条必须撑开与下一分组的距离）
        for n in span_nodes:
            rs = (n.span.get("rows") or [])
            if not rs:
                continue
            r0, r1 = float(rs[0]), float(rs[-1] if len(rs) > 1 else rs[0])
            cs = n.span.get("cols") or [0, 0]
            c0, c1 = int(cs[0]), int(cs[1])
            if r1 == r_up:
                up_items.append((c0, c1, "node", None))
            if r0 == r_dn:
                dn_items.append((c0, c1, "node", None))
        for (a0, a1, ka, ga) in up_items:
            for (b0, b1, kb, gb) in dn_items:
                if ga is not None and ga == gb:
                    continue  # 同一分组横跨两行：内部无额外约束
                if not _span_overlap(a0, a1, b0, b1):
                    continue
                if ka == "group":
                    bot = max(bot, st["group_pad"])
                if kb == "group":
                    top = max(top, st["group_pad"] + (st["group_title_h"] if gtitle.get(gb) else 0.0))
        # 一侧为空时（中间夹了"无分组的裸行"，如 capture_card 的 raw_play 行），
        # 上面双层循环不执行 → 组边界边距被漏掉，两组的框会叠在一起（E11）。
        # 这里补：只要有组在这一缝结束/开始，就按它的列范围直接计 pad（不再要求对侧有对象）。
        if not dn_items:
            for (a0, a1, ka, ga) in up_items:
                if ka == "group":
                    bot = max(bot, st["group_pad"])
        if not up_items:
            for (b0, b1, kb, gb) in dn_items:
                if kb == "group":
                    top = max(top, st["group_pad"] + (st["group_title_h"] if gtitle.get(gb) else 0.0))
        if bot > 0 and top > 0:
            g = max(gap_y, bot + top + 0.10)
        elif bot > 0 or top > 0:
            g = max(gap_y, bot + top + 0.06)
        else:
            g = gap_y
        # 直落缝（横条上下）只压缩"无分组约束"的空隙；若两侧确有分组边框/标题带，
        # 仍以分组边距为下限，否则分组框会互相压上（E11）。
        if straight_g > g:
            g = straight_g
        # 同列相邻两行之间有一条"垂直直连"边（无 exit/enter 显式改向）：缝至少 0.32in，
        # 否则 0.26in 的箭头杆会把整条连线盖掉、看着像"线没了"。
        # 有标签的竖直直连边（不论是否显式指定 exit/enter）：缝还要容得下标签文字，
        # 否则标签只能骑到分组框线上（bms_board 的"3.3 V"、pv_inverter 的"供电"即此症）。
        from .text import text_width_in as _tw
        _es = st.get("edge_size", S.SIZE_EDGE)
        for e in spec.edges:
            if e.src not in row or e.dst not in row or e.src not in col or e.dst not in col:
                continue
            if col[e.src] != col[e.dst]:
                continue
            if {row[e.src], row[e.dst]} != {r_up, r_dn}:
                continue
            if not (e.exit or e.enter):
                g = max(g, st.get("vert_gap_min", 0.34))
            if e.label:
                from .text import line_height_pt as _lhp
                _lh = _lhp(_es) / 72.0
                g = max(g, _lh + 0.16)
        return g

    # 统一处理：按 row 升序，整数行占满，半行作为额外偏移
    int_rows = sorted(r for r in all_rows if abs(r - round(r)) < 1e-6)
    # 连续顺序：每个 row（含小数行）作为一个"条目"，条目间按 _gap_between 留距
    entries = []
    for k, r in enumerate(int_rows):
        entries.append(r)
        nxt_int = int_rows[k + 1] if k + 1 < len(int_rows) else None
        mids = [m for m in all_rows if (abs(m - round(m)) > 1e-6 and
                                        m > r and (nxt_int is None or m < nxt_int))]
        entries.extend(mids)
    # 首个整数行之前的小数行
    first_int = int_rows[0] if int_rows else None
    head_mids = [m for m in all_rows if abs(m - round(m)) > 1e-6 and
                 (first_int is None or m < first_int)]
    if head_mids:
        entries = head_mids + entries

    cursor = 0.0
    for i, r in enumerate(entries):
        row_top[r] = cursor
        row_h[r] = lane_h.get(r, 0.0)
        if i + 1 < len(entries):
            cursor += row_h[r] + _gap_between(r, entries[i + 1])

    # 通道中心线
    row_center = {r: row_top[r] + row_h.get(r, 0.0) / 2.0 for r in row_top}

    # ---- 节点坐标（同列冲突顺排） ----
    by_col: dict[int, list[NodeSpec]] = {}
    for n in spec.nodes:
        if n.span:
            continue
        by_col.setdefault(col[n.id], []).append(n)
    boxes: dict[str, Box] = {}
    for c in sorted(by_col):
        members = sorted(by_col[c], key=lambda n: (row[n.id], n.id))
        # 单独一列只有一个节点且 row 未指定 → 垂直居中于整体通道跨度
        single_auto = (len(members) == 1 and members[0].row is None)
        placed_bottom = None
        for n in members:
            w, h = sizes[n.id]
            if single_auto:
                span_top = min(row_top.values())
                span_bot = max(row_top[r] + row_h[r] for r in row_top)
                cy = (span_top + span_bot) / 2.0
            else:
                cy = row_center[row[n.id]]
            y = cy - h / 2.0
            if placed_bottom is not None and y < placed_bottom + gap_y:
                y = placed_bottom + gap_y
            placed_bottom = y + h
            bx = Box(x=0.0, y=y, w=w, h=h, name=n.id, kind=n.kind, text=n.text, sub=n.sub,
                     shape=n.shape, dashed=n.dashed, fill=n.fill, stroke=n.stroke,
                     tcolor=n.tcolor, size=n.size, bold=n.bold, group=n.group, layer=n.layer,
                     data=dict(n.data))
            boxes[n.id] = bx

    # ---- 列 x 坐标 ----
    col_x = [0.0] * ncols
    for c in range(1, ncols):
        col_x[c] = col_x[c - 1] + col_w[c - 1] + gap_x[c - 1]

    # 列内水平居中：节点在本列内居中（span 节点跳过）
    for n in spec.nodes:
        if n.span:
            continue
        c = col[n.id]
        b = boxes[n.id]
        b.x = col_x[c] + (col_w[c] - b.w) / 2.0

    # ---- 跨格节点（span）：x 覆盖列区间，y 覆盖行区间（居中） ----
    for n in span_nodes:
        sp = n.span or {}
        cs = sp.get("cols") or [0, 0]
        rs = sp.get("rows") or [0, 0]
        c0, c1 = int(cs[0]), int(cs[1])
        r0, r1 = float(rs[0]), float(rs[1])
        w, h = sizes[n.id]
        x0 = col_x[max(0, c0)]
        x1 = col_x[min(ncols - 1, c1)] + col_w[min(ncols - 1, c1)]
        # 行区间：用 row_center 的跨度（含 gap），取 min(top)-max(bottom)
        cand = [r for r in row_center if r0 - 1e-6 <= r <= r1 + 1e-6]
        if cand:
            y0 = min(row_center[r] - lane_h.get(r, 0.0) / 2.0 for r in cand)
            y1 = max(row_center[r] + lane_h.get(r, 0.0) / 2.0 for r in cand)
        else:
            y0 = y1 = 0.0
        span_w = max(0.4, x1 - x0)
        span_h = max(0.3, y1 - y0)
        # 默认铺满整个列区间/行区间；显式给 w/h 才用指定尺寸
        w = n.w if n.w is not None else span_w
        h = n.h if n.h is not None else span_h
        bx = Box(x=x0 + (span_w - w) / 2.0, y=y0 + (span_h - h) / 2.0, w=w, h=h,
                 name=n.id, kind=n.kind, text=n.text, sub=n.sub,
                 shape=n.shape, dashed=n.dashed, fill=n.fill, stroke=n.stroke,
                 tcolor=n.tcolor, size=n.size, bold=n.bold, group=n.group, layer=n.layer,
                 data=dict(n.data))
        boxes[n.id] = bx

    # ---- 同列竖向错位的"连直"微调 ----
    # 场景：A 在列 c1、B 在列 c2，两者唯一连线且 B 在 A 的正右方（水平边对水平边）。
    # 如果两框的中心 y 只差一点点（≤0.22in），把它们对齐到同一中心线，这条线就是
    # 0 折直线（"能拉直就拉直"）；对齐后仍保持与同行其他节点不重叠。
    # 只对"该列只有一个节点"或"该节点与同列其他节点无纵向冲突"的情况生效。
    col_nodes: dict[int, list[NodeSpec]] = {}
    for n in spec.nodes:
        if not n.span:
            col_nodes.setdefault(col[n.id], []).append(n)

    # ---- 同列"自动顺排"记录 ----
    # 同列两行过挤（间隔 < gap_y）时会把节点往下顶（placed_bottom），被顶的那行节点
    # 会溢出到下一行带、压到下一分组（E11）。这里记录被顶的节点，允许它在
    # 行带内整体下移一格（最多 1 格）来拉开，而不是把下面的分组挤坏。
    pass

    def _shift_node(nid: str, dy: float) -> bool:
        b = boxes[nid]
        c = col[nid]
        new_y = b.y + dy
        for other in col_nodes[c]:
            if other.id == nid:
                continue
            ob = boxes[other.id]
            if new_y < ob.y + ob.h + gap_y * 0.6 and new_y + b.h + gap_y * 0.6 > ob.y:
                return False
        b.y = new_y
        return True

    for e in spec.edges:
        if e.exit or e.enter or e.src in span_ids or e.dst in span_ids:
            continue
        if e.src not in boxes or e.dst not in boxes:
            continue          # 分组端点（g_card ↔ g_srv）不参与"节点拉直微调"
        a, b = boxes[e.src], boxes[e.dst]
        ca, cb = col[e.src], col[e.dst]
        if ca == cb:
            continue
        # 只处理左右相邻列、且是"右→左"的主方向连线
        dx = b.cx - a.cx
        if abs(dx) < 0.2:
            continue
        left, right = (a, b) if dx > 0 else (b, a)
        dy = right.cy - left.cy
        if 0.02 < abs(dy) <= 0.22:
            # 优先移动"该列节点数少"的一侧；都多则都不动
            cl, cr = col[left.name], col[right.name]
            if len(col_nodes[cr]) <= len(col_nodes[cl]):
                _shift_node(right.name, -dy)
            else:
                _shift_node(left.name, dy)

    # ---- 归一化到内容原点 ----
    all_boxes = list(boxes.values())
    min_x = min(b.x for b in all_boxes)
    min_y = min(b.y for b in all_boxes)
    for b in all_boxes:
        b.x -= min_x
        b.y -= min_y
    col_x = [x - min_x for x in col_x]
    row_center = {r: v - min_y for r, v in row_center.items()}

    # ---- 分组包围盒（支持嵌套，按深度由深到浅） ----
    gspec = {g.id: g for g in spec.groups}
    depth: dict[str, int] = {}

    def gdepth(gid: str, stack=()) -> int:
        if gid in depth:
            return depth[gid]
        p = gspec[gid].parent
        if p is None or p in stack:
            depth[gid] = 0
        else:
            depth[gid] = 1 + gdepth(p, stack + (gid,))
        return depth[gid]

    for g in spec.groups:
        gdepth(g.id)
    groups_out = []
    gbox: dict[str, Box] = {}
    pad = st["group_pad"]
    th = st["group_title_h"]
    for gid in sorted(gspec, key=lambda x: -depth[x]):
        g = gspec[gid]
        members = [b for b in all_boxes if b.group == gid]
        members += [gbox[cg.id] for cg in spec.groups if cg.parent == gid and cg.id in gbox]
        if not members:
            warnings.append("分组 %s 没有成员，已忽略" % gid)
            continue
        x0 = min(b.x for b in members) - pad
        y0 = min(b.y for b in members) - pad - (th if g.title else 0.0)
        x1 = max(b.x + b.w for b in members) + pad
        y1 = max(b.y + b.h for b in members) + pad
        # 带行带（lane）的分组：上下边框严格夹在本组行带里 —— y0 不低于
        # "行带首行顶 - pad - 标题带"，y1 不超过 "行带末行底 + pad"。
        # 否则组的 pad/标题带会越过 lane 边界压到相邻分组（E11）。
        if g.lane:
            # 若组内有 span 成员跨越了行带边界（如纵向汇流的 MCU），行带夹紧会把标题带压进成员内部，
            # 此时放弃夹紧（该组本来就不是"行带独占"型分组）。
            _span_out = False
            for _sn in span_nodes:
                if _sn.group != gid:
                    continue
                _rs = _sn.span.get("rows") or []
                if _rs and (float(_rs[0]) < g.lane[0] - 1e-6 or float(_rs[-1]) > g.lane[1] + 1e-6):
                    _span_out = True
            _cand = [] if _span_out else [row_center[r] for r in row_center if g.lane[0] - 1e-6 <= r <= g.lane[1] + 1e-6]
            if _cand:
                lane_top = min(row_center[r] - lane_h.get(r, 0.0) / 2.0 for r in row_center
                               if g.lane[0] - 1e-6 <= r <= g.lane[1] + 1e-6)
                lane_bot = max(row_center[r] + lane_h.get(r, 0.0) / 2.0 for r in row_center
                               if g.lane[0] - 1e-6 <= r <= g.lane[1] + 1e-6)
                y0 = max(y0, lane_top - pad - (th if g.title else 0.0))
                y1 = min(y1, lane_bot + pad)
                # 标题带不得压进成员框：组框顶边必须 ≤ 成员框顶 - pad - 标题带。
                # （"能拉直就拉直"微调可能把成员上移几丝，之前只靠 lane 夹紧防不住——
                #  bms_board2 的"隔离通信"被上移 0.12in 后顶进了"隔离与主控"标题带。）
                if g.title:
                    _m_top2 = min(b.y for b in members)
                    y0 = min(y0, _m_top2 - pad - th)
        # 显式分组包围盒（g.span）：按列区间 [c0,c1] 取列外缘（左列左 + 右列右）作 x 范围，
        # 按行区间 [r0,r1] 取行带外缘作 y 范围，再与成员实际范围取并集——用于"分组与另一分组等宽/等高"。
        if g.span:
            cs = g.span.get("cols")
            rs = g.span.get("rows")
            sx0, sx1, sy0, sy1 = None, None, None, None
            if cs:
                ac = [v for v in cs if v is not None]
                if ac:
                    c0, c1 = max(0, int(ac[0])), min(ncols - 1, int(ac[-1]))
                    sx0 = col_x[c0]
                    sx1 = col_x[c1] + col_w[c1]
            if rs:
                ar = [v for v in rs if v is not None]
                if not ar:
                    ar = None
            if rs and ar:
                r0s, r1s = float(ar[0]), float(ar[-1])
                cand = [r for r in row_center if r0s - 1e-6 <= r <= r1s + 1e-6]
                if cand:
                    sy0 = min(row_center[r] - lane_h.get(r, 0.0) / 2.0 for r in cand)
                    sy1 = max(row_center[r] + lane_h.get(r, 0.0) / 2.0 for r in cand)
            if sx0 is not None:
                x0 = min(x0, sx0 - pad)
                x1 = max(x1, sx1 + pad)
            if sy0 is not None:
                y0 = min(y0, sy0 - pad - (th if g.title else 0.0))
                y1 = max(y1, sy1 + pad)
        gb = Box(x=x0, y=y0, w=x1 - x0, h=y1 - y0, name=gid, kind=g.kind, text=g.title,
                 dashed=g.dashed, group=g.parent, layer="group", data=dict(g.data))
        gbox[gid] = gb
        is_span_g = bool(g.span)
        groups_out.append({"id": gid, "title": g.title, "box": gb, "kind": g.kind,
                           "dashed": g.dashed, "depth": depth[gid], "parent": g.parent,
                           "span_g": is_span_g,
                           # 被某条边当作端点引用的分组 → 路由里当"端点实体"处理（不做穿框罚）
                           "group_entity": any(e.src == gid or e.dst == gid for e in spec.edges)})

    # ---- lane 夹紧后的越框兜底 ----
    # 带行带（lane）的分组，若成员被纵向挤开、越出了夹紧后的框（如同一 lane 里多模块共行，
    # 后一列模块被顺排顶到 lane 之外），把框向该侧扩到包住成员——但只在"不会因此与
    # 其他分组框交叠（E11）"时才扩（扩展被邻居挡住时宁可保持原样，由 lint 提示）。
    def _g_ancestors(gid: str):
        cur, out = gspec[gid].parent, set()
        while cur and cur not in out:
            out.add(cur)
            cur = gspec[cur].parent
        return out

    for gg in groups_out:
        gs0 = gspec.get(gg["id"])
        if gs0 is None or not gs0.lane:
            continue
        mem = [b for b in all_boxes if b.group == gg["id"]]
        if not mem:
            continue
        gb = gg["box"]
        m_top = min(b.y for b in mem)
        m_bot = max(b.y + b.h for b in mem)
        ttl_h = th if gs0.title else 0.0
        need_top = m_top - 0.04 - ttl_h
        need_bot = m_bot + 0.04
        if need_top >= gb.y and need_bot <= gb.y + gb.h:
            continue
        anc = _g_ancestors(gg["id"])
        sibs = [o["box"] for o in groups_out
                if o["id"] != gg["id"] and o["id"] not in anc
                and gg["id"] not in _g_ancestors(o["id"])]

        def _ov(a, b):
            return not (a.y + a.h <= b.y + 1e-6 or b.y + b.h <= a.y + 1e-6 or
                        a.x + a.w <= b.x + 1e-6 or b.x + b.w <= a.x + 1e-6)

        if need_top < gb.y:
            cand = Box(gb.x, need_top, gb.w, gb.y + gb.h - need_top)
            if not any(_ov(cand, ob) for ob in sibs):
                gb.h = gb.y + gb.h - need_top
                gb.y = need_top
        if need_bot > gb.y + gb.h:
            cand = Box(gb.x, gb.y, gb.w, need_bot - gb.y)
            if not any(_ov(cand, ob) for ob in sibs):
                gb.h = need_bot - gb.y

    # ---- 同列区间的"显式分组"强制等宽对齐（如 数据处理卡 ↔ 高性能服务器 上下等宽） ----
    # 同一 span.cols 的显式分组取并集 x 范围：x0 取最小、x1 取最大，保证严格等宽、左右对齐。
    by_cols: dict[tuple, list] = {}
    for g in groups_out:
        if g.get("span_g"):
            gs = gspec[g["id"]]
            cs = [v for v in (gs.span.get("cols") or []) if v is not None]
            if cs:
                by_cols.setdefault((int(cs[0]), int(cs[-1])), []).append(g)
    for key, gl in by_cols.items():
        if len(gl) < 2:
            continue
        x0 = min(g["box"].x for g in gl)
        x1 = max(g["box"].x + g["box"].w for g in gl)
        for g in gl:
            g["box"].x = x0
            g["box"].w = x1 - x0

    # 分组可能超出内容原点（向左/向上）——再归一化一次
    min_x2 = min([b.x for b in all_boxes] + [g["box"].x for g in groups_out])
    min_y2 = min([b.y for b in all_boxes] + [g["box"].y for g in groups_out])
    dx, dy = min_x2, min_y2
    if abs(dx) > 1e-9 or abs(dy) > 1e-9:
        for b in all_boxes:
            b.x -= dx
            b.y -= dy
        for g in groups_out:
            g["box"].x -= dx
            g["box"].y -= dy
        col_x = [x - dx for x in col_x]
        row_center = {r: v - dy for r, v in row_center.items()}

    # ---- 整板大边框（frame）：把全部模块/分组包在一张板卡轮廓里 ----
    frame_out = None
    if spec.frame:
        fspec = spec.frame if isinstance(spec.frame, dict) else {}
        fpad = float(fspec.get("pad", st["frame_pad"]))
        ftitle = str(fspec.get("title", "") or "")
        ftitle_h = float(fspec.get("title_h", 0.26)) if ftitle else 0.0
        fx0 = min([b.x for b in all_boxes] + [g["box"].x for g in groups_out]) - fpad
        fy0 = min([b.y for b in all_boxes] + [g["box"].y for g in groups_out]) - fpad - ftitle_h
        fx1 = max([b.x + b.w for b in all_boxes] + [g["box"].x + g["box"].w for g in groups_out]) + fpad
        fy1 = max([b.y + b.h for b in all_boxes] + [g["box"].y + g["box"].h for g in groups_out]) + fpad
        frame_out = {"box": Box(x=fx0, y=fy0, w=fx1 - fx0, h=fy1 - fy0, name="__frame__",
                                kind="frame", text=ftitle, layer="frame"),
                     "title": ftitle, "title_h": ftitle_h,
                     "fill": fspec.get("fill"), "stroke": fspec.get("stroke")}

    # ---- 内容包围盒与页面尺寸 ----
    extra_boxes = [g["box"] for g in groups_out] + ([frame_out["box"]] if frame_out else [])
    content_x0 = min([b.x for b in all_boxes] + [b.x for b in extra_boxes])
    content_y0 = min([b.y for b in all_boxes] + [b.y for b in extra_boxes])
    content_x1 = max([b.x + b.w for b in all_boxes] + [b.x + b.w for b in extra_boxes])
    content_y1 = max([b.y + b.h for b in all_boxes] + [b.y + b.h for b in extra_boxes])
    cw, ch = content_x1 - content_x0, content_y1 - content_y0

    legend_rect = None
    # ---- 页边距（先算，目标页适配与自适应都要用） ----
    show = spec.show or {}
    # 图要插入 Word 等文档：图题、图注默认不画（文档里有图号图名），
    # 图内信息（注释、图例）默认保留；需要独立成图时用 show 打开图题图注。
    show_title = bool(show.get("title", False))
    show_caption = bool(show.get("caption", False))
    show_notes = bool(show.get("notes", True))
    show_legend = bool(show.get("legend", True))
    # 底部预留高度：左下角图例 + 注释（上下堆叠，统一由页脚几何算出）
    from .render import legend_size, legend_items  # 延迟导入避免循环
    from .text import line_height_pt
    note_lh = line_height_pt(S.SIZE_NOTE) / 72.0
    note_h = note_lh * len(spec.notes) if (spec.notes and show_notes) else 0.0
    legend_h = legend_size(spec)[1] if (spec.legend and show_legend and legend_items(spec)) else 0.0
    side = float(st.get("side_margin", st["margin_x"]))
    bottom_gap = 0.20
    footer_h = bottom_gap + note_h
    if note_h:
        footer_h += 0.06
    if legend_h:
        footer_h += legend_h + (0.06 if note_h else 0.0)
    if spec.caption and show_caption:
        footer_h += 0.24
    footer_h += 0.14          # 内容与页脚之间的净空
    margin_x = st["margin_x"]
    margin_top = st["margin_top"] if show_title else 0.34
    margin_bottom = max(st["margin_bottom"] if show_caption else 0.30, footer_h)

    # 只缩放 render 用 st token 绘制的字号；图题/图注/注释是固定 pt（不计入缩放），
    # 避免"token 说 6.6pt、实际画 7.5pt"的名实不符。
    FONT_KEYS = ("font_size", "sub_size", "edge_size", "group_size")

    def _apply_scale(k: float) -> None:
        nonlocal content_x0, content_x1, content_y0, content_y1, cw, ch, st
        if abs(k - 1.0) <= 1e-3:
            return
        cx0 = (content_x0 + content_x1) / 2.0
        cy0 = (content_y0 + content_y1) / 2.0
        for b in all_boxes:
            b.w *= k; b.h *= k
            b.x = cx0 + (b.x - cx0) * k
            b.y = cy0 + (b.y - cy0) * k
            if b.size:
                b.size = max(6.0, b.size * k)
        for g in groups_out:
            gb = g["box"]
            gb.w *= k; gb.h *= k
            gb.x = cx0 + (gb.x - cx0) * k
            gb.y = cy0 + (gb.y - cy0) * k
        if frame_out:
            gb = frame_out["box"]
            gb.w *= k; gb.h *= k
            gb.x = cx0 + (gb.x - cx0) * k
            gb.y = cy0 + (gb.y - cy0) * k
        content_x0 = cx0 + (content_x0 - cx0) * k
        content_x1 = cx0 + (content_x1 - cx0) * k
        content_y0 = cy0 + (content_y0 - cy0) * k
        content_y1 = cy0 + (content_y1 - cy0) * k
        cw, ch = content_x1 - content_x0, content_y1 - content_y0
        st = dict(st)
        st["_scale"] = k
        for key in FONT_KEYS:
            st[key] = max(6.0, st[key] * k)
        # 内边距同步缩放：框宽 ×k、字号 ×k，但 pad_x/pad_y 若不缩，文字内宽（w - pad_x）
        # 就会相对变窄，原本刚好放下的标签（如"备份参考 10 MHz"）会被挤到折行。
        for key in ("pad_x", "pad_y"):
            if key in st:
                st[key] = max(0.02, st[key] * k)
        # 分组边距/标题带同样要随比例缩放：组框 bbox 已按 k 缩，若 group_pad 不缩，
        # 框→成员净距相对变宽，标题带被挤出可用区（capture_card 的 g_freq/g_dig 即此症）。
        for key in ("group_pad", "group_title_h"):
            if key in st:
                st[key] = max(0.02, st[key] * k)

    # ---- 整体缩放到目标宽高比（默认 16:10），保持居中 ----
    # 只调整"图的宽高比"，图保持自然尺寸（不压成 A4 页面）。
    # 插入 A4 页面后的可读性在末尾用 fit 指标评估。
    target_ar = float(st.get("aspect", 1.62)) if spec.auto_page else None
    if target_ar and cw > 0 and ch > 0:
        sx = sy = 1.0
        cur_ar = cw / ch
        if cur_ar > target_ar:
            sy = min(1.30, target_ar / cur_ar)
        elif cur_ar < target_ar:
            sx = min(1.30, target_ar / cur_ar)
        _apply_scale(min(max(min(sx, sy), 0.88), 1.25))
    if spec.auto_page:
        page_w = cw + 2 * margin_x
        page_h = ch + margin_top + margin_bottom
        # 最小尺寸不小于 4:3 小页，避免"太扁"
        page_w = max(page_w, 6.0)
        page_h = max(page_h, 3.2)
        off_x = (page_w - cw) / 2.0 - content_x0
        off_y = margin_top + (page_h - margin_top - margin_bottom - ch) / 2.0 - content_y0
    else:
        page_w, page_h = spec.page_w, spec.page_h
        if cw > page_w - 2 * 0.3 or ch > page_h - margin_top - margin_bottom:
            warnings.append("内容尺寸 %.2f×%.2f in 超出页面可用区域，建议改用 page:\"auto\""
                            % (cw, ch))
        off_x = (page_w - cw) / 2.0 - content_x0
        off_y = margin_top + max(0.0, (page_h - margin_top - margin_bottom - ch) / 2.0) - content_y0

    for b in all_boxes:
        b.x += off_x
        b.y += off_y
    for g in groups_out:
        g["box"].x += off_x
        g["box"].y += off_y
    if frame_out:
        frame_out["box"].x += off_x
        frame_out["box"].y += off_y
    col_x = [x + off_x for x in col_x]
    row_center = {r: v + off_y for r, v in row_center.items()}

    # ---- 宽箭头（block_arrow）定位：骑在两容器之间的缝正中，并收紧容器相向边 ----
    #  横向（默认）：{"shape":"block_arrow","between":["g_card","g_srv"], ...} 上下排列的两容器之间；
    #  竖向（"vertical":true）：{"between":["g_left","g_right"]} 左右排列的两容器之间——
    #  宽箭头是一根"竖向连接线"，带宽方向为水平，用来表示左右两个大框之间的连接关系。
    #  两种都只收容器相向边（不压内容），箭头居中于缝、两端空腔等长。
    bus_gap = float(st.get("bus_gap", 0.22))
    gcont: dict[str, tuple[float, float]] = {}
    for g in sorted(groups_out, key=lambda x: -x["depth"]):
        gid = g["id"]
        mem = [b for b in all_boxes if b.group == gid]
        mem += [gbox[cg.id] for cg in spec.groups if cg.parent == gid and cg.id in gbox]
        if mem:
            y0 = min(b.y for b in mem)
            y1 = max(b.y + b.h for b in mem)
            if gid in gcont:
                y0 = min(y0, gcont[gid][0]); y1 = max(y1, gcont[gid][1])
            gcont[gid] = (y0, y1)

    def _ref_box(ref: str):
        if ref in boxes:
            return boxes[ref]
        for g in groups_out:
            if g["id"] == ref:
                return g["box"]
        return None

    _gbox_ids = {id(g["box"]): g for g in groups_out}
    for n in spec.nodes:
        if n.shape != "block_arrow":
            continue
        b = boxes.get(n.id)
        refs = (n.data or {}).get("between")
        if b is None or not refs or len(refs) < 2:
            continue
        A, B = _ref_box(refs[0]), _ref_box(refs[1])
        if A is None or B is None:
            continue
        vert = bool((n.data or {}).get("vertical"))
        if vert:
            # 竖向宽箭头：两容器上下排列，箭头竖放、两端分别顶住上下两框的边
            # （宽 = 带宽方向水平厚度，长 = 缝高；x 居中于两框公共区间，y 填满缝）
            if B.y < A.y:
                A, B = B, A
            ga, gb_ = _gbox_ids.get(id(A)), _gbox_ids.get(id(B))
            pad = st["group_pad"]
            th_b = st["group_title_h"] if (gb_ is not None and gb_["title"]) else 0.0
            gap_hi = A.y + A.h          # 上框底边
            gap_lo = B.y                # 下框顶边
            mid = (gap_hi + gap_lo) / 2.0
            x0, x1 = max(A.x, B.x), min(A.x + A.w, B.x + B.w)
            if x1 > x0 + 0.2:
                b.x = (x0 + x1) / 2.0 - b.w / 2.0
            else:
                b.x = (A.cx + B.cx) / 2.0 - b.w / 2.0
            # 箭头落在缝里：两端各留一点净空（不贴边、不压容器）；长度按缝高自动填满
            gap = gap_lo - gap_hi
            if n.h is None:
                b.h = max(0.22, gap - 0.08)
            b.y = mid - b.h / 2.0
            continue
        if B.y < A.y:
            A, B = B, A
        mid = (A.y + A.h + B.y) / 2.0
        b.y = mid - b.h / 2.0
        x0, x1 = max(A.x, B.x), min(A.x + A.w, B.x + B.w)
        if x1 > x0 + 0.2:
            b.x = (x0 + x1) / 2.0 - b.w / 2.0
        else:
            b.x = (A.cx + B.cx) / 2.0 - b.w / 2.0
        # 收紧两个容器型分组的相向边（只收到内容外侧，不压内容）
        ga, gb_ = _gbox_ids.get(id(A)), _gbox_ids.get(id(B))
        if ga is not None and gb_ is not None:
            ca1 = gcont.get(ga["id"], (A.y, A.y + A.h))[1]
            cb0 = gcont.get(gb_["id"], (B.y, B.y + B.h))[0]
            pad = st["group_pad"]
            top_new = mid - bus_gap / 2.0
            bot_new = mid + bus_gap / 2.0
            if top_new > ca1 + pad and A.y + 0.1 < top_new < A.y + A.h:
                A.h = top_new - A.y
            th_b = st["group_title_h"] if gb_["title"] else 0.0
            if bot_new < cb0 - pad - th_b and B.y < bot_new < B.y + B.h - 0.05:
                B.h = (B.y + B.h) - bot_new
                B.y = bot_new

    # ---- 能拉直就拉直（最终坐标上做）：端口几乎对齐（差 ≤0.20in）时微移节点，使连线成为 0 折直线 ----
    # 只移动"该侧单端口"的节点（多端口组整组端口对称，不能拆），不得与其他节点重叠，
    # 也不得越出页面。放在缩放/偏移之后做，避免缩放把微移量又缩回去。
    try:
        from .route import assign_ports as _ap
    except Exception:
        _ap = None
    if _ap is not None:
        for _round in range(3):
            ports = _ap(spec, boxes, lr, groups_out)
            moved_any = False
            for e in spec.edges:
                if e.src in span_ids or e.dst in span_ids:
                    continue
                if e.src not in boxes or e.dst not in boxes:
                    continue     # 分组端点（g_card ↔ g_srv 等）不参与节点微调
                pe, pi = ports["E:" + e.key], ports["I:" + e.key]
                same_axis = (pe.side in ("top", "bottom")) == (pi.side in ("top", "bottom"))
                if not same_axis:
                    continue
                vertical = pe.side in ("top", "bottom")
                delta = (pi.x - pe.x) if vertical else (pi.y - pe.y)
                if not (1e-4 < abs(delta) <= 0.20):
                    continue
                ge = [p for p in ports.values() if p.node == pe.node and p.side == pe.side]
                gi = [p for p in ports.values() if p.node == pi.node and p.side == pi.side]
                if len(ge) == 1 and len(gi) > 1:
                    target_node, d = pe.node, delta
                elif len(gi) == 1 and len(ge) > 1:
                    target_node, d = pi.node, -delta
                elif len(ge) == 1 and len(gi) == 1:
                    target_node, d = pi.node, -delta
                else:
                    continue
                b = boxes[target_node]
                nx = b.x + (d if vertical else 0.0)
                ny = b.y + (0.0 if vertical else d)
                if nx < 0.15 or ny < 0.15 or nx + b.w > page_w - 0.15 or ny + b.h > page_h - 0.15:
                    continue
                # 不得越出所属分组框（否则节点会压在组框边线上 / 跑出组框——如"控制接口 SPI"压边）
                _gb = next((g["box"] for g in groups_out if g["id"] == b.group), None)
                if _gb is not None and b.group:
                    if nx < _gb.x + 0.02 or ny < _gb.y + 0.02 or \
                       nx + b.w > _gb.x + _gb.w - 0.02 or ny + b.h > _gb.y + _gb.h - 0.02:
                        continue
                    # 不得顶进分组标题带（组框顶部给标题留的那一条）：微调上移会把成员框
                    # 推到标题文字下面（bms_board2 的"隔离通信"顶部 0.888 < 标题带底 0.978）。
                    # 注意：这里必须用「整条标题带」而不是只判标题文字矩形——组标题的位置
                    # （title_x）在路由阶段才定，布局时还不知道；只判文字矩形会放进
                    # "成员上移后挤到标题同一带、标题被迫搬家或压框"的情况。
                    _gdat = next((g for g in groups_out if g["id"] == b.group), None)
                    if _gdat is not None and _gdat.get("title"):
                        _band = _gb.y + st["group_pad"] + max(0.15, st["group_size"] / 72.0 * 1.55)
                        if ny < _band + 0.02:
                            # 放行条件（同时满足）：
                            #   a) 该节点是「叶子」（全图只挂一条边，如 bms_board 的 CAN 收发器）：
                            #      上移只牵动这一条线，拉直收益明确、不会波及别的走线；
                            #   b) 上移后不与组标题默认左上角文字矩形相交。
                            # 多边节点（如 servo_drive_unit 的 pwm/mcu）上移会改变整组端口的 y
                            # 并把别的走线挤成交叉（实测 1→2 处），仍按整条标题带拦住。
                            _deg = sum(1 for _e in spec.edges
                                       if _e.src == target_node or _e.dst == target_node)
                            if _deg != 1:
                                continue
                            _gsize = st.get("group_size", 8.0)
                            _ttw = min(text_width_in(_gdat["title"], _gsize) + 0.10, _gb.w - 0.10)
                            _tx0 = _gb.x + 0.05
                            _tx1 = _tx0 + _ttw
                            _tty0 = _gb.y + 0.025
                            _tty1 = _tty0 + max(0.15, _gsize / 72.0 * 1.55)
                            if (nx < _tx1 + 0.02 and nx + b.w + 0.02 > _tx0 and
                                    ny < _tty1 + 0.02 and ny + b.h + 0.02 > _tty0):
                                continue
                # 横向微移不得伸出本列"核心带"（同列其他节点的 x 并集）：伸出会把列间间隙
                # 切成两段、打散并行车道，使右侧多条控制线叠成一根（trig 右移 0.13in 即此症）。
                if vertical and d != 0.0:
                    _c = col.get(target_node)
                    _sib = [ob for o, ob in boxes.items()
                            if o != target_node and col.get(o) == _c]
                    if _sib:
                        _bl = min(ob.x for ob in _sib)
                        _br = max(ob.x + ob.w for ob in _sib)
                        if nx < _bl - 0.005 or nx + b.w > _br + 0.005:
                            continue
                ok = True
                for other, ob in boxes.items():
                    if other == target_node:
                        continue
                    if nx < ob.x + ob.w + 0.06 and nx + b.w + 0.06 > ob.x and \
                       ny < ob.y + ob.h + 0.06 and ny + b.h + 0.06 > ob.y:
                        ok = False
                        break
                if ok:
                    b.x, b.y = nx, ny
                    moved_any = True
            if not moved_any:
                break
        if _round > 0:
            # 组框随节点微移重新贴合（只扩不缩，保证标题与边距）
            pass

    # 图例位置：页面左下角，注释上方（二者左对齐，紧贴页面底部）
    if spec.legend and show_legend and legend_items(spec):
        lw, lh = legend_size(spec)
        base = page_h - bottom_gap - (0.24 if (spec.caption and show_caption) else 0.0) - note_h
        ly = base - (0.06 if note_h else 0.0) - lh
        lx = side
        legend_rect = (lx, ly, lw, lh)
    if spec.notes and show_notes:
        st = dict(st)
        st["side_margin"] = side

    # ---- 插入目标页面的可读性评估（只评估，不改页面尺寸） ----
    if spec.target_page:
        tw, th = spec.target_page
        inset = float(st.get("insert_inset", 0.6))    # 文档页边距（约 1.5 cm）
        avail_w, avail_h = tw - 2 * inset, th - 2 * inset
        k = min(avail_w / page_w, avail_h / page_h) if page_w > 0 and page_h > 0 else 1.0
        k = min(k, 1.0)
        fit = {
            "target": (round(tw, 2), round(th, 2)),
            "avail": (round(avail_w, 2), round(avail_h, 2)),
            "scale": round(k, 3),
            "node_pt": round(st["font_size"] * k, 2),
            "sub_pt": round(st["sub_size"] * k, 2),
            "edge_pt": round(st["edge_size"] * k, 2),
            "group_pt": round(st["group_size"] * k, 2),
        }
        st = dict(st)
        st["_fit"] = fit
        if fit["node_pt"] < 6.5 or fit["edge_pt"] < 6.0:
            warnings.append(
                "插入 %.0f×%.0f mm 页面后主字号仅 %.1fpt（标注 %.1fpt，<6.5pt）："
                "建议减小行/列间距、删减模块，或改用更宽的页面"
                % (tw * 25.4, th * 25.4, fit["node_pt"], fit["edge_pt"]))

    return LayoutResult(
        page_w=round(page_w, 3), page_h=round(page_h, 3),
        nodes=boxes, groups=groups_out,
        col_x=col_x, col_w=col_w,
        row_y=[row_center[r] for r in sorted(row_center)],
        row_h=[row_h.get(r, 0.0) for r in sorted(row_center)],
        style=st, warnings=warnings, legend_rect=legend_rect, frame=frame_out,
    )
