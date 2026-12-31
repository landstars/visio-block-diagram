# -*- coding: utf-8 -*-
"""同几何 SVG 渲染（无 Visio 环境也能看图，或用于网页预览）。"""

from __future__ import annotations

import math
from html import escape

from . import style as S
from .geom import Box
from .route import Route
from .text import line_height_pt, text_width_in

DPI = 96.0


def _esc(s) -> str:
    return escape(str(s), quote=True)


def _family() -> str:
    return "'%s', '%s', serif" % (S.FONT_CJK, S.FONT_ASCII)


def _tspan_lines(lines: list[str], cx: float, cy: float, size_px: float, color: str,
                 bold: bool, lh_px: float, family: str | None = None) -> str:
    n = len(lines)
    total = n * lh_px
    y0 = cy - total / 2.0 + lh_px * 0.5
    out = []
    for i, ln in enumerate(lines):
        y = y0 + i * lh_px
        out.append('<text x="%.2f" y="%.2f" text-anchor="middle" dominant-baseline="central" '
                   'font-family="%s" font-size="%.2f" fill="%s"%s>%s</text>'
                   % (cx, y, family or _family(), size_px, color, ' font-weight="bold"' if bold else "", _esc(ln)))
    return "".join(out)


def render_svg(spec, lay, routes: list[Route], out_path: str) -> str:
    palette = S.get_palette(spec.palette)
    st = lay.style
    W = lay.page_w * DPI
    H = lay.page_h * DPI
    out = ['<?xml version="1.0" encoding="UTF-8"?>',
           '<svg xmlns="http://www.w3.org/2000/svg" width="%.0f" height="%.0f" viewBox="0 0 %.0f %.0f">' % (W, H, W, H),
           '<rect width="100%" height="100%" fill="#FFFFFF"/>']

    def PX(v):
        return v * DPI

    # 分组
    for g in sorted(lay.groups, key=lambda x: x["depth"]):
        gb: Box = g["box"]
        tone = S.resolve_tone(palette, g["kind"] if g["kind"] in palette.tones else "sub")
        white = str(getattr(palette, "group_fill", "") or "") == "white"
        if white:
            fill = "#FFFFFF"
            stroke = palette.ink2 if g["kind"] in ("sub", "logic") else tone["stroke"]
            fop = "1"
        else:
            fill = tone["fill"] if g["kind"] != "sub" else "#FFFFFF"
            stroke = tone["stroke"]
            fop = "0.45" if g["kind"] != "sub" else "0"
        dash = ' stroke-dasharray="4 3"' if g["dashed"] else ""
        out.append('<rect x="%.2f" y="%.2f" width="%.2f" height="%.2f" rx="%.2f" fill="%s" fill-opacity="%s" '
                   'stroke="%s" stroke-width="%.2f"%s/>'
                   % (PX(gb.x), PX(gb.y), PX(gb.w), PX(gb.h), PX(0.06), fill,
                      fop, stroke, 0.75 * DPI / 72.0, dash))
        if g["title"]:
            tx = PX(g.get("title_x", gb.x + 0.06) + 0.01) if g.get("title_x") is not None else PX(gb.x + 0.06)
            out.append('<text x="%.2f" y="%.2f" font-family="%s" font-size="%.2f" fill="%s" font-weight="bold">%s</text>'
                       % (tx, PX(gb.y + 0.03) + 10, _family(), st.get("group_size", S.SIZE_GROUP) * DPI / 72.0, stroke, _esc(g["title"])))

    # 连线
    for r in routes:
        pts = " ".join("%.2f,%.2f" % (PX(p[0]), PX(p[1])) for p in r.points)
        dash = ' stroke-dasharray="5 3"' if r.dashed else ""
        lw = r.width * DPI / 72.0
        out.append('<polyline points="%s" fill="none" stroke="%s" stroke-width="%.2f"%s/>' % (pts, r.color, lw, dash))
        # 箭头：在末端/起端画三角形
        def arrow(p_from, p_to):
            dx, dy = p_to[0] - p_from[0], p_to[1] - p_from[1]
            L = math.hypot(dx, dy) or 1.0
            ux, uy = dx / L, dy / L
            size = 8.0 * (1.0 + 0.25 * lw)
            nx, ny = -uy, ux
            tip = (PX(p_to[0]), PX(p_to[1]))
            base = (tip[0] - ux * size, tip[1] - uy * size)
            a = (base[0] + nx * size * 0.42, base[1] + ny * size * 0.42)
            b = (base[0] - nx * size * 0.42, base[1] - ny * size * 0.42)
            out.append('<polygon points="%.2f,%.2f %.2f,%.2f %.2f,%.2f" fill="%s"/>'
                       % (tip[0], tip[1], a[0], a[1], b[0], b[1], r.color))
        if r.arrow in ("end", "both"):
            arrow(r.points[-2], r.points[-1])
        if r.arrow == "both":
            arrow(r.points[1], r.points[0])

    # 标签
    for r in routes:
        if r.edge.label and r.label_xy:
            out.append('<text x="%.2f" y="%.2f" text-anchor="middle" dominant-baseline="central" '
                       'font-family="%s" font-size="%.2f" fill="%s">%s</text>'
                       % (PX(r.label_xy[0]), PX(r.label_xy[1]), _family(), st["edge_size"] * DPI / 72.0,
                          palette.ink2, _esc(r.edge.label)))

    # 节点
    for n in spec.nodes:
        b: Box = lay.nodes[n.id]
        tone = S.resolve_tone(palette, b.kind, b.fill, b.stroke, b.tcolor)
        fill, stroke, tc = tone["fill"], tone["stroke"], tone["text"]
        size = b.size or st["font_size"]
        sub_size = max(size - 1.5, 6.0) if b.sub else 0.0
        x, y, w, h = PX(b.x), PX(b.y), PX(b.w), PX(b.h)
        dash = ' stroke-dasharray="4 3"' if b.dashed else ""
        lw = S.LW_BOX * DPI / 72.0
        if b.shape == "block_arrow":
            d = b.data or {}
            hdir = int(d.get("hdir", 1) or 1)
            head_in = float(d.get("head", 0.30) or 0.30)
            bh = float(d.get("body_h", 0.24) or 0.24) * (w if d.get("vertical") else h)
            dbl = bool(d.get("double", True))
            if d.get("vertical"):
                # 竖向宽箭头：长轴为竖（h）、带宽方向为水平（举身半宽 bh）
                hf = max(0.10, min(0.45, head_in / max(h, 0.10)))
                xm = x + w * 0.5
                if dbl:
                    pts = [(xm, y), (x, y + h * hf), (xm - bh, y + h * hf), (xm - bh, y + h * (1 - hf)),
                           (x, y + h * (1 - hf)), (xm, y + h), (x + w, y + h * (1 - hf)),
                           (xm + bh, y + h * (1 - hf)), (xm + bh, y + h * hf), (x + w, y + h * hf)]
                else:
                    hy = y + h * (1 - hf)
                    pts = [(xm - bh, y), (xm + bh, y), (xm + bh, hy), (x + w, hy),
                           (xm, y + h), (x, hy), (xm - bh, hy)]
            else:
                hf = max(0.06, min(0.45, head_in / max(w, 0.10)))
                ym = y + h * 0.5
                if dbl:
                    pts = [(x, ym), (x + w * hf, y), (x + w * hf, ym - bh), (x + w * (1 - hf), ym - bh),
                           (x + w * (1 - hf), y), (x + w, ym), (x + w * (1 - hf), y + h),
                           (x + w * (1 - hf), ym + bh), (x + w * hf, ym + bh), (x + w * hf, y + h)]
                elif hdir > 0:
                    hx = x + w * (1 - hf)
                    pts = [(x, ym - bh), (hx, ym - bh), (hx, y), (x + w, ym), (hx, y + h), (hx, ym + bh), (x, ym + bh)]
                else:
                    hx = x + w * hf
                    pts = [(x + w, ym - bh), (hx, ym - bh), (hx, y), (x, ym), (hx, y + h), (hx, ym + bh), (x + w, ym + bh)]
            out.append('<polygon points="%s" fill="%s" stroke="%s" stroke-width="%.2f"/>'
                       % (" ".join("%.2f,%.2f" % pt for pt in pts), fill, stroke, lw))
            # 宽箭头旁的标注文字（与 vsdx 对齐：默认在箭头右侧、垂直居中）
            if b.text:
                ls = str(d.get("label_side", "right"))
                tw_px = text_width_in(b.text, size) * DPI
                th_px = lh = line_height_pt(size) * DPI / 72.0
                if ls == "left":
                    tx = x - PX(0.08) - tw_px
                elif ls == "inside":
                    tx = x + w / 2.0 - tw_px / 2.0
                else:
                    tx = x + w + PX(0.08)
                out.append('<text x="%.2f" y="%.2f" text-anchor="middle" dominant-baseline="central" '
                           'font-family="%s" font-size="%.2f" fill="%s">%s</text>'
                           % (tx + tw_px / 2.0, y + h / 2.0, _family(), size * DPI / 72.0,
                              d.get("tcolor") or palette.ink2, _esc(b.text)))
            continue
        if b.shape == "container":
            d = b.data or {}
            sp = float(d.get("split", 0.55) or 0.55)
            out.append('<rect x="%.2f" y="%.2f" width="%.2f" height="%.2f" rx="0" fill="%s" stroke="%s" stroke-width="%.2f"/>'
                       % (x, y, w, h, fill, stroke, lw))
            out.append('<line x1="%.2f" y1="%.2f" x2="%.2f" y2="%.2f" stroke="%s" stroke-width="%.2f"/>'
                       % (x, y + h * sp, x + w, y + h * sp, stroke, lw))
            parts = d.get("parts") or []
            total = sum(float(p.get("weight", 1.0)) for p in parts) or 1.0
            acc = 0.0
            for p in parts:
                wt = float(p.get("weight", 1.0)) / total
                txt = str(p.get("text", ""))
                if txt:
                    ps = float(p.get("size") or size)
                    cyy = y + h * (acc + wt / 2.0)
                    for ln in txt.split("\n"):
                        out.append('<text x="%.2f" y="%.2f" text-anchor="middle" dominant-baseline="central" '
                                   'font-family="%s" font-size="%.2f" fill="%s">%s</text>'
                                   % (x + w / 2.0, cyy, _family(), ps * DPI / 72.0,
                                      p.get("color") or tc, _esc(ln)))
                        cyy += line_height_pt(ps) * DPI / 72.0
                acc += wt
            continue
        if b.shape == "circle":
            out.append('<ellipse cx="%.2f" cy="%.2f" rx="%.2f" ry="%.2f" fill="%s" stroke="%s" stroke-width="%.2f"%s/>'
                       % (x + w / 2, y + h / 2, w / 2, h / 2, fill, stroke, lw, dash))
        elif b.shape == "diamond":
            pts = [(x + w / 2, y), (x + w, y + h / 2), (x + w / 2, y + h), (x, y + h / 2)]
            out.append('<polygon points="%s" fill="%s" stroke="%s" stroke-width="%.2f"%s/>'
                       % (" ".join("%.2f,%.2f" % p for p in pts), fill, stroke, lw, dash))
        elif b.shape == "hexagon":
            pts = [(x + w * 0.22, y), (x + w * 0.78, y), (x + w, y + h / 2), (x + w * 0.78, y + h),
                   (x + w * 0.22, y + h), (x, y + h / 2)]
            out.append('<polygon points="%s" fill="%s" stroke="%s" stroke-width="%.2f"%s/>'
                       % (" ".join("%.2f,%.2f" % p for p in pts), fill, stroke, lw, dash))
        else:
            rx = PX((b.radius if b.radius is not None else (0.05 if b.shape in ("rounded", "stadium") else 0.0)))
            if b.shape == "stadium":
                rx = min(w, h) / 2.0
            out.append('<rect x="%.2f" y="%.2f" width="%.2f" height="%.2f" rx="%.2f" fill="%s" stroke="%s" '
                       'stroke-width="%.2f"%s/>' % (x, y, w, h, rx, fill, stroke, lw, dash))
        # 文本
        lines_t = _wrap_for_svg(b.text, size, b.w - st["pad_x"] - 0.02)
        lines_s = _wrap_for_svg(b.sub, sub_size, b.w - st["pad_x"] - 0.02) if b.sub else []
        lh_t = line_height_pt(size) * DPI / 72.0
        lh_s = line_height_pt(sub_size) * DPI / 72.0 if b.sub else 0.0
        total = len(lines_t) * lh_t + len(lines_s) * lh_s
        cy0 = y + h / 2 - total / 2
        if lines_t:
            out.append(_tspan_lines(lines_t, x + w / 2, cy0 + len(lines_t) * lh_t / 2, size * DPI / 72.0,
                                    tc, b.bold, lh_t))
        if lines_s:
            out.append(_tspan_lines(lines_s, x + w / 2, cy0 + len(lines_t) * lh_t + len(lines_s) * lh_s / 2,
                                    sub_size * DPI / 72.0, palette.ink2, False, lh_s))

    # 页面级文字：与 vsdx 渲染保持一致（show 开关；图注/注释位置取自布局）
    show = spec.show or {}
    if spec.title and bool(show.get("title", False)):
        out.append('<text x="%.2f" y="%.2f" text-anchor="middle" font-family="%s" font-size="%.2f" '
                   'font-weight="bold" fill="%s">%s</text>'
                   % (W / 2, PX(0.22) + 12, _family(), S.SIZE_TITLE * DPI / 72.0, palette.ink, _esc(spec.title)))
    if spec.caption and bool(show.get("caption", False)):
        out.append('<text x="%.2f" y="%.2f" text-anchor="middle" font-family="%s" font-size="%.2f" '
                   'fill="%s">%s</text>'
                   % (W / 2, PX(lay.page_h - 0.44) + 8, _family(), S.SIZE_CAPTION * DPI / 72.0, palette.ink2, _esc(spec.caption)))
    if spec.notes and bool(show.get("notes", True)):
        lh = line_height_pt(S.SIZE_NOTE) * DPI / 72.0
        nx = st.get("side_margin", 0.45)
        y0 = lay.page_h - 0.20 - (lh / DPI) * len(spec.notes)
        if spec.caption and bool(show.get("caption", False)):
            y0 -= 0.24
        for i, note in enumerate(spec.notes):
            out.append('<text x="%.2f" y="%.2f" font-family="%s" font-size="%.2f" fill="%s">%s</text>'
                       % (PX(nx), PX(y0) + i * lh + lh * 0.5, _family(), S.SIZE_NOTE * DPI / 72.0, palette.ink2, _esc(note)))
    # 图例（左下角，与 vsdx 同一 rect）
    if spec.legend and lay.legend_rect:
        from .render import LEGEND_COLS, LEGEND_LH, LEGEND_SW, LEGEND_SH, LEGEND_TW, LEGEND_PAD, LEGEND_LEAD, LEGEND_GAP, LEGEND_SIZE, LEGEND_LABEL, legend_items
        items = legend_items(spec)
        if items:
            lx, ly, gw, gh = lay.legend_rect
            out.append('<rect x="%.2f" y="%.2f" width="%.2f" height="%.2f" rx="%.2f" fill="#FFFFFF" stroke="#D1D1D6" stroke-width="%.2f"/>'
                       % (PX(lx), PX(ly), PX(gw), PX(gh), PX(0.03), 0.5 * DPI / 72.0))
            step = LEGEND_SW + LEGEND_LEAD + LEGEND_TW + LEGEND_GAP
            for i, k in enumerate(items):
                c, r = i % LEGEND_COLS, i // LEGEND_COLS
                ix = lx + LEGEND_PAD + c * step
                iy = ly + LEGEND_PAD + r * LEGEND_LH
                tone = palette.tones[k]
                out.append('<rect x="%.2f" y="%.2f" width="%.2f" height="%.2f" rx="%.2f" fill="%s" stroke="%s" stroke-width="%.2f"/>'
                           % (PX(ix), PX(iy + (LEGEND_LH - LEGEND_SH) / 2.0), PX(LEGEND_SW), PX(LEGEND_SH),
                              PX(0.02), tone["fill"], tone["stroke"], 0.5 * DPI / 72.0))
                out.append('<text x="%.2f" y="%.2f" font-family="%s" font-size="%.2f" fill="%s">%s</text>'
                           % (PX(ix + LEGEND_SW + LEGEND_LEAD), PX(iy) + LEGEND_LH * DPI * 0.72, _family(),
                              LEGEND_SIZE * DPI / 72.0, palette.ink2, _esc(LEGEND_LABEL.get(k, k))))
    out.append("</svg>")
    with open(out_path, "w", encoding="utf-8") as f:
        f.write("\n".join(out))
    return out_path


def _wrap_for_svg(text: str, size: float, max_w_in: float) -> list[str]:
    from .text import wrap_text
    return wrap_text(text, size, max(max_w_in, 0.2))
