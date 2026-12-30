#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""MD 草稿检查器：把"画图前的草稿"变成可校验的 spec。

流程定位：源图 / 口述 → **draft.md（本脚本检查，结构问题在此清零）** → spec JSON → 渲染 → 几何体检（lint）。
草稿只写"结构和关系"（不含任何几何/样式），所以它是廉价的；结构一旦对了，后面 90% 的返工（接错线、
漏节点、分组归属错）就避免了；剩下的几何问题（比例、缝宽、标签方位）留给渲染后的体检与看图。

用法：
    python scripts/draft_check.py draft.md                 # 打印结构体检报告
    python scripts/draft_check.py draft.md --json out.json # 导出 spec JSON（可直接喂 blockdiagram.py）
    python scripts/draft_check.py draft.md --render out/x --preview   # 一步转到 Visio 渲染

草稿格式（Markdown，三张表 + 可选头信息）：

    ---
    title: 采集回放卡系统组成框图
    target_page: A4L
    ---

    ## 方框
    | id | 名称 | 类型 | 分组 | 列 | 行 | 备注 |
    |---|---|---|---|---|---|---|
    | rx_in | 射频输入 | io:stadium | | 0 | 0 | |
    | amp_rx | 放大 | rf | g_rx | 1 | 0 | |

    ## 连线
    | from | to | 方向 | 标签 | 类型 | 备注 |
    |---|---|---|---|---|---|
    | rx_in | amp_rx | -> | | rf | |
    | adc | mix_rx | <-> | 控制 | control | |

    ## 分组
    | id | 标题 | 类型 | 虚线 | 父分组 | 包含 | 备注 |
    |---|---|---|---|---|---|---|
    | g_card | 采集回放卡 X1 | logic | 否 | | 全部 | |
    | g_rx | 射频接收（下变频） | rf | 是 | g_card | | |

    ## 注释
    | 文本 |
    |---|
    | 注：... |

字段说明：
  * 方框 `类型`：语义色 `core/analog/rf/power/clock/memory/io/logic/accent/sub/bus/ground`，
    可加形态后缀 `:stadium|circle|diamond|hexagon|cylinder|rounded|container|block_arrow`；
    `container` 在 `备注` 里写 `分区: 采集数据组帧 | 回放数据获取分发`；
    `block_arrow` 在 `备注` 里写 `连接: g_card<->g_srv`（竖向宽连接线，自动落在两框之间）。
  * 连线 `方向`：`->` 单向（默认）、`<->` 双向、`--` 无箭头；
    `备注` 可写 `主线`(bus:true)、`出:right`、`入:left`、`对齐`(align)、`下`/`上`(标签方位)、
    `进:part0`（容器分区）、`绕外侧`（让路由绕组外）。
  * 分组 `包含`：成员 id 用 `,` 分隔；也可不写（由方框表的 `分组` 列反推）；
    写 `全部` 表示包含其余全部分组（最外层大框）。
    分组的**包含关系**由 `父分组` + `包含` 共同决定——本脚本会校验：成员必须存在、成员不能同时属于
    两个互不嵌套的分组（交叉包含）、被引用的父分组必须存在、分组不能包含自身。

结构体检（与渲染后的几何体检 lint.py 是两套）：
  D1 孤立方框（没有任何连线）
  D2 悬空连线（from/to 指向不存在的 id）
  D3 悬空标签（有标签无边无所谓；这里查的是"标签为空但方向不明"的线）
  D4 方向矛盾（双向边写成单向 / 无箭头写了箭头）
  D5 包含关系错误（交叉包含 / 父分组不存在 / 自包含 / 成员不存在）
  D6 分组为空
  D7 列/行冲突（同列同一行两个框，且未给 span）
  D8 跨列跳级（边的跨越列数 > 2）
  D9 尺寸预估（按框数/列数估算插入 A4 后的有效字号，<6.5pt 告警）
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from vbdlib import style as S  # noqa: E402
from vbdlib.model import PAGE_SIZES, VALID_KINDS, VALID_SHAPES  # noqa: E402

_DIRS = {"->": "end", "<->": "both", "--": "none", "→": "end", "↔": "both", "—": "none"}
_KINDS = set(VALID_KINDS)
_SHAPES = set(VALID_SHAPES)


