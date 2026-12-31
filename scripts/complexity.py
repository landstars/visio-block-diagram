# -*- coding: utf-8 -*-
"""复杂度评估：给框图打「低 / 中 / 高」标，并给出对应的一段式绘图流程建议。

用法：
    python scripts/complexity.py examples/capture_card.json
    python scripts/complexity.py examples/drafts/capture_card.md
    python scripts/complexity.py examples/*.json --table

复杂度评分（0~∞ 的连续分，再分档）：
    结构规模   N(节点) E(边) G(分组) 嵌套深度
    布局压力   单列最大节点数 max_col、跨列 span 节点、特殊形状
    走线压力   预估交叉（拓扑粗估）、折点总数、扇出（单节点最大度数）
    可读性     插入目标页（A4L/A4P）后的有效字号（有 target_page 时评估）

分档阈值（默认，可用 --low / --high 改）：
    低 complex < 21      中 21 ≤ complex < 32      高 ≥ 32
    对应示例：signal_chain / mcu_bus_matrix / capture_card 这一档的分布与经验一致。
"""

from __future__ import annotations

import json
import os
import sys

# ---- 评分权重 ---------------------------------------------------------------
W_NODE = 0.35
W_EDGE = 0.30
W_GROUP = 0.90
W_DEPTH = 1.60
W_MAXCOL = 0.60
W_SPAN = 1.50
W_SPECIAL = 1.50
W_FAN = 0.25
W_CROSS = 1.40
W_BEND = 0.20

LEVEL_LOW = 21.0
LEVEL_HIGH = 32.0


def _spec_from_any(path: str) -> dict:
    """接受 spec JSON 或草稿 MD；草稿走 draft_check 解析。"""
    if path.lower().endswith(".md"):
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        import draft_check as dc
        spec, _ = dc.draft_to_spec(open(path, encoding="utf-8").read())
        return spec
    return json.load(open(path, encoding="utf-8"))


def measure(spec: dict) -> dict:
    """只按 spec 的结构字段做复杂度度量（不渲染，快）。"""
    nodes = [n for n in spec.get("nodes", []) if n.get("shape") not in ("block_arrow",)]
    edges = spec.get("edges", []) or []
    groups = spec.get("groups", []) or []
    n, e, g = len(nodes), len(edges), len(groups)

    cols: dict = {}
    for nd in nodes:
        c = nd.get("col")
        if c is not None:
            cols[c] = cols.get(c, 0) + 1
    max_col = max(cols.values()) if cols else 0

    span = sum(1 for nd in nodes if nd.get("span"))
    special = sum(1 for nd in spec.get("nodes", [])
                  if nd.get("shape") in ("block_arrow", "container"))

    parent = {gg["id"]: gg.get("parent") for gg in groups}

    def depth(gid):
        dd, cur, guard = 0, gid, 0
        while parent.get(cur) and guard < 20:
            cur = parent[cur]
            dd += 1
            guard += 1
        return dd

    depth_max = max([depth(gg["id"]) for gg in groups], default=0)

    deg: dict = {}
    for ed in edges:
        deg[ed["from"]] = deg.get(ed["from"], 0) + 1
        deg[ed["to"]] = deg.get(ed["to"], 0) + 1
    fan = max(deg.values()) if deg else 0

    labels = sum(1 for ed in edges if ed.get("label"))
    buses = sum(1 for ed in edges if ed.get("kind") == "bus")

    return dict(nodes=n, edges=e, groups=g, depth=depth_max, max_col=max_col,
                span=span, special=special, fan=fan, labels=labels, buses=buses)


def estimate_geometry(spec: dict) -> dict:
    """跑一次真实布局+路由（不落盘），拿交叉数 / 折点数；失败时返回 0。"""
    try:
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        from vbdlib import style as S
        from vbdlib.layout import layout
        from vbdlib.model import parse_spec
        from vbdlib.route import route_edges
        from vbdlib.lint import lint_all

        sp = parse_spec(spec)
        lay = layout(sp)
        routes, _ = route_edges(sp, lay.nodes, lay.groups, S.get_palette(sp.palette),
                                sp.direction != "TB", lay.page_w, lay.page_h, lay.style)
        res = lint_all(sp, lay, routes, S.get_palette(sp.palette), sp.direction != "TB")
        summ = res["summary"]
        bends = sum(int(k) * v for k, v in (summ.get("bend_hist") or {}).items())
        fit = (lay.style or {}).get("_fit") or {}
        return dict(crossings=summ.get("crossings", 0), bends=bends,
                    node_pt=fit.get("node_pt"), edge_pt=fit.get("edge_pt"),
                    page=(lay.page_w, lay.page_h))
    except Exception:
        return dict(crossings=0, bends=0, node_pt=None, edge_pt=None, page=None)


def score_of(m: dict, geo: dict | None = None) -> float:
    geo = geo or {}
    s = (W_NODE * m["nodes"] + W_EDGE * m["edges"] + W_GROUP * m["groups"] +
         W_DEPTH * m["depth"] + W_MAXCOL * m["max_col"] + W_SPAN * m["span"] +
         W_SPECIAL * m["special"] + W_FAN * m["fan"] +
         W_CROSS * geo.get("crossings", 0) + W_BEND * geo.get("bends", 0))
    return round(s, 1)


def level_of(score: float, low: float = LEVEL_LOW, high: float = LEVEL_HIGH) -> str:
    if score < low:
        return "低"
    if score < high:
        return "中"
    return "高"


