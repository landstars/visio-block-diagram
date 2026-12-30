# -*- coding: utf-8 -*-
"""纯 Python 写入 Visio .vsdx（OOXML）。

为什么不用 COM：Visio 未激活时 `SaveAs` 会被拒绝，而本机常出现这种情况。
.vsdx 本质是 OPC 包（zip + 若干 XML），直接写就能得到 Visio 原生可编辑文件，
且每个模块都是独立 Shape（可直接拖动、改字、改色）。

关键实现要点（都是踩过的坑）：
  * 坐标：内部用「左上角原点、y 向下」，写文件时翻转为 Visio 的「左下角原点、y 向上」。
  * 文本：多行/多字号用 <cp IX=n/> 分段 + Character 区多行；换行用 \\n，Visio 会按
    Paragraph 的 SpLine 渲染行距。段间换行必须写在文本里（<cp> 本身不换行）。
  * 字体：西文 Font=Times New Roman，中文 AsianFont=SimSun（宋体）。
  * 连线：每条边一个 Polyline 形状（MoveTo/LineTo 多行），箭头用 EndArrow/BeginArrow
    编码 13（实心三角，EndArrowSize=2）；虚线用 LinePattern=2。
  * 圆角：Rounding 单元格（英寸）。
  * 分组框：半透明无填充矩形 + 左上角标题；边框在节点下层（先写先画）。
"""

from __future__ import annotations

import math
import zipfile
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from xml.sax.saxutils import escape

from . import style as S
from .geom import Box
from .route import Route
from .text import fit_text

NS = "http://schemas.microsoft.com/office/visio/2012/main"
NS_R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"


def esc(s: str) -> str:
    return escape(str(s), {'"': "&quot;"})


def cell(n: str, v, f: str | None = None, u: str | None = None) -> str:
    a = "N='%s' V='%s'" % (n, v)
    if u:
        a += " U='%s'" % u
    if f:
        a += " F='%s'" % f
    return "<Cell %s/>" % a


def _rgb(hex_color: str) -> str:
    return hex_color if hex_color.startswith("#") else "#" + hex_color


# ---------------------------------------------------------------------------
# 形状构造
# ---------------------------------------------------------------------------
def _char_row(ix: int, size_pt: float, color: str, bold: bool = False) -> str:
    cells = [
        cell("Font", S.FONT_ASCII), cell("Color", _rgb(color)),
        cell("Style", 1 if bold else 0), cell("Case", 0), cell("Pos", 0),
        cell("FontScale", 1), cell("Size", "%.5f" % (size_pt / 72.0)),
        cell("DblUnderline", 0), cell("Overline", 0), cell("Strikethru", 0),
        cell("DoubleStrikethrough", 0), cell("Letterspace", 0), cell("ColorTrans", 0),
        cell("AsianFont", S.FONT_CJK), cell("ComplexScriptFont", ""),
        cell("ComplexScriptSize", -1), cell("LangID", "zh-CN"),
    ]
    return "<Row IX='%d'>%s</Row>" % (ix, "".join(cells))


def _para_row(ix: int, align: int = 1, spacing: float = -1.16, before: float = 0,
              after: float = 0, indent: float = 0) -> str:
    cells = [
        cell("IndFirst", indent), cell("IndLeft", 0), cell("IndRight", 0),
        cell("SpLine", spacing), cell("SpBefore", "%.4f" % before),
        cell("SpAfter", "%.4f" % after), cell("HorzAlign", align),
        cell("Bullet", 0), cell("BulletStr", ""), cell("BulletFont", 0),
        cell("BulletFontSize", -1), cell("TextPosAfterBullet", 0), cell("Flags", 0),
    ]
    return "<Row IX='%d'>%s</Row>" % (ix, "".join(cells))


def _geom_rect(no_fill: bool = False, no_line: bool = False, rounding: float = 0.0) -> str:
    s = ["<Section N='Geometry' IX='0'>",
         cell("NoFill", 1 if no_fill else 0), cell("NoLine", 1 if no_line else 0),
         cell("NoShow", 0)]
    if rounding > 0:
        s.append(cell("Rounding", "%.5f" % rounding))
    for i, (rx, ry) in enumerate([(0, 0), (1, 0), (1, 1), (0, 1), (0, 0)]):
        tag = "RelMoveTo" if i == 0 else "RelLineTo"
        s.append("<Row T='%s' IX='%d'><Cell N='X' V='%d'/><Cell N='Y' V='%d'/></Row>" % (tag, i + 1, rx, ry))
    s.append("</Section>")
    return "".join(s)


