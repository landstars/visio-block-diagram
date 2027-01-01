# visio-block-diagram —— 工程框图绘制（Visio）

把整机 / 设备（板卡）/ 电路模块的连接关系，按大厂 datasheet 与工程制图规范画成
**Visio 原生 `.vsdx`**（每个模块独立可编辑），也可同步输出 `.svg` / `.pdf` / `.png`。

## 安装（作为 Agent Skill）

把本仓库整体作为 skill 目录放到宿主的 skills 目录即可，例如：

```bash
# 克隆到宿主的 skills 目录（名称用 visio-block-diagram）
git clone https://github.com/landstars/visio-block-diagram.git <宿主 skills 目录>/visio-block-diagram
#   WorkBuddy:     ~/.workbuddy/skills/visio-block-diagram
#   Claude Code:   ~/.claude/skills/visio-block-diagram
#   Codex / 其他:  对应的 skills 目录
```

目录结构即 `SKILL.md` + `scripts/` + `references/` + `examples/` + `templates/`，无需额外安装步骤。

## 快速开始

```bash
python scripts/blockdiagram.py --check

# 推荐流程：先写 MD 草稿（结构层）→ 草稿体检 → 渲染
python scripts/complexity.py examples/capture_card.json                  # 复杂度评估（低/中/高）
python scripts/draft_check.py examples/drafts/capture_card.md              # D1–D9 结构体检
python scripts/draft_check.py examples/drafts/capture_card.md --render out/capture_card --preview --svg

# 或者直接用 spec JSON
python scripts/blockdiagram.py examples/soc_board.json --out out/soc_board --preview --svg
python scripts/blockdiagram.py examples/soc_board.json --out out/soc_board --doc 报告.docx --preview --insert 报告.docx --embed png
python scripts/check_vsdx.py out/soc_board.vsdx
```

依赖：Python 3.10+（纯标准库即可出 `.vsdx`/`.svg`）。`--preview` 额外需要本机 Visio + `pywin32`
（未安装/未激活时自动跳过，不影响 `.vsdx`）。

## 目录

```
SKILL.md                    技能说明（触发条件、流程、硬规则、体检表）
references/complexity-workflow.md  复杂度评估与低/中/高三档标准流程
references/draft-format.md  MD 草稿格式（方框/连线/分组/包含关系 + D1–D9 草稿体检）
references/spec-schema.md   spec JSON 全字段
references/style-guide.md   配图风格调研结论（ADI/TI/Xilinx/ST/华为 + 工程制图惯例）
references/style-samples-40.md  40 张样本蒸馏（低13/中14/高13，TI/ADI/NVIDIA/Advantech/华为等）：布局·走线·风格·配色结论
references/design-patterns.md  整机/板卡/模块三类框图设计范式
gallery/                    35 套示例成品图册（png/svg/pdf/vsdx，已脱敏；README 含清单与复杂度实测）
examples/                   可直接运行的示例（35 个：整机/板卡/模块三级 + 电源树/时钟树/信号链 + SoM/载板两级 + 高复杂度综合图）
examples/drafts/            MD 草稿示例（capture_card.md 覆盖容器分区/宽箭头/包含关系/端口备注）
templates/                  与 examples 同构的空白模板（9 个基础图型）
scripts/complexity.py       复杂度评估（低/中/高 → 对应标准流程与令牌档位）
scripts/draft_check.py      MD 草稿检查器（元素/连线/包含关系统计 + 结构体检 + 导出 spec / 渲染）
scripts/blockdiagram.py     命令行入口（--doc 读 Word 页面字体 / --embed png|ole 插入 / --insert）
scripts/docx_profile.py     读 Word 文档的页面尺寸、横竖版与中英文字体
scripts/docx_insert.py      把图插入 Word（png 300dpi 位图 / ole 嵌入 .vsdx）
scripts/check_vsdx.py       .vsdx 结构自检
scripts/vbdlib/             引擎（style/text/geom/model/layout/route/vsdx/svg/preview/lint/render）
```

