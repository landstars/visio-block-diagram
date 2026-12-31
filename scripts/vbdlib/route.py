# -*- coding: utf-8 -*-
"""正交布线器。

核心约定（对应需求 3/4/5）：
  1. 端口：同一条边上的多条连线等间距、关于边框中心对称；顺序按对端中心坐标排序，
     避免扇形交叉。
  2. 候选路径：直线（0 折）→ L（1 折）→ Z（2 折）→ U（3 折以上绕行），全部横平竖直。
  3. 代价评分：长度 + 拐点惩罚 + 交叉惩罚 + 共线重叠惩罚 + 贴框惩罚 + 逆主方向惩罚。
  4. 逐条贪心：先布"确定性高"的短直连，后布长跨列线，每条都与已布线比较。
  5. 每条边输出单一 polyline（一次成型的多段线形状，不是多条线拼接）。
"""

from __future__ import annotations

from dataclasses import dataclass, field
import math

from . import style as S
from .geom import (Box, bends, polyline_length, seg_h, seg_hits_box, seg_intersect,
                   seg_v, segs_overlap, simplify_polyline)
from .model import EdgeSpec, Spec
from .text import text_width_in

STUB = 0.26            # 出线/入线最短直段（英寸）——箭头本身约 0.17in，必须留出可见直杆
CLEAR = 0.045          # 走线距框体最小净空
BEND_COST = 0.30       # 每个拐点折合长度（英寸）
CROSS_COST = 2.20      # 每次交叉折合长度
OVERLAP_COST = 3.50    # 共线重叠折合长度
BOX_PENALTY = 8.0      # 贴近框体（非端点框）
WRONG_DIR_COST = 0.55  # 逆主方向走线
OFFSET_COST = 0.06     # 偏离推荐通道（gap 中心）的惩罚系数
JOG_COST = 0.45        # 入口/出口处「先横后竖」的小折（J 形）：工程图里不美观
SHORT_STUB_COST = 3.2  # 首末直段过短（横向折线贴箭头）：视觉上箭头"顶"在折线上
NEAR_PARALLEL_COST = 2.6   # 平行贴线（间距 <0.10in 且投影重叠）：视觉上糊成一根线/重影


@dataclass
class Port:
    x: float
    y: float
    side: str
    node: str
    edge_key: str
    idx: int = 0
    bar: bool = False        # 总线横条（span 节点）上的"对齐落点"端口：不参与等间距/对称检查


@dataclass
class Route:
    edge: EdgeSpec
    points: list
    label_xy: tuple | None = None
    label_anchor: str = "start"
    color: str = "#1D1D1F"
    width: float = 1.0
    dashed: bool = False
    arrow: str = "end"


# ---------------------------------------------------------------------------
# 端口分配
# ---------------------------------------------------------------------------
def _side_axis(box: Box, side: str) -> tuple[float, float, float, float]:
    """返回该边的 (固定坐标, 起点, 终点, 法向符号)。"""
    if side == "left":
        return box.x, box.y, box.y + box.h, -1.0
    if side == "right":
        return box.x + box.w, box.y, box.y + box.h, 1.0
    if side == "top":
        return box.y, box.x, box.x + box.w, -1.0
    return box.y + box.h, box.x, box.x + box.w, 1.0


def _decide_sides(e: EdgeSpec, sb: Box, db: Box, lr: bool) -> tuple[str, str]:
    if e.exit and e.enter:
        return e.exit, e.enter
    dx = db.cx - sb.cx
    dy = db.cy - sb.cy
    # 上下对齐（水平投影大幅重叠，如"模块 → 横向总线横条"）时优先竖直接入：
    # 源在目标上方且 x 区间重叠过半 → bottom→top，反之 top→bottom。
    # 否则中心 x 稍有偏移就会错选 right→left，线被迫绕到侧面再折回来。
    x_ov = min(sb.x + sb.w, db.x + db.w) - max(sb.x, db.x)
    min_w = max(0.05, min(sb.w, db.w))
    # 宽对齐：x 区间完全被包含（如 "模块 → 总线横条"：源是横条上的窄模块，目标是大横条）
    covered = x_ov > 0.85 * min_w
    if (x_ov > 0.5 * min_w and abs(dy) > 0.18 and abs(dx) <= max(sb.w, db.w) * 0.5 + 0.05) or \
       (covered and abs(dy) > 0.18):
        if e.exit and not e.enter:
            return e.exit, ("bottom" if dy > 0 else "top")
        return ("bottom", "top") if dy > 0 else ("top", "bottom")
    if lr:
        if abs(dx) > 0.18:
            return ("right", "left") if dx > 0 else ("left", "right")
        if e.exit and not e.enter:
            return e.exit, ("bottom" if dy > 0 else "top")
        return ("bottom", "top") if dy > 0 else ("top", "bottom")
    if abs(dy) > 0.18:
        return ("bottom", "top") if dy > 0 else ("top", "bottom")
    if e.exit and not e.enter:
        return e.exit, ("right" if dx > 0 else "left")
    return ("right", "left") if dx > 0 else ("left", "right")