def _geom_ellipse() -> str:
    # 用 4 段椭圆弧近似：Visio 的 EllipticalArcTo 需要 3 个点
    k = 0.5522847498
    pts = [
        ("MoveTo", 0.5, 0.0),
        ("EllipticalArcTo", 1.0, 0.0, 1.0, 0.5, 1.0, 0.5 + k * 0.5),
    ]
    # 更稳妥：用 8 段 LineTo 折线近似椭圆（Visio 显示为光滑多边形，编辑无碍）
    n = 24
    s = ["<Section N='Geometry' IX='0'>", cell("NoFill", 0), cell("NoLine", 0), cell("NoShow", 0)]
    for i in range(n + 1):
        ang = 2 * math.pi * i / n
        x = 0.5 + 0.5 * math.cos(ang)
        y = 0.5 + 0.5 * math.sin(ang)
        tag = "RelMoveTo" if i == 0 else "RelLineTo"
        s.append("<Row T='%s' IX='%d'><Cell N='X' V='%.5f'/><Cell N='Y' V='%.5f'/></Row>" % (tag, i + 1, x, y))
    s.append("</Section>")
    return "".join(s)


def _geom_diamond() -> str:
    s = ["<Section N='Geometry' IX='0'>", cell("NoFill", 0), cell("NoLine", 0), cell("NoShow", 0)]
    pts = [(0.5, 0.0), (1.0, 0.5), (0.5, 1.0), (0.0, 0.5), (0.5, 0.0)]
    for i, (x, y) in enumerate(pts):
        tag = "RelMoveTo" if i == 0 else "RelLineTo"
        s.append("<Row T='%s' IX='%d'><Cell N='X' V='%.3f'/><Cell N='Y' V='%.3f'/></Row>" % (tag, i + 1, x, y))
    s.append("</Section>")
    return "".join(s)


def _geom_arrow(double: bool = True, hdir: int = 1, head_frac: float = 0.30,
                body_h: float = 0.24, vertical: bool = False) -> str:
    """宽箭头（实心）：double=True 为双向（两端箭头），否则单头（hdir=+1 向右/向上）。

    vertical=True 时箭头沿竖向（宽箭头自下而上/自上而下，带宽方向为水平）：
    几何坐标是"自下而上"的 Visio 局部坐标，所以竖向时把 (x, y) 互换。
    head_frac 为头部长度占总长的比例；body_h 为尾杆半宽（占总宽比例）。
    """
    ym = 0.50
    if double:
        pts = [(0.0, ym), (head_frac, ym - 0.5), (head_frac, ym - body_h),
               (1.0 - head_frac, ym - body_h), (1.0 - head_frac, ym - 0.5), (1.0, ym),
               (1.0 - head_frac, ym + 0.5), (1.0 - head_frac, ym + body_h),
               (head_frac, ym + body_h), (head_frac, ym + 0.5), (0.0, ym)]
    else:
        x0, x1 = (0.0, 1.0) if hdir > 0 else (1.0, 0.0)
        hx = 0.5 - 0.5 * hdir * head_frac
        pts = [(x0, ym - body_h), (hx, ym - body_h), (hx, ym - 0.5), (x1, ym),
               (hx, ym + 0.5), (hx, ym + body_h), (x0, ym + body_h), (x0, ym - body_h)]
    if vertical:
        pts = [(y, x) for (x, y) in pts]
    s = ["<Section N='Geometry' IX='0'>", cell("NoFill", 0), cell("NoLine", 0), cell("NoShow", 0)]
    for i, (x, y) in enumerate(pts):
        tag = "RelMoveTo" if i == 0 else "RelLineTo"
        s.append("<Row T='%s' IX='%d'><Cell N='X' V='%.4f'/><Cell N='Y' V='%.4f'/></Row>" % (tag, i + 1, x, y))
    s.append("</Section>")
    return "".join(s)