## 三条硬约束的实现位置

| 约束 | 实现 |
|---|---|
| 连线横平竖直、不交叉、少折、不绕远 | `vbdlib/route.py`：候选路径 + 代价评分 + 端口方向合法性过滤 + 贴边/小折/交叉/重叠惩罚 |
| 同边多端口等间距、关于边框中心对称 | `vbdlib/route.py::assign_ports`；`vbdlib/lint.py` E8/E9 复核 |
| 宋体 + Times New Roman（可用 spec.fonts 覆盖）、文字居中 | `vbdlib/style.py`（每次 layout 复位）；`vbdlib/vsdx.py`（Font/AsianFont、HorzAlign=1、VerticalAlign=1） |
| 扁平化配色 | `vbdlib/style.py`：白底 + 浅填充 + 中饱和描边，无渐变无阴影 |
| 每条连线一次成型（单一多段线） | `vbdlib/vsdx.py::polyline`（单 Shape，MoveTo/LineTo 多行） |
| 供电模块在原理框图中作为孤立对象（不画供电线） | 写 spec 时不画「power 节点 → 非 power 节点」的 `kind:power` 边；电源分配由电源树框图表达 |
| 核心处理器枢纽放大、同缝并行线分车道 | `vbdlib/layout.py`（core 度≥4 保底 0.95×1.35in、列缝按并行线数加宽）、`vbdlib/route.py`（多车道 + `canon_x`/`vcanon_y` 车道指派） |
| 可从模块（分组）边框引出连线 | 边写 `exit_on:"group"` / `enter_on:"group"`（配 `exit_at:"align"` 对齐对端端口）；`style.col_gap` 给隔离带留缝宽 |

## 示例图册

`gallery/` 放 35 套渲染成品（每套 png/svg/pdf/vsdx 四件），清单与复杂度实测见 `gallery/README.md`；
先看总览：`gallery/00_contact35.png`。示例均为通用工程场景，已脱敏。

## 版本

- `1.5.1`（2027-01-01）：`som_carrier` 从 ELK 回退 classic（恢复 v1.4.2 端口设置）——ELK 首版在图上出现
  两处退化：① `PCIe/SDIO→M.2 Key E` 线在 SoC 右侧出钩；② `UART/I2C/SPI→40-pin` 改从 SoM 边框底部
  穿出，箭头与标签挤压。ELK 保留为实验后端（`--engine elk` / `"engine":"elk"`），逐图验证后再转正。
  回退后实测：8.74×6.36in、A4 主字 8.6pt、0 error/0 warn/0 交叉、全部连线 ≤2 折。
- `1.5.0`（2026-12-31）：**新增 ELK（Eclipse Layout Kernel）布局后端**——调研 Graphviz/dagre/yFiles/OGDF/elkjs 后
  选型 elkjs（分层+正交+端口约束+层级嵌套，JS 可嵌入）：spec 写 `"engine": "elk"`（或 `--engine elk`）启用，
  需要 Node ≥16 + `npm i elkjs`，不可用自动回退 classic。分工：模块内部（固定模块，分组标 `"data": {"fixed": true}`）
  由 Python 预排竖向堆叠 + 端口等距对称 + 0 折直连，模块间对齐/层距/正交通道/端口排序交给 ELK；
`som_carrier` 曾试迁移后回退（见 1.5.1），其余 34 例仍走 classic，可逐图迁移。
  其余 34 例仍走 classic，可逐图迁移。
- `1.4.2`（2026-12-31）：`som_carrier` 按标注二次重排——左列外部接口按信号归类自上而下排 `DC → USB Type-C → RJ45 → 摄像头 FPC → 40-pin 扩展排针`，
  USB 路移到 RJ45 上方后不再与网口线并行抢道，PHY 与 SoC 同行 `RGMII` 成为 0 折直线；摄像头 FPC 与 40-pin 均落到左侧；
  LPDDR4X 与 SoC 的竖向间隙加宽（新令牌 `style.vert_gap_pad: 0.26` → 0.52in），`I2C/复位` 与 `LPDDR4X` 标签和箭头不再挤在一起；
  40-pin 改由 SoC 底部右侧出线、2 折直落左下（原 4 折阶梯取消）；整页 8.74×6.36in，A4 主字 8.6pt，0 error/0 warn/0 交叉。