def assign_ports(spec: Spec, nodes: dict[str, Box], lr: bool,
                 groups: list | None = None) -> dict[str, Port]:
    """给每条边分配 (exit port, enter port)。

    同一条边上的「出线」与「入线」端口放在一起统一排布：等间距、关于边框中心对称，
    顺序按对端中心坐标排序。否则一条边的出端口与入端口会各自居中而重合（两线叠在一起）。
    端点可以是节点，也可以是分组（groups 里的 box）——后者用于"整卡 ↔ 服务器"这类
    以分组轮廓为端点的总线箭头。
    """
    nodes = dict(nodes)
    for g in (groups or []):
        nodes.setdefault(g["id"], g["box"])
        # 组框 name 固定为 gid：assign_ports 输出的 Port.node 会被 route_edges 当作
        # boxes_all 的键反查（exit_on/enter_on="group" 时端点就是组框），name 为空会查不到。
        try:
            g["box"].name = g["id"]
        except Exception:
            pass
    # 端点落点：默认落在器件自身边框；exit_on/enter_on == "group" 时改为落在
    # 「所属分组」的边框上（工程图惯例：对外接口线常从模块外框引出，线更短、少拐弯）。
    _node_group = {nid: getattr(b, "group", None) for nid, b in nodes.items()}
    _gbox = {g["id"]: g["box"] for g in (groups or [])}
    _end_box: dict[str, Box] = {}     # "E:key" / "I:key" -> 落点框

    def _end_key(nid: str, on: str | None) -> str:
        if on == "group":
            gid = _node_group.get(nid)
            if gid and gid in _gbox:
                return gid
        return nid

    def _end_box_of(nid: str, on: str | None) -> Box:
        return nodes[_end_key(nid, on)]

    # (端点id, side) -> [(edge_key, other_center, is_exit)]
    side_items: dict[tuple, list[tuple]] = {}
    for e in spec.edges:
        sb, db = nodes[e.src], nodes[e.dst]
        # 落点框：默认是器件自身框；exit_on/enter_on == "group" 时改用所属分组框
        sb_eff = _end_box_of(e.src, getattr(e, "exit_on", None))
        db_eff = _end_box_of(e.dst, getattr(e, "enter_on", None))
        _end_box["E:" + e.key] = sb_eff
        _end_box["I:" + e.key] = db_eff
        ex, en = _decide_sides(e, sb_eff, db_eff, lr)
        ex_vert = ex in ("left", "right")
        en_vert = en in ("left", "right")
        side_items.setdefault((_end_key(e.src, getattr(e, "exit_on", None)), ex), []).append(
            (e.key, db_eff.cy if ex_vert else db_eff.cx, True))
        side_items.setdefault((_end_key(e.dst, getattr(e, "enter_on", None)), en), []).append(
            (e.key, sb_eff.cy if en_vert else sb_eff.cx, False))

    ports: dict[str, Port] = {}

    def place(node: str, side: str, items: list[tuple]) -> None:
        box = nodes[node]
        fixed, lo, hi, _n = _side_axis(box, side)
        length = hi - lo
        # 显式指定的端口位置（exit_at/enter_at，0~1）：不参与"居中/等间距"排布，
        # 直接落在指定位置；其余自动端口仍按居中、等间距、关于中心对称排布。
        explicit: dict[str, float] = {}
        auto_items: list[tuple] = []
        edge_map = {e.key: e for e in spec.edges}
        for it in items:
            key, _c, is_exit = it
            e = edge_map.get(key)
            at = (e.exit_at if is_exit else e.enter_at) if e is not None else None
            if at is not None:
                explicit[key] = at
            else:
                auto_items.append(it)
        # 先按对端坐标排；同坐标时出线在前（出线更靠"外侧"端）
        auto_items = sorted(auto_items, key=lambda t: (round(t[1], 3), t[0]))
        is_bar = bool(box.data.get("span")) and side in ("top", "bottom")
        n = len(auto_items)
        if n > 0 and is_bar:
            # 总线横条（span 节点）：上/下边每条连线对齐到对端中心 x（垂直直落 0 折）。
            # 若两条边的对端中心几乎相同（例如同一列上下两个模块都挂在横条上），
            # 直接对齐会让两条线共用一段竖线（E2 共线重叠）——此时按 MIN_BAR_GAP 左右错开。
            raw = []
            for i, (key, other_c, is_exit) in enumerate(auto_items):
                raw.append([other_c, key, is_exit])
            raw.sort(key=lambda t: (t[0], t[1]))
            MIN_BAR_GAP = 0.13
            for i in range(1, len(raw)):
                if raw[i][0] - raw[i - 1][0] < MIN_BAR_GAP:
                    raw[i][0] = raw[i - 1][0] + MIN_BAR_GAP
            # 整体夹回横条范围；若被挤到越界则整体平移
            overflow = raw[-1][0] - (hi - 0.05)
            if overflow > 0:
                for t in raw:
                    t[0] -= overflow
            for i, (pos_c, key, is_exit) in enumerate(raw):
                pos = max(lo + 0.05, min(hi - 0.05, pos_c))
                p = Port(x=pos, y=fixed, side=side, node=node, edge_key=key, idx=i, bar=True)
                if is_exit:
                    ports["E:" + key] = p
                else:
                    ports["I:" + key] = p
        elif n > 0:
                # 等间距、关于中心对称：间距取「期望 0.26in」与「不超出边长的上限」中的较小者
                max_sp = max(0.10, (length - 0.16) / max(n, 1))
                sp = min(0.26, max_sp)
                center = (lo + hi) / 2.0
                for i, (key, _c, is_exit) in enumerate(auto_items):
                    off = (i - (n - 1) / 2.0) * sp
                    pos = center + off
                    if side in ("left", "right"):
                        p = Port(x=fixed, y=pos, side=side, node=node, edge_key=key, idx=i)
                    else:
                        p = Port(x=pos, y=fixed, side=side, node=node, edge_key=key, idx=i)
                    if is_exit:
                        ports["E:" + key] = p
                    else:
                        ports["I:" + key] = p
        for key, at in explicit.items():
            if isinstance(at, str) and at.startswith("part"):
                # 容器分区内定位："part0" / "part0:0.8"（第 0 个分区；frac 为分区内的纵向比例，默认 0.5）
                body = at[4:]
                frac = 0.5
                if ":" in body:
                    body, fr = body.split(":", 1)
                    try:
                        frac = float(fr)
                    except ValueError:
                        frac = 0.5
                try:
                    idx = int(body or 0)
                except ValueError:
                    idx = 0
                parts = (box.data or {}).get("parts") or []
                total = sum(float(p.get("weight", 1.0)) for p in parts) or 1.0
                acc = 0.0
                p_y0 = box.y
                p_y1 = box.y + box.h
                for i, p in enumerate(parts):
                    wt = float(p.get("weight", 1.0)) / total
                    if i == idx:
                        p_y0 = box.y + box.h * acc
                        p_y1 = box.y + box.h * (acc + wt)
                        break
                    acc += wt
                y_target = p_y0 + max(0.0, min(1.0, frac)) * (p_y1 - p_y0)
                if side in ("left", "right"):
                    p = Port(x=fixed, y=y_target, side=side, node=node, edge_key=key, idx=0)
                else:
                    x_target = p_y0 + max(0.0, min(1.0, frac)) * (p_y1 - p_y0)
                    p = Port(x=x_target, y=fixed, side=side, node=node, edge_key=key, idx=0)
                is_exit = key in {t[0] for t in items if t[2]}
                if is_exit:
                    ports["E:" + key] = p
                else:
                    ports["I:" + key] = p
                continue
            if isinstance(at, str) and at == "align":
                # 对齐对端：优先用对端已解析好的端口坐标（使连线 0 折直线）；
                # 对端也是 align（或没有端口）时退化为对端框中心。
                e = edge_map.get(key)
                is_exit = key in {t[0] for t in items if t[2]}
                other_id = (e.dst if is_exit else e.src) if e else None
                other_key = ("I:" if is_exit else "E:") + key
                target = None
                if other_key in ports:
                    op = ports[other_key]
                    target = op.y if side in ("left", "right") else op.x
                else:
                    ob = nodes.get(other_id) if other_id else None
                    if ob is not None:
                        target = ob.cy if side in ("left", "right") else ob.cx
                if target is not None and length > 1e-6:
                    at = max(0.02, min(0.98, (target - lo) / length))
                else:
                    at = 0.5
            pos = lo + max(0.0, min(1.0, at)) * length
            is_exit = key in {t[0] for t in items if t[2]}
            _fkey = ("E:" + key) if is_exit else ("I:" + key)
            _fnode = _end_box[_fkey].name if _fkey in _end_box else node
            if side in ("left", "right"):
                p = Port(x=fixed, y=pos, side=side, node=_fnode, edge_key=key, idx=0)
            else:
                p = Port(x=pos, y=fixed, side=side, node=_fnode, edge_key=key, idx=0)
            if is_exit:
                ports["E:" + key] = p
            else:
                ports["I:" + key] = p

    # 两遍：第一遍 align 端口退化为对端框中心，第二遍用对端已解析的端口坐标 → 真对齐（0 折直线）
    for _pass in range(2):
        for (node, side), items in side_items.items():
            place(node, side, items)
    return ports


# ---------------------------------------------------------------------------
# 候选路径生成
# ---------------------------------------------------------------------------
def _dir(side: str) -> tuple[float, float]:
    return {"left": (-1, 0), "right": (1, 0), "top": (0, -1), "bottom": (0, 1)}[side]


def _candidate_mids_x(p0, p1, ex, en, nodes, lr, corridors_x):
    """H-V-H 的中间 x 候选（在两端点之间取中线/等分点/框间通道）。"""
    xs = []
    a, b = sorted((p0[0], p1[0]))
    lo, hi = a + 0.02, b - 0.02
    if hi - lo < 0.06:
        return xs
    xs.append((lo + hi) / 2.0)
    for t in (0.34, 0.66):
        xs.append(lo + t * (hi - lo))
    for cx in corridors_x:
        if lo <= cx <= hi:
            xs.append(cx)
    xs.sort()
    out = []
    for x in xs:
        if not out or abs(x - out[-1]) > 0.04:
            out.append(x)
    return out