def _geom_container(split_frac: float) -> str:
    """双分区容器框（单一形状）：外框 + 横分隔线（split_frac 为分隔线距底边的高度比例）。"""
    s = ["<Section N='Geometry' IX='0'>", cell("NoFill", 0), cell("NoLine", 0), cell("NoShow", 0)]
    pts = [(0.0, 0.0), (1.0, 0.0), (1.0, 1.0), (0.0, 1.0), (0.0, 0.0)]
    for i, (x, y) in enumerate(pts):
        tag = "RelMoveTo" if i == 0 else "RelLineTo"
        s.append("<Row T='%s' IX='%d'><Cell N='X' V='%.4f'/><Cell N='Y' V='%.4f'/></Row>" % (tag, i + 1, x, y))
    s.append("</Section>")
    # 分隔线：单独一条几何段（NoFill），y 采用 Visio 坐标（0 底 1 顶）
    s.append("<Section N='Geometry' IX='1'>")
    s.append(cell("NoFill", 1)); s.append(cell("NoLine", 0)); s.append(cell("NoShow", 0))
    s.append("<Row T='RelMoveTo' IX='1'><Cell N='X' V='0.0'/><Cell N='Y' V='%.4f'/></Row>" % split_frac)
    s.append("<Row T='RelLineTo' IX='2'><Cell N='X' V='1.0'/><Cell N='Y' V='%.4f'/></Row>" % split_frac)
    s.append("</Section>")
    return "".join(s)


def _geom_hexagon() -> str:
    s = ["<Section N='Geometry' IX='0'>", cell("NoFill", 0), cell("NoLine", 0), cell("NoShow", 0)]
    pts = [(0.22, 0.0), (0.78, 0.0), (1.0, 0.5), (0.78, 1.0), (0.22, 1.0), (0.0, 0.5), (0.22, 0.0)]
    for i, (x, y) in enumerate(pts):
        tag = "RelMoveTo" if i == 0 else "RelLineTo"
        s.append("<Row T='%s' IX='%d'><Cell N='X' V='%.3f'/><Cell N='Y' V='%.3f'/></Row>" % (tag, i + 1, x, y))
    s.append("</Section>")
    return "".join(s)


def _geom_cylinder() -> str:
    # 数据库/存储圆柱：上下椭圆弧 + 两侧直线（用折线近似）
    s = ["<Section N='Geometry' IX='0'>", cell("NoFill", 0), cell("NoLine", 0), cell("NoShow", 0)]
    ry = 0.14
    pts = []
    n = 12
    # 顶椭圆（右半 → 左半）
    for i in range(n + 1):
        a = math.pi * i / n
        pts.append((0.5 + 0.5 * math.cos(a), ry - ry * math.sin(a) * 0 + ry * math.sin(a) * 0))
    # 简化：矩形 + 顶部椭圆线（保证显示稳定）
    pts = [(0.0, ry), (0.0, 1.0), (1.0, 1.0), (1.0, ry)]
    for i, (x, y) in enumerate(pts):
        tag = "RelMoveTo" if i == 0 else "RelLineTo"
        s.append("<Row T='%s' IX='%d'><Cell N='X' V='%.3f'/><Cell N='Y' V='%.3f'/></Row>" % (tag, i + 1, x, y))
    # 顶部椭圆弧（用多点折线）
    for i in range(n + 1):
        a = math.pi * i / n
        x = 0.5 + 0.5 * math.cos(a)
        y = ry + ry * math.sin(a) * -1 + ry
        s.append("<Row T='RelLineTo' IX='%d'><Cell N='X' V='%.3f'/><Cell N='Y' V='%.3f'/></Row>" % (len(pts) + i + 1, x, y))
    s.append("</Section>")
    return "".join(s)


