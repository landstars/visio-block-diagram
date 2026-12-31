#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""工程框图生成器 CLI（Visio .vsdx）。

用法：
    python blockdiagram.py examples/soc_board.json --out out/soc_board
    python blockdiagram.py examples/soc_board.json --out out/soc_board --preview --svg
    python blockdiagram.py --check

输出：
    out/soc_board.vsdx      Visio 原生文件（每个模块独立可编辑）
    out/soc_board.svg       同几何 SVG（--svg 时）
    out/soc_board.pdf/.png  预览（--preview 时，需要本机有 Visio）
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="工程框图生成器（Visio .vsdx）")
    ap.add_argument("spec", nargs="?", help="框图规格 JSON 文件")
    ap.add_argument("--out", help="输出路径（不含扩展名；默认与 spec 同名的 out/ 目录）")
    ap.add_argument("--preview", action="store_true", help="用本机 Visio 导出 PDF/PNG 预览")
    ap.add_argument("--svg", action="store_true", help="同时输出同几何 SVG")
    ap.add_argument("--dpi", type=int, default=200, help="PNG 预览分辨率")
    ap.add_argument("--no-lint", action="store_true", help="跳过几何体检")
    ap.add_argument("--check", action="store_true", help="检查环境")
    ap.add_argument("--strict", action="store_true", help="体检有 error 时返回非零退出码")
    ap.add_argument("--page", help="目标页面：A4L(默认) / A4P / A3L / A3P / 16:9 / 4:3 / auto")
    ap.add_argument("--font-cjk", help="中文字体（默认 SimSun 宋体）")
    ap.add_argument("--font-ascii", help="西文字体（默认 Times New Roman）")
    ap.add_argument("--show", help="要绘制的页面文字，逗号分隔：title,caption,notes,legend（默认只画注释与图例）")
    ap.add_argument("--doc", help="要插入的 Word 文档（.docx）：自动读取其页面尺寸/方向与中英文字体，"
                                  "无需再问用户页面与字体（--page/--font-* 可覆盖）")
    ap.add_argument("--embed", choices=["png", "ole"], default="png",
                    help="插入 Word 的方式：png（300dpi 位图，默认，打印清晰、任何电脑显示一致）/ ole（嵌入 .vsdx，双击可编辑）")
    ap.add_argument("--insert", help="把生成结果插入指定 .docx（追加到文末；配合 --embed png|ole）")
    ap.add_argument("--engine", choices=["classic", "elk"], default=None,
                    help="布局引擎：classic（默认，自研网格+路由）/ elk（Eclipse Layout Kernel 分层+正交，需 node + npm i elkjs）；spec 可写 engine: elk")
    args = ap.parse_args(argv)

    from vbdlib.preview import visio_available
    from vbdlib.render import render_spec

    if args.check:
        ok, info = visio_available()
        print("Python      :", sys.version.split()[0])
        print("VSDX 写入   : 纯 Python，可用（不依赖 Visio 激活）")
        print("SVG 输出    : 可用")
        print("Visio 预览  :", ("可用 " + info) if ok else ("不可用（" + info + "），仍可出 .vsdx / .svg"))
        return 0

    if not args.spec:
        ap.error("请给出 spec JSON，或使用 --check")

    spec_path = Path(args.spec)
    if not spec_path.exists():
        print("找不到 spec：%s" % spec_path, file=sys.stderr)
        return 1
    try:
        spec_data = json.loads(spec_path.read_text(encoding="utf-8"))
    except Exception as e:
        print("spec 解析失败：%s" % e, file=sys.stderr)
        return 1

    # ---- 傻瓜化：给了目标 Word 文档就直接读它的页面与字体，不再询问 ----
    if args.doc:
        from docx_profile import read_docx_profile
        try:
            prof = read_docx_profile(args.doc)
        except Exception as e:
            print("读取 Word 文档失败：%s" % e, file=sys.stderr)
            return 1
        pg, ft = prof["page"], prof["fonts"]
        spec_data["target_page"] = (pg["name"] if pg.get("name")
                                    else {"width": pg["w_in"], "height": pg["h_in"]})
        fonts = dict(spec_data.get("fonts") or {})
        fonts.update({"cjk": ft["cjk"], "ascii": ft["ascii"]})
        spec_data["fonts"] = fonts
        print("已读取文档：%s → 页面 %s（%.0f×%.0fmm，%s），字体 中文 %s / 西文 %s"
              % (Path(args.doc).name, pg["name"] or "自定义", pg["w_mm"], pg["h_mm"],
                 "横版" if pg["orient"] == "landscape" else "竖版", ft["cjk"], ft["ascii"]))
        for note in prof.get("notes", []):
            print("文档提示：", note)

    if args.page:
        if args.page.lower() == "auto":
            spec_data["target_page"] = "auto"
            spec_data["page"] = "auto"
        else:
            spec_data["target_page"] = args.page
    fonts = dict(spec_data.get("fonts") or {})
    if args.font_cjk:
        fonts["cjk"] = args.font_cjk
    if args.font_ascii:
        fonts["ascii"] = args.font_ascii
    if fonts:
        spec_data["fonts"] = fonts
    if args.show:
        # 只打开列出的项；未列出的保持默认（title/caption 默认 False，notes/legend 默认 True）
        want = {k.strip() for k in args.show.split(",") if k.strip()}
        show = dict(spec_data.get("show") or {})
        for k in ("title", "caption"):
            show[k] = k in want
        for k in ("notes", "legend"):
            if k in want:
                show[k] = True
        spec_data["show"] = show

    out = args.out or str(Path.cwd() / "out" / spec_path.stem)
    try:
        res = render_spec(spec_data, out, backend="both" if args.svg else "vsdx",
                          preview=args.preview, preview_dpi=args.dpi, lint=not args.no_lint,
                          engine=args.engine)
    except Exception as e:
        print("渲染失败：%s" % e, file=sys.stderr)
        return 1

    # ---- 插入 Word（png 位图 / ole 嵌入 .vsdx） ----
    if args.insert:
        from docx_insert import insert_all
        try:
            # png 模式要求 300dpi：若本次只导了 200dpi 预览，就重新用高质量导一份
            png = res.get("png")
            if args.embed == "png" and png and args.dpi < 300:
                from docx_insert import _ensure_png
                png = _ensure_png(res["vsdx"], None, dpi=300)
            info = insert_all(args.insert, res["vsdx"], mode=args.embed, png_path=png)
        except Exception as e:
            print("插入 Word 失败：%s" % e, file=sys.stderr)
            return 1
        print("插入 Word：%s（方式 %s，宽 %.2fin）" % (Path(info["docx"]).name, args.embed,
                                                      info.get("width_in", 0)))

    print("已生成：", res["vsdx"])
    if res.get("svg"):
        print("SVG   ：", res["svg"])
    if res.get("pdf"):
        print("PDF   ：", res["pdf"])
    if res.get("png"):
        print("PNG   ：", res["png"], res.get("png_size", ""))
    if res.get("fit"):
        f = res["fit"]
        print("插入可读性：目标页 %.0f×%.0fmm，缩放 %.3f → 主字号 %.1fpt / 标注 %.1fpt / 分组 %.1fpt"
              % (f["target"][0] * 25.4, f["target"][1] * 25.4, f["scale"],
                 f["node_pt"], f["edge_pt"], f["group_pt"]))
    if res.get("preview_error"):
        print("预览不可用：%s" % res["preview_error"])
    for w in res.get("warnings", []):
        print("提示：", w)
    lint = res.get("lint")
    if lint:
        s = lint["summary"]
        print("体检：errors=%d warnings=%d crossings=%d overlaps=%d bends=%s"
              % (s["errors"], s["warnings"], s["crossings"], s["overlaps"], s["bend_hist"]))
        for it in lint["issues"]:
            print("  [%s][%s] %s" % (it["severity"], it["code"], it["msg"]))
        if args.strict and s["errors"]:
            return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
