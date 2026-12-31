# -*- coding: utf-8 -*-
"""规格（spec JSON / Python dict）解析与数据模型。

spec 顶层字段：
{
  "title": "图题",                  # 可选，页面顶部居中
  "caption": "图 1  系统原理框图",     # 可选，页面底部居中
  "page": "A4L" | "A3L" | {"width": 11.69, "height": 8.27},
  "palette": "st-framework" | "apple-flat" | "mono" | "telecom",
  "direction": "LR" | "TB",         # 主方向，默认 LR
  "style": {"node_w": 1.55, "node_h": 0.62, "font": 9, ...},   # 可选覆盖
  "groups": [{"id": "ps", "title": "处理系统", "kind": "sub", "dashed": false}],
  "nodes": [
    {"id": "fpga", "text": "主控 FPGA", "sub": "XC7K325T", "kind": "core",
     "col": 1, "row": 0, "shape": "rect", "w": 1.8, "h": 0.7}
  ],
  "edges": [
    {"from": "adc", "to": "fpga", "label": "LVDS ×8", "kind": "data",
     "arrow": "end", "exit": "right", "enter": "left", "bus": false}
  ],
  "notes": ["注：…"]                  # 可选，页面左下角
}
"""

from __future__ import annotations

from dataclasses import dataclass, field

PAGE_SIZES = {
    "A4L": (11.69, 8.27),
    "A4P": (8.27, 11.69),
    "A3L": (16.54, 11.69),
    "A3P": (11.69, 16.54),
    "16:9": (13.333, 7.5),
    "4:3": (10.0, 7.5),
}

VALID_KINDS = {"core", "analog", "power", "clock", "memory", "io", "logic",
               "accent", "sub", "bus", "ground", "rf"}
VALID_SHAPES = {"rect", "rounded", "circle", "diamond", "hexagon", "cylinder", "none", "stadium",
                "block_arrow", "container"}   # block_arrow：实心宽箭头（双向总线）；container：带标题栏的容器框
VALID_SIDES = {"left", "right", "top", "bottom"}


@dataclass
class NodeSpec:
    id: str
    text: str
    sub: str = ""
    kind: str = "logic"
    shape: str = "rect"
    group: str | None = None
    col: int | None = None
    row: float | None = None
    w: float | None = None
    h: float | None = None
    size: float | None = None
    bold: bool = False
    dashed: bool = False
    fill: str | None = None
    stroke: str | None = None
    tcolor: str | None = None
    radius: float | None = None
    layer: str = "node"
    span: dict | None = None     # 跨格节点：{"cols":[c0,c1], "rows":[r0,r1]}（总线横条、纵向汇流框）
    data: dict = field(default_factory=dict)


@dataclass
class EdgeSpec:
    src: str
    dst: str
    label: str = ""
    kind: str = "data"
    arrow: str = "end"            # end | both | none
    exit: str | None = None       # left | right | top | bottom
    enter: str | None = None
    bus: bool = False
    dashed: bool = False
    width: float | None = None
    label_pos: str | None = None  # auto | start | mid | end
    label_side: str | None = None  # 标签方位约束：above | below（水平段上/下方）；不写=自动
    exit_at: float | str | None = None   # 显式出线端口：0~1 比例，或 "align"（对齐对端中心，使连线拉直）
    enter_at: float | str | None = None  # 显式入线端口：同上
    # 端点落点（"node" 默认=器件边框；"group"=所属分组边框）：
    # 工程图里"对外接口"类连线（如 SPI 隔离 → 主控 MCU）常从模块/分组的外框引出，
    # 不必绕到器件小框边上——线更短、少拐弯、不穿越组内其他模块。
    exit_on: str | None = None           # None/node | group
    enter_on: str | None = None
    arrow_size: int | None = None  # 箭头大小（Visio 0~6，默认 2）
    data: dict = field(default_factory=dict)

    @property
    def key(self) -> str:
        return "%s->%s" % (self.src, self.dst)


@dataclass
class GroupSpec:
    id: str
    title: str = ""
    kind: str = "sub"
    dashed: bool = False
    parent: str | None = None
    layer: str = "group"
    col_span: tuple | None = None   # 预留
    span: dict | None = None        # 显式分组包围盒：{"cols":[c0,c1], "rows":[r0,r1]}（让分组与外框等宽/等高）
    lane: tuple | None = None       # 分组行带：独占的行区间 (r0, r1)，成员的行只能落在其中（防分组框交叠）
    data: dict = field(default_factory=dict)


