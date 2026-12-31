# -*- coding: utf-8 -*-
"""渲染编排：spec → 布局 → 布线 → .vsdx（+ SVG + 体检）。

页面元素顺序（决定叠放）：分组底框 → 分组标题 → 连线 → 标签 → 节点 → 标题/图注/注释/图例。
"""

from __future__ import annotations

from pathlib import Path

from . import style as S
from .geom import Box, simplify_polyline
from .layout import LayoutResult, layout
from .model import Spec, parse_spec
from .route import Route, route_edges
from .text import (block_height_in, fit_text, line_height_pt, text_width_in)
from .vsdx import ShapeWriter, build_vsdx, esc

# 渲染结果
class RenderResult(dict):
    pass


def _resolve_node_style(box: Box, palette: S.Palette):
    tone = S.resolve_tone(palette, box.kind, box.fill, box.stroke, box.tcolor)
    return tone["fill"], tone["stroke"], tone["text"]


def _draw_group(sw: ShapeWriter, g: dict, palette: S.Palette, st: dict, shapes: list[str]) -> None:
    """分组底框（只画框，标题延后到最上层画，避免被连线压住）。"""
    gb: Box = g["box"]
    kind = g["kind"]
    tone = S.resolve_tone(palette, kind if kind in palette.tones else "sub")
    # 分组底：极浅填充 + 细描边；虚线分组用虚线。
    # 风格开关 palette.group_fill=="white"：组框一律纯白底（ST datasheet / 论文风——
    # 分组只是线框，层级交给模块自身的灰度），否则用成员色的 55% 透明浅底（苹果风）。
    white = str(getattr(palette, "group_fill", "") or "") == "white"
    if white:
        fill = "#FFFFFF"
        ftrans = 0.0
        ltrans = 0.0
        stroke = palette.ink2 if kind in ("sub", "logic") else tone["stroke"]
    else:
        fill = tone["fill"] if kind not in ("sub",) else "#FFFFFF"
        ftrans = 55.0 if kind != "sub" else 0.0
        ltrans = 25.0 if kind == "sub" else 0.0
        stroke = tone["stroke"]
    shapes.append(sw.box(
        gb, fill=fill, line=stroke, lw=S.LW_GROUP,
        radius=0.06 if gb.w > 0.6 else 0.02,
        text="", sub="", size=st["group_size"] if "group_size" in st else S.SIZE_GROUP,
        sub_size=0.0, color=palette.ink2, sub_color=palette.ink2,
        dashed=g["dashed"], fill_trans=ftrans, line_trans=ltrans,
    ))


def group_title_rect(g: dict, size: float | None = None) -> tuple:
    """分组标题文字的包围盒 (x, y, w, h)：组框内左上角（或右上角，路由避让时自动切换）。"""
    if size is None:
        size = S.SIZE_GROUP
    # 标题高度随字号略缩放（字体 8pt→0.19in），保证框内文字始终装得下
    h = max(0.15, size / 72.0 * 1.55)
    gb: Box = g["box"]
    tw = min(text_width_in(g["title"], size) + 0.10, gb.w - 0.10)
    # 顶边距 0.03→0.025：组框顶部留给标题的带子 = group_pad + group_title_h，
    # 若带子恰好等于 h+0.03（capture_card / st_datacard 缩放到 0.88 后），标题会刚好
    # 压到成员框顶边 0.004in。把顶边距收 5 丝，留出文字与框线的净空。
    ty = gb.y + 0.025
    if g.get("title_x") is not None:
        return (g["title_x"] + 0.01, ty, tw, h)
    if g.get("title_side") == "right":
        return (gb.x + gb.w - 0.05 - tw, ty, tw, h)
    return (gb.x + 0.06, ty, tw, h)