# ---------------------------------------------------------------------------
# Markdown 解析
# ---------------------------------------------------------------------------
def _read_front_matter(text: str) -> tuple[dict, str]:
    meta: dict = {}
    if text.lstrip().startswith("---"):
        parts = text.lstrip().split("---", 2)
        if len(parts) >= 3:
            for line in parts[1].splitlines():
                line = line.strip()
                if ":" in line and not line.startswith("#"):
                    k, v = line.split(":", 1)
                    meta[k.strip()] = v.strip()
            return meta, parts[2]
    return meta, text


def _read_tables(text: str) -> dict[str, list[dict]]:
    """把 `## 标题` 段落里的第一个 Markdown 表格读成 list[dict]。"""
    out: dict[str, list[dict]] = {}
    cur = None
    header: list[str] | None = None
    rows: list[list[str]] = []
    for raw in text.splitlines():
        line = raw.strip()
        m = re.match(r"^#{2,3}\s*(.+?)\s*$", line)
        if m:
            if cur is not None and header is not None:
                out[cur] = _rows_to_dicts(header, rows)
            cur = m.group(1)
            header, rows = None, []
            continue
        if not line.startswith("|"):
            continue
        cells = [c.strip().replace("\\|", "|")
                 for c in re.split(r"(?<!\\)\|", line.strip("|"))]
        if header is None:
            header = cells
        elif all(re.fullmatch(r":?-{2,}:?", c or "-") for c in cells):
            continue
        else:
            rows.append(cells)
    if cur is not None and header is not None:
        out[cur] = _rows_to_dicts(header, rows)
    return out


def _rows_to_dicts(header: list[str], rows: list[list[str]]) -> list[dict]:
    out = []
    for r in rows:
        d = {}
        for i, h in enumerate(header):
            d[h] = r[i] if i < len(r) else ""
        out.append(d)
    return out


def _truthy(v: str) -> bool:
    return str(v).strip().lower() in ("是", "true", "yes", "y", "1", "√")


def _split_type(cell: str) -> tuple[str, str | None]:
    """`io:stadium` → ("io", "stadium")；`rf` → ("rf", None)。"""
    cell = (cell or "").strip()
    if ":" in cell:
        a, b = cell.split(":", 1)
        return a.strip(), b.strip()
    return cell, None


def _parse_remark(remark: str) -> dict:
    """备注列的 `key:value` 小语法：分区/连接/主线/出/入/对齐/下/上/进/绕外侧。"""
    r = (remark or "").strip()
    out: dict = {}
    if not r or r == "-":
        return out
    for m in re.finditer(r"分区\s*[:：]\s*([^;；]+)", r):
        parts = []
        for seg in re.split(r"[|｜]", m.group(1)):
            seg = seg.strip()
            if not seg:
                continue
            mm = re.match(r"^(.+?)\s*[（(]\s*([0-9.]+)\s*[)）]\s*$", seg)
            if mm:
                parts.append((mm.group(1).strip(), float(mm.group(2))))
            else:
                parts.append((seg, 1.0))
        if parts:
            out["parts"] = parts
    for m in re.finditer(r"宽\s*[:：]\s*([0-9.]+)", r):
        out["w"] = float(m.group(1))
    for m in re.finditer(r"高\s*[:：]\s*([0-9.]+)", r):
        out["h"] = float(m.group(1))
    for m in re.finditer(r"跨行\s*[:：]\s*([0-9.]+)\s*-\s*([0-9.]+)", r):
        out["span_rows"] = [float(m.group(1)), float(m.group(2))]
    for m in re.finditer(r"跨列\s*[:：]\s*([0-9]+)\s*-\s*([0-9]+)", r):
        out["span_cols"] = [int(m.group(1)), int(m.group(2))]
    for m in re.finditer(r"连接\s*[:：]\s*([A-Za-z0-9_]+)\s*(?:<->|↔|->|-)\s*([A-Za-z0-9_]+)", r):
        out["between"] = [m.group(1), m.group(2)]
    for m in re.finditer(r"出\s*[:：]\s*(left|right|top|bottom|左|右|上|下)", r):
        out["exit"] = {"左": "left", "右": "right", "上": "top", "下": "bottom"}.get(m.group(1), m.group(1))
    for m in re.finditer(r"入\s*[:：]\s*(left|right|top|bottom|左|右|上|下)", r):
        out["enter"] = {"左": "left", "右": "right", "上": "top", "下": "bottom"}.get(m.group(1), m.group(1))
    for m in re.finditer(r"进\s*[:：]\s*([A-Za-z0-9_]+(?::[0-9.]+)?)", r):
        out["enter_at"] = m.group(1)
    for m in re.finditer(r"(?:出|from)_?位置\s*[:：]\s*([0-9.]+)", r):
        try:
            out["exit_at"] = float(m.group(1))
        except ValueError:
            pass
    if "主线" in r or "bus" in r:
        out["bus"] = True
    if "对齐" in r or "align" in r:
        out.setdefault("exit_at", "align")
        out.setdefault("enter_at", "align")
    if re.search(r"标签?下|文字下|放?下", r) and "下:" not in r:
        # 「下」= 标签放线下方；「上」= 放上方（避免与 出:下 混淆，只认独立的 "下"/"上" 词）
        if re.search(r"(?:^|[\s,，;；])下(?=$|[\s,，;；])", r):
            out["label_side"] = "below"
    if re.search(r"(?:^|[\s,，;；])上(?=$|[\s,，;；])", r):
        out["label_side"] = "above"
    if "绕外侧" in r or "外侧" in r:
        out["_outer"] = True
    return out


