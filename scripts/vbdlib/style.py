# -*- coding: utf-8 -*-
"""视觉令牌：配色、字体、线宽、字号。

设计依据：
  * 扁平化、无阴影、无渐变；白底 + 低饱和浅色填充 + 中饱和描边（Apple HIG 风格的
    克制配色：用层级和留白而不是装饰来表达结构）。
  * 中文宋体 / 西文 Times New Roman（工程文档、论文、Datasheet 的通行搭配）。
  * 线宽三档：0.75pt（模块框）/ 1.0pt（信号线）/ 1.5pt（总线或强调线）。
"""

from __future__ import annotations

from dataclasses import dataclass, field

# ---------------------------------------------------------------------------
# 字体
# ---------------------------------------------------------------------------
FONT_ASCII = "Times New Roman"   # 西文 / 数字
FONT_CJK = "SimSun"              # 中文 宋体（Visio 内部名，导出显示为「宋体」）
_FONT_ASCII_DEFAULT = FONT_ASCII
_FONT_CJK_DEFAULT = FONT_CJK


def reset_fonts() -> None:
    """恢复默认字体（每次 layout 开头调用，避免上一张图的 spec.fonts 污染下一张）。"""
    global FONT_ASCII, FONT_CJK
    FONT_ASCII, FONT_CJK = _FONT_ASCII_DEFAULT, _FONT_CJK_DEFAULT

# 字号（pt）
SIZE_TITLE = 11.0      # 图标题
SIZE_CAPTION = 8.0     # 图注 / 图号
SIZE_NODE = 9.0        # 模块主名称
SIZE_NODE_SUB = 7.5    # 模块副名称（型号 / 说明）
SIZE_EDGE = 7.5        # 连线信号名
SIZE_NOTE = 7.5        # 注释 / 图例
SIZE_GROUP = 8.0       # 分组标题

# 线宽（pt）
LW_BOX = 0.75
LW_SIGNAL = 1.0
LW_BUS = 1.5
LW_GROUP = 0.75
LW_RULE = 0.5


# ---------------------------------------------------------------------------
# 调色板
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class Palette:
    name: str
    ink: str = "#1D1D1F"          # 主文字 / 主描边
    ink2: str = "#6E6E73"         # 次级文字
    line: str = "#1D1D1F"         # 连接线（数据线）
    line2: str = "#86868B"        # 次级连接线（控制 / 配置）
    paper: str = "#FFFFFF"
    # 可选：连线主色（个别风格整体用彩色连线，如 ST 的灰蓝线；缺省＝line）
    wire: str | None = None
    # 可选：分组底框填充（缺省用成员色的浅填充 + 55% 透明，苹果风）；
    #   "white" = 纯白底细框（ST/论文风：分组只是线框，不抢模块层级）
    group_fill: str | None = None
    # 语义色：fill 填充，stroke 描边，text 文字
    tones: dict = field(default_factory=dict)


def _tones(core, analog, power, clock, memory, io, logic, accent, sub, bus, ground, rf):
    def t(fill, stroke, text):
        return {"fill": fill, "stroke": stroke, "text": text}
    return {
        "core":   t(*core),      # 处理器 / FPGA / SoC / MCU
        "analog": t(*analog),    # 模拟前端 / 运放 / 数据转换器模拟侧
        "power":  t(*power),     # 电源 / 时钟供电 / 保护
        "clock":  t(*clock),     # 时钟 / 定时
        "memory": t(*memory),    # 存储器
        "io":     t(*io),        # 接口 / 连接器 / 外部端口
        "logic":  t(*logic),     # 逻辑 / 胶合 / 默认
        "accent": t(*accent),    # 强调（关键器件 / 主链路）
        "sub":    t(*sub),       # 次要 / 可选 / 外部
        "bus":    t(*bus),       # 总线
        "ground": t(*ground),    # 地 / 参考
        "rf":     t(*rf),        # 射频
    }


# 主调色板：冷色为主，暖色只给电源，绿色给模拟/射频，紫色给时钟
APPLE_FLAT = Palette(
    name="apple-flat",
    tones=_tones(
        core=("#E8F1FD", "#2F6FDE", "#0B2B5B"),
        analog=("#EAF7EF", "#2E9E5B", "#0E3B22"),
        power=("#FDF1E3", "#D9822B", "#4A2A06"),
        clock=("#E3F1F8", "#3E8CB5", "#123245"),
        memory=("#E7F6F8", "#1E9AA8", "#0B3A40"),
        io=("#F2F2F7", "#8E8E93", "#1D1D1F"),
        logic=("#FFFFFF", "#48484A", "#1D1D1F"),
        accent=("#FFF4E5", "#E08A00", "#3D2400"),
        sub=("#F7F7FA", "#C7C7CC", "#48484A"),
        bus=("#EEF3FA", "#5B7BA8", "#1D2B3D"),
        ground=("#F2F2F7", "#48484A", "#1D1D1F"),
        rf=("#EAF7EF", "#1F8A70", "#0B3B30"),
    ),
)