def _draw_group_title(sw: ShapeWriter, g: dict, palette: S.Palette, shapes: list[str], st: dict | None = None) -> None:
    """分组标题：组框内顶部（左/中/右由路由避让选定 title_x），最上层、无白底衬。"""
    if not g["title"]:
        return
    st = st or {}
    gb: Box = g["box"]
    kind = g["kind"]
    tone = S.resolve_tone(palette, kind if kind in palette.tones else "sub")
    size = st.get("group_size", S.SIZE_GROUP)
    tx, ty, tw2, th = group_title_rect(g, size)
    shapes.append(sw.text(tx, ty, tw2, th, g["title"], size, tone["stroke"], align="left", bold=True))


def _draw_edge(sw: ShapeWriter, r: Route, palette: S.Palette, st: dict, shapes: list[str]) -> None:
    pts = simplify_polyline(r.points)
    asz = getattr(r.edge, "arrow_size", None) or 2
    shapes.append(sw.polyline(
        pts, color=r.color, lw=r.width,
        arrow=r.arrow, begin_arrow=(r.arrow == "both"),
        dashed=r.dashed, arrow_code=13, arrow_size=asz,
    ))


def _draw_label(sw: ShapeWriter, r: Route, palette: S.Palette, st: dict, shapes: list[str]) -> None:
    """连线标签：纯文字、无边框、无底色（工程图惯例）。"""
    if not r.edge.label or not r.label_xy:
        return
    size = st["edge_size"]
    w = text_width_in(r.edge.label, size) + 0.10
    h = line_height_pt(size) / 72.0 + 0.04
    cx, cy = r.label_xy
    shapes.append(sw.text(cx - w / 2.0, cy - h / 2.0, w, h, r.edge.label, size,
                          palette.ink2, align="center"))


def _draw_frame(sw: ShapeWriter, spec: Spec, lay, palette: S.Palette, st: dict,
                shapes: list[str]) -> None:
    """整板/整机大边框：把全部模块与分组包在一个矩形轮廓里（最底层）。"""
    fr = lay.frame
    if not fr:
        return
    fb: Box = fr["box"]
    fill = fr.get("fill") or "#FFFFFF"
    stroke = fr.get("stroke") or palette.ink
    shapes.append(sw.box(
        fb, fill=fill, line=stroke, lw=1.0, radius=0.0,
        text="", sub="", size=st["group_size"] if "group_size" in st else S.SIZE_GROUP,
        sub_size=0.0, color=palette.ink, sub_color=palette.ink2,
    ))
    if fr["title"]:
        fsz = st.get("group_size", S.SIZE_GROUP) + 1.0
        tw = text_width_in(fr["title"], fsz) + 0.16
        shapes.append(sw.text(
            fb.x + 0.12, fb.y + 0.05, min(tw, fb.w - 0.24), max(0.20, fsz / 72.0 * 1.8),
            fr["title"], fsz, palette.ink, align="left", bold=True,
        ))


def _draw_node(sw: ShapeWriter, b: Box, palette: S.Palette, st: dict, shapes: list[str]) -> None:
    fill, stroke, tcolor = _resolve_node_style(b, palette)
    size = b.size or st["font_size"]
    sub_size = max(size - 1.5, 6.0) if b.sub else 0.0
    radius = b.radius if b.radius is not None else (0.05 if b.shape in ("rounded", "stadium") else 0.0)
    if b.shape == "stadium":
        radius = min(b.h, b.w) / 2.0
    if b.shape == "block_arrow":
        # 实心宽箭头：整块用"边色"填充（semantic fill/stroke 由 spec 指定），无文字
        shapes.append(sw.box(
            b, fill=fill, line=stroke, lw=S.LW_BOX, radius=0.0,
            text="", sub="", size=size, sub_size=0.0, color=tcolor, sub_color=palette.ink2,
            shape="block_arrow", pad_x=0.0, pad_y=0.0,
        ))
        return
    if b.shape == "container":
        # 双分区容器：外框 + 分隔线（分隔比例 _split，自上而下）；分区文字由 render_spec 另画
        shapes.append(sw.box(
            b, fill=fill, line=stroke, lw=S.LW_BOX, radius=0.0,
            text="", sub="", size=size, sub_size=0.0, color=tcolor, sub_color=palette.ink2,
            shape="container", pad_x=0.0, pad_y=0.0,
        ))
        return
    shapes.append(sw.box(
        b, fill=fill, line=stroke, lw=S.LW_BOX, radius=radius,
        text=b.text, sub=b.sub, size=size, sub_size=sub_size,
        color=tcolor, sub_color=palette.ink2, bold=b.bold,
        dashed=b.dashed, shape=b.shape,
        pad_x=st["pad_x"] / 2.0 + 0.02, pad_y=st["pad_y"] / 2.0,
        shadow=st.get("shadow", False) and b.layer == "node",
    ))