- `1.4.1`（2026-12-31）：按标注反馈重修 4 张示例并修引擎文字度量——
  ① 文字宽度加 1.05 保险系数 + 补登记 `→ – × · ±` 等符号字宽（修「电调输出 1–2」「VRM 12 V → Vcore/Vccin」在 Visio 里折行溢出），E6 口径同步；
  ② 新增 `style.lane_smart`（同 row 直连线不占竖向车道，默认关，避免扰动既有示例）；
  ③ 重排 `som_carrier`（I2C/复位 改走 SoM 内部竖直通道 0 折、40-pin 移到 SoM 正下方、整页 8.88×6.54in，8.8pt）、
  `usb_dock`（PD 移到上行口正下方、纵向 10 行压到 6 行：9.83×5.63in，字号 7.3→7.9pt）、
  `server_motherboard`（同通道只标一次「DDR5 通道 A/B」、修 DDR5 B2 绕行，8.1pt）、
  `flight_controller`（控制核心分组只圈 MCU+IO、状态显示屏移出、去重复协议标注，10.46×7.40in / 8.2pt）；
  4 张全部 0 error / 0 warn / 0 交叉 / 0 重叠。
- `1.4.0`（2026-12-31）：样本蒸馏扩到 **40 张**（新增 NVIDIA Jetson ×4、华为硬件工程师手册 ×3、Advantech
  服务器/工控主板 ×3；低13/中14/高13），`references/style-samples-40.md` 更新四维结论（两级模块框 SoM/载板、
  整机配色上限 26%、电源树按电压域着色、块内引脚清单、教科书/整机手册/系列图三种气质）；
  按蒸馏结论新建 5 张示例（低 `usb_pd_sink` 8.4、中 `usb_dock` 21.5 / `som_carrier` 22.9、
  高 `flight_controller` 32.9 / `server_motherboard` 34.8，均 0 error/0 warn/0 交叉，A4 主字 7.3–8.5pt），
  示例与图册扩到 35 套；SKILL 分档改为 低16 / 中12 / 高7。
- `1.3.0`（2026-12-31）：`gallery/` 30 套成品入库（脱敏）；新增
  `references/style-samples-30.md`——本地资料库取 30 张样本（低/中/高 1:1:1），蒸馏布局/走线/风格/配色，（v1.4.0 已扩为 `style-samples-40.md`）
  并给出与引擎的映射与下一版候选（原理符号、引脚墙、重复通道缩写、hw-mono/intel-blue 调色板、配色 lint）；
  SKILL 示例分档改为 `complexity.py` 实测口径（低 15 / 中 10 / 高 5）。
- `1.2.0`（2026-12-31）：多车道并行布线 + 车道指派（`canon_x`/`vcanon_y`）、列缝按并行线数加宽、
  核心处理器枢纽保底放大、微调三重边界约束、分组标题带/标签带几何修复、标签网格兜底、
  供电模块孤立（不画供电线）、`exit_on/enter_on:"group"` 从分组边框出线、`col_gap` 隔离带、
  分组标题避让正对竖线；示例扩到 30 个（`out/` 可随时重渲染，不入库）。

## 已知限制

- 引擎保证"不重叠、不交叉、端口对称"，但**自动分层不保证符合你的叙事顺序**；复杂图请显式给 `col/row`。
- 文字宽度用经验表估算（不是真实字体度量），极长型号串可能略宽/略窄，必要时显式给 `w`。
- 斜线不走（工程框图惯例为正交）；`direction:"TB"` 支持但示例以 `LR` 为主。