@dataclass
class ShapeWriter:
    page_w: float
    page_h: float
    sid: int = 1

    def next_id(self) -> int:
        i = self.sid
        self.sid += 1
        return i

    # ---- 坐标翻转 ----
    def Y(self, y_down: float) -> float:
        return self.page_h - y_down

    def _base_shape(self, sid: int, x: float, y: float, w: float, h: float,
                    fill: str | None, line: str | None, lw: float, line_pattern: int = 1,
                    fill_trans: float = 0.0, line_trans: float = 0.0,
                    shadow: bool = False) -> list[str]:
        cx = x + w / 2.0
        cy = self.Y(y + h / 2.0)
        p = ["<Shape ID='%d' Type='Shape' LineStyle='0' FillStyle='0' TextStyle='0'>" % sid]
        p.append(cell("PinX", "%.5f" % cx)); p.append(cell("PinY", "%.5f" % cy))
        p.append(cell("Width", "%.5f" % w)); p.append(cell("Height", "%.5f" % h))
        p.append(cell("LocPinX", "%.5f" % (w / 2), "Width*0.5"))
        p.append(cell("LocPinY", "%.5f" % (h / 2), "Height*0.5"))
        p.append(cell("Angle", 0)); p.append(cell("FlipX", 0)); p.append(cell("FlipY", 0))
        p.append(cell("ResizeMode", 0))
        p.append(cell("FillForegnd", _rgb(fill) if fill else "#FFFFFF"))
        p.append(cell("FillPattern", 1 if fill else 0))
        if fill_trans:
            p.append(cell("FillForegndTrans", "%.3f" % fill_trans))
        if line is None:
            # 无描边：必须把 LinePattern 置 0，否则默认 1 + 黑色 LineColor 会画出一圈黑框
            p.append(cell("LineColor", "#000000"))
            p.append(cell("LineWeight", "0.00000"))
            p.append(cell("LinePattern", 0))
        else:
            p.append(cell("LineColor", _rgb(line)))
            p.append(cell("LineWeight", "%.5f" % (lw / 72.0)))
            p.append(cell("LinePattern", line_pattern))
        if line_trans:
            p.append(cell("LineColorTrans", "%.3f" % line_trans))
        p.append(cell("ShdwPattern", 1 if shadow else 0))
        if shadow:
            p.append(cell("ShdwForegnd", "#000000"))
            p.append(cell("ShdwForegndTrans", "0.88"))
            p.append(cell("ShapeShdwOffsetX", "0.02"))
            p.append(cell("ShapeShdwOffsetY", "-0.02"))
            p.append(cell("ShapeShdwBlur", "0.04"))
            p.append(cell("ShapeShdwShow", 2))
        return p

    def box(self, box: Box, fill: str, line: str, lw: float, radius: float,
            text: str, sub: str, size: float, sub_size: float, color: str, sub_color: str,
            bold: bool = False, dashed: bool = False, align: int = 1,
            vertical: int = 1, shape: str = "rect", pad_x: float = 0.06,
            pad_y: float = 0.03, fill_trans: float = 0.0, line_trans: float = 0.0,
            wrap_w: float | None = None, wrap_h: float | None = None,
            shadow: bool = False) -> str:
        sid = self.next_id()
        p = self._base_shape(sid, box.x, box.y, box.w, box.h, fill, line, lw,
                             line_pattern=2 if dashed else 1,
                             fill_trans=fill_trans, line_trans=line_trans, shadow=shadow)
        p.append(cell("VerticalAlign", vertical))
        p.append(cell("LeftMargin", "%.4f" % pad_x)); p.append(cell("RightMargin", "%.4f" % pad_x))
        p.append(cell("TopMargin", "%.4f" % pad_y)); p.append(cell("BottomMargin", "%.4f" % pad_y))
        # 文本自动折行由 Visio 负责：这里只控制段落/字符格式
        chars = [_char_row(0, size, color, bold)]
        paras = [_para_row(0, align=align, spacing=-1.16)]
        if sub:
            chars.append(_char_row(1, sub_size, sub_color, False))
            paras.append(_para_row(1, align=align, spacing=-1.14))
        p.append("<Section N='Character'>%s</Section>" % "".join(chars))
        p.append("<Section N='Paragraph'>%s</Section>" % "".join(paras))
        if shape in ("circle",):
            p.append(_geom_ellipse())
        elif shape == "diamond":
            p.append(_geom_diamond())
        elif shape == "hexagon":
            p.append(_geom_hexagon())
        elif shape == "cylinder":
            p.append(_geom_cylinder())
        elif shape == "block_arrow":
            d = box.data or {}
            hdir = int(d.get("hdir", 1) or 1)
            head_in = float(d.get("head", 0.30) or 0.30)
            vert = bool(d.get("vertical"))
            hf = max(0.08, min(0.45, head_in / max(box.h if vert else box.w, 0.10)))
            dbl = bool(d.get("double", True))
            p.append(_geom_arrow(dbl, hdir, head_frac=hf, body_h=float(d.get("body_h", 0.24) or 0.24),
                                 vertical=bool(d.get("vertical"))))
        elif shape == "container":
            sp_in = float(getattr(box, "data", {}).get("split", 0.55) or 0.55)
            # _split 是"自上而下"的比例：分隔线在 y = top + split*h；Visio 局部坐标自下而上取 1-split
            p.append(_geom_container(1.0 - sp_in))
        else:
            p.append(_geom_rect(rounding=radius))
        # 文本
        if text or sub:
            t = "<Text>"
            t += "<cp IX='0'/><pp IX='0'/>" + esc(text)
            if sub:
                t += "\n<cp IX='1'/><pp IX='1'/>" + esc(sub)
            t += "</Text>"
            p.append(t)
        p.append("</Shape>")
        return "".join(p)

    def polyline(self, pts, color: str, lw: float, arrow: str = "end",
                 begin_arrow: bool = False, dashed: bool = False,
                 arrow_code: int = 13, arrow_size: int = 2) -> str:
        """多段线：单 Shape，MoveTo/LineTo 绝对坐标。"""
        sid = self.next_id()
        xs = [p[0] for p in pts]
        ys = [p[1] for p in pts]
        x0, x1 = min(xs), max(xs)
        y0, y1 = min(ys), max(ys)
        w = max(x1 - x0, 1e-4)
        h = max(y1 - y0, 1e-4)
        # Visio 形状局部坐标：原点在包围盒左下角，y 向上
        # 页面坐标 → 局部坐标：lx = px - x0 ; ly = (y1 - py)  (因为 y1 是下边)
        p = ["<Shape ID='%d' Type='Shape' LineStyle='0' FillStyle='0' TextStyle='0'>" % sid]
        p.append(cell("PinX", "%.5f" % ((x0 + x1) / 2.0)))
        p.append(cell("PinY", "%.5f" % self.Y((y0 + y1) / 2.0)))
        p.append(cell("Width", "%.5f" % w)); p.append(cell("Height", "%.5f" % h))
        p.append(cell("LocPinX", "%.5f" % (w / 2), "Width*0.5"))
        p.append(cell("LocPinY", "%.5f" % (h / 2), "Height*0.5"))
        p.append(cell("Angle", 0))
        p.append(cell("LineColor", _rgb(color)))
        p.append(cell("LineWeight", "%.5f" % (lw / 72.0)))
        p.append(cell("LinePattern", 2 if dashed else 1))
        p.append(cell("FillPattern", 0))
        p.append(cell("BeginArrow", arrow_code if begin_arrow else 0))
        p.append(cell("EndArrow", arrow_code if arrow in ("end", "both") else 0))
        p.append(cell("BeginArrowSize", arrow_size)); p.append(cell("EndArrowSize", arrow_size))
        p.append(cell("ShdwPattern", 0))
        p.append("<Section N='Geometry' IX='0'>")
        p.append(cell("NoFill", 1)); p.append(cell("NoLine", 0)); p.append(cell("NoShow", 0))
        for i, (px, py) in enumerate(pts):
            lx = px - x0
            ly = y1 - py
            tag = "MoveTo" if i == 0 else "LineTo"
            p.append("<Row T='%s' IX='%d'><Cell N='X' V='%.5f'/><Cell N='Y' V='%.5f'/></Row>"
                     % (tag, i + 1, lx, ly))
        p.append("</Section></Shape>")
        return "".join(p)

    def text(self, x: float, y: float, w: float, h: float, text: str, size: float,
             color: str, align: str = "center", bold: bool = False, italic: bool = False,
             spacing: float = -1.15) -> str:
        """独立文本框（无边框无填充），x,y 为左上角。"""
        sid = self.next_id()
        p = self._base_shape(sid, x, y, w, h, None, None, 0.0, line_pattern=0)
        p.append(cell("LinePattern", 0)); p.append(cell("FillPattern", 0))
        p.append(cell("VerticalAlign", 1))
        for m in ("LeftMargin", "RightMargin", "TopMargin", "BottomMargin"):
            p.append(cell(m, 0.0))
        al = {"center": 1, "left": 0, "right": 2}.get(align, 1)
        style = (1 if bold else 0) | (2 if italic else 0)
        cells = [
            cell("Font", S.FONT_ASCII), cell("Color", _rgb(color)), cell("Style", style),
            cell("Size", "%.5f" % (size / 72.0)), cell("AsianFont", S.FONT_CJK),
            cell("LangID", "zh-CN"),
        ]
        p.append("<Section N='Character'><Row IX='0'>%s</Row></Section>" % "".join(cells))
        p.append("<Section N='Paragraph'><Row IX='0'>%s</Row></Section>" % _para_row(0, align=al, spacing=spacing)[len("<Row IX='0'>"):-len("</Row>")])
        p.append(_geom_rect(no_fill=True, no_line=True))
        p.append("<Text><cp IX='0'/><pp IX='0'/>%s</Text>" % esc(text))
        p.append("</Shape>")
        return "".join(p)

    def circle_dot(self, cx: float, cy: float, r: float, fill: str) -> str:
        sid = self.next_id()
        p = self._base_shape(sid, cx - r, cy - r, 2 * r, 2 * r, fill, fill, 0.25)
        p.append(cell("LinePattern", 0))
        p.append(_geom_ellipse())
        p.append("</Shape>")
        return "".join(p)