def _draw_node_extra_text(sw: ShapeWriter, spec, lay, palette: S.Palette, st: dict,
                          shapes: list[str]) -> None:
    """容器框的分区文字、宽箭头的文字（若有）。"""
    for n in spec.nodes:
        b = lay.nodes.get(n.id)
        if b is None:
            continue
        size = b.size or st["font_size"]
        d = b.data or {}
        if b.shape == "container":
            parts = d.get("parts") or []
            total = sum(float(p.get("weight", 1.0)) for p in parts) or 1.0
            acc = 0.0
            for p in parts:
                wt = float(p.get("weight", 1.0)) / total
                y0 = b.y + b.h * acc
                y1 = b.y + b.h * (acc + wt)
                txt = str(p.get("text", ""))
                if txt:
                    ps = p.get("size") or size
                    lh = line_height_pt(ps) / 72.0
                    nlines = txt.count("\n") + 1
                    hh = lh * nlines
                    shapes.append(sw.text(b.x + 0.04, (y0 + y1) / 2.0 - hh / 2.0,
                                          b.w - 0.08, hh, txt, ps,
                                          p.get("color") or palette.ink, align=str(p.get("align", "center")),
                                          bold=bool(p.get("bold", False))))
                acc += wt
        elif b.shape == "block_arrow" and b.text:
            # 宽箭头旁的文字：默认放在箭头右侧，垂直居中（不压箭头本体）
            cy = b.cy
            lh = line_height_pt(size) / 72.0
            w = max(0.3, text_width_in(b.text, size) + 0.1)
            ls = str(d.get("label_side", "right"))
            if ls == "left":
                x0 = b.x - 0.08 - w
            elif ls == "inside":
                x0 = b.cx - w / 2.0
            else:
                x0 = b.x + b.w + 0.08
            shapes.append(sw.text(x0, cy - lh / 2.0, w, lh, b.text, size,
                                  d.get("tcolor") or d.get("_tcolor") or palette.ink2, align="center"))


def _draw_title(sw: ShapeWriter, spec: Spec, palette: S.Palette, st: dict, shapes: list[str]) -> None:
    if not spec.title:
        return
    w = min(sw.page_w - 1.0, max(3.0, text_width_in(spec.title, S.SIZE_TITLE) + 0.4))
    shapes.append(sw.text((sw.page_w - w) / 2.0, 0.22, w, 0.30, spec.title,
                          S.SIZE_TITLE, palette.ink, align="center", bold=True))


def _draw_caption(sw: ShapeWriter, spec: Spec, palette: S.Palette, st: dict, shapes: list[str]) -> None:
    if not spec.caption:
        return
    w = min(sw.page_w - 0.8, max(2.5, text_width_in(spec.caption, S.SIZE_CAPTION) + 0.3))
    y = sw.page_h - 0.44
    shapes.append(sw.text((sw.page_w - w) / 2.0, y, w, 0.24, spec.caption,
                          S.SIZE_CAPTION, palette.ink2, align="center"))


