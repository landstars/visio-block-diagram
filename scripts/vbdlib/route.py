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


@dataclass
class Port:
    x: float
    y: float
    side: str
    node: str
    edge_key: str
    idx: int = 0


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
    # (node, side) -> [(edge_key, other_center, is_exit)]
    side_items: dict[tuple, list[tuple]] = {}
    for e in spec.edges:
        sb, db = nodes[e.src], nodes[e.dst]
        ex, en = _decide_sides(e, sb, db, lr)
        # 端口沿边排列：left/right 边是竖边 → 按对端中心的 y 排序；
        # top/bottom 边是横边 → 按对端中心的 x 排序。顺序一致才能避免扇形交叉。
        ex_vert = ex in ("left", "right")
        en_vert = en in ("left", "right")
        side_items.setdefault((e.src, ex), []).append(
            (e.key, db.cy if ex_vert else db.cx, True))
        side_items.setdefault((e.dst, en), []).append(
            (e.key, sb.cy if en_vert else sb.cx, False))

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
        n = len(auto_items)
        if n > 0:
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
            if side in ("left", "right"):
                p = Port(x=fixed, y=pos, side=side, node=node, edge_key=key, idx=0)
            else:
                p = Port(x=pos, y=fixed, side=side, node=node, edge_key=key, idx=0)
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
    """H-V-H 的中间 x 候选。"""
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
    # 框间隙中心（对 p0/p1 区间内任意两个相邻框）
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
    for mx in _candidate_mids_x(E, I, ex, en, nodes, lr, corridors_x):
        add([p0, E, (mx, E[1]), (mx, I[1]), I, p1])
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
    # 折线中心对称：Z 形（3 段）时中间段应落在两端口正中，否则左右两段不等长、视觉偏心
    if len(pts) == 4:
        a, b = pts[0], pts[-1]
        if seg_h(pts[0], pts[1]) and seg_v(pts[1], pts[2]) and seg_h(pts[2], pts[3]):
            mid_x = pts[1][0]
            want = (a[0] + b[0]) / 2.0
            cost += abs(mid_x - want) * 2.6
        elif seg_v(pts[0], pts[1]) and seg_h(pts[1], pts[2]) and seg_v(pts[2], pts[3]):
            mid_y = pts[1][1]
            want = (a[1] + b[1]) / 2.0
            cost += abs(mid_y - want) * 2.6
    # 4 折以上（含 U 形绕行）：要求"先到位再横走"，不允许出现"先横一点再竖走再横"的台阶
    if len(pts) >= 5:
        # 首段之后紧跟一小段横/竖（台阶）→ 视觉上像多了一个小拐弯
        for i in range(1, len(pts) - 2):
            L = abs(pts[i + 1][0] - pts[i][0]) + abs(pts[i + 1][1] - pts[i][1])
            if L < 0.30:
                cost += 1.6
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
    # 与已布线的交叉 / 重叠
    for other in placed:
        for i in range(len(pts) - 1):
            for j in range(len(other) - 1):
                a1, a2 = pts[i], pts[i + 1]
                b1, b2 = other[j], other[j + 1]
                if segs_overlap(a1, a2, b1, b2):
                    cost += OVERLAP_COST
                elif seg_intersect(a1, a2, b1, b2):
                    cost += CROSS_COST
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
    corridors_x: list[float] = []
    for i in range(len(xs) - 1):
        gap = xs[i + 1] - xs[i]
        if gap > 0.10:
            mid = (xs[i] + xs[i + 1]) / 2.0
            corridors_x.append(mid)
            # 间隙较宽时补充多条并行通道，避免多条线挤在同一条中线上重叠
            if gap > 0.45:
                for t in (-0.18, 0.18):
                    corridors_x.append(mid + t * gap)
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

    order = sorted(range(len(spec.edges)), key=lambda i: (est_len(spec.edges[i]), i))

    placed: list[list] = []
    results: dict[int, list] = {}
    for idx in order:
        e = spec.edges[idx]
        sb, db = boxes_all[e.src], boxes_all[e.dst]
        pe, pi = ports["E:" + e.key], ports["I:" + e.key]
        best = None
        best_cost = float("inf")
        for stub in (STUB, 0.06, 0.03):
            cands = _gen_candidates(e, sb, db, pe, pi, boxes_all, lr, corridors_x, corridors_y, stub=stub)
            for pts in cands:
                if _path_hits_own_box(pts, sb, db):
                    continue
                c = _path_cost(pts, sb, db, penalized, placed, lr, pe.side, pi.side, keepouts)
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
        w = text_width_in(label, size) + 0.04
        h = lh + 0.02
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

        if best is None:
            # 兜底：放在路径中点上方
            mx = (pts[0][0] + pts[-1][0]) / 2.0
            my = (pts[0][1] + pts[-1][1]) / 2.0
            best = (mx - w / 2.0, my - h - 0.06, mx + w / 2.0, my - 0.06)
        placed_rects.append(best)
        r.label_xy = ((best[0] + best[2]) / 2.0, (best[1] + best[3]) / 2.0)
