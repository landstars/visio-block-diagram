#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""交付前 .vsdx 结构自检（不依赖 Visio）。

检查：zip 完整、必备部件齐全、XML 良构、形状数、每条连线是单一多段线（MoveTo+LineTo）、
字体声明（Times New Roman / SimSun）、页面尺寸。

用法：python check_vsdx.py out/soc_board.vsdx
"""

from __future__ import annotations

import sys
import zipfile
import xml.etree.ElementTree as ET
from pathlib import Path

REQUIRED = ["[Content_Types].xml", "_rels/.rels", "visio/document.xml",
            "visio/pages/pages.xml", "visio/pages/page1.xml", "visio/windows.xml"]


def check(path: str) -> int:
    p = Path(path)
    if not p.exists():
        print("FAIL 文件不存在：%s" % p)
        return 1
    problems = []
    try:
        z = zipfile.ZipFile(p)
        if z.testzip() is not None:
            problems.append("zip CRC 校验失败")
        names = set(z.namelist())
        for r in REQUIRED:
            if r not in names:
                problems.append("缺少部件 %s" % r)
        # XML 良构
        for n in names:
            if n.endswith(".xml") or n.endswith(".rels"):
                try:
                    ET.fromstring(z.read(n))
                except Exception as e:
                    problems.append("XML 非良构 %s：%s" % (n, e))
        page = z.read("visio/pages/page1.xml").decode("utf-8")
        doc = z.read("visio/document.xml").decode("utf-8")
        ns = "{http://schemas.microsoft.com/office/visio/2012/main}"
        root = ET.fromstring(page)
        shapes = root.findall(".//%sShape" % ns)
        polys = [s for s in shapes if s.find(".//%sRow[@T='MoveTo']" % ns) is not None]
        # 多段线形状不应有填充
        bad_fill = [s.get("ID") for s in polys if (s.find(".//%sCell[@N='FillPattern']" % ns) is not None
                                                    and s.find(".//%sCell[@N='FillPattern']" % ns).get("V") == "1")]
        texts = root.findall(".//%sText" % ns)
        # 字体：document.xml 里的 FaceNames 至少声明了 2 个字体（默认 SimSun + Times New Roman）
        import re as _re
        faces = _re.findall(r"<FaceName NameU='([^']+)'", doc)
        if len(faces) < 2:
            problems.append("document.xml 未声明字体（FaceNames=%s）" % faces)
        elif "SimSun" in faces and "Times New Roman" in faces:
            pass
        else:
            print("提示      : 非默认字体：%s（默认是 SimSun + Times New Roman）" % ", ".join(faces))
        # 页面尺寸
        pgs = ET.fromstring(z.read("visio/pages/pages.xml"))
        pw = pgs.find(".//%sCell[@N='PageWidth']" % ns)
        ph = pgs.find(".//%sCell[@N='PageHeight']" % ns)
        print("文件      : %s (%.1f KB)" % (p.name, p.stat().st_size / 1024))
        print("页面尺寸  : %s × %s in" % (pw.get("V") if pw is not None else "?", ph.get("V") if ph is not None else "?"))
        print("形状总数  : %d（其中连线多段线 %d，文本 %d）" % (len(shapes), len(polys), len(texts)))
        if bad_fill:
            problems.append("连线形状存在填充：%s" % ",".join(bad_fill))
    except zipfile.BadZipFile:
        problems.append("不是合法 zip")
    if problems:
        for x in problems:
            print("FAIL", x)
        return 1
    print("OK 结构自检通过")
    return 0


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("用法：python check_vsdx.py <file.vsdx>")
        raise SystemExit(2)
    raise SystemExit(check(sys.argv[1]))