def _draw_notes(sw: ShapeWriter, spec: Spec, palette: S.Palette, st: dict, shapes: list[str]) -> None:
    """注释：页面左下角（紧贴底部），与图例左对齐。"""
    if not spec.notes:
        return
    size = S.SIZE_NOTE
    lh = line_height_pt(size) / 72.0
    y = sw.page_h - 0.20 - lh * len(spec.notes)
    show = spec.show or {}
    if spec.caption and bool(show.get("caption", False)):
        y -= 0.24
    x = st.get("side_margin", 0.45)
    for i, note in enumerate(spec.notes):
        w = min(sw.page_w - 2 * x, max(2.5, text_width_in(note, size) + 0.2))
        shapes.append(sw.text(x, y + i * lh, w, lh, note, size, palette.ink2, align="left"))


LEGEND_ITEMS = ["core", "analog", "rf", "power", "clock", "memory", "io", "logic", "sub"]
LEGEND_LABEL = {"core": "处理器/主控", "analog": "模拟", "rf": "射频", "power": "电源",
                "clock": "时钟", "memory": "存储", "io": "接口/外设", "logic": "逻辑/其他",
                "sub": "外部/可选"}
# 图例尺寸（紧凑版：小色块 + 6.5pt 字，放左下角）
LEGEND_SIZE = 6.5          # 图例文字字号（pt）
LEGEND_COLS = 4
LEGEND_LH = 0.135          # 行高（in）
LEGEND_SW = 0.15           # 色块宽（in）
LEGEND_SH = 0.085          # 色块高（in）
LEGEND_TW = 0.58           # 文字列宽（in）
LEGEND_PAD = 0.045         # 图例内边距（in）
LEGEND_GAP = 0.08          # 列间距（in）
LEGEND_LEAD = 0.035        # 色块与文字间距（in）


def legend_items(spec: Spec) -> list[str]:
    used = {n.kind for n in spec.nodes}
    return [k for k in LEGEND_ITEMS if k in used]


def legend_size(spec: Spec) -> tuple[float, float]:
    items = legend_items(spec)
    n = max(len(items), 1)
    rows = (n + LEGEND_COLS - 1) // LEGEND_COLS
    step = LEGEND_SW + LEGEND_LEAD + LEGEND_TW + LEGEND_GAP
    w = LEGEND_PAD * 2 + LEGEND_COLS * step
    h = LEGEND_PAD * 2 + rows * LEGEND_LH
    return w, h


def _draw_legend(sw: ShapeWriter, spec: Spec, lay, palette: S.Palette, st: dict,
                 used: list[str], shapes: list[str]) -> None:
    """图例：小号色块 + 6.5pt 文字，位于页面左下角、注释上方。"""
    if not spec.legend or not lay.legend_rect:
        return
    size = LEGEND_SIZE
    items = legend_items(spec)
    if not items:
        return
    lx, ly, gw, gh = lay.legend_rect
    if ly is None:
        return
    shapes.append(sw.box(Box(lx, ly, gw, gh), fill="#FFFFFF", line="#D1D1D6", lw=0.5,
                         radius=0.03, text="", sub="", size=size, sub_size=0, color=palette.ink,
                         sub_color=palette.ink2))
    step = LEGEND_SW + LEGEND_LEAD + LEGEND_TW + LEGEND_GAP
    for i, k in enumerate(items):
        c, r = i % LEGEND_COLS, i // LEGEND_COLS
        ix = lx + LEGEND_PAD + c * step
        iy = ly + LEGEND_PAD + r * LEGEND_LH
        tone = palette.tones[k]
        shapes.append(sw.box(Box(ix, iy + (LEGEND_LH - LEGEND_SH) / 2.0, LEGEND_SW, LEGEND_SH),
                             fill=tone["fill"], line=tone["stroke"], lw=0.5, radius=0.02,
                             text="", sub="", size=size, sub_size=0, color=tone["text"],
                             sub_color=palette.ink2))
        shapes.append(sw.text(ix + LEGEND_SW + LEGEND_LEAD, iy, LEGEND_TW, LEGEND_LH,
                              LEGEND_LABEL.get(k, k), size, palette.ink2, align="left"))


