# -*- coding: utf-8 -*-
"""文本度量与自适应字号。

工程图里文字溢出是最常见的"丑"来源。这里用「字符宽度表 + 经验系数」估算
每行像素宽度（不依赖字体文件，跨机器可复现），据此：
  1. 自动缩字号（9 → 8 → 7.5 → 7 …，下限 6.5pt）
  2. 自动折行（中英文分别按字/词断行）
  3. 计算框的最小宽高
"""

from __future__ import annotations

import math
import re

# Times New Roman 常见字符相对宽度（em），经验值
_TNR = {
    " ": 0.25, "!": 0.33, '"': 0.41, "#": 0.5, "$": 0.5, "%": 0.83, "&": 0.78,
    "'": 0.18, "(": 0.33, ")": 0.33, "*": 0.5, "+": 0.56, ",": 0.25, "-": 0.33,
    ".": 0.25, "/": 0.28, ":": 0.28, ";": 0.28, "<": 0.56, "=": 0.56, ">": 0.56,
    "?": 0.44, "@": 0.92, "[": 0.33, "\\": 0.28, "]": 0.33, "^": 0.47, "_": 0.5,
    "`": 0.33, "{": 0.48, "|": 0.2, "}": 0.48, "~": 0.54,
    "0": 0.5, "1": 0.5, "2": 0.5, "3": 0.5, "4": 0.5, "5": 0.5, "6": 0.5,
    "7": 0.5, "8": 0.5, "9": 0.5,
    "A": 0.72, "B": 0.67, "C": 0.67, "D": 0.72, "E": 0.61, "F": 0.56, "G": 0.72,
    "H": 0.72, "I": 0.33, "J": 0.39, "K": 0.72, "L": 0.61, "M": 0.89, "N": 0.72,
    "O": 0.72, "P": 0.56, "Q": 0.72, "R": 0.67, "S": 0.56, "T": 0.61, "U": 0.72,
    "V": 0.72, "W": 0.94, "X": 0.72, "Y": 0.72, "Z": 0.61,
    "a": 0.44, "b": 0.5, "c": 0.44, "d": 0.5, "e": 0.44, "f": 0.33, "g": 0.5,
    "h": 0.5, "i": 0.28, "j": 0.28, "k": 0.5, "l": 0.28, "m": 0.78, "n": 0.5,
    "o": 0.5, "p": 0.5, "q": 0.5, "r": 0.33, "s": 0.39, "t": 0.28, "u": 0.5,
    "v": 0.5, "w": 0.72, "x": 0.5, "y": 0.5, "z": 0.44,
    # 工程图常用符号（Visio 实际宽度，之前按默认 0.55 低估导致文字溢出/折行）
    "\u2013": 0.5, "\u2014": 1.0, "\u00d7": 0.55, "\u2192": 1.0, "\u2190": 1.0,
    "\u00b7": 0.28, "\u00b1": 0.56, "\u00b0": 0.4, "\u03a9": 0.72, "\u00b5": 0.5,
    "\u2026": 1.0, "\u2022": 0.35, "\u00b0": 0.4, "\u2264": 0.56, "\u2265": 0.56,
}

# Visio 对 Times New Roman / 宋体混排的实测宽度比"字符表估算"宽约 4~6%（字距、
# 全角标点与混排基线），宽度估算统一乘此保险系数，避免 Visio 端偷偷折行/溢出。
WIDTH_SAFE = 1.05

# 宋体全角字符按 1.0em，半角按 0.5em；英文在宋体里会略宽于 Times
_CJK_RE = re.compile(r"[\u2e80-\u9fff\uf900-\ufaff\uff00-\uffef\u3000-\u303f]")


def _is_cjk(ch: str) -> bool:
    return bool(_CJK_RE.match(ch))


def char_width_em(ch: str) -> float:
    """单个字符的宽度（em）。CJK 1.0，西文查 Times 表。"""
    if _is_cjk(ch):
        return 1.0
    return _TNR.get(ch, 0.60)