@dataclass
class Spec:
    title: str = ""
    caption: str = ""
    page_w: float = 11.69
    page_h: float = 8.27
    auto_page: bool = True
    target_page: tuple | None = None      # (宽, 高) 英寸：定尺页面 + 内容等比适配
    fonts: dict = field(default_factory=dict)  # {"ascii": "...", "cjk": "..."}
    palette: str = "st-framework"
    direction: str = "LR"
    groups: list[GroupSpec] = field(default_factory=list)
    nodes: list[NodeSpec] = field(default_factory=list)
    edges: list[EdgeSpec] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    style: dict = field(default_factory=dict)
    legend: bool = False
    show: dict = field(default_factory=dict)   # title/caption/notes/legend 是否绘制（默认全关：图插入文档，图号图名由文档负责）
    frame: dict | None = None
    raw: dict = field(default_factory=dict)


def parse_page(page) -> tuple[float, float, bool]:
    """返回 (宽, 高, 是否自动)。"""
    if page is None:
        return 11.69, 8.27, True
    if isinstance(page, str):
        if page.lower() == "auto":
            return 11.69, 8.27, True
        if page in PAGE_SIZES:
            w, h = PAGE_SIZES[page]
            return w, h, False
        raise ValueError("未知页面规格：%s（可用：%s）" % (page, ", ".join(PAGE_SIZES)))
    if isinstance(page, dict):
        if page.get("auto"):
            return 11.69, 8.27, True
        return float(page.get("width", 11.69)), float(page.get("height", 8.27)), False
    raise ValueError("page 字段格式错误")


