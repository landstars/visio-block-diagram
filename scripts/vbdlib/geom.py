# -*- coding: utf-8 -*-
"""几何基元与判定。

坐标约定：英寸，原点在页面左上角，x 向右、y 向下（看图直觉）。
所有布局与布线都在这个坐标系里计算；写 .vsdx 时才翻转 y。
"""

from __future__ import annotations

from dataclasses import dataclass, field

EPS = 1e-6


@dataclass
class Box:
    x: float
    y: float
    w: float
    h: float
    name: str = ""
    kind: str = "logic"
    text: str = ""
    sub: str = ""
    shape: str = "rect"       # rect | rounded | circle | diamond | hexagon | cylinder | none
    dashed: bool = False
    fill: str | None = None
    stroke: str | None = None
    tcolor: str | None = None
    size: float | None = None
    bold: bool = False
    radius: float = 0.0
    group: str | None = None
    layer: str = "node"       # node | group | external | note
    data: dict = field(default_factory=dict)
    sid: int = 0

    # ---- 便捷属性 ----
    @property
    def cx(self) -> float:
        return self.x + self.w / 2.0

    @property
    def cy(self) -> float:
        return self.y + self.h / 2.0

    @property
    def left(self) -> float:
        return self.x

    @property
    def right(self) -> float:
        return self.x + self.w

    @property
    def top(self) -> float:
        return self.y

    @property
    def bottom(self) -> float:
        return self.y + self.h

    def contains(self, px: float, py: float, pad: float = 0.0) -> bool:
        return (self.x - pad - EPS <= px <= self.x + self.w + pad + EPS and
                self.y - pad - EPS <= py <= self.y + self.h + pad + EPS)

    def expand(self, m: float) -> "Box":
        return Box(self.x - m, self.y - m, self.w + 2 * m, self.h + 2 * m)


# ---------------------------------------------------------------------------
# 线段
# ---------------------------------------------------------------------------
def seg_h(p1, p2) -> bool:
    return abs(p1[1] - p2[1]) < 1e-4


def seg_v(p1, p2) -> bool:
    return abs(p1[0] - p2[0]) < 1e-4


def seg_intersect(a1, a2, b1, b2, ignore_shared_end: bool = True) -> bool:
    """两条正交线段的相交判定（含 T 形接触）。共享端点不算交叉。"""
    a_h = seg_h(a1, a2)
    b_h = seg_h(b1, b2)
    if a_h and b_h:
        return False
    if (not a_h) and (not b_h):
        return False
    if a_h:
        ha, hb, va, vb = a1, a2, b1, b2
    else:
        ha, hb, va, vb = b1, b2, a1, a2
    y = ha[1]
    x = va[0]
    x_lo, x_hi = sorted((ha[0], hb[0]))
    y_lo, y_hi = sorted((va[1], vb[1]))
    if not (x_lo - EPS <= x <= x_hi + EPS and y_lo - EPS <= y <= y_hi + EPS):
        return False
    if ignore_shared_end:
        # 端点在另一条线的端点处重合 → 是连接不是交叉
        for p in (ha, hb):
            for q in (va, vb):
                if abs(p[0] - q[0]) < 1e-4 and abs(p[1] - q[1]) < 1e-4:
                    return False
    return True


def seg_hits_box(p1, p2, box: Box, pad: float = 0.0, include_endpoints: bool = False) -> bool:
    """线段是否穿过矩形内部（严格内部，端点在边上不算）。"""
    x0, x1 = box.x - pad, box.x + box.w + pad
    y0, y1 = box.y - pad, box.y + box.h + pad
    if seg_h(p1, p2):
        y = p1[1]
        if not (y0 + EPS < y < y1 - EPS):
            return False
        lo, hi = sorted((p1[0], p2[0]))
        if include_endpoints:
            return lo < x1 - EPS and hi > x0 + EPS
        return hi > x0 + EPS and lo < x1 - EPS
    if seg_v(p1, p2):
        x = p1[0]
        if not (x0 + EPS < x < x1 - EPS):
            return False
        lo, hi = sorted((p1[1], p2[1]))
        if include_endpoints:
            return lo < y1 - EPS and hi > y0 + EPS
        return hi > y0 + EPS and lo < y1 - EPS
    # 非正交线段：按参数裁剪（理论上不用，但保留）
    return False


def segs_overlap(a1, a2, b1, b2, tol: float = 1e-3) -> bool:
    """两条线段是否共线重叠（非共享端点）。"""
    if seg_h(a1, a2) and seg_h(b1, b2) and abs(a1[1] - b1[1]) < tol:
        a_lo, a_hi = sorted((a1[0], a2[0]))
        b_lo, b_hi = sorted((b1[0], b2[0]))
        return min(a_hi, b_hi) - max(a_lo, b_lo) > 0.02
    if seg_v(a1, a2) and seg_v(b1, b2) and abs(a1[0] - b1[0]) < tol:
        a_lo, a_hi = sorted((a1[1], a2[1]))
        b_lo, b_hi = sorted((b1[1], b2[1]))
        return min(a_hi, b_hi) - max(a_lo, b_lo) > 0.02
    return False


def polyline_length(pts) -> float:
    return sum(((pts[i + 1][0] - pts[i][0]) ** 2 + (pts[i + 1][1] - pts[i][1]) ** 2) ** 0.5
               for i in range(len(pts) - 1))


def simplify_polyline(pts) -> list:
    """去掉重复点和共线中间点。"""
    out = []
    for p in pts:
        if not out or abs(p[0] - out[-1][0]) > 1e-6 or abs(p[1] - out[-1][1]) > 1e-6:
            out.append((round(p[0], 4), round(p[1], 4)))
    changed = True
    while changed and len(out) > 2:
        changed = False
        for i in range(1, len(out) - 1):
            a, b, c = out[i - 1], out[i], out[i + 1]
            if (abs(a[0] - b[0]) < 1e-6 and abs(b[0] - c[0]) < 1e-6) or \
               (abs(a[1] - b[1]) < 1e-6 and abs(b[1] - c[1]) < 1e-6):
                out.pop(i)
                changed = True
                break
    return out


def bends(pts) -> int:
    """折线拐点数（已简化）。"""
    return max(0, len(pts) - 2)