def _candidate_mids_y(p0, p1, corridors_y):
    ys = []
    a, b = sorted((p0[1], p1[1]))
    lo, hi = a + 0.02, b - 0.02
    if hi - lo >= 0.06:
        ys.append((lo + hi) / 2.0)
        for t in (0.34, 0.66):
            ys.append(lo + t * (hi - lo))
    for cy in corridors_y:
        ys.append(cy)
    ys.sort()
    out = []
    for y in ys:
        if not out or abs(y - out[-1]) > 0.04:
            out.append(y)
    return out


def _gen_candidates(e: EdgeSpec, sb: Box, db: Box, pe: Port, pi: Port,
                    nodes: dict[str, Box], lr: bool,
                    corridors_x: list[float], corridors_y: list[float],
                    stub: float = STUB) -> list[list]:
    """生成候选折线（含两端 stub）。"""
    cands: list[list] = []
    ex, en = pe.side, pi.side
    de = _dir(ex)
    dn = _dir(en)
    # 出/入 stub 长度：直连时为 0，否则至少 STUB
    p0 = (pe.x, pe.y)
    p1 = (pi.x, pi.y)

    def add(pts):
        pts = simplify_polyline(pts)
        if len(pts) < 2:
            return
        for i in range(len(pts) - 1):
            if not (seg_h(pts[i], pts[i + 1]) or seg_v(pts[i], pts[i + 1])):
                return
        # 端口方向合法性：出线边决定首段走向，入线边决定末段走向。
        # 例：从左边进入方框，最后一段必须是水平线；否则会沿方框边框竖直走，糊成一条边。
        first = pts[1]
        last = pts[-2]
        if ex in ("left", "right") and abs(first[1] - pts[0][1]) > 1e-6:
            return
        if ex in ("top", "bottom") and abs(first[0] - pts[0][0]) > 1e-6:
            return
        if en in ("left", "right") and abs(last[1] - pts[-1][1]) > 1e-6:
            return
        if en in ("top", "bottom") and abs(last[0] - pts[-1][0]) > 1e-6:
            return
        cands.append(pts)

    # 0 折：两端在同一直线上且方向相对
    aligned_h = abs(p0[1] - p1[1]) < 1e-4 and ex in ("left", "right") and en in ("left", "right")
    aligned_v = abs(p0[0] - p1[0]) < 1e-4 and ex in ("top", "bottom") and en in ("top", "bottom")
    if aligned_h or aligned_v:
        # 方向必须一致朝向对方
        if aligned_h:
            ok = (p1[0] - p0[0]) * de[0] > 0 and (p0[0] - p1[0]) * dn[0] > 0
        else:
            ok = (p1[1] - p0[1]) * de[1] > 0 and (p0[1] - p1[1]) * dn[1] > 0
        if ok:
            add([p0, p1])

    # 端点逃生点（stub）
    E = (p0[0] + de[0] * stub, p0[1] + de[1] * stub)
    I = (p1[0] + dn[0] * stub, p1[1] + dn[1] * stub)

    # 1) HV 形：出 → 横向 → 纵向 → 入（H-V-H / H-V）
    add([p0, E, (I[0], E[1]), I, p1])
    # 2) VH 形：出 → 纵向 → 横向 → 入（V-H-V / V-H）
    add([p0, E, (E[0], I[1]), I, p1])
    # 2b) 纯 L 形：直接以端口坐标作拐点（不经过 stub），用于端口几乎对齐的短距离
    add([p0, (p1[0], p0[1]), p1])
    add([p0, (p0[0], p1[1]), p1])

    # 3) H-V-H：中间竖线 x 候选（两端都为横向边时最自然）
    # 两个来源：
    #   a) 经典：竖线落在两 stub 端点之间（E/I 区间中线、等分点、区间内通道）；
    #   b) 同侧并行分离：竖线落在"出/入端口所在列间隙"的任一通道（含 stub 区间之外），
    #      并允许不经过 stub 的直接 Z 形——同侧多根线（如 4 根右侧控制线都从右进 FPGA）
    #      各占一条车道，才不会叠成一根竖线。
    _mids = set(round(x, 4) for x in _candidate_mids_x(E, I, ex, en, nodes, lr, corridors_x))
    # b) 出/入两边同向（都是 left/right 或都是 top/bottom）：整段框间隙通道都可作竖线候选
    if ex in ("left", "right") and en in ("left", "right"):
        _span_lo = min(E[0], I[0], p0[0], p1[0]) - 0.5
        _span_hi = max(E[0], I[0], p0[0], p1[0]) + 0.5
        for cx in corridors_x:
            if _span_lo <= cx <= _span_hi:
                _mids.add(round(cx, 4))
    elif ex in ("top", "bottom") and en in ("top", "bottom"):
        _span_lo = min(E[0], I[0], p0[0], p1[0]) - 0.5
        _span_hi = max(E[0], I[0], p0[0], p1[0]) + 0.5
        for cx in corridors_x:
            if _span_lo <= cx <= _span_hi:
                _mids.add(round(cx, 4))

    _mids = sorted(_mids)
    for mx in _mids:
        # a) 经典路径：p0 → E → 竖线 → I → p1
        add([p0, E, (mx, E[1]), (mx, I[1]), I, p1])
        # b) 直接 Z 形：p0 → (mx, p0.y) → (mx, p1.y) → p1（无 stub，竖线可落整间隙任何车道）
        if ex in ("left", "right") and en in ("left", "right"):
            add([p0, (mx, p0[1]), (mx, p1[1]), p1])
        elif ex in ("top", "bottom") and en in ("top", "bottom"):
            add([p0, (p0[0], mx), (p1[0], mx), p1])
    # 4) V-H-V：中间横线 y 候选（两端都为纵向边时最自然）
    for my in _candidate_mids_y(E, I, corridors_y):
        add([p0, E, (E[0], my), (I[0], my), I, p1])
    # 5) 4 折绕行：出 → 纵向通道 → 横向 → 纵向 → 入 / 出 → 横向通道 → 纵向 → 横向 → 入
    for my in corridors_y:
        for mx in corridors_x:
            add([p0, E, (E[0], my), (mx, my), (mx, I[1]), I, p1])
            add([p0, E, (mx, E[1]), (mx, my), (I[0], my), I, p1])
    return cands