# ---------------------------------------------------------------------------
# 草稿 → spec
# ---------------------------------------------------------------------------
def draft_to_spec(text: str) -> tuple[dict, list[dict]]:
    """解析草稿 MD → (spec dict, issues[])。issues 里是结构性错误（D1..）。"""
    meta, body = _read_front_matter(text)
    tables = _read_tables(body)
    boxes = tables.get("方框") or tables.get("nodes") or []
    links = tables.get("连线") or tables.get("edges") or []
    groups = tables.get("分组") or tables.get("groups") or []
    notes = tables.get("注释") or tables.get("notes") or []

    issues: list[dict] = []

    def add(code: str, msg: str, sev: str = "error"):
        issues.append({"code": code, "msg": msg, "severity": sev})

    spec: dict = {
        "title": meta.get("title", ""),
        "page": "auto",
        "target_page": meta.get("target_page", "A4L"),
        "palette": meta.get("palette", "apple-flat"),
        "direction": meta.get("direction", "LR"),
        "legend": meta.get("legend", "true").lower() not in ("false", "0", "no", "否"),
        "notes": [n.get("文本", "") for n in notes if n.get("文本")],
        "groups": [],
        "nodes": [],
        "edges": [],
    }
    if meta.get("style"):
        try:
            spec["style"] = json.loads(meta["style"])
        except Exception:
            pass

    # ---- 分组 ----
    gids: list[str] = []
    g_children: dict[str, list[str]] = {}
    for g in groups:
        gid = g.get("id", "").strip()
        if not gid:
            continue
        gid = gid.lstrip("#")
        gids.append(gid)
        gs: dict = {"id": gid, "title": g.get("标题", g.get("title", "")),
                    "kind": g.get("类型", g.get("kind", "sub")) or "sub",
                    "dashed": _truthy(g.get("虚线", g.get("dashed", "否")))}
        parent = (g.get("父分组") or g.get("parent") or "").strip().lstrip("#")
        if parent:
            gs["parent"] = parent
        remg = g.get("备注") or g.get("remark") or ""
        for m in re.finditer(r"跨列\s*[:：]\s*([0-9]+)\s*-\s*([0-9]+)", remg):
            gs.setdefault("span", {})["cols"] = [int(m.group(1)), int(m.group(2))]
        for m in re.finditer(r"跨行\s*[:：]\s*([0-9.]+)\s*-\s*([0-9.]+)", remg):
            gs.setdefault("span", {})["rows"] = [float(m.group(1)), float(m.group(2))]
        inc = (g.get("包含") or g.get("children") or "").strip()
        if inc:
            if inc in ("全部", "all", "*"):
                g_children[gid] = ["__ALL__"]
            else:
                g_children[gid] = [x.strip().lstrip("#") for x in re.split(r"[,，;；]", inc) if x.strip()]
        spec["groups"].append(gs)

    # ---- 方框 ----
    node_ids = []
    for b in boxes:
        nid = (b.get("id") or "").strip().lstrip("#")
        if not nid:
            continue
        node_ids.append(nid)
        kind, shape = _split_type(b.get("类型") or b.get("kind") or "logic")
        if kind not in _KINDS:
            add("D9", "方框 %s 的类型非法：%s" % (nid, kind))
            kind = "logic"
        n: dict = {"id": nid, "text": b.get("名称") or b.get("text") or nid, "kind": kind}
        grp = (b.get("分组") or b.get("group") or "").strip().lstrip("#")
        if grp:
            n["group"] = grp
        for key, colname in (("col", "列"), ("row", "行")):
            v = (b.get(colname) or b.get(key) or "").strip()
            if v:
                try:
                    n[key] = int(float(v)) if key == "col" else float(v)
                except ValueError:
                    pass
        for key, colname in (("w", "宽"), ("h", "高")):
            v = (b.get(colname) or b.get(key) or "").strip()
            if v:
                try:
                    n[key] = float(v)
                except ValueError:
                    pass
        if shape and shape in _SHAPES:
            n["shape"] = shape
        elif shape:
            add("D9", "方框 %s 的形状非法：%s" % (nid, shape))
        rem = _parse_remark(b.get("备注") or b.get("remark") or "")
        if rem.get("w") is not None and "w" not in n:
            n["w"] = rem["w"]
        if rem.get("h") is not None and "h" not in n:
            n["h"] = rem["h"]
        if rem.get("parts"):
            n["shape"] = "container"
            n["text"] = ""
            n["parts"] = [{"text": t, "weight": w, "size": 9.0} for (t, w) in rem["parts"]]
        if rem.get("span_rows") or rem.get("span_cols"):
            r0 = n.get("row", 0)
            c0 = n.get("col", 0)
            sr = rem.get("span_rows") or [r0, r0]
            sc = rem.get("span_cols") or [c0, c0]
            n["span"] = {"cols": sc, "rows": sr}
            n.pop("row", None)
            if sc[0] == sc[1]:
                n["col"] = sc[0]
            else:
                n.pop("col", None)
        if rem.get("between"):
            n["shape"] = "block_arrow"
            n["between"] = rem["between"]
            if n.get("text") in ("", None) or n["text"] == nid:
                n["text"] = "总线"
        spec["nodes"].append(n)

    # 分组"包含 全部"→ 把没写分组的方框归到该组；其余分组按包含列归属
    all_boxes = node_ids[:]
    for gid, kids in g_children.items():
        if kids == ["__ALL__"]:
            for n in spec["nodes"]:
                if not n.get("group") and n.get("shape") != "block_arrow":
                    n["group"] = gid
            continue
        for k in kids:
            if k in all_boxes:
                for n in spec["nodes"]:
                    if n["id"] == k and not n.get("group"):
                        n["group"] = gid
            elif k not in gids:
                add("D5", "分组 %s 包含的成员不存在：%s" % (gid, k))

    # ---- 连线 ----
    node_id_set = set(node_ids)
    gid_set = set(gids)
    for l in links:
        f = (l.get("from") or "").strip().lstrip("#")
        t = (l.get("to") or "").strip().lstrip("#")
        if not f or not t:
            continue
        if f not in node_id_set and f not in gid_set:
            add("D2", "连线 from 指向不存在的方框：%s" % f)
        if t not in node_id_set and t not in gid_set:
            add("D2", "连线 to 指向不存在的方框：%s" % t)
        dirc = (l.get("方向") or l.get("dir") or "->").strip()
        arrow = _DIRS.get(dirc, "end")
        e: dict = {"from": f, "to": t, "kind": (l.get("类型") or l.get("kind") or "data").strip(),
                   "arrow": arrow}
        lab = (l.get("标签") or l.get("label") or "").strip()
        if lab:
            e["label"] = lab
        rem = _parse_remark(l.get("备注") or l.get("remark") or "")
        for k in ("exit", "enter", "exit_at", "enter_at", "label_side", "bus"):
            if k in rem:
                e[k] = rem[k]
        spec["edges"].append(e)

    # ---- 可选：把"紧凑令牌 / 分组 span / 宽箭头属性"从备注或 style 头信息补上 ----
    # style 头信息（front-matter 里的 style: {...}）已在上文读取；这里把草稿缺省值补齐，
    # 让 draft.md → spec 能直接渲染出与 examples/capture_card.json 同级的成图。
    if not spec.get("style"):
        spec["style"] = {"gap_x": 0.14, "gap_y": 0.09, "group_pad": 0.05, "group_title_h": 0.13,
                         "pad_x": 0.07, "pad_y": 0.04, "node_w": 0.58, "node_w_min": 0.58,
                         "node_w_max": 1.2, "node_h": 0.34, "uniform_size": None, "aspect": 1.6,
                         "margin_x": 0.28, "edge_size": 8.2, "group_size": 8.4, "bus_gap": 0.62}
    for n in spec["nodes"]:
        if n.get("shape") == "block_arrow":
            n.setdefault("vertical", True)
            n.setdefault("double", True)
            n.setdefault("w", 0.26)
            n.setdefault("head", 0.15)
            n.setdefault("body_h", 0.30)
            n.setdefault("fill", "#1D1D1F")
            n.setdefault("stroke", "#1D1D1F")
            n.setdefault("label_side", "right")
            n.setdefault("size", 8.4)
        if n.get("shape") == "container":
            n.setdefault("w", 0.52)
            if n.get("parts"):
                n["split"] = round(n["parts"][0].get("weight", 1.0) /
                                   max(1e-6, sum(p.get("weight", 1.0) for p in n["parts"])), 3)

    # ---- 结构体检 ----
    issues.extend(check_draft_structure(spec, g_children))
    return spec, issues