def text_width_safe_in(s: str, size_pt: float) -> float:
    """给"排版可用宽度"用的保守宽度（×WIDTH_SAFE）。"""
    return text_width_in(s, size_pt) * WIDTH_SAFE


def text_width_pt(s: str, size_pt: float) -> float:
    """单行文本宽度（pt）。"""
    return sum(char_width_em(c) for c in s) * size_pt


def text_width_in(s: str, size_pt: float) -> float:
    return text_width_pt(s, size_pt) / 72.0


def wrap_text(s: str, size_pt: float, max_width_in: float) -> list[str]:
    """按宽度折行：中文逐字断，西文按空格断（超长单词再硬切）。"""
    max_w = max_width_in * 72.0
    out: list[str] = []
    for para in s.split("\n"):
        if not para:
            out.append("")
            continue
        if text_width_pt(para, size_pt) <= max_w:
            out.append(para)
            continue
        # 分词：CJK 单字成词，西文按空格/连字符
        tokens: list[str] = []
        buf = ""
        for ch in para:
            if _is_cjk(ch):
                if buf:
                    tokens.append(buf)
                    buf = ""
                tokens.append(ch)
            elif ch in " \t":
                if buf:
                    tokens.append(buf)
                    buf = ""
                tokens.append(ch)
            elif ch in "-/·_":
                buf += ch
                tokens.append(buf)
                buf = ""
            else:
                buf += ch
        if buf:
            tokens.append(buf)

        line = ""
        for tk in tokens:
            cand = line + tk
            if text_width_pt(cand, size_pt) <= max_w or not line.strip():
                # 单个超长词硬切
                while text_width_pt(cand, size_pt) > max_w and len(tk) > 1:
                    cut = len(tk) - 1
                    while cut > 1 and text_width_pt(tk[:cut], size_pt) > max_w:
                        cut -= 1
                    out.append((line + tk[:cut]).strip())
                    line = ""
                    tk = tk[cut:]
                    cand = line + tk
                line = cand
            else:
                out.append(line.strip())
                line = tk.lstrip() if tk.isspace() else tk
        if line.strip():
            out.append(line.strip())
    return out or [""]


def line_height_pt(size_pt: float, spacing: float = 1.18) -> float:
    return size_pt * spacing


def block_height_in(lines: list[str], size_pt: float, spacing: float = 1.18) -> float:
    return len(lines) * line_height_pt(size_pt, spacing) / 72.0


def fit_text(text: str, box_w_in: float, box_h_in: float,
             preferred_pt: float, min_pt: float = 6.5,
             pad_x_in: float = 0.08, pad_y_in: float = 0.06,
             spacing: float = 1.18) -> tuple[float, list[str]]:
    """在给定框内找最大可用字号并折行。返回 (字号, 行列表)。

    pad_x_in 为左右合计留白，pad_y_in 为上下合计留白。
    """
    inner_w = max(box_w_in - pad_x_in, 0.1)
    inner_h = max(box_h_in - pad_y_in, 0.1)
    size = preferred_pt
    # 字号按 0.5pt 步进下降，直到装得下；最小字号仍装不下则截断行数
    while size >= min_pt - 1e-6:
        lines = wrap_text(text, size, inner_w)
        if block_height_in(lines, size, spacing) <= inner_h:
            return size, lines
        size -= 0.5
    lines = wrap_text(text, min_pt, inner_w)
    max_lines = max(1, int(inner_h / (line_height_pt(min_pt, spacing) / 72.0)))
    if len(lines) > max_lines:
        lines = lines[:max_lines]
        lines[-1] = lines[-1].rstrip(" .，。") + "…"
    return min_pt, lines


def est_min_box(text: str, size_pt: float, pad_x_in: float = 0.16, pad_y_in: float = 0.10,
                max_w_in: float = 1.9) -> tuple[float, float]:
    """估算容纳文本的最小框（宽, 高）。"""
    lines = wrap_text(text, size_pt, max_w_in)
    w = max(text_width_in(l, size_pt) for l in lines) + pad_x_in
    h = block_height_in(lines, size_pt) + pad_y_in
    return max(w, 0.55), max(h, 0.30)