# ---------------------------------------------------------------------------
# 文档组装
# ---------------------------------------------------------------------------
def _document_xml(page_w: float, page_h: float) -> str:
    # 简化但合法的 document.xml：仅样式表 0（No Style）+ 文档表
    return (
        "<?xml version='1.0' encoding='utf-8' ?>\n"
        "<VisioDocument xmlns='%s' xmlns:r='%s' xml:space='preserve'>"
        "<DocumentSettings TopPage='0' DefaultTextStyle='0' DefaultLineStyle='0' DefaultFillStyle='0'>"
        "<GlueSettings>9</GlueSettings><SnapSettings>65847</SnapSettings>"
        "<SnapExtensions>34</SnapExtensions><SnapAngles/><DynamicGridEnabled>1</DynamicGridEnabled>"
        "<ProtectStyles>0</ProtectStyles><ProtectShapes>0</ProtectShapes>"
        "<ProtectMasters>0</ProtectMasters><ProtectBkgnds>0</ProtectBkgnds></DocumentSettings>"
        "<Colors><ColorEntry IX='24' RGB='#7F7F7F'/><ColorEntry IX='25' RGB='#FFFFFF'/></Colors>"
        "<FaceNames>"
        "<FaceName NameU='%s' UnicodeRanges='3 680460288 6 0' CharSets='262145 0' Panose='2 1 6 0 3 1 1 1 1 1' Flags='421'/>"
        "<FaceName NameU='%s' UnicodeRanges='3 680460288 6 0' CharSets='262145 0' Panose='2 1 6 0 3 1 1 1 1 1' Flags='421'/>"
        "</FaceNames>"
        "<StyleSheets><StyleSheet ID='0' NameU='No Style' IsCustomNameU='1' Name='No Style' IsCustomName='1'>"
        "<Cell N='EnableLineProps' V='1'/><Cell N='EnableFillProps' V='1'/><Cell N='EnableTextProps' V='1'/>"
        "<Cell N='HideForApply' V='0'/><Cell N='LineWeight' V='0.01041666666666667'/><Cell N='LineColor' V='0'/>"
        "<Cell N='LinePattern' V='1'/><Cell N='Rounding' V='0'/><Cell N='EndArrowSize' V='2'/>"
        "<Cell N='BeginArrow' V='0'/><Cell N='EndArrow' V='0'/><Cell N='LineCap' V='0'/><Cell N='BeginArrowSize' V='2'/>"
        "<Cell N='LineColorTrans' V='0'/><Cell N='CompoundType' V='0'/><Cell N='FillForegnd' V='1'/>"
        "<Cell N='FillBkgnd' V='0'/><Cell N='FillPattern' V='1'/><Cell N='ShdwForegnd' V='0'/><Cell N='ShdwPattern' V='0'/>"
        "<Cell N='FillForegndTrans' V='0'/><Cell N='FillBkgndTrans' V='0'/><Cell N='LeftMargin' V='0'/>"
        "<Cell N='RightMargin' V='0'/><Cell N='TopMargin' V='0'/><Cell N='BottomMargin' V='0'/>"
        "<Cell N='VerticalAlign' V='1'/><Cell N='TextBkgnd' V='0'/><Cell N='DefaultTabStop' V='0.5905511811023622'/>"
        "<Cell N='TextDirection' V='0'/><Cell N='TextBkgndTrans' V='0'/>"
        "<Section N='Character'><Row IX='0'><Cell N='Font' V='%s'/><Cell N='Color' V='0'/>"
        "<Cell N='Style' V='0'/><Cell N='Size' V='0.125'/><Cell N='AsianFont' V='%s'/><Cell N='LangID' V='zh-CN'/></Row></Section>"
        "<Section N='Paragraph'><Row IX='0'><Cell N='IndFirst' V='0'/><Cell N='IndLeft' V='0'/><Cell N='IndRight' V='0'/>"
        "<Cell N='SpLine' V='-1.2'/><Cell N='SpBefore' V='0'/><Cell N='SpAfter' V='0'/><Cell N='HorzAlign' V='1'/></Row></Section>"
        "</StyleSheet></StyleSheets>"
        "<DocumentSheet NameU='TheDoc' IsCustomNameU='1' Name='TheDoc' IsCustomName='1' LineStyle='0' FillStyle='0' TextStyle='0'>"
        "<Cell N='OutputFormat' V='0'/><Cell N='LockPreview' V='0'/><Cell N='AddMarkup' V='0'/><Cell N='ViewMarkup' V='0'/>"
        "<Cell N='PreviewQuality' V='0'/><Cell N='PreviewScope' V='0'/><Cell N='DocLangID' V='zh-CN'/>"
        "</DocumentSheet></VisioDocument>"
    ) % (NS, NS_R, esc(S.FONT_CJK), esc(S.FONT_ASCII), esc(S.FONT_ASCII), esc(S.FONT_CJK))


