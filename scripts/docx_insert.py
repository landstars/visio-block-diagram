#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""把画好的框图插入 Word 文档：两种方式。

  * png —— 插入 300 dpi 位图（快、兼容好、打印清晰；不可在 Word 里改图形，改图要改 .vsdx 重出）
  * ole —— 嵌入 Visio 对象（.vsdx 原文件进文档，双击可在 Word 里用 Visio 编辑；
           文件更大、打开慢些，字体/版本受本机 Visio 影响）

用法（通常由 blockdiagram.py --insert 调用）：
    python scripts/docx_insert.py 报告.docx 图.vsdx --mode png
    python scripts/docx_insert.py 报告.docx 图.vsdx --mode ole
"""

from __future__ import annotations

import argparse
import sys
import zipfile
from pathlib import Path
from xml.etree import ElementTree as ET


def vsdx_page_size(vsdx_path: str) -> tuple[float, float]:
    """读 .vsdx 的页面尺寸（英寸）。"""
    ns = "{http://schemas.microsoft.com/office/visio/2012/main}"
    try:
        z = zipfile.ZipFile(vsdx_path)
        root = ET.fromstring(z.read("visio/pages/pages.xml"))
        pw = root.find(".//%sCell[@N='PageWidth']" % ns)
        ph = root.find(".//%sCell[@N='PageHeight']" % ns)
        return float(pw.get("V")), float(ph.get("V"))
    except Exception:
        return 11.69, 8.27


def _ensure_png(vsdx_path: str, png_path: str | None, dpi: int = 300) -> str:
    """得到 300dpi PNG。
    已有 png_path 且像素密度够（按 页面宽 in × dpi 判断）就直接用；
    否则用 Visio 按 dpi 重新导一份到同目录 `<stem>_300dpi.png`（不覆盖预览图）。
    """
    if png_path and Path(png_path).exists():
        try:
            from PIL import Image
            w_in, _h = vsdx_page_size(vsdx_path)
            im = Image.open(png_path)
            if im.size[0] >= w_in * dpi * 0.95:
                return str(png_path)
        except Exception:
            return str(png_path)
    from vbdlib.preview import export_preview
    res = export_preview(vsdx_path, preview_dpi=dpi)
    if res.get("png") and Path(res["png"]).exists():
        return res["png"]
    raise RuntimeError("导不出 PNG 预览：%s" % (res.get("preview_error") or res.get("png_error") or "未知原因"))


def insert_png(docx_path: str, vsdx_path: str, png_path: str | None = None,
               width_in: float | None = None) -> dict:
    """把 PNG 追加到 .docx 文末（按页面版心宽度等比例缩放）。"""
    from docx import Document
    from docx.shared import Inches, Mm
    png = _ensure_png(vsdx_path, png_path)
    doc = Document(docx_path)
    sec = doc.sections[-1]
    avail = (sec.page_width - sec.left_margin - sec.right_margin) if sec else Mm(159)
    max_w = width_in or (avail / 914400.0 if avail else 6.3)
    doc.add_picture(png, width=Inches(max_w))
    doc.save(docx_path)
    return {"docx": str(docx_path), "png": png, "mode": "png", "width_in": round(max_w, 2)}


def insert_ole(docx_path: str, vsdx_path: str, width_in: float | None = None) -> dict:
    """用 Word COM 把 .vsdx 作为 OLE 对象嵌入（双击可用 Visio 编辑），追加在文末。"""
    import win32com.client
    docx = str(Path(docx_path).resolve())
    vsdx = str(Path(vsdx_path).resolve())
    pw, ph = vsdx_page_size(vsdx)
    app = None
    doc = None
    try:
        app = win32com.client.Dispatch("Word.Application")
        app.Visible = 0
        try:
            app.DisplayAlerts = 0
        except Exception:
            pass
        doc = app.Documents.Open(docx)
        if width_in is None:
            sec = doc.Sections.Last
            width_in = (sec.PageSetup.PageWidth - sec.PageSetup.LeftMargin -
                        sec.PageSetup.RightMargin) / 72.0
        # 用 Selection 移到文末 → 新起一段 → 插入 OLE（保证落在最后，不插到正文段首）
        sel = app.Selection
        sel.EndKey(6)            # wdStory
        sel.TypeParagraph()
        sel.InlineShapes.AddOLEObject(ClassType="Visio.Drawing.15",
                                      FileName=vsdx, LinkToFile=False,
                                      DisplayAsIcon=False)
        # 找到刚插入的对象并等比缩放
        try:
            sh = doc.InlineShapes.Item(doc.InlineShapes.Count)
            sh.LockAspectRatio = -1
            sh.Width = width_in * 72.0
            sh.Height = width_in * 72.0 * (ph / pw)
        except Exception:
            pass
        doc.Save()
        doc.Close()
        doc = None
        return {"docx": docx, "mode": "ole", "width_in": round(width_in, 2)}
    finally:
        if doc is not None:
            try:
                doc.Close(False)
            except Exception:
                pass
        if app is not None:
            try:
                app.Quit()
            except Exception:
                pass


def insert_all(docx_path: str, vsdx_path: str, mode: str = "png",
               png_path: str | None = None, width_in: float | None = None) -> dict:
    """插入到所有节之后（多节时取最后一节）。"""
    if mode == "ole":
        return insert_ole(docx_path, vsdx_path, width_in=width_in)
    return insert_png(docx_path, vsdx_path, png_path=png_path, width_in=width_in)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="把框图插入 Word 文档（png 位图 / ole 嵌入）")
    ap.add_argument("docx", help="目标 Word 文档（.docx）")
    ap.add_argument("vsdx", help="框图 .vsdx")
    ap.add_argument("--mode", choices=["png", "ole"], default="png", help="插入方式（默认 png）")
    ap.add_argument("--png", help="已导出的 PNG（仅 png 模式；缺省自动用 Visio 导 300dpi）")
    ap.add_argument("--width", type=float, help="插图宽度（英寸；默认按文档版心宽度）")
    args = ap.parse_args(argv)
    try:
        info = insert_all(args.docx, args.vsdx, mode=args.mode, png_path=args.png, width_in=args.width)
    except Exception as e:
        print("插入失败：%s" % e, file=sys.stderr)
        return 1
    print("插入完成：%s（方式 %s）" % (info["docx"], args.mode))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