def advice(level: str, m: dict) -> dict:
    """每个复杂度档的标准流程（与 references/complexity-workflow.md 一致）。"""
    if level == "低":
        return {
            "plan": "直出：col/row 全自动 + 默认令牌",
            "steps": ["草稿三表（方框/连线/分组）", "draft_check（0 error）",
                      "blockdiagram 直出（默认令牌）", "体检 = 0 error 后交付"],
            "tokens": "默认（gap_x 0.5 / gap_y 0.26 / node_w 1.5）",
            "lane": "不需要",
            "check": "lint 0 error；交叉 ≤ 1 可接受",
        }
    if level == "中":
        return {
            "plan": "半自动：显式 col/row + 紧凑令牌 + 分组行带（lane）",
            "steps": ["草稿三表 + 每列/每行显式分派", "draft_check（注意 D7 行列冲突）",
                      "给多分组设 lane: [r0,r1] 独占行带", "紧凑令牌（gap_x≈0.3 gap_y≈0.14）",
                      "render → 体检；E1 交叉 ≤ 2 且交叉处可区分即可",
                      "看图修 1 轮：补 exit/enter 或 label_side"],
            "tokens": "紧凑：gap_x 0.28~0.32 / gap_y 0.13~0.16 / group_pad 0.08 / group_title_h 0.16",
            "lane": "每个并行分组一条 lane；跨组总线/汇流用 span 节点",
            "check": "lint 0 error；E2 共线重叠必须为 0；交叉 ≤ 2 且不压字",
        }
    return {
        "plan": "精修：先分块（可拆图则拆）+ 显式端口/对齐 + 迭代体检",
        "steps": ["复杂度评估 → 判定是否拆成 2 张（>35 节点或有效字号 < 6.5pt 就拆）",
                  "草稿三表 + 分组 lane + 跨组边列表单独过一遍",
                  "显式 col/row + span 汇流条 + 达到目标的 exit/enter/align",
                  "紧凑令牌：gap_x 0.14~0.2 / gap_y 0.09~0.12 / group_pad 0.05~0.07",
                  "render → 体检；只允许「可区分的少量交叉」，E2/E11 必须为 0",
                  "看图 2 轮：按 lint 点位逐个砍折点/改端口；最后核对 A4 可读性 ≥6.5pt"],
        "tokens": "极紧：gap_x 0.14~0.20 / gap_y 0.09~0.12 / group_pad 0.05~0.07 / edge_size 8.2",
        "lane": "所有并行分组都必须给 lane；跨组总线用 span 横条",
        "check": "lint 0 error；E2 共线重叠 0；交叉尽量 ≤ 3；A4 有效字号 ≥ 6.5pt",
    }


def assess(path: str, geo: bool = True) -> dict:
    spec = _spec_from_any(path)
    m = measure(spec)
    g = estimate_geometry(spec) if geo else None
    sc = score_of(m, g)
    lv = level_of(sc)
    return {"file": path, "score": sc, "level": lv, "metrics": m,
            "geometry": g, "advice": advice(lv, m)}


def render_report(r: dict) -> str:
    m, g = r["metrics"], r["geometry"] or {}
    lines = []
    lines.append("复杂度：%s（score %.1f）｜ %s" % (r["level"], r["score"], r["advice"]["plan"]))
    lines.append("  规模：节点 %d / 边 %d / 分组 %d / 嵌套深度 %d / 单列最多 %d 节点 / "
                 "跨列条 %d / 特殊形状 %d / 扇出 %d"
                 % (m["nodes"], m["edges"], m["groups"], m["depth"], m["max_col"],
                    m["span"], m["special"], m["fan"]))
    if g:
        fit = ""
        if g.get("node_pt") is not None:
            fit = " / 插入后主字 %.1fpt 标注 %.1fpt" % (g["node_pt"], g["edge_pt"])
        lines.append("  估算：交叉 %d / 折点 %d%s" % (g.get("crossings", 0), g.get("bends", 0), fit))
    lines.append("  标准流程：%s" % " → ".join(r["advice"]["steps"]))
    lines.append("  令牌：%s ｜ 行带：%s" % (r["advice"]["tokens"], r["advice"]["lane"]))
    return "\n".join(lines)


def main(argv: list[str]) -> int:
    args = [a for a in argv if not a.startswith("-")]
    table = "--table" in argv
    brief = "--brief" in argv
    geo = "--fast" not in argv
    if not args:
        print(__doc__)
        return 1
    rows = [assess(p, geo=geo) for p in args]
    if table:
        for r in sorted(rows, key=lambda x: -x["score"]):
            m = r["metrics"]
            print("%-22s %5.1f %s   N=%2d E=%2d G=%d depth=%d maxcol=%d span=%d fan=%2d"
                  % (os.path.splitext(os.path.basename(r["file"]))[0], r["score"], r["level"],
                     m["nodes"], m["edges"], m["groups"], m["depth"], m["max_col"],
                     m["span"], m["fan"]))
    elif brief:
        for r in rows:
            print("%s｜%s（%.1f）｜%s" % (os.path.splitext(os.path.basename(r["file"]))[0],
                                         r["level"], r["score"], r["advice"]["plan"]))
    else:
        for r in rows:
            print("=== %s" % os.path.splitext(os.path.basename(r["file"]))[0])
            print(render_report(r))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