def _pages_xml(page_w: float, page_h: float, name: str = "Page-1") -> str:
    return (
        "<?xml version='1.0' encoding='utf-8' ?>\n"
        "<Pages xmlns='%s' xmlns:r='%s' xml:space='preserve'>"
        "<Page ID='0' NameU='%s' Name='%s' ViewScale='-1' ViewCenterX='%.4f' ViewCenterY='%.4f'>"
        "<PageSheet LineStyle='0' FillStyle='0' TextStyle='0'>"
        "<Cell N='PageWidth' V='%.5f'/><Cell N='PageHeight' V='%.5f'/>"
        "<Cell N='ShdwOffsetX' V='0.1181102362204724'/><Cell N='ShdwOffsetY' V='-0.1181102362204724'/>"
        "<Cell N='PageScale' V='1' U='IN'/><Cell N='DrawingScale' V='1' U='IN'/>"
        "<Cell N='DrawingSizeType' V='0'/><Cell N='DrawingScaleType' V='0'/><Cell N='InhibitSnap' V='0'/>"
        "<Cell N='PageLockReplace' V='0' U='BOOL'/><Cell N='PageLockDuplicate' V='0' U='BOOL'/>"
        "<Cell N='UIVisibility' V='0'/><Cell N='ShdwType' V='0'/><Cell N='ShdwObliqueAngle' V='0'/>"
        "<Cell N='ShdwScaleFactor' V='1'/><Cell N='DrawingResizeType' V='1'/><Cell N='PageShapeSplit' V='1'/>"
        "<Cell N='PrintPageOrientation' V='2'/>"
        "</PageSheet><Rel r:id='rId1'/></Page></Pages>"
    ) % (NS, NS_R, esc(name), esc(name), page_w / 2, page_h / 2, page_w, page_h)