# ---------------------------------------------------------------------------
# 代价评分
# ---------------------------------------------------------------------------
def _path_cost(pts, sb: Box, db: Box, all_nodes: dict[str, Box], placed: list[list],
               lr: bool, ex: str, en: str, keepouts: list | None = None) -> float:
    cost = polyline_length(pts)
    nb = bends(pts)
    cost += nb * BEND_COST
    # 小拐弯惩罚：长度 < 0.28in 的中间段看起来像"抖一下"，尽量避免。
    # 注意 i 取到 len-2：末段（入线短段）过短也会让"横向折线贴着箭头"，同样罚。
    for i in range(len(pts) - 1):
        seg_len = abs(pts[i + 1][0] - pts[i][0]) + abs(pts[i + 1][1] - pts[i][1])
        if seg_len < 0.28 and 0 < i < len(pts) - 1:
            cost += 0.9 * (0.28 - seg_len) / 0.28 + 0.35
    # 端口处小折（J 形）惩罚：出线边法向是横/竖，首段却先沿另一个方向走 → "先横后竖"的小拐弯
    def _is_jog(a, b, side):
        dx = abs(b[0] - a[0])
        dy = abs(b[1] - a[1])
        if side in ("left", "right"):
            return dx < 1e-6 and dy > 1e-6      # 水平边却先竖走
        return dy < 1e-6 and dx > 1e-6          # 垂直边却先横走

    if len(pts) >= 3:
        if _is_jog(pts[0], pts[1], ex) and (abs(pts[1][0] - pts[0][0]) + abs(pts[1][1] - pts[0][1])) < 0.42:
            cost += JOG_COST
        if _is_jog(pts[-1], pts[-2], en) and (abs(pts[-1][0] - pts[-2][0]) + abs(pts[-1][1] - pts[-2][1])) < 0.42:
            cost += JOG_COST
    # 端口处首末直段过短（<0.26in）：折线会贴着箭头/边框，视觉上"箭头顶在折线上"
    for i in (0, len(pts) - 2):
        if 0 <= i < len(pts) - 1:
            seg_len = abs(pts[i + 1][0] - pts[i][0]) + abs(pts[i + 1][1] - pts[i][1])
            if 0 < seg_len < 0.26:
                cost += SHORT_STUB_COST * (0.26 - seg_len) / 0.26 + 0.6
    # 折线中心对称：Z 形（3 段）时中间段应落在两端口正中，否则左右两段不等长、视觉偏心。
    # 但本项封顶：居中只是"锦上添花"，偏心的 Z 形（2 折）仍远好过为居中而多绕 2 折的
    # 阶梯线（4 折差 0.6）；封顶值取略小于 2 个拐点代价，保证"能 Z 就 Z"。
    ZCENTER_CAP = 0.55
    if len(pts) == 4:
        a, b = pts[0], pts[-1]
        if seg_h(pts[0], pts[1]) and seg_v(pts[1], pts[2]) and seg_h(pts[2], pts[3]):
            mid_x = pts[1][0]
            want = (a[0] + b[0]) / 2.0
            cost += min(ZCENTER_CAP, abs(mid_x - want) * 2.6)
        elif seg_v(pts[0], pts[1]) and seg_h(pts[1], pts[2]) and seg_v(pts[2], pts[3]):
            mid_y = pts[1][1]
            want = (a[1] + b[1]) / 2.0
            cost += min(ZCENTER_CAP, abs(mid_y - want) * 2.6)
    # 4 折以上（含 U 形绕行）：要求"先到位再横走"，不允许出现"先横一点再竖走再横"的台阶
    if len(pts) >= 5:
        # 首段之后紧跟一小段横/竖（台阶）→ 视觉上像多了一个小拐弯
        for i in range(1, len(pts) - 2):
            L = abs(pts[i + 1][0] - pts[i][0]) + abs(pts[i + 1][1] - pts[i][1])
            if L < 0.30:
                cost += 1.6
    # 绕远惩罚：候选总长 > 1.6 × 端点曼哈顿距离 → 逐步加罚；横向越出端点区间（绕页面外侧）
    # 额外重罚。ST 图里"先退到页面最左再折回来"这种大回环就是本项要治的病。
    _xs = [p[0] for p in pts]
    _ys = [p[1] for p in pts]
    _dx = abs(pts[-1][0] - pts[0][0])
    _dy = abs(pts[-1][1] - pts[0][1])
    _man = _dx + _dy
    _len = sum(abs(pts[i + 1][0] - pts[i][0]) + abs(pts[i + 1][1] - pts[i][1])
               for i in range(len(pts) - 1))
    if _man > 0.05 and _len > 1.6 * _man:
        cost += min(8.0, (_len - 1.6 * _man) * 1.1)
    _lo_x, _hi_x = min(pts[0][0], pts[-1][0]), max(pts[0][0], pts[-1][0])
    _lo_y, _hi_y = min(pts[0][1], pts[-1][1]), max(pts[0][1], pts[-1][1])
    for _p in pts:
        if _p[0] < _lo_x - 0.55 or _p[0] > _hi_x + 0.55:
            cost += 1.4
        if _p[1] < _lo_y - 0.55 or _p[1] > _hi_y + 0.55:
            cost += 1.4

    # 主方向逆行惩罚
    if lr:
        dx_total = pts[-1][0] - pts[0][0]
        for i in range(len(pts) - 1):
            seg = pts[i + 1][0] - pts[i][0]
            if dx_total > 0 and seg < -0.02:
                cost += WRONG_DIR_COST + abs(seg) * 0.5
            if dx_total < 0 and seg > 0.02:
                cost += WRONG_DIR_COST + abs(seg) * 0.5
    else:
        dy_total = pts[-1][1] - pts[0][1]
        for i in range(len(pts) - 1):
            seg = pts[i + 1][1] - pts[i][1]
            if dy_total > 0 and seg < -0.02:
                cost += WRONG_DIR_COST + abs(seg) * 0.5
            if dy_total < 0 and seg > 0.02:
                cost += WRONG_DIR_COST + abs(seg) * 0.5

    # 穿框检查（首末段允许贴近自身框体）
    segs = [(pts[i], pts[i + 1]) for i in range(len(pts) - 1)]
    for idx, (a, b) in enumerate(segs):
        for name, box in all_nodes.items():
            if box is sb or box is db:
                # 自身框：不允许穿越内部；非首末段不允许贴着边框走（否则线糊在边框上）
                if seg_hits_box(a, b, box, pad=-0.002):
                    cost += 50.0
                elif 0 < idx < len(segs) - 1 and seg_hits_box(a, b, box, pad=0.035):
                    cost += 4.0
                continue
            if seg_hits_box(a, b, box, pad=CLEAR):
                cost += 500.0
            elif seg_hits_box(a, b, box, pad=0.16):
                cost += BOX_PENALTY * 0.05
    # 与已布线的交叉 / 重叠 / 近平行贴线
    for other in placed:
        for i in range(len(pts) - 1):
            for j in range(len(other) - 1):
                a1, a2 = pts[i], pts[i + 1]
                b1, b2 = other[j], other[j + 1]
                if segs_overlap(a1, a2, b1, b2):
                    cost += OVERLAP_COST
                elif seg_intersect(a1, a2, b1, b2):
                    cost += CROSS_COST
                else:
                    # 近平行贴线：两条平行线间距 < 0.10in 且投影重叠显著 → 视觉上"重影成一根线"
                    # （蓝圈处 4 根竖线挤在 0.02in 内就是被本项漏判导致）。
                    if seg_h(a1, a2) and seg_h(b1, b2) and abs(a1[1] - b1[1]) < 0.10:
                        lo1, hi1 = sorted((a1[0], a2[0]))
                        lo2, hi2 = sorted((b1[0], b2[0]))
                        if min(hi1, hi2) - max(lo1, lo2) > 0.06:
                            cost += NEAR_PARALLEL_COST
                    elif seg_v(a1, a2) and seg_v(b1, b2) and abs(a1[0] - b1[0]) < 0.10:
                        lo1, hi1 = sorted((a1[1], a2[1]))
                        lo2, hi2 = sorted((b1[1], b2[1]))
                        if min(hi1, hi2) - max(lo1, lo2) > 0.06:
                            cost += NEAR_PARALLEL_COST
    # 节点附近贴框惩罚（走线贴着别的框边）
    for name, box in all_nodes.items():
        if box is sb or box is db:
            continue
        g = box.expand(0.03)
        for a, b in segs:
            if seg_hits_box(a, b, g, pad=0.0):
                cost += 200.0

    # 贴边惩罚：走线距任意方框（含自身源/目标框）<0.14in 且端点不在框边上 → 视觉上"糊在边框旁"
    def _on_border(p, box):
        x, y = p
        near_x = abs(x - box.x) < 1e-3 or abs(x - box.x - box.w) < 1e-3
        near_y = abs(y - box.y) < 1e-3 or abs(y - box.y - box.h) < 1e-3
        in_x = box.x - 1e-3 <= x <= box.x + box.w + 1e-3
        in_y = box.y - 1e-3 <= y <= box.y + box.h + 1e-3
        return (near_x and in_y) or (near_y and in_x)

    for box in all_nodes.values():
        for a, b in segs:
            if _on_border(a, box) or _on_border(b, box):
                continue
            if seg_hits_box(a, b, box, pad=0.14):
                cost += 0.55
    # 避让保留区（分组标题文字、大边框标题等）：线不得从文字上穿过
    for box in (keepouts or []):
        for a, b in segs:
            if seg_hits_box(a, b, box, pad=0.02):
                cost += 600.0
    return cost