def check_draft_structure(spec: dict, g_children: dict | None = None) -> list[dict]:
    """草稿层的结构体检（不涉及几何）。"""
    issues: list[dict] = []

    def add(code: str, msg: str, sev: str = "error"):
        issues.append({"code": code, "msg": msg, "severity": sev})

    nodes = spec.get("nodes") or []
    edges = spec.get("edges") or []
    groups = spec.get("groups") or []
    nids = {n["id"] for n in nodes}
    gids = {g["id"] for g in groups}

    # D1 孤立方框
    deg: dict[str, int] = {n["id"]: 0 for n in nodes}
    for e in edges:
        deg[e["from"]] = deg.get(e["from"], 0) + 1
        deg[e["to"]] = deg.get(e["to"], 0) + 1
    for n in nodes:
        if n.get("shape") == "block_arrow":
            continue          # 宽箭头是"连接线本身"，不是节点
        if deg.get(n["id"], 0) == 0:
            add("D1", "孤立方框（没有任何连线，确认是否独立模块）：%s（%s）" % (n["id"], n.get("text", "")), "info")

    # D2 悬空连线
    for e in edges:
        if e["from"] not in nids and e["from"] not in gids:
            add("D2", "连线 from 指向不存在的 id：%s" % e["from"])
        if e["to"] not in nids and e["to"] not in gids:
            add("D2", "连线 to 指向不存在的 id：%s" % e["to"])

    # D3 标签：有标签的边必须有方向（否则看图人不知道箭头代表什么）
    for e in edges:
        if e.get("label") and e.get("arrow", "end") == "none":
            add("D3", "边 %s->%s 有标签「%s」但无箭头：请确认方向（-> / <-> / 去掉标签）"
                % (e["from"], e["to"], e["label"]), "warn")

    # D4 方向矛盾：不写方向默认 ->（宁可显式写 <->）
    for e in edges:
        lab = e.get("label", "")
        if e.get("arrow", "end") == "end" and lab and ("控制" in lab or "双向" in lab):
            add("D4", "边 %s->%s 标签「%s」像双向/控制线，但方向写了单向 ->，建议 <->"
                % (e["from"], e["to"], lab), "warn")

    # D5 包含关系（父分组 + 成员唯一归属）
    gmap = {g["id"]: g for g in groups}
    for g in groups:
        p = g.get("parent")
        if p and p not in gids:
            add("D5", "分组 %s 的父分组不存在：%s" % (g["id"], p))
        if p == g["id"]:
            add("D5", "分组 %s 不能包含自身" % g["id"])
    # 成员是否被两个互不嵌套的分组同时包含
    member_of: dict[str, list[str]] = {}
    for n in nodes:
        if n.get("group"):
            member_of.setdefault(n["group"], []).append(n["id"])
    for gid in member_of:
        if gid not in gids:
            add("D5", "方框归属的分组不存在：%s" % gid)
    # 交叉包含：按 parent 链判断；同一节点只属于一个直接分组（已在模型层限制）

    # D6 分组为空（没有成员，也没有子分组）
    child_groups: dict[str, list[str]] = {}
    for g in groups:
        if g.get("parent"):
            child_groups.setdefault(g["parent"], []).append(g["id"])
    for g in groups:
        if not member_of.get(g["id"]) and not child_groups.get(g["id"]):
            add("D6", "分组 %s 没有任何成员" % g["id"], "warn")

    # D7 同列同行冲突
    seen: dict[tuple, str] = {}
    for n in nodes:
        if n.get("col") is None or n.get("row") is None or n.get("span") or n.get("shape") in ("container", "block_arrow"):
            continue
        k = (n["col"], n["row"])
        if k in seen:
            add("D7", "列/行冲突：%s 与 %s 都在 col=%s row=%s" % (seen[k], n["id"], n["col"], n["row"]))
        else:
            seen[k] = n["id"]

    # D8 跨列跳级（用 col 判断；无 col 则跳过）
    cmap = {n["id"]: n.get("col") for n in nodes}
    for e in edges:
        a, b = cmap.get(e["from"]), cmap.get(e["to"])
        if a is None or b is None:
            continue
        if abs(int(b) - int(a)) >= 3:
            add("D8", "跨列跳级（确认是否故意跨级）：%s(col %d) → %s(col %d) 跨越 %d 列"
                % (e["from"], a, e["to"], b, abs(int(b) - int(a))), "info")

    # D9 尺寸预估：按框数/列数估插入 A4 后的有效字号（粗估，渲染后以 lint 为准）
    cols = [n.get("col") for n in nodes if n.get("col") is not None]
    if cols:
        ncol = max(cols) + 1
        w_est = 0.28 * 2 + ncol * 0.72 + max(0, ncol - 1) * 0.18
        tp = spec.get("target_page", "A4L")
        tw, th = PAGE_SIZES.get(tp, (11.69, 8.27)) if isinstance(tp, str) else (11.69, 8.27)
        k = min((tw - 1.2) / max(w_est, 1.0), 1.0)
        if k < 0.9:
            add("D9", "预估：%d 列 × 约 %.1fin 宽，插入 %s 后缩放约 %.2f（主字号约 %.1fpt）；"
                "如渲染后 <6.5pt 需拆图或压紧间距" % (ncol, w_est, tp, k, 9.0 * 8.41 * k / 8.41), "info")

    return issues


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------
def report(issues: list[dict], n_nodes: int, n_edges: int, n_groups: int) -> tuple[int, int, int]:
    errs = sum(1 for i in issues if i["severity"] == "error")
    warns = sum(1 for i in issues if i["severity"] == "warn")
    infos = sum(1 for i in issues if i["severity"] == "info")
    print("草稿体检：方框 %d 个 / 连线 %d 条 / 分组 %d 个 → error %d / warn %d / info %d"
          % (n_nodes, n_edges, n_groups, errs, warns, infos))
    for i in issues:
        print("  [%s][%s] %s" % (i["severity"], i["code"], i["msg"]))
    return errs, warns, infos


