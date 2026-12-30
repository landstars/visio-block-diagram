# -*- coding: utf-8 -*-
"""用本机 Visio（COM）把 .vsdx 导出为 PDF / PNG 预览。

要点：
  * 只读打开，不改原文件；打开后 doc.Saved = True 直接 Close，避免写回。
  * 中文路径下 Page.Export 偶发失败，统一先导出到 ASCII 临时目录再拷回。
  * Visio 未安装或未激活时静默降级，返回 {"preview_error": ...}，不影响 .vsdx 交付。
"""

from __future__ import annotations

import os
import shutil
import tempfile
import time
from pathlib import Path


def visio_available() -> tuple[bool, str]:
    try:
        import win32com.client  # noqa: F401
    except Exception as e:  # pragma: no cover
        return False, "缺少 pywin32：%s" % e
    exe = None
    for p in (
        r"C:\Program Files (x86)\Microsoft Office\root\Office16\VISIO.EXE",
        r"C:\Program Files\Microsoft Office\root\Office16\VISIO.EXE",
        r"C:\Program Files (x86)\Microsoft Office\Office16\VISIO.EXE",
        r"C:\Program Files\Microsoft Office\Office16\VISIO.EXE",
    ):
        if os.path.exists(p):
            exe = p
            break
    if not exe:
        return False, "未找到 VISIO.EXE"
    return True, exe


def export_preview(vsdx_path: str, preview_dpi: int = 200) -> dict:
    ok, info = visio_available()
    if not ok:
        return {"preview_error": info}
    try:
        import win32com.client
    except Exception as e:  # pragma: no cover
        return {"preview_error": str(e)}
    vsdx = str(Path(vsdx_path).resolve())
    out_dir = Path(vsdx).parent
    stem = Path(vsdx).stem
    pdf_target = out_dir / (stem + ".pdf")
    png_target = out_dir / (stem + ".png")
    tmp = tempfile.mkdtemp(prefix="vbd_")
    app = None
    doc = None
    res: dict = {}
    try:
        app = win32com.client.Dispatch("Visio.Application")
        app.Visible = 1
        try:
            app.AlertResponse = 7
        except Exception:
            pass
        doc = app.Documents.Open(vsdx)
        page = doc.Pages.Item(1)
        # PDF（矢量，最稳）
        tmp_pdf = os.path.join(tmp, "out.pdf")
        try:
            doc.ExportAsFixedFormat(1, tmp_pdf, 1, 0)
            if os.path.exists(tmp_pdf):
                shutil.copy2(tmp_pdf, pdf_target)
                res["pdf"] = str(pdf_target)
        except Exception as e:
            res["pdf_error"] = str(e)[:200]
        # PNG：优先用 PyMuPDF 从 PDF 渲染（高清、无裁切），否则 Page.Export
        if res.get("pdf"):
            try:
                import pymupdf
                d = pymupdf.open(res["pdf"])
                pix = d[0].get_pixmap(dpi=preview_dpi)
                pix.save(str(png_target))
                res["png"] = str(png_target)
                res["png_size"] = [pix.width, pix.height]
                d.close()
            except Exception as e:
                res["png_from_pdf_error"] = str(e)[:160]
        if "png" not in res:
            tmp_png = os.path.join(tmp, "out.png")
            try:
                page.Export(tmp_png)
                if os.path.exists(tmp_png):
                    shutil.copy2(tmp_png, png_target)
                    res["png"] = str(png_target)
            except Exception as e:
                res["png_error"] = str(e)[:200]
        try:
            doc.Saved = True
            doc.Close()
        except Exception:
            pass
        doc = None
    except Exception as e:
        res["preview_error"] = str(e)[:300]
    finally:
        if doc is not None:
            try:
                doc.Saved = True
                doc.Close()
            except Exception:
                pass
        if app is not None:
            try:
                app.Quit()
            except Exception:
                pass
        shutil.rmtree(tmp, ignore_errors=True)
    return res