# 备选：纯黑白印刷风（Datasheet / 论文黑白稿）
MONO = Palette(
    name="mono",
    ink="#111111", ink2="#555555", line="#111111", line2="#555555",
    tones=_tones(
        core=("#FFFFFF", "#111111", "#111111"),
        analog=("#FFFFFF", "#111111", "#111111"),
        power=("#FFFFFF", "#111111", "#111111"),
        clock=("#FFFFFF", "#111111", "#111111"),
        memory=("#FFFFFF", "#111111", "#111111"),
        io=("#FFFFFF", "#111111", "#111111"),
        logic=("#FFFFFF", "#111111", "#111111"),
        accent=("#F2F2F2", "#111111", "#111111"),
        sub=("#FAFAFA", "#666666", "#333333"),
        bus=("#FFFFFF", "#111111", "#111111"),
        ground=("#FFFFFF", "#111111", "#111111"),
        rf=("#FFFFFF", "#111111", "#111111"),
    ),
)

# 备选：华为/通信蓝灰风（偏冷、稳重）
TELECOM = Palette(
    name="telecom",
    tones=_tones(
        core=("#DCE9F8", "#1F5FA8", "#0A2540"),
        analog=("#DFF0E6", "#2A8A57", "#0C3320"),
        power=("#FBEBDA", "#C7741E", "#4A2606"),
        clock=("#DCEBF2", "#3F7F9E", "#12303E"),
        memory=("#D9F0F2", "#1B8794", "#083238"),
        io=("#ECECF0", "#7A7A82", "#1A1A1A"),
        logic=("#FFFFFF", "#3C3C40", "#1A1A1A"),
        accent=("#FDEEDC", "#C7741E", "#3A1F05"),
        sub=("#F4F4F7", "#B8B8BF", "#3C3C40"),
        bus=("#E6EDF5", "#4A6B92", "#16263A"),
        ground=("#F4F4F7", "#3C3C40", "#1A1A1A"),
        rf=("#DFF0E6", "#1C7A62", "#0A3229"),
    ),
)

# 备选：ST datasheet 风（灰底功能块 + 淡紫总线条 + 暖黄存储器 + 灰蓝连线）
# 参考 ST 芯片框图（如 STM32 系列 block diagram）：CPU/内核用中灰绿、存储器暖黄、
# 总线矩阵淡紫横条、外设浅灰、连线灰蓝细线、小标签蓝底白字；整体低饱和、靠"层级灰度"分层。
ST_FRAMEWORK = Palette(
    name="st-framework",
    ink="#1B1F24", ink2="#4E555C", line="#5A6A74", line2="#8B969E", wire="#6C8494",
    group_fill="white",
    tones=_tones(
        core=("#D6E3F0", "#5B7FA6", "#142132"),      # 处理器/内核：浅蓝灰
        analog=("#D5EEDC", "#4F9A72", "#12301F"),    # 模拟：浅绿
        power=("#FBE7D0", "#C98A3C", "#3A2408"),     # 电源：浅杏
        clock=("#DCEBF2", "#4A8CA6", "#16323D"),     # 时钟：浅青蓝（原浅紫，用户要求少用紫）
        memory=("#FCEFB4", "#B99A3A", "#3A2E08"),    # 存储：亮暖黄
        io=("#E3E8EC", "#7E8A93", "#1B2126"),        # 外设/接口：浅灰
        logic=("#EEF2F5", "#8A959D", "#1B2126"),     # 逻辑：更浅灰
        accent=("#F9D98C", "#B9862A", "#3A2A08"),    # 强调：亮黄
        sub=("#F4F6F8", "#B9C2C8", "#4A5258"),       # 次要：近白
        bus=("#D9E2E8", "#6E8494", "#1D2933"),       # 总线矩阵：灰蓝（原淡紫）
        ground=("#E9EDF0", "#7D868D", "#1B2126"),
        rf=("#CDE8E0", "#4F8C82", "#12302B"),        # 射频：浅青绿
    ),
)

PALETTES = {"apple-flat": APPLE_FLAT, "mono": MONO, "telecom": TELECOM,
            "st-framework": ST_FRAMEWORK}


def get_palette(name: str | None) -> Palette:
    if not name:
        return APPLE_FLAT
    return PALETTES.get(name, APPLE_FLAT)


def resolve_tone(palette: Palette, kind: str | None, fill=None, stroke=None, text=None) -> dict:
    """按语义色名取色，并允许逐形状覆盖。"""
    base = palette.tones.get(kind or "logic", palette.tones["logic"])
    return {
        "fill": fill or base["fill"],
        "stroke": stroke or base["stroke"],
        "text": text or base["text"],
    }


# 连接线语义色：数据=墨色，控制=次级灰，时钟=紫，电源=橙，总线=蓝灰，模拟=绿
def edge_color(palette: Palette, kind: str | None) -> str:
    k = (kind or "data").lower()
    if k == "control":
        return palette.line2
    if k == "clock":
        return palette.tones["clock"]["stroke"]
    if k == "power":
        return palette.tones["power"]["stroke"]
    if k == "bus":
        return palette.tones["bus"]["stroke"]
    if k == "analog":
        return palette.tones["analog"]["stroke"]
    return palette.wire or palette.line