def parse_spec(data: dict) -> Spec:
    if not isinstance(data, dict):
        raise ValueError("spec 必须是 JSON 对象")
    w, h, auto = parse_page(data.get("page"))
    # 目标页面：优先 target_page，其次 page 指定为固定页（如 "A4L"）
    tp = None
    if data.get("target_page"):
        if isinstance(data["target_page"], str):
            if data["target_page"] in PAGE_SIZES:
                tp = PAGE_SIZES[data["target_page"]]
            elif data["target_page"].lower() == "auto":
                tp = None
            else:
                raise ValueError("未知 target_page：%s（可用：%s）" % (data["target_page"], ", ".join(PAGE_SIZES)))
        elif isinstance(data["target_page"], dict):
            tp = (float(data["target_page"].get("width", 11.69)),
                  float(data["target_page"].get("height", 8.27)))
    elif (not auto) and isinstance(data.get("page"), str) and data["page"].upper() in PAGE_SIZES:
        tp = (w, h)
    sp = Spec(
        title=str(data.get("title", "") or ""),
        caption=str(data.get("caption", "") or ""),
        page_w=w, page_h=h, auto_page=auto,
        target_page=tp,
        fonts=dict(data.get("fonts", {}) or {}),
        palette=str(data.get("palette", "st-framework")),
        direction=str(data.get("direction", "LR")).upper(),
        notes=[str(x) for x in data.get("notes", []) or []],
        style=dict(data.get("style", {}) or {}),
        legend=bool(data.get("legend", False)),
        show=dict(data.get("show", {}) or {}),
        frame=(dict(data["frame"]) if isinstance(data.get("frame"), dict) else
               ({"title": ""} if data.get("frame") else None)),
        raw=data,
    )
    ids: set[str] = set()
    for g in data.get("groups", []) or []:
        gid = str(g["id"])
        if gid in ids:
            raise ValueError("group id 重复：%s" % gid)
        ids.add(gid)
        _ln = g.get("lane")
        if isinstance(_ln, (list, tuple)) and len(_ln) == 2:
            _ln = (float(_ln[0]), float(_ln[1]))
            if _ln[0] > _ln[1]:
                raise ValueError("group %s 的 lane 需要 [r0,r1] 且 r0 ≤ r1：%s" % (gid, _ln))
        else:
            _ln = None
        sp.groups.append(GroupSpec(
            id=gid, title=str(g.get("title", "") or ""), kind=str(g.get("kind", "sub")),
            dashed=bool(g.get("dashed", False)), parent=g.get("parent"),
            layer=str(g.get("layer", "group")),
            span=(dict(g["span"]) if isinstance(g.get("span"), dict) else None),
            lane=_ln,
            data=dict(g),
        ))
    gids = {g.id for g in sp.groups}
    for n in data.get("nodes", []) or []:
        nid = str(n["id"])
        if nid in ids:
            raise ValueError("id 重复：%s" % nid)
        ids.add(nid)
        kind = str(n.get("kind", "logic"))
        if kind not in VALID_KINDS:
            raise ValueError("节点 %s 的 kind 非法：%s（可用：%s）" % (nid, kind, ", ".join(sorted(VALID_KINDS))))
        shape = str(n.get("shape", "rect"))
        if shape not in VALID_SHAPES:
            raise ValueError("节点 %s 的 shape 非法：%s" % (nid, shape))
        grp = n.get("group")
        if grp is not None and grp not in gids:
            raise ValueError("节点 %s 引用了不存在的 group：%s" % (nid, grp))
        sp.nodes.append(NodeSpec(
            id=nid, text=str(n.get("text", nid)), sub=str(n.get("sub", "") or ""),
            kind=kind, shape=shape, group=grp,
            col=int(n["col"]) if n.get("col") is not None else None,
            row=float(n["row"]) if n.get("row") is not None else None,
            w=float(n["w"]) if n.get("w") is not None else None,
            h=float(n["h"]) if n.get("h") is not None else None,
            size=float(n["size"]) if n.get("size") is not None else None,
            bold=bool(n.get("bold", False)), dashed=bool(n.get("dashed", False)),
            fill=n.get("fill"), stroke=n.get("stroke"), tcolor=n.get("tcolor"),
            radius=float(n["radius"]) if n.get("radius") is not None else None,
            layer=str(n.get("layer", "node")), span=(dict(n["span"]) if isinstance(n.get("span"), dict) else None),
            data=dict(n),
        ))
    node_ids = {n.id for n in sp.nodes}
    if not sp.nodes:
        raise ValueError("spec 里没有 nodes")
    for e in data.get("edges", []) or []:
        s, d = str(e["from"]), str(e["to"])
        # 端点可以是节点，也可以是分组 id（引用分组包围盒的边，如"整卡 ↔ 服务器"的总线箭头）
        if s not in node_ids and s not in gids:
            raise ValueError("edge 引用了不存在的节点：%s" % s)
        if d not in node_ids and d not in gids:
            raise ValueError("edge 引用了不存在的节点：%s" % d)
        for attr in ("exit_at", "enter_at"):
            v = e.get(attr)
            if v is None:
                continue
            if isinstance(v, str):
                if v != "align" and not v.startswith("part"):
                    raise ValueError("edge %s->%s 的 %s 只能给 0~1 的比例、\"align\" 或 \"partK[:frac]\"：%s" % (s, d, attr, v))
            elif not (0.0 <= float(v) <= 1.0):
                raise ValueError("edge %s->%s 的 %s 必须在 0~1：%s" % (s, d, attr, v))
        ex, en = e.get("exit"), e.get("enter")
        if ex is not None and ex not in VALID_SIDES:
            raise ValueError("edge %s->%s 的 exit 非法：%s" % (s, d, ex))
        if en is not None and en not in VALID_SIDES:
            raise ValueError("edge %s->%s 的 enter 非法：%s" % (s, d, en))
        sp.edges.append(EdgeSpec(
            src=s, dst=d, label=str(e.get("label", "") or ""),
            kind=str(e.get("kind", "data")), arrow=str(e.get("arrow", "end")),
            exit=ex, enter=en, bus=bool(e.get("bus", False)),
            dashed=bool(e.get("dashed", False)),
            width=float(e["width"]) if e.get("width") is not None else None,
            label_pos=e.get("label_pos"),
            label_side=e.get("label_side"),
            exit_at=((e["exit_at"] if isinstance(e["exit_at"], str) else float(e["exit_at"]))
                     if e.get("exit_at") is not None else None),
            enter_at=((e["enter_at"] if isinstance(e["enter_at"], str) else float(e["enter_at"]))
                      if e.get("enter_at") is not None else None),
            arrow_size=int(e["arrow_size"]) if e.get("arrow_size") is not None else None,
            exit_on=e.get("exit_on"), enter_on=e.get("enter_on"),
            data=dict(e),
        ))
    return sp