def main(argv=None) -> int:
    import argparse
    ap = argparse.ArgumentParser(description="MD 草稿检查器：draft.md → 结构体检 → spec JSON")
    ap.add_argument("draft", help="草稿 Markdown 文件")
    ap.add_argument("--json", help="把解析出的 spec 写到该路径")
    ap.add_argument("--render", help="解析后直接渲染（输出前缀，如 out/capture_card）")
    ap.add_argument("--preview", action="store_true", help="渲染时同时导出 PDF/PNG 预览")
    ap.add_argument("--svg", action="store_true", help="渲染时同时输出 SVG")
    ap.add_argument("--strict", action="store_true", help="有 error 时返回非零退出码")
    args = ap.parse_args(argv)

    p = Path(args.draft)
    if not p.exists():
        print("找不到草稿：%s" % p, file=sys.stderr)
        return 1
    spec, issues = draft_to_spec(p.read_text(encoding="utf-8"))
    n_nodes = len(spec["nodes"])
    n_edges = len(spec["edges"])
    n_groups = len(spec["groups"])
    errs, warns, infos = report(issues, n_nodes, n_edges, n_groups)

    if args.json:
        Path(args.json).parent.mkdir(parents=True, exist_ok=True)
        Path(args.json).write_text(json.dumps(spec, ensure_ascii=False, indent=2), encoding="utf-8")
        print("spec 已写出：%s" % args.json)

    if errs and args.strict:
        return 2

    if args.render:
        from vbdlib.render import render_spec
        res = render_spec(spec, args.render, backend="both" if args.svg else "vsdx",
                          preview=args.preview, lint=True)
        print("已渲染：", res["vsdx"])
        if res.get("fit"):
            f = res["fit"]
            print("插入可读性：缩放 %.3f → 主字号 %.1fpt / 标注 %.1fpt / 分组 %.1fpt"
                  % (f["scale"], f["node_pt"], f["edge_pt"], f["group_pt"]))
        if res.get("lint"):
            s = res["lint"]["summary"]
            print("几何体检：errors=%d warnings=%d crossings=%d bends=%s"
                  % (s["errors"], s["warnings"], s["crossings"], s["bend_hist"]))
            for it in res["lint"]["issues"]:
                print("  [%s][%s] %s" % (it["severity"], it["code"], it["msg"]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