def _path_hits_own_box(pts, sb: Box, db: Box) -> bool:
    """路径中间段不得穿过源/目标框内部。"""
    for i in range(len(pts) - 1):
        a, b = pts[i], pts[i + 1]
        for box in (sb, db):
            if i == 0 and box is sb:
                continue
            if i == len(pts) - 2 and box is db:
                continue
            if seg_hits_box(a, b, box, pad=0.0):
                return True
    return False


# ---------------------------------------------------------------------------
# 主入口
# ---------------------------------------------------------------------------
def route_edges(spec: Spec, nodes: dict[str, Box], groups: list[dict],
                palette: S.Palette, lr: bool, page_w: float, page_h: float,
                style: dict) -> tuple[list[Route], list[str]]:
    warnings: list[str] = []
    ports = assign_ports(spec, nodes, lr, groups)
    # 路由用的框集合 = 节点 + 分组框。框体分两类：
    #   penalized：真正"不能穿过"的框（节点、以及与某条边端点无关的容器框）；
    #   端点分组框（groups_as_entities）：只用于边端点的 sb/db，不给其它连线施加穿框罚
    #   （否则任何跨组连线都会被 500 分的穿框罚阻断，路由退化）。
    # 分组框只是"边框"，不是障碍物：任何连线都会穿过分组边框，所以不能把分组放进
    # 穿框惩罚集合（否则每条线都被罚 500，路由退化）。分组框只用于"边端点是分组"时
    # 取 sb/db 坐标（boxes_all）。
    boxes_all: dict[str, Box] = {}
    boxes_all.update(nodes)
    for g in (groups or []):
        boxes_all[g["id"]] = g["box"]
    penalized: dict[str, Box] = dict(nodes)
    # 端口落点：exit_on/enter_on == "group" 的边以所属分组框为端点，记下这些组框 id，
    # 路由时它们不当"穿框障碍"（只当端点 sb/db），与 boxes_all 里分组端点的处理一致。
    _end_groups: set[str] = set()
    for e in spec.edges:
        for _nid, _on in ((e.src, getattr(e, "exit_on", None)), (e.dst, getattr(e, "enter_on", None))):
            if _on == "group":
                _gid = getattr(nodes.get(_nid), "group", None)
                if _gid and _gid in boxes_all:
                    _end_groups.add(_gid)
    # 分组框的 name 在 layout 里是 gid；确保 boxes_all 键一致。
    for g in (groups or []):
        try:
            g["box"].name = g["id"]
        except Exception:
            pass

    # 保留区：分组标题文字 —— 走线不得压在上面。
    # 标题默认放组框内左上角；若该位置有竖线穿过（从组内节点顶部出线），
    # 自动改放右上角，两边都穿才保持左侧。
    keepouts: list[Box] = []
    gsize = style.get("group_size", S.SIZE_GROUP) if style else S.SIZE_GROUP
    band_h = max(0.18, gsize / 72.0 * 1.75)
    for g in groups or []:
        if not g.get("title"):
            continue
        gb = g["box"]
        tw = min(text_width_in(g["title"], gsize) + 0.12, gb.w - 0.10)
        band_y0, band_y1 = gb.y, gb.y + band_h
        # 竖线 x 集合：所有 top/bottom 端口的 x，以及穿过该 y 带的竖线（由端口推得）
        vx = sorted({round(p.x, 4) for p in ports.values()
                     if p.side in ("top", "bottom") and band_y0 - 0.01 <= p.y <= band_y1 + 0.30})
        # 额外：同一条边两端端口上下"正对"（同 x，top↔bottom）时，这条线天然是 0 折竖直直线，
        # 必然穿过该带——标题若压在上面就只能让连线绕 4 折（pv_inverter 的 mppt→boost 即此症）。
        # 只对"同一条边"的端口对生效（不同边的端口偶然同 x 不一定是直线，避免标题被无谓推走）。
        for _e in spec.edges:
            _pe = ports.get("E:" + _e.key)
            _pi = ports.get("I:" + _e.key)
            if _pe is None or _pi is None:
                continue
            if _pe.side not in ("top", "bottom") or _pi.side not in ("top", "bottom"):
                continue
            if abs(_pe.x - _pi.x) > 1e-3:
                continue
            _lo, _hi = min(_pe.y, _pi.y), max(_pe.y, _pi.y)
            if _lo <= band_y1 + 0.02 and _hi >= band_y0 - 0.02:
                vx.append(round(_pe.x, 4))
        vx = sorted(set(vx))
        # 额外：端点不在组内但竖线穿过该带的（用端口 x 近似即可）
        def blocked(x0, x1):
            return any(x0 - 0.03 <= x <= x1 + 0.03 for x in vx)
        left_x0 = gb.x + 0.05
        right_x0 = gb.x + gb.w - 0.05 - tw
        center_x0 = gb.x + (gb.w - tw) / 2.0
        cands = [left_x0, center_x0, right_x0]
        # 以竖线为界，在每条竖线两侧再补候选
        for x in vx:
            cands.append(x + 0.06)
            cands.append(x - 0.06 - tw)
        chosen = None
        for cx0 in cands:
            cx0 = min(max(cx0, gb.x + 0.04), gb.x + gb.w - 0.04 - tw)
            if not blocked(cx0, cx0 + tw):
                chosen = cx0
                break
        if chosen is None:
            chosen = left_x0
        g["title_x"] = chosen
        g["title_side"] = "left" if abs(chosen - left_x0) < 1e-6 else (
            "right" if abs(chosen - right_x0) < 1e-6 else "custom")
        keepouts.append(Box(chosen, gb.y + 0.02, tw, band_h - 0.02))

    # 通道候选：所有框间隙的中线 + 页面外侧
    xs = sorted({round(b.x, 4) for b in nodes.values()} |
                {round(b.x + b.w, 4) for b in nodes.values()})
    ys = sorted({round(b.y, 4) for b in nodes.values()} |
                {round(b.y + b.h, 4) for b in nodes.values()})
    # 车道间距：与 NEAR_PARALLEL 阈值（0.10）错开，留 0.14 以免相邻车道互相贴线
    LANE_PITCH = 0.14
    STUB_END = STUB          # 0.26：进框/出框的水平端头，短于它箭头会顶在竖线上

    corridors_x: list[float] = []
    for i in range(len(xs) - 1):
        gap = xs[i + 1] - xs[i]
        if gap > 0.10:
            if gap >= 2 * STUB_END + LANE_PITCH:
                # 宽缝：只在"两端各留出端头"的可用区间里铺车道，否则靠近边的车道会被
                # 短端头惩罚、实际选不中（蓝圈 4 根线曾只能挤到同一 x）。
                lo, hi = xs[i] + STUB_END, xs[i + 1] - STUB_END
                # 车道数：可用长度 / 间距 + 1（四舍五入，保证 n 条车道真的塞得进 hi-lo）
                n_lane = max(2, int(round((hi - lo) / LANE_PITCH)) + 1)
                for k in range(n_lane):
                    corridors_x.append(lo + (hi - lo) * k / max(1, n_lane - 1))
            else:
                n_lane = max(1, int(round(gap / 0.11)))
                for k in range(n_lane):
                    corridors_x.append(xs[i] + gap * (k + 0.5) / n_lane)
    corridors_y: list[float] = []
    for i in range(len(ys) - 1):
        gap = ys[i + 1] - ys[i]
        if gap > 0.10:
            mid = (ys[i] + ys[i + 1]) / 2.0
            corridors_y.append(mid)
            if gap > 0.45:
                for t in (-0.18, 0.18):
                    corridors_y.append(mid + t * gap)
    # 页面外围绕行通道
    corridors_y += [0.22, page_h - 0.22]
    corridors_x += [0.22, page_w - 0.22]
    corridors_x.sort()
    corridors_y.sort()

    # 布线顺序：直线距离短者优先（确定性高），同长度按声明顺序
    def est_len(e: EdgeSpec) -> float:
        pe, pi = ports["E:" + e.key], ports["I:" + e.key]
        return abs(pe.x - pi.x) + abs(pe.y - pi.y)

    # ---- 并行车道归属（ELK 分层端口顺序原则）----
    # 同一个列间空隙里"跨缝并行"的多条线，竖向车道的 x 顺序必须与其端点 y 顺序一致：
    # 否则贪心布线先占中车道，后到的线只能绕到外侧，必然产生交叉（蓝圈处 4 根右侧控制线
    # 交叉 2 处即此症）。canon_x[edge_key] = 该边在此缝内应占的专属车道 x。
    def _gap_idx(px: float) -> int | None:
        """返回 px 所在的"真空隙"（xs 相邻两项之间、且没有任何节点覆盖的区间）的键。"""
        for i in range(len(xs) - 1):
            if xs[i] - 1e-6 <= px <= xs[i + 1] + 1e-6:
                # 该区间若有节点横跨（xs[i]..xs[i+1] 在某个框内部），不算空隙
                mid = (xs[i] + xs[i + 1]) / 2.0
                for b in nodes.values():
                    if b.x - 1e-6 <= mid <= b.x + b.w + 1e-6:
                        return None
                return i
        return None

    # 先把车道按"真空隙"归档（排除框体内部的 xs 区间）
    _box_spans = [(b.x, b.x + b.w) for b in nodes.values()]
    def _is_free(iv0: float, iv1: float) -> bool:
        for a, e_ in _box_spans:
            if min(iv1, e_) - max(iv0, a) > 0.01:
                return False
        return True
    lanes_by_gap: dict[int, list[float]] = {}
    for i in range(len(xs) - 1):
        if xs[i + 1] - xs[i] > 0.10 and _is_free(xs[i], xs[i + 1]):
            lanes_by_gap[i] = [c for c in corridors_x
                               if xs[i] - 1e-6 <= c <= xs[i + 1] + 1e-6]
    canon_x: dict[str, float] = {}
    _span_ids = {nid for nid, b in nodes.items() if b.data.get("span")}
    _groups: dict[tuple, list] = {}
    for e in spec.edges:
        if e.src in _span_ids or e.dst in _span_ids:
            continue
        pe, pi = ports["E:" + e.key], ports["I:" + e.key]
        if pe.side not in ("left", "right") or pi.side not in ("left", "right"):
            continue
        if abs(pe.x - pi.x) < 0.05:      # 同一列（竖向直连）不占横向车道
            continue
        # 取"两者之间"的那个空隙
        gx = (pe.x + pi.x) / 2.0
        gi = _gap_idx(gx)
        if gi is None or gi not in lanes_by_gap:
            continue
        _groups.setdefault((gi, pe.side, pi.side), []).append(e.key)
    for (gi, eside, iside), keys in _groups.items():
        # ≥2 条并行就指派专属车道（按端点 y 分车道 → 不抢位不交叉）。
        # 但仅当"真的会挤"才生效：若这组里所有边都是同向直通且端 y 分得开（差异大），
        # 各自 L 形本来就不会撞，强行指派反而把 L 形罚成绕路（iso->mcu 曾被逼 4.89）。
        # 判据：2 条时只在"端点 y 太近（<0.30in）"或"同侧回折"时才启用 canon。
        if len(keys) < 2:
            continue
        lanes = lanes_by_gap[gi]
        if len(lanes) < len(keys):
            continue
        if len(keys) == 2 and eside != iside:
            _ys = sorted(abs(ports["E:" + k].y - ports["I:" + k].y) for k in keys)
            _close = min(abs(ports["E:" + keys[0]].y - ports["E:" + keys[1]].y),
                         abs(ports["I:" + keys[0]].y - ports["I:" + keys[1]].y))
            if _close > 0.30:
                # 两条线端点离得开：不指派车道，让各自走最短 L
                continue
        # y 排序 → 车道排序：
        #   出线侧在左（right 出、向右走）时，上方出线（y 小）走上车道、下方（y 大）走下车道；
        #   同侧回折（ex == en）时：入线条目的 y 决定车道：y 小的在右（靠框）、y 大的在左。
        if eside == "right" and iside == "left":
            rows = sorted(keys, key=lambda k: ports["E:" + k].y)
            for k, lane in zip(rows, lanes):
                canon_x[k] = lane
        elif eside == "left" and iside == "right":
            rows = sorted(keys, key=lambda k: ports["E:" + k].y)
            for k, lane in zip(rows, reversed(lanes)):
                canon_x[k] = lane
        elif eside == iside:
            # 同侧回折：按"对端端口 y"排，y 最大（最下）→ 最靠框（外侧）车道
            rows = sorted(keys, key=lambda k: ports["E:" + k].y)
            for k, lane in zip(rows, lanes):
                canon_x[k] = lane

    # ---- 竖向扇出并行车道（top/bottom 同侧出线、≥3 条、目标 x 不同）----
    # 典型：PLL 顶部 3 路出线 x=4.267/4.522/4.776，目标 x 都=4.522、y 各异。
    # 这些边走 V-H-V：各自先竖直冲出，再横向，再竖直进目标。按"出线 x 排序"给每条边
    # 指派一条"中段横线的 y 档位"（最左出线 → 最外/最远的 y 档，最右 → 最内），
    # 这样各线学习到不交叉的先天顺序（否则贪心先选直下，后到的绕出外侧必交叉）。
    _vgrp: dict[tuple, list] = {}
    for e in spec.edges:
        if e.src in _span_ids or e.dst in _span_ids:
            continue
        pe, pi = ports["E:" + e.key], ports["I:" + e.key]
        if pe.side not in ("top", "bottom") or pi.side not in ("top", "bottom"):
            continue
        _vgrp.setdefault((pe.side, pi.side), []).append(e.key)
    vcanon_y: dict[str, float] = {}
    for (eside, iside), keys in _vgrp.items():
        if len(keys) < 3:
            continue
        # 按出线 x 从外到内排（左出 → rank 0）；目标 y 越大（越远）→ 越外
        rows = sorted(keys, key=lambda k: ports["E:" + k].x)
        # 若目标 y 与出线 x 同序遍历（单调）→ 不需要额外排序；否则按"目标 y 从大到小"
        # 依次配"出线 x 从小到大"，尽量避免交叉。
        rows_by_y = sorted(keys, key=lambda k: -ports["I:" + k].y)
        n = len(rows)
        for i, k in enumerate(rows_by_y):
            # 最远的目标（y 最大）对应最外档（最左/最高）：
            # 每条边期望的中段横线 y = 出线 y + i*(间距) 小偏移，按分布给不同档
            # （用稳定的 0.16in 档位间距，放在出线 y 与目标 y 之间的 1/4..3/4 区间）
            pe, pi = ports["E:" + k], ports["I:" + k]
            frac = 0.25 + 0.5 * (i / max(1, n - 1)) if n > 1 else 0.5
            vcanon_y[k] = pe.y + (pi.y - pe.y) * frac

    # 端点落点分组（exit_on/enter_on=group）：只作端点 sb/db，不做穿框障碍
    for _gid in _end_groups:
        penalized.pop(_gid, None)

    order = sorted(range(len(spec.edges)), key=lambda i: (est_len(spec.edges[i]), i))

    placed: list[list] = []
    results: dict[int, list] = {}
    for idx in order:
        e = spec.edges[idx]
        # 端点框：默认是器件自身框；exit_on/enter_on == "group" 时改用所属分组框
        # （与 assign_ports 的落点一致：端口坐标落在组框边上，候选/穿框判定也必须以组框为准）
        _sb_n = ports["E:" + e.key].node
        _db_n = ports["I:" + e.key].node
        sb = boxes_all.get(_sb_n, boxes_all[e.src])
        db = boxes_all.get(_db_n, boxes_all[e.dst])
        pe, pi = ports["E:" + e.key], ports["I:" + e.key]
        best = None
        best_cost = float("inf")
        for stub in (STUB, 0.06, 0.03):
            cands = _gen_candidates(e, sb, db, pe, pi, boxes_all, lr, corridors_x, corridors_y, stub=stub)
            for pts in cands:
                if _path_hits_own_box(pts, sb, db):
                    continue
                c = _path_cost(pts, sb, db, penalized, placed, lr, pe.side, pi.side, keepouts)
                # 并行车道归属：该边被指派了专属车道时，竖线落在别的车道要加罚
                # （让同一缝内的多条线按端点 y 顺序各就各位，不互相抢位导致交叉）
                cx_want = canon_x.get(e.key)
                if cx_want is not None and len(pts) >= 3:
                    _vx = [pts[i][0] for i in range(len(pts) - 1)
                           if abs(pts[i][0] - pts[i + 1][0]) < 1e-4]
                    if _vx and all(abs(v - cx_want) > 0.06 for v in _vx):
                        c += 2.0
                # 竖向扇出车道 y 档位：中段横线偏离期望档位 → 加罚
                ywant = vcanon_y.get(e.key)
                if ywant is not None and len(pts) >= 3:
                    _hy = [pts[i][1] for i in range(1, len(pts) - 1)
                           if abs(pts[i][1] - pts[i + 1][1]) < 1e-4]
                    if _hy and all(abs(v - ywant) > 0.12 for v in _hy):
                        c += 1.6
                if c < best_cost:
                    best_cost, best = c, pts
            # 已经找到很好的路径（无交叉、少折）就不再试更短 stub
            if best is not None and best_cost < 5.0:
                break
        if best is None:
            # 兜底：简单 Z 形
            mx = (pe.x + pi.x) / 2.0
            best = simplify_polyline([(pe.x, pe.y), (mx, pe.y), (mx, pi.y), (pi.x, pi.y)])
            warnings.append("边 %s 无合法候选，已用兜底 Z 形" % e.key)
        placed.append(best)
        results[idx] = best

    # 组装 Route
    routes: list[Route] = []
    for idx, e in enumerate(spec.edges):
        pts = results[idx]
        color = S.edge_color(palette, e.kind)
        width = e.width or (S.LW_BUS if e.bus else S.LW_SIGNAL)
        r = Route(edge=e, points=pts, color=color, width=width,
                  dashed=e.dashed, arrow=e.arrow)
        routes.append(r)

    # 标签定位
    _place_labels(routes, nodes, style, keepouts, groups)
    return routes, warnings


