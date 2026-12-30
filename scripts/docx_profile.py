#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""从现有 Word 文档读取「插入页面的版面与字体设置」，用于傻瓜化绘图。

用途：当用户说"给这份 Word 文档画一张框图"时，不用再问页面横竖/字体——
直接读文档的节（section）得到页面尺寸与方向，读 styles/docDefaults 得到中英文字体，
再喂给 blockdiagram.py（--doc / --from-docx）。

读取项：
  * 页面尺寸（twips → 英寸）与方向（横版/竖版）
  * 默认中文字体（w:eastAsia）/ 西文字体（w:ascii / w:hAnsi）
  * 文档名、首页节数（取第一节，多节时提示）

用法：
    python scripts/docx_profile.py report.docx
    python scripts/docx_profile.py report.docx --json
"""

from __future__ import annotations

import argparse
import json
import sys
import zipfile
from pathlib import Path
from xml.etree import ElementTree as ET

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
TWIP_PER_INCH = 1440.0

# 中文显示名 → Visio/Windows 内部字体名（Word 里常写"宋体""黑体"等中文名）
FONT_ALIAS = {
    "宋体": "SimSun", "新宋体": "NSimSun", "黑体": "SimHei", "微软雅黑": "Microsoft YaHei",
    "仿宋": "FangSong", "楷体": "KaiTi", "等线": "DengXian", "隶书": "LiSu",
    "幼圆": "YouYuan", "華文細明體": "MingLiU", "微软雅黑 Light": "Microsoft YaHei Light",
    "Times": "Times New Roman", "Arial": "Arial", "Calibri": "Calibri",
}


def norm_font(name: str) -> str:
    n = (name or "").strip()
    return FONT_ALIAS.get(n, n)


def _int(v, default=None):
    try:
        return int(v)
    except Exception:
        return default


def _fonts_from_rpr(rpr) -> dict:
    """从 w:rPr 读字体：eastAsia（中文）、ascii/hAnsi（西文）。"""
    out: dict[str, str] = {}
    if rpr is None:
        return out
    rfonts = rpr.find(W + "rFonts")
    if rfonts is None:
        return out
    ea = rfonts.get(W + "eastAsia")
    asc = rfonts.get(W + "ascii")
    hans = rfonts.get(W + "hAnsi")
    if ea:
        out["cjk"] = ea
    if asc:
        out["ascii"] = asc
    elif hans:
        out["ascii"] = hans
    return out


def read_docx_profile(path: str | Path) -> dict:
    """返回文档版面与字体画像：{page:{w,h,orient,twips}, fonts:{cjk,ascii}, notes:[]}"""
    p = Path(path)
    if not p.exists():
        raise FileNotFoundError("找不到文档：%s" % p)
    try:
        z = zipfile.ZipFile(p)
    except Exception as e:
        raise ValueError("不是有效的 .docx（zip）文件：%s" % e)
    names = set(z.namelist())
    if "word/document.xml" not in names:
        raise ValueError("不是 Word 文档（缺少 word/document.xml）：%s" % p)

    notes: list[str] = []
    root = ET.fromstring(z.read("word/document.xml"))

    # ---- 页面尺寸：取第一节 sectPr ----
    pg_w = pg_h = None
    orient = "portrait"
    sect = root.find(".//" + W + "sectPr")
    sect_count = len(root.findall(".//" + W + "sectPr"))
    if sect is not None:
        sz = sect.find(W + "pgSz")
        if sz is not None:
            pg_w = _int(sz.get(W + "w"))
            pg_h = _int(sz.get(W + "h"))
            o = (sz.get(W + "orient") or "").lower()
            orient = "landscape" if o == "landscape" else "portrait"
    if not pg_w or not pg_h:
        pg_w, pg_h = 11906, 16838  # A4 纵向默认
        notes.append("文档未显式设置页面尺寸，按 A4 纵向处理")
    w_in, h_in = pg_w / TWIP_PER_INCH, pg_h / TWIP_PER_INCH
    # orient 属性只是标记；以实际宽高为准判断横竖
    orient = "landscape" if w_in > h_in else "portrait"
    if sect_count > 1:
        notes.append("文档有 %d 节，页面设置取第一节；若图要插到其它节，请用 --page 显式指定" % sect_count)

    # ---- 字体：docDefaults rPrDefault，其次 Normal 样式 ----
    fonts: dict[str, str] = {}
    default_sz = None
    styles = None
    if "word/styles.xml" in names:
        try:
            styles = ET.fromstring(z.read("word/styles.xml"))
        except Exception:
            styles = None
    if styles is not None:
        dd = styles.find(W + "docDefaults")
        if dd is not None:
            rpr = dd.find(W + "rPrDefault/" + W + "rPr")
            fonts.update(_fonts_from_rpr(rpr))
            sz = rpr.find(W + "sz") if rpr is not None else None
            if sz is not None:
                default_sz = _int(sz.get(W + "val"))
        # Normal 样式补齐
        for st in styles.findall(W + "style"):
            if (st.get(W + "type") == "paragraph" and
                    (st.get(W + "default") == "1" or (st.find(W + "name") is not None and
                                                       (st.find(W + "name").get(W + "val") or "").lower() == "normal"))):
                rpr = st.find(W + "rPr")
                for k, v in _fonts_from_rpr(rpr).items():
                    fonts.setdefault(k, v)
                sz = rpr.find(W + "sz") if rpr is not None else None
                if sz is not None and default_sz is None:
                    default_sz = _int(sz.get(W + "val"))
                break
    if not fonts:
        notes.append("文档未显式设置字体（继承 Word 默认），按 宋体 + Times New Roman 处理")
        fonts = {"cjk": "SimSun", "ascii": "Times New Roman"}
    else:
        fonts.setdefault("cjk", "SimSun")
        fonts.setdefault("ascii", "Times New Roman")

    # 正文字号（半磅）：用于给出"图内字号不超过正文"的参考
    body_pt = round(default_sz / 2.0, 1) if default_sz else None

    # 页面规格名（A4L / A4P 等）
    spec_name = _match_page_name(w_in, h_in)

    fonts = {k: norm_font(v) for k, v in fonts.items()}

    return {
        "file": str(p),
        "page": {"w_in": round(w_in, 3), "h_in": round(h_in, 3), "orient": orient,
                 "w_mm": round(w_in * 25.4), "h_mm": round(h_in * 25.4),
                 "name": spec_name, "twips": [pg_w, pg_h]},
        "fonts": fonts,
        "body_pt": body_pt,
        "notes": notes,
    }


def _match_page_name(w_in: float, h_in: float) -> str | None:
    """把读取到的页面尺寸匹配到内置规格名（A4L/A4P/A3L/...）；非标准返回 None。"""
    try:
        from .model import PAGE_SIZES
    except Exception:
        try:
            import os
            sys.path.insert(0, str(Path(__file__).resolve().parent))
            from vbdlib.model import PAGE_SIZES  # type: ignore
        except Exception:
            PAGE_SIZES = None
    if not PAGE_SIZES:
        return None
    for name, (pw, ph) in PAGE_SIZES.items():
        if abs(pw - w_in) < 0.06 and abs(ph - h_in) < 0.06:
            return name
    return None


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="读取 Word 文档的页面与字体设置（供框图绘图傻瓜化）")
    ap.add_argument("docx", help="Word 文档路径（.docx）")
    ap.add_argument("--json", action="store_true", help="输出 JSON（便于脚本消费）")
    args = ap.parse_args(argv)
    try:
        prof = read_docx_profile(args.docx)
    except Exception as e:
        print("读取失败：%s" % e, file=sys.stderr)
        return 1
    if args.json:
        print(json.dumps(prof, ensure_ascii=False, indent=2))
        return 0
    pg, ft = prof["page"], prof["fonts"]
    print("文档      : %s" % prof["file"])
    print("页面      : %s（%.0f×%.0f mm，%s）" % (pg["name"] or "自定义",
                                               pg["w_mm"], pg["h_mm"],
                                               "横版" if pg["orient"] == "landscape" else "竖版"))
    print("字体      : 中文 %s / 西文 %s" % (ft["cjk"], ft["ascii"]))
    if prof.get("body_pt"):
        print("正文字号  : %.1f pt" % prof["body_pt"])
    for n in prof["notes"]:
        print("提示      : %s" % n)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
