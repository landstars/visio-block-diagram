# -*- coding: utf-8 -*-
"""几何体检：把「美观要求」变成可量化的检查项。

检查项：
  E1 连线交叉次数（不同边之间的正交交叉）
  E2 连线共线重叠
  E3 连线穿过非端点方框
  E4 连线拐点数分布（>2 折提示）
  E5 方框重叠
  E6 方框文字溢出（估算）
  E7 标签压框 / 标签重叠
  E8 同边多端口是否等间距、关于中心对称
  E9 端口是否在边框中心（单端口）
  E10 页面越界
"""

from __future__ import annotations

from collections import Counter, defaultdict

from . import style as S
from .geom import (Box, bends, seg_h, seg_hits_box, seg_intersect, seg_v, segs_overlap,
                   simplify_polyline)
from .text import block_height_in, fit_text, line_height_pt, text_width_in


def lint_all(spec, lay, routes, palette, lr: bool) -> dict:
    nodes: dict[str, Box] = lay.nodes
    st = lay.style
    issues: list[dict] = []

    def add(code: str, msg: str, sev: str = "warn"):
        issues.append({"code": code, "severity": sev, "msg": msg})

    # ---- E5 方框重叠 ----
    ids = list(nodes)
    for i in range(len(ids)):
        for j in range(i + 1, len(ids)):
            a, b = nodes[ids[i]], nodes[ids[j]]
            if a.x < b.x + b.w - 1e-3 and a.x + a.w > b.x + 1e-3 and \
               a.y < b.y + b.h - 1e-3 and a.y + a.h > b.y + 1e-3:
                add("E5", "方框重叠：%s 与 %s" % (ids[i], ids[j]), "error")

    # ---- E1/E2/E3/E4 连线 ----
    cross_pairs = 0
    overlap_pairs = 0
    bend_hist = Counter()
    for r in routes:
        pts = simplify_polyline(r.points)
        nb = bends(pts)
        bend_hist[nb] += 1
        if nb > 2:
            add("E4", "连线 %s 有 %d 个拐点（>2）：%s" % (r.edge.key, nb,
                                                     " → ".join("(%.2f,%.2f)" % p for p in pts)), "info")
        # 穿框：首末段对「落点框」（器件或分组）豁免；其余节点（含落点分组的成员）
        # 一律不允许被穿过——exit_on/enter_on="group" 的线从组框出/入，落点是组框，
        # 但组内成员仍须绕开。
        _grp_ids = {g["id"] for g in (getattr(lay, "groups", None) or [])}
        for i in range(len(pts) - 1):
            a, b = pts[i], pts[i + 1]
            for nid, box in nodes.items():
                if nid in (r.edge.src, r.edge.dst):
                    # 只检查非首末段
                    if (i == 0 and nid == r.edge.src) or (i == len(pts) - 2 and nid == r.edge.dst):
                        continue
                    # 分组端点（整卡↔服务器这类以分组轮廓为端点的边）：整条线都不做穿框罚
                    if nid in _grp_ids:
                        continue
                if seg_hits_box(a, b, box, pad=-0.001):
                    add("E3", "连线 %s 穿过方框 %s" % (r.edge.key, nid), "error")
    for i in range(len(routes)):
        p1 = simplify_polyline(routes[i].points)
        for j in range(i + 1, len(routes)):
            p2 = simplify_polyline(routes[j].points)
            c = 0
            o = 0
            for a in range(len(p1) - 1):
                for b in range(len(p2) - 1):
                    if segs_overlap(p1[a], p1[a + 1], p2[b], p2[b + 1]):
                        o += 1
                    elif seg_intersect(p1[a], p1[a + 1], p2[b], p2[b + 1]):
                        c += 1
            if c:
                cross_pairs += c
                add("E1", "连线交叉：%s × %s（%d 处）" % (routes[i].edge.key, routes[j].edge.key, c), "warn")
            if o:
                overlap_pairs += o
                add("E2", "连线共线重叠：%s × %s（%d 段）" % (routes[i].edge.key, routes[j].edge.key, o), "warn")

    # ---- E6 文字溢出 ----
    for nid, b in nodes.items():
        if b.shape in ("circle", "diamond", "hexagon"):
            continue
        # 宽箭头 / 容器框的文字画在形状之外（旁注、分区文字），不做"框内溢出"检查
        if b.shape in ("block_arrow", "container"):
            continue
        size = b.size or st["font_size"]
        sub_size = max(size - 1.5, 6.0) if b.sub else 0.0
        inner_w = b.w - st["pad_x"] - 0.04
        inner_h = b.h - st["pad_y"]
        _pad = st["pad_x"] + 0.04
        lt = fit_text(b.text, b.w, 10.0, size, pad_x_in=_pad, pad_y_in=st["pad_y"])[1]
        ls = fit_text(b.sub, b.w, 10.0, sub_size, pad_x_in=_pad, pad_y_in=st["pad_y"])[1] if b.sub else []
        need_h = block_height_in(lt, size, 1.16) + block_height_in(ls, sub_size, 1.14)
        from .text import WIDTH_SAFE as _WS
        max_w = max(text_width_in(l, size) for l in lt) * _WS if lt else 0
        if max_w > inner_w + 0.01:
            add("E6", "方框 %s 文字超宽：需要 %.2f in，可用 %.2f in" % (nid, max_w, inner_w), "warn")
        if need_h > inner_h + 0.02:
            add("E6", "方框 %s 文字超高：需要 %.2f in，可用 %.2f in" % (nid, need_h, inner_h), "warn")

    # ---- E7 标签压框 / 重叠 ----
    boxes = [(nid, b) for nid, b in nodes.items()]
    lab_rects = []
    for r in routes:
        if not r.edge.label or not r.label_xy:
            continue
        size = st["edge_size"]
        w = text_width_in(r.edge.label, size) + 0.04
        h = line_height_pt(size) / 72.0 + 0.02
        cx, cy = r.label_xy
        rect = (cx - w / 2, cy - h / 2, cx + w / 2, cy + h / 2)
        for nid, b in boxes:
            if rect[0] < b.x + b.w and rect[2] > b.x and rect[1] < b.y + b.h and rect[3] > b.y:
                add("E7", "标签「%s」压住方框 %s" % (r.edge.label, nid), "warn")
        for (okey, orect) in lab_rects:
            if rect[0] < orect[2] and rect[2] > orect[0] and rect[1] < orect[3] and rect[3] > orect[1]:
                add("E7", "标签重叠：「%s」与 %s" % (r.edge.label, okey), "warn")
        lab_rects.append((r.edge.key, rect))

    # ---- E8/E9 端口对称与中心 ----
    # 口径：同一条边上的全部端口（出线 + 入线）统一检查——单端口必须居中；
    # 多端口必须等间距且关于边框中心对称（与 assign_ports 的实现一致）。
    from .route import assign_ports, _side_axis
    ports = assign_ports(spec, nodes, lr, lay.groups)
    # 显式指定位置的端口（exit_at / enter_at）不参与"居中/等间距/对称"检查
    _emap = {e.key: e for e in spec.edges}
    explicit_keys = set()
    for e in spec.edges:
        if e.exit_at is not None:
            explicit_keys.add("E:" + e.key)
        if e.enter_at is not None:
            explicit_keys.add("I:" + e.key)
    _boxes = dict(nodes)
    for _g in lay.groups:
        _boxes.setdefault(_g["id"], _g["box"])
    groups: dict[tuple, list] = defaultdict(list)
    for k, p in ports.items():
        if k in explicit_keys:
            continue
        groups[(p.node, p.side)].append(p)
    for (node, side), ps in groups.items():
        if any(getattr(p, "bar", False) for p in ps):
            continue      # 总线横条的对齐落点：位置由对端决定，不做等间距/对称检查
        box = _boxes.get(node)
        if box is None:
            continue
        fixed, lo, hi, _n = _side_axis(box, side)
        center = (lo + hi) / 2.0
        coords = sorted(p.y if side in ("left", "right") else p.x for p in ps)
        if len(coords) == 1:
            if abs(coords[0] - center) > 0.01:
                add("E9", "端口 %s.%s 不在边中心：%.3f vs %.3f" % (node, side, coords[0], center), "warn")
        else:
            gaps = [coords[i + 1] - coords[i] for i in range(len(coords) - 1)]
            if max(gaps) - min(gaps) > 0.005:
                add("E8", "端口 %s.%s 间距不等：%s" % (node, side, ["%.3f" % g for g in gaps]), "warn")
            mid = (coords[0] + coords[-1]) / 2.0
            if abs(mid - center) > 0.01:
                add("E8", "端口 %s.%s 未关于中心对称：中点 %.3f，中心 %.3f" % (node, side, mid, center), "warn")

    # ---- E10 越界 ----
    for nid, b in nodes.items():
        if b.x < 0.02 or b.y < 0.02 or b.x + b.w > lay.page_w - 0.02 or b.y + b.h > lay.page_h - 0.02:
            add("E10", "方框 %s 超出页面" % nid, "error")
    for r in routes:
        for (x, y) in r.points:
            if x < 0.01 or y < 0.01 or x > lay.page_w - 0.01 or y > lay.page_h - 0.01:
                add("E10", "连线 %s 越出页面" % r.edge.key, "warn")
                break

    # ---- E11 分组框交叠 ----
    gs = lay.groups
    def _is_ancestor(a, b) -> bool:
        """a 是否为 b 的祖先分组（嵌套分组允许包含关系，不算交叠）。"""
        cur, guard = gs_by_id.get(b, {}).get("parent"), 0
        while cur and guard < 20:
            if cur == a:
                return True
            cur = gs_by_id.get(cur, {}).get("parent")
            guard += 1
        return False
    gs_by_id = {g["id"]: g for g in gs}
    for i in range(len(gs)):
        for j in range(i + 1, len(gs)):
            if _is_ancestor(gs[i]["id"], gs[j]["id"]) or _is_ancestor(gs[j]["id"], gs[i]["id"]):
                continue
            a, b = gs[i]["box"], gs[j]["box"]
            if a.x < b.x + b.w - 1e-3 and a.x + a.w > b.x + 1e-3 and \
               a.y < b.y + b.h - 1e-3 and a.y + a.h > b.y + 1e-3:
                add("E11", "分组框交叠：%s 与 %s" % (gs[i]["id"], gs[j]["id"]), "error")

    # ---- E12 大边框包住全部 ----
    fr = getattr(lay, "frame", None)
    if fr:
        fb = fr["box"]
        for g in gs:
            gb = g["box"]
            if not (fb.x - 1e-3 <= gb.x and fb.y - 1e-3 <= gb.y and
                    gb.x + gb.w <= fb.x + fb.w + 1e-3 and gb.y + gb.h <= fb.y + fb.h + 1e-3):
                add("E12", "分组 %s 超出大边框" % g["id"], "error")
        for nid, b in nodes.items():
            if not (fb.x - 1e-3 <= b.x and fb.y - 1e-3 <= b.y and
                    b.x + b.w <= fb.x + fb.w + 1e-3 and b.y + b.h <= fb.y + fb.h + 1e-3):
                add("E12", "节点 %s 超出大边框" % nid, "error")

    # 汇总
    errors = sum(1 for i in issues if i["severity"] == "error")
    warns = sum(1 for i in issues if i["severity"] == "warn")
    return {
        "issues": issues,
        "summary": {
            "errors": errors,
            "warnings": warns,
            "crossings": cross_pairs,
            "overlaps": overlap_pairs,
            "bend_hist": dict(sorted(bend_hist.items())),
            "routes": len(routes),
            "nodes": len(nodes),
        },
    }
