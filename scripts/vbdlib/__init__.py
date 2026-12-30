# -*- coding: utf-8 -*-
"""vbdlib —— 工程框图（Visio .vsdx）生成库。

模块划分：
    style   配色 / 字体 / 线宽令牌
    text    文本度量与自适应字号
    geom    几何基元与相交判定
    model   规格（JSON）解析与数据模型
    layout  列/行网格布局与端口分配
    route   正交布线（候选通道 + 代价评分 + 成束对称）
    vsdx    纯 Python OOXML 写入（不依赖 Visio 激活）
    svg     同几何 SVG 渲染（无 Visio 环境也能看图）
    preview Visio COM 导出 PDF/PNG（可选）
    lint    几何体检（交叉 / 重叠 / 居中 / 对称 / 文本溢出）
    render  编排：spec → 布局 → 布线 → 渲染 → 体检
"""

__version__ = "1.0.0"