def render_spec(spec_data: dict, out_base: str, backend: str = "vsdx",
                preview: bool = False, preview_dpi: int = 200,
                lint: bool = True) -> RenderResult:
    spec = parse_spec(spec_data)
    lr = spec.direction != "TB"
    palette = S.get_palette(spec.palette)

    lay: LayoutResult = layout(spec)
    routes, rwarn = route_edges(spec, lay.nodes, lay.groups, palette, lr,
                                lay.page_w, lay.page_h, lay.style)
    warnings = list(lay.warnings) + rwarn

    sw = ShapeWriter(lay.page_w, lay.page_h)
    shapes: list[str] = []

    # 0) 整板/整机大边框（最底层）
    _draw_frame(sw, spec, lay, palette, lay.style, shapes)
    # 1) 分组底框（按深度由浅到深）
    for g in sorted(lay.groups, key=lambda x: x["depth"]):
        _draw_group(sw, g, palette, lay.style, shapes)
    # 2) 连线
    for r in routes:
        _draw_edge(sw, r, palette, lay.style, shapes)
    # 3) 连线标签
    for r in routes:
        _draw_label(sw, r, palette, lay.style, shapes)
    # 4) 节点
    for n in spec.nodes:
        _draw_node(sw, lay.nodes[n.id], palette, lay.style, shapes)
    # 4a) 容器分区文字 / 宽箭头文字
    _draw_node_extra_text(sw, spec, lay, palette, lay.style, shapes)
    # 4b) 分组标题（最上层，无白底衬；位置已让开竖线）
    for g in sorted(lay.groups, key=lambda x: x["depth"]):
        _draw_group_title(sw, g, palette, shapes, lay.style)
    # 5) 页面级文字（图题 / 图注 / 注释 / 图例）默认不画：
    #    这些图要插入 Word 等文档，图号与图名由文档排版负责；需要独立成图时用 show 打开。
    show = spec.show or {}
    show_title = bool(show.get("title", False))
    show_caption = bool(show.get("caption", False))
    show_notes = bool(show.get("notes", True))
    show_legend = bool(show.get("legend", True))
    if spec.title and show_title:
        _draw_title(sw, spec, palette, lay.style, shapes)
    if spec.caption and show_caption:
        _draw_caption(sw, spec, palette, lay.style, shapes)
    if spec.notes and show_notes:
        _draw_notes(sw, spec, palette, lay.style, shapes)
    if spec.legend and show_legend:
        used = [n.kind for n in spec.nodes]
        _draw_legend(sw, spec, lay, palette, lay.style, used, shapes)

    out_base = str(out_base)
    if out_base.lower().endswith(".vsdx"):
        out_base = out_base[:-5]
    vsdx_path = build_vsdx(out_base + ".vsdx", lay.page_w, lay.page_h, "".join(shapes),
                           title=spec.title)

    result = RenderResult(
        vsdx=vsdx_path,
        page={"width": lay.page_w, "height": lay.page_h},
        fit=lay.style.get("_fit"),
        nodes={k: {"x": round(v.x, 3), "y": round(v.y, 3), "w": round(v.w, 3), "h": round(v.h, 3)}
               for k, v in lay.nodes.items()},
        routes={r.edge.key: [list(p) for p in simplify_polyline(r.points)] for r in routes},
        warnings=warnings,
    )

    if backend in ("svg", "both"):
        from .svg import render_svg
        result["svg"] = render_svg(spec, lay, routes, out_base + ".svg")
    if preview:
        from .preview import export_preview
        result.update(export_preview(vsdx_path, preview_dpi=preview_dpi))
    if lint:
        from .lint import lint_all
        result["lint"] = lint_all(spec, lay, routes, palette, lr)
    return result