def _windows_xml(page_w: float, page_h: float) -> str:
    return (
        "<?xml version='1.0' encoding='utf-8' ?>\n"
        "<Windows ClientWidth='1564' ClientHeight='855' xmlns='%s' xmlns:r='%s' xml:space='preserve'>"
        "<Window ID='0' WindowType='Drawing' WindowState='1073741824' WindowLeft='-9' WindowTop='-38' "
        "WindowWidth='1582' WindowHeight='902' ContainerType='Page' Page='0' ViewScale='-1' "
        "ViewCenterX='%.4f' ViewCenterY='%.4f'>"
        "<ShowRulers>1</ShowRulers><ShowGrid>0</ShowGrid><ShowPageBreaks>1</ShowPageBreaks>"
        "<ShowGuides>1</ShowGuides><ShowConnectionPoints>1</ShowConnectionPoints>"
        "<GlueSettings>9</GlueSettings><SnapSettings>65847</SnapSettings><SnapExtensions>34</SnapExtensions>"
        "<SnapAngles/><DynamicGridEnabled>1</DynamicGridEnabled><TabSplitterPos>0.5</TabSplitterPos>"
        "</Window></Windows>"
    ) % (NS, NS_R, page_w / 2, page_h / 2)


def build_vsdx(out_path: str, page_w: float, page_h: float, shapes_xml: str,
               title: str = "", creator: str = "") -> str:
    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    content_types = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        '<Override PartName="/visio/document.xml" ContentType="application/vnd.ms-visio.drawing.main+xml"/>'
        '<Override PartName="/visio/pages/pages.xml" ContentType="application/vnd.ms-visio.pages+xml"/>'
        '<Override PartName="/visio/pages/page1.xml" ContentType="application/vnd.ms-visio.page+xml"/>'
        '<Override PartName="/visio/windows.xml" ContentType="application/vnd.ms-visio.windows+xml"/>'
        '<Override PartName="/docProps/core.xml" ContentType="application/vnd.openxmlformats-package.core-properties+xml"/>'
        '<Override PartName="/docProps/app.xml" ContentType="application/vnd.openxmlformats-officedocument.extended-properties+xml"/>'
        "</Types>"
    )
    rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.microsoft.com/visio/2010/relationships/document" Target="visio/document.xml"/>'
        '<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/package/2006/relationships/metadata/core-properties" Target="docProps/core.xml"/>'
        '<Relationship Id="rId3" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/extended-properties" Target="docProps/app.xml"/>'
        "</Relationships>"
    )
    doc_rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.microsoft.com/visio/2010/relationships/pages" Target="pages/pages.xml"/>'
        '<Relationship Id="rId2" Type="http://schemas.microsoft.com/visio/2010/relationships/windows" Target="windows.xml"/>'
        "</Relationships>"
    )
    pages_rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.microsoft.com/visio/2010/relationships/page" Target="page1.xml"/>'
        "</Relationships>"
    )
    core = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
        '<cp:coreProperties xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/core-properties" '
        'xmlns:dc="http://purl.org/dc/elements/1.1/" xmlns:dcterms="http://purl.org/dc/terms/" '
        'xmlns:dcmitype="http://purl.org/dc/dcmitype/" xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">'
        "<dc:title>%s</dc:title><dc:creator>%s</dc:creator><cp:lastModifiedBy>%s</cp:lastModifiedBy>"
        '<dcterms:created xsi:type="dcterms:W3CDTF">%s</dcterms:created>'
        '<dcterms:modified xsi:type="dcterms:W3CDTF">%s</dcterms:modified>'
        "<dc:language>zh-CN</dc:language></cp:coreProperties>"
    ) % (esc(title), esc(creator), esc(creator), now, now)
    app = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
        '<Properties xmlns="http://schemas.openxmlformats.org/officeDocument/2006/extended-properties" '
        'xmlns:vt="http://schemas.openxmlformats.org/officeDocument/2006/docPropsVTypes">'
        "<Application>Microsoft Visio</Application><ScaleCrop>false</ScaleCrop>"
        '<HeadingPairs><vt:vector size="2" baseType="variant"><vt:variant><vt:lpstr>Pages</vt:lpstr></vt:variant>'
        "<vt:variant><vt:i4>1</vt:i4></vt:variant></vt:vector></HeadingPairs>"
        '<TitlesOfParts><vt:vector size="1" baseType="lpstr"><vt:lpstr>Page-1</vt:lpstr></vt:vector></TitlesOfParts>'
        "<LinksUpToDate>false</LinksUpToDate><SharedDoc>false</SharedDoc>"
        "<HyperlinksChanged>false</HyperlinksChanged><AppVersion>16.0000</AppVersion></Properties>"
    )
    page_xml = (
        "<?xml version='1.0' encoding='utf-8' ?>\n"
        "<PageContents xmlns='%s' xmlns:r='%s' xml:space='preserve'><Shapes>%s</Shapes></PageContents>"
    ) % (NS, NS_R, shapes_xml)

    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", content_types)
        z.writestr("_rels/.rels", rels)
        z.writestr("visio/document.xml", _document_xml(page_w, page_h))
        z.writestr("visio/_rels/document.xml.rels", doc_rels)
        z.writestr("visio/pages/pages.xml", _pages_xml(page_w, page_h))
        z.writestr("visio/pages/_rels/pages.xml.rels", pages_rels)
        z.writestr("visio/pages/page1.xml", page_xml)
        z.writestr("visio/windows.xml", _windows_xml(page_w, page_h))
        z.writestr("docProps/core.xml", core)
        z.writestr("docProps/app.xml", app)
    return str(out)