def _place_labels(routes: list[Route], nodes: dict[str, Box], style: dict,
                  keepouts: list | None = None, groups: list | None = None) -> None:
    """给带标签的连线选标注位置。

    目标（按优先级）：
      1. 不压方框（含自身源/目标框、分组保留区）；
      2. 不骑在分组框边线上（否则文字与框线重叠）；与边框保持 ≥0.05in 净距；
      3. 不压其他标签、不压任何连线（含自身）、不碰箭头（端点前 0.30in）与折点；
      4. 只在图上边缘/外围绕行的长横段上找不到干净位置时，允许把标签放到
         "竖直段旁"或"更靠段端"处，但绝不与框线交叠。
    """
    from .text import text_width_in, line_height_pt
    size = style.get("edge_size", S.SIZE_EDGE)
    lh = line_height_pt(size) / 72.0
    placed_rects: list[tuple] = []
    for b in nodes.values():
        placed_rects.append((b.x, b.y, b.x + b.w, b.y + b.h))
    for kb in (keepouts or []):
        placed_rects.append((kb.x, kb.y, kb.x + kb.w, kb.y + kb.h))

    # 分组框四条边（禁止标签骑线）
    g_boxes: list[tuple] = []
    for g in groups or []:
        gb = g["box"]
        g_boxes.append((gb.x, gb.y, gb.x + gb.w, gb.y + gb.h))

    all_segs = []
    for r in routes:
        pts = r.points
        for i in range(len(pts) - 1):
            all_segs.append((pts[i], pts[i + 1], r.edge.key))

    def overlap_area(rect, box):
        ox = min(rect[2], box[2]) - max(rect[0], box[0])
        oy = min(rect[3], box[3]) - max(rect[1], box[1])
        return max(0.0, ox) * max(0.0, oy)

    def rect_hits_rect(rect, pad=0.05):
        x0, y0, x1, y1 = rect
        for (a0, b0, a1, b1) in placed_rects:
            if x0 - pad < a1 and x1 + pad > a0 and y0 - pad < b1 and y1 + pad > b0:
                return True
        return False

    def rect_hits_seg(rect, a, b, pad=0.06):
        x0, y0, x1, y1 = rect
        if seg_h(a, b):
            lo, hi = sorted((a[0], b[0]))
            y = a[1]
            return (hi > x0 - pad and lo < x1 + pad and y0 - pad < y < y1 + pad)
        lo, hi = sorted((a[1], b[1]))
        x = a[0]
        return (hi > y0 - pad and lo < y1 + pad and x0 - pad < x < x1 + pad)

    def edge_clear(rect):
        """标签矩形与最近分组边框的最小间隙（<0.10 视为贴线/压线，返回真）。"""
        for gb in g_boxes:
            gx0, gy0, gx1, gy1 = gb
            if rect[0] < gx1 + 0.10 and rect[2] > gx0 - 0.10 and \
               rect[1] < gy1 + 0.10 and rect[3] > gy0 - 0.10:
                inside = (rect[0] > gx0 + 0.06 and rect[2] < gx1 - 0.06 and
                          rect[1] > gy0 + 0.06 and rect[3] < gy1 - 0.06)
                if not inside:
                    return True
        return False

    def edge_crosses(rect):
        """标签矩形是否与任何分组边框相交（含 0.05in 净距带）。"""
        for gb in g_boxes:
            gx0, gy0, gx1, gy1 = gb
            # 标签与边框带相交
            if rect[0] - 0.05 < gx1 and rect[2] + 0.05 > gx0 and rect[1] - 0.05 < gy1 and rect[3] + 0.05 > gy0:
                # 完全在框内（不贴边）不算交叉；只要标签矩形跨过某条边线，或紧贴边线 < 0.05 才算
                inside = (rect[0] > gx0 + 0.05 and rect[2] < gx1 - 0.05 and
                          rect[1] > gy0 + 0.05 and rect[3] < gy1 - 0.05)
                if not inside:
                    return True
        return False

    def score_rect(rect, pts, orient, side):
        sc = 0.0
        if rect_hits_rect(rect):
            sc += 2000.0
        for (a0, b0, a1, b1) in placed_rects:
            sc += 900.0 * overlap_area(rect, (a0, b0, a1, b1))
        if edge_crosses(rect):
            sc += 1200.0
        elif edge_clear(rect):
            sc += 300.0
        for (a, b, key) in all_segs:
            if rect_hits_seg(rect, a, b):
                sc += 500.0
        # 竖向段更长时，标签偏到"远离该段"的外侧（避免骑在折点/贴边）
        if orient != "h":
            sc += 8.0
        if orient != "h":
            sc += 35.0
        if side == 1:
            sc += 2.0
        for p in pts[1:-1]:
            if rect[0] - 0.06 < p[0] < rect[2] + 0.06 and rect[1] - 0.06 < p[1] < rect[3] + 0.06:
                sc += 60.0
        return sc

    order = sorted([r for r in routes if r.edge.label],
                   key=lambda r: -(text_width_in(r.edge.label, size)))

    for r in order:
        label = r.edge.label
        # 与 render._draw_label 的绘制框同口径（+0.10 / +0.04）：之前避让用 +0.04/+0.02，
        # 每边少 0.03in，判"干净"的位置实际画出来压到框线/方框。
        w = text_width_in(label, size) + 0.10
        h = lh + 0.04
        pts = r.points
        segs = [(pts[i], pts[i + 1]) for i in range(len(pts) - 1)]
        cands = []
        for si, (a, b) in enumerate(segs):
            is_first = (si == 0)
            is_last = (si == len(segs) - 1)
            both = getattr(r.edge, "arrow", "end") == "both"
            if seg_h(a, b):
                lo, hi = sorted((a[0], b[0]))
                pad_l = 0.36 if (is_first or both) else 0.16
                pad_r = 0.34 if is_last else 0.16
                if hi - lo - pad_l - pad_r < w:
                    # 段太短：放宽端点留白（但不越过端点，仍保持 0.04 余量）
                    pad_l = min(pad_l, 0.10)
                    pad_r = min(pad_r, 0.10)
                x_lo, x_hi = lo + pad_l, hi - pad_r
                if x_hi - x_lo < w * 0.5:
                    continue
                centers = [(x_lo + x_hi) / 2.0]
                if x_hi - x_lo > w + 0.20:
                    centers += [x_lo + w / 2.0 + 0.02, x_hi - w / 2.0 - 0.02]
                for cx in centers:
                    for side, dy in ((0, -0.07 - h), (1, 0.07)):
                        cands.append((cx - w / 2.0, a[1] + dy, "h", side))
            else:
                lo, hi = sorted((a[1], b[1]))
                cy_lo = max(lo + h / 2.0 + 0.04, lo)
                cy_hi = min(hi - h / 2.0 - 0.04, hi)
                cy = (cy_lo + cy_hi) / 2.0 if cy_hi >= cy_lo else (lo + hi) / 2.0
                cands.append((a[0] + 0.10, cy - h / 2.0, "v", 0))
                cands.append((a[0] - 0.10 - w, cy - h / 2.0, "v", 1))
                if hi - lo > h + 0.30:
                    for t in (0.25, 0.75):
                        yy = lo + (hi - lo) * t
                        cands.append((a[0] + 0.10, yy - h / 2.0, "v", 0))
                        cands.append((a[0] - 0.10 - w, yy - h / 2.0, "v", 1))

        # 标签方位约束（edge.label_side）：above=|水平段上方| below=|水平段下方|
        ls = getattr(r.edge, "label_side", None)

        def _side_ok(orient, side):
            if not ls or orient != "h":
                return True
            return (side == 1) if ls == "below" else (side == 0)

        best = None
        best_score = 1e9
        for (x0, y0, orient, side) in cands:
            if not _side_ok(orient, side):
                continue
            rect = (x0, y0, x0 + w, y0 + h)
            sc = score_rect(rect, pts, orient, side)
            if sc < best_score:
                best_score, best = sc, rect

        # 若最佳仍不合格（与框/边框/线冲突），沿各段滑动/上下翻转再找
        if best is None or best_score >= 400.0:
            for si, (a, b) in enumerate(segs):
                for off in (0.0, 0.2, 0.4, 0.5, 0.6, 0.8, 1.0):
                    if seg_h(a, b):
                        lo, hi = sorted((a[0], b[0]))
                        L = hi - lo
                        if L < w * 0.6:
                            continue
                        cx = lo + (L - w) * off + w / 2.0
                        for side, dy in ((0, -0.09 - h), (1, 0.09), (0, -0.20 - h), (1, 0.20)):
                            if not _side_ok("h", side if dy < 0 else 1):
                                continue
                            rect = (cx - w / 2.0, a[1] + dy, cx + w / 2.0, a[1] + dy + h)
                            sc = score_rect(rect, pts, "h", side if dy < 0 else 1)
                            if sc < best_score:
                                best_score, best = sc, rect
                    else:
                        lo, hi = sorted((a[1], b[1]))
                        L = hi - lo
                        if L < h * 0.6:
                            continue
                        cy = lo + (L - h) * off + h / 2.0
                        for side, dx in ((0, 0.10), (1, -0.10 - w), (0, 0.22), (1, -0.22 - w)):
                            if ls and ls in ("above", "below"):
                                continue
                            rect = (a[0] + dx, cy - h / 2.0, a[0] + dx + w, cy + h / 2.0)
                            sc = score_rect(rect, pts, "v", side)
                            if sc < best_score:
                                best_score, best = sc, rect

        # ---- 终极兜底：若最佳仍骑组框线/压节点（score 未清零），在路径附近做一次
        # 粗网格搜索，找一个"不压节点、不骑组框线（整块在组内或整块在组外）"的干净位。
        # 根因：候选只试"段旁 ±0.09~0.22in"，缝窄时全撞；网格可逃到段端外/组框外。
        # 不做全图搜索，限定在路径包围盒外扩 0.55in，且优先离路径近的干净位。
        def _clean_label(rect):
            # 与节点/已放标签至少留 0.02in 净空（浮点边界贴边不算干净）
            for (a0, b0, a1, b1) in placed_rects:
                if rect[0] < a1 + 0.02 and rect[2] > a0 - 0.02 and rect[1] < b1 + 0.02 and rect[3] > b0 - 0.02:
                    return False
            for gb in g_boxes:
                gx0, gy0, gx1, gy1 = gb
                if rect[0] < gx1 + 0.02 and rect[2] > gx0 - 0.02 and rect[1] < gy1 + 0.02 and rect[3] > gy0 - 0.02:
                    inside = (rect[0] > gx0 + 0.04 and rect[2] < gx1 - 0.04 and
                              rect[1] > gy0 + 0.04 and rect[3] < gy1 - 0.04)
                    outside = (rect[2] < gx0 - 0.02 or rect[0] > gx1 + 0.02 or
                               rect[3] < gy0 - 0.02 or rect[1] > gy1 + 0.02)
                    if not (inside or outside):
                        return False
            return True

        if best is None or not _clean_label(best):
            xs_ = [p[0] for p in pts]
            ys_ = [p[1] for p in pts]
            _x0, _x1 = min(xs_) - 0.85, max(xs_) + 0.85
            _y0, _y1 = min(ys_) - 0.85, max(ys_) + 0.85
            _cands = []
            nx = int((_x1 - _x0) / 0.04) + 1
            ny = int((_y1 - _y0) / 0.04) + 1
            for i in range(nx):
                gx = _x0 + (_x1 - _x0) * i / max(1, nx - 1)
                for j in range(ny):
                    gy = _y0 + (_y1 - _y0) * j / max(1, ny - 1)
                    rc = (gx, gy, gx + w, gy + h)
                    if not _clean_label(rc):
                        continue
                    # 与路径的最近距离（chebyshev 到路径点）
                    dist = min(max(abs(gx + w / 2 - p[0]) - w / 2,
                                   abs(gy + h / 2 - p[1]) - h / 2, 0.0) for p in pts)
                    # 还要不压任何连线（含自身）
                    hitline = any(rect_hits_seg(rc, aa, bb, pad=0.0) for (aa, bb, _k) in all_segs)
                    _cands.append((hitline, dist, rc))
            if _cands:
                _cands.sort(key=lambda t: (t[0], t[1]))
                if best is None or not _clean_label(best):
                    best = _cands[0][2]

        if best is None:
            # 兜底：放在路径中点上方
            mx = (pts[0][0] + pts[-1][0]) / 2.0
            my = (pts[0][1] + pts[-1][1]) / 2.0
            best = (mx - w / 2.0, my - h - 0.06, mx + w / 2.0, my - 0.06)
        placed_rects.append(best)
        r.label_xy = ((best[0] + best[2]) / 2.0, (best[1] + best[3]) / 2.0)
