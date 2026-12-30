---
name: visio-block-diagram
description: "工程框图绘制：把整机/设备、板卡、电路模块的连接关系画成 Visio .vsdx 原生框图。适用于整机系统原理框图、设备内模块连接图、板卡内电路模块连接图、电源树、时钟树、信号链框图。当用户说「画一张系统框图」「画板卡原理框图」「画整机框图」「画模块连接关系图」「用 Visio 画框图」「出 .vsdx 框图」「画电源树/时钟树」时触发。输出扁平化、宋体+Times New Roman、连线横平竖直不交叉的工程图风格（参考 ADI/TI/Xilinx/ST/华为 datasheet 与 IEEE/IEC 工程制图惯例）。支持先写 MD 草稿做元素/连线/包含关系统计与布线评估再转 Visio。不用于流程图、时序图、网络拓扑、思维导图。"
version: 1.1.0
display_name: 工程框图绘制（Visio）
display_name_en: Engineering Block Diagram (Visio)
license: MIT
triggers: [画系统框图, 画板卡原理框图, 画整机框图, 画模块连接关系图, 用Visio画框图, 出.vsdx框图, 画电源树, 画时钟树, 工程框图, 框图草稿, MD草稿]
---

# 工程框图绘制（Visio）

把「整机 → 设备 → 板卡 → 电路模块」的连接关系，按大厂 datasheet / 工程制图规范画成
**Visio 原生 .vsdx**。核心不是"能画框"，而是**框排得整齐、线走得干净、字放得进去**。

## 一、先判环境

```bash
python scripts/blockdiagram.py --check
```

- `.vsdx` 由**纯 Python 直接写 OOXML**，不依赖 Visio 激活（本机 Visio 未激活也能出可编辑文件）。
- `--preview` 才需要本机 Visio（COM）导出 PDF/PNG；不可用时静默降级，不影响 .vsdx。
- `--svg` 额外输出同几何 SVG，便于网页预览。

## 二、标准流程

1. **定层级**：问清这是哪一级——整机系统 / 设备（板卡）/ 电路模块。三级的节点粒度不同：
   - 整机级：射频前端、基带处理、电源、时钟、接口、结构（天线/机箱）；
   - 板卡级：连接器、保护、AFE、主控 FPGA/SoC、存储、接口芯片、电源轨；
   - 模块级：运放/ADC/DAC/时钟/接口等器件级功能块与信号名。
2. **先判「是给现成 Word 文档配图，还是单独绘图」——决定要不要问页面与字体**：

   | 场景 | 怎么做 | 要不要问 |
   |---|---|---|
   | **A. 图要插进某份 Word 文档**（用户给了 .docx，或说"给这份文档画一张图"） | **不问**。运行 `python scripts/docx_profile.py 他的文档.docx` 读它的页面尺寸/横竖版与中英文字体；或直接 `--doc 他的文档.docx` 一步读完，落到 `target_page` 与 `fonts` | 不问页面、不问字体 |
   | **B. 单独绘图**（没有目标文档） | 问用户 3 件事：要插入的页面是**横版还是竖版**、多大（默认 A4 横向 297×210mm）、中文字体（默认宋体 SimSun）、西文字体（默认 Times New Roman） | 必须问 |

   判断口径：**只要用户的目标是"让图出现在 Word 文档里"，就走 A，不打扰用户问版面字体**；
   只有无目标文档、或文档读不到（`.wps`/`.et`/加密）时才退到 B 并声明用了默认值。
   页面/字体分别落到 spec 的 `target_page` 与 `fonts`，也可命令行 `--page` / `--font-cjk` / `--font-ascii`。

   **A 场景还要再问 1 个问题：图是「以 PNG 图片插入」还是「以 OLE 对象嵌入」Word？**
   问的时候把下面这张表的意思用一两句说清，让用户选：

   | 方式 | 是什么 | 优点 | 代价 |
   |---|---|---|---|
   | **PNG 图片**（默认） | 把图导出成 300dpi 位图贴进 Word | 文件小、打开快、任何电脑/任何字体都显示一致、打印清晰 | 不能在 Word 里改图；要改得改 spec 重出图再替换 |
   | **OLE 嵌入** | 把 `.vsdx` 原文件嵌进 Word 文档 | 双击可在 Word 里用 Visio 直接编辑（拖框改字） | 文件更大、打开慢一点；打开图那台电脑要有 Visio，字体也可能被本机替换 |

   一句话版：「**PNG 是拍张照片贴进去**——稳、快、到处都长一样，但改不了；
   **OLE 是把 Visio 源文件塞进去**——双击能改，但文件大、换台没 Visio 的电脑只能看。」
3. **先写 MD 草稿（结构层，零几何成本）——结构问题在这里清零**：
   在 `examples/drafts/<名>.md` 写三张表（**方框 / 连线 / 分组**）+ 注释。草稿只写"有哪些框、
   谁连谁、谁包含谁"，不写坐标样式。用 `draft_check.py` 检查（**元素统计 + 连接线统计 + 布局线索 + 包含关系**）：

   ```bash
   python scripts/draft_check.py examples/drafts/capture_card.md            # 草稿体检
   python scripts/draft_check.py examples/drafts/capture_card.md --json out/x.json  # 草稿 → spec
   python scripts/draft_check.py examples/drafts/capture_card.md --render out/x --preview  # 一步渲染
   ```

   草稿字段速查（完整见 `references/draft-format.md`）：
   - **方框**：`| id | 名称 | 类型 | 分组 | 列 | 行 | 备注 |`；`类型`可带形态后缀 `rf:stadium`、
     `core:container`（备注写 `分区: A（60）| B（40）`）；宽箭头写 `logic:block_arrow`，备注 `连接: g_card<->g_srv`。
   - **连线**：`| from | to | 方向 | 标签 | 类型 | 备注 |`；方向 `->` / `<->` / `--`；
     备注 `主线`、`出:right`、`入:left`、`对齐`、`上`/`下`（标签方位）、`进:part0:0.97`（容器分区内定位）。
   - **分组**：`| id | 标题 | 类型 | 虚线 | 父分组 | 包含 | 备注 |`；`父分组` + `包含` 共同表达**包含与被包含关系**
     （`包含: 全部` 表示最外层大框；成员用逗号列 id）。**这一项必须在草稿阶段确认清楚**——
     谁在谁里面决定布局分组包围盒，画完再改代价最大。
   - **草稿体检 D1–D11**：孤立方框(D1)、悬空连线(D2)、标签无方向(D3)、方向矛盾(D4)、
     **包含关系错误(D5：交叉包含/父分组不存在/自包含/成员不存在)**、空分组(D6)、
     同列同行冲突(D7)、跨列跳级(D8)、A4 可读性粗估(D9)、
     **布线预估(D10 潜在交叉 / D11 绕远)**——草稿阶段先给方向，渲染后再看 lint。
   - 草稿阶段**只清零 error（D2/D5/D9）与需确认的 warn（D4）**；info 项（孤立方框、跨级连线）
     是提醒你确认"是不是故意的"，不是错。

4. **转为 spec 并渲染**：草稿通过后既可用 `--render` 一步出图，也可 `--json` 导出 spec 再按需补
   `style` 令牌（紧凑参数）与显式端口。按 `references/spec-schema.md` 写 JSON（或直接 Python dict）：
   - 节点给 `id/text/sub/kind/group/col/row`；连线给 `from/to/label/kind`。
   - `col` 不写则按拓扑最长路径自动分层；`row` 不写则按重心法自动排序。
   - 跨组连线、竖直接入建议显式写 `exit`/`enter`（`left|right|top|bottom`）。
5. **渲染**：
   ```bash
   # 给现成 Word 文档配图（自动读页面+字体，不问用户）
   python scripts/blockdiagram.py spec.json --out out/xxx --doc 报告.docx --preview --svg
   # 单独绘图（默认 A4 横向 + 宋体/Times New Roman，可显式指定）
   python scripts/blockdiagram.py spec.json --out out/xxx --page A4L --font-cjk SimSun --font-ascii "Times New Roman" --preview --svg
   ```
6. **看体检报告**（脚本末尾自动打印）：`errors` 必须为 0；`crossings` 尽量为 0；
   `bends` 以 0~2 折为主。按报告调 `col/row/exit/enter` 或分组，不要靠手拖。
7. **交付**：`.vsdx`（主交付）+ `.pdf/.png`（预览）。每个模块都是独立 Shape，可在 Visio 里
   直接拖动、改字、改色。若用户要直接插进 Word：
   ```bash
   # PNG 方式（默认）：300dpi 位图按版心宽度贴到文末
   python scripts/blockdiagram.py spec.json --out out/x --doc 报告.docx --preview --insert 报告.docx --embed png
   # OLE 方式：把 .vsdx 作为 Visio 对象嵌进文档（双击可编辑）
   python scripts/blockdiagram.py spec.json --out out/x --doc 报告.docx --preview --insert 报告.docx --embed ole
   ```
   终端会同时打印「插入可读性」一行：按目标页版心等比缩放后，
   主字号 / 标注 / 分组各自是多少 pt。低于 6.5pt 会给出告警——先减小行/列间距（3.2 的紧凑令牌）、
   删减模块或拆图，**不要**改页边距硬塞。

## 三、硬规则（对应需求 1–8，全部由引擎强制）

| 需求 | 引擎怎么做 |
|---|---|
| 1 三类框图 | 节点/分组/连线模型通用；整机、板卡、模块级只是粒度不同，见 `references/design-patterns.md` |
| 2 布局从左到右、从上到下、从小到大 | 列 = 阶段（左→右），行 = 通道（上→下）；列宽由列内最宽节点决定；同列冲突自动顺排；未指定时拓扑分层 + 重心法降交叉 |
| 3 扁平化配色 | `apple-flat` 调色板：白底 + 低饱和浅填充 + 中饱和描边，无渐变无立体；语义色区分 处理器/模拟/射频/电源/时钟/存储/接口 |
| 3 连线横平竖直、不交叉、不绕远、一次成型 | 候选路径：0 折直线 → L 形 → Z 形 → 绕行；代价 = 长度 + 拐点惩罚 + 交叉惩罚 + 共线重叠惩罚 + 逆主方向惩罚 + 穿框硬罚；**每条边一个 Polyline 形状**（不是多条线拼接） |
| 4 方向与信号名 | 每条边有 `arrow`（end/both/none）与 `label`；标签是**纯文字（无边框无底色）**，自动选不压框、不叠字、不压连线/箭头/折点的位置 |
| 5 从边框中心出线、等间距、对称 | 端口分配：单端口居中于边；多端口按对端中心排序、**等间距、关于边框中心对称**（体检 E8/E9 复核） |
| 6 文字左右居中、垂直居中 | 所有节点 `HorzAlign=1` + `VerticalAlign=1`，四边 margin 对称 |
| 7 宋体 + Times New Roman | `Font=Times New Roman`（西文/数字）、`AsianFont=SimSun`（中文） |
| 8 更漂亮 | 见下节 |

### 3.1 新增硬约束（2026-12-30 修订）

| 约束 | 引擎实现 |
|---|---|
| 默认不画整板外框 | **不生成**整板/整机大矩形外框（分组框就是最外层）；需要时显式写 `"frame": {"title":"板卡名"}` 仍可用（最底层、1.0pt 墨色描边） |
| 能拉直就拉直 | 端口差 ≤0.20in 时在最终坐标上微移节点（只动单端口侧、不重叠、不出页面），使该连线成为 0 折直线 |
| 横向折线中心对称 | Z 形（3 段）中间段强制落在两端口正中（代价项 `|mid-(a+b)/2|`），左右两段等长 |
| 分组框不交叠、组内不空 | 相邻两行之间**只在水平方向压到分组时才让位**：上行分组底边占 `group_pad`、下行分组顶边占 `group_pad + group_title_h`，两侧都有再加 0.10in 净空；同一分组内部行距就是普通 `gap_y` |
| 整体紧凑 | 默认 `gap_x 0.50 / gap_y 0.26 / group_pad 0.14 / margin_x 0.40`；组内列间距只在分组边界加组边距 |
| 连线标签无边框 | 标签是纯文字（无白底框、无描边）；只贴水平段上方，避开框体/连线/箭头/折点 |
| 横向折线不贴箭头 | `STUB = 0.26in`；首末直段 <0.26in 重罚（`SHORT_STUB_COST=3.2`）；箭头三角实测约 0.17in，保证箭头前有可见直杆 |
| 分组标题不被压 | 分组标题最后绘制（最上层），不带白底衬 |
| 图例/注释放左下角 | 注释贴页面底部、图例在其上方，**二者左下角、左对齐**、不重叠；`margin_bottom` 按 `0.20 + note + 0.06 + legend + 净空` 联动 |
| 图例更小 | 图例字号 6.5pt、色块 0.15×0.085in、行高 0.135in（原 7.5pt / 0.24×0.13in / 0.19in），4 列紧凑排布 |
| 等长等高 | 同列模块自动统一为列内最大宽×高（`style.uniform_size: "col"`，可改 `"all"` / `"group"` / 关闭）；虚线/可选模块保持原尺寸 |
| 图内不带图题/图注 | 图要插入 Word 等文档：`title` / `caption` **默认不绘制**（文档负责"图 N 图名"），仅 `notes`（图内注释）与 `legend`（图例）保留；需要独立成图时用 `show:{title:true,caption:true}` 或 `--show title,caption` |
| 插入页面可读性 | spec 加 `"target_page":"A4L"`（或 `"A4P"`/`"A3L"`/`{"width":..,"height":..}`）：**不改图的实际尺寸**，只按该页版心算等比缩放后的有效字号；`<6.5pt` 告警。`page` 仍是 `"auto"` 自适应尺寸 |
| Word 文档傻瓜化 | `--doc 他的文档.docx`：自动读该文档的页面（A4L/A4P/自定义）与中英文字体（含中文名归一：宋体→SimSun）；`scripts/docx_profile.py` 可单独跑 |
| 插 Word 两种方式 | `--embed png`（300dpi 位图贴文末，默认；`scripts/docx_insert.py` 用 python-docx）/ `--embed ole`（Word COM 把 .vsdx 作为 `Visio.Drawing.15` 对象嵌入，带缩略图、双击可编辑）；配 `--insert 报告.docx` 一步插到位 |

### 3.2 插入 A4 的可读性：紧凑令牌档位

页面是"横版"（A4L，297×210mm）还是"竖版"（A4P，210×297mm）直接决定图的放置方向：
横向框图（左→右流程）默认用横版；竖版只有纵向/树形图才合适。若按 A4L 评估后主字号仍偏小
（节点多、分组多），先压间距令牌，再考虑拆图：

| 档位 | `gap_x` | `gap_y` | `group_pad` | `group_title_h` | `pad_x` | `pad_y` |
|---|---|---|---|---|---|---|
| 默认 | 0.50 | 0.26 | 0.14 | 0.22 | 0.24 | 0.12 |
| 紧凑 | 0.44 | 0.20 | 0.11 | 0.19 | 0.18 | 0.09 |
| 极紧（节点很多时） | 0.40 | 0.18 | 0.10 | 0.18 | 0.16 | 0.08 |

判断口径：按 A4 版心（页边距各 1.5cm）等比缩小后，**目标 模块名 ≥7pt、标注 ≥6pt**；
`<6.5pt`（主字）/`<6.0pt`（标注）是**硬下限**，脚本会直接告警。
低于硬下限不是"字号小一点"的问题，是这页放不下这么多模块——应拆成两张图，或先用上一行紧凑令牌。

## 四、怎么画得更漂亮（第 8 条的实现）

1. **留白**：页面自动定尺，左右页边 `margin_x 0.40`、顶部 0.34（无图题时）、底部按左下角图例+注释联动；
   分组框比成员框外扩 `group_pad 0.14`，组标题带 `group_title_h 0.22`。
2. **对齐**：同通道节点中心线严格水平对齐（共享 row 中心线）；同列节点在本列内水平居中；
   跨组行之间自动加宽间距，分组框不打架、标题不被压。
3. **字级**（标称值，随图整体缩放 0.88–1.25 倍）：模块名 9pt / 副名 7.5pt 灰 / 连线名 7.5pt 灰 /
   分组标题 8pt 粗 / 图例 6.5pt / 图题 11pt / 图注 8pt。模块名与副名用两级字号与灰度区分层级。
4. **配色克制**：最多 5 种语义色同时出现；分组底色用同色系 45% 透明浅色，不抢模块框。
5. **线有语义**：数据=墨色（总线加粗 1.5pt），控制/状态=次级灰，时钟=紫，电源=橙，模拟=绿；
   粗线走主链路，细线走控制，读图顺序自然浮现。
6. **标签**：纯文字（**无白底、无边框**）、居中；优先放在水平段上方，自动避开框体/连线/箭头/折点/分组框线。
7. **比例**：自动页按 16:10 目标宽高比做整体缩放（0.88–1.25 倍），避免出现又长又扁的"面条图"。
8. **图例/注释/图题**：`legend:true` 生成语义色图例（6.5pt 小色块、4 列、**页面左下角**）；
   `notes` 左下角小字、与图例左对齐；`title` / `caption` **默认不画**（文档负责"图 N 图名"），
   需要独立成图时用 `show:{title:true,caption:true}` 打开。

## 五、spec 速查

```json
{
  "title": "板卡原理框图", "caption": "图 1  板卡原理框图",
  "page": "auto", "target_page": "A4L", "palette": "apple-flat", "direction": "LR", "legend": true,
  "fonts": {"cjk": "SimSun", "ascii": "Times New Roman"},
  "groups": [{"id": "g_core", "title": "处理核心", "kind": "core"}],
  "nodes": [
    {"id": "fpga", "text": "主控 FPGA", "sub": "XC7K325T", "kind": "core",
     "group": "g_core", "col": 3, "row": 1.2, "w": 1.8, "h": 0.82}
  ],
  "edges": [
    {"from": "afe", "to": "fpga", "label": "LVDS ×8", "kind": "data", "bus": true}
  ]
}
```

完整字段（含 `shape`、`dashed`、`exit/enter`、`style`、`notes`）见 `references/spec-schema.md`。
可直接复制的图型模板在 `examples/`（9 个，覆盖 4 类板卡 + 4 类整机/树形 + 1 个综合系统图）：

| 文件 | 类型 | 看点 |
|---|---|---|
| `soc_board.json` | 数据采集处理板卡 | 整板大边框 + 3 分组 + 电源/时钟竖直接入 |
| `system_block.json` | 通信终端整机 | 射频/基带/供电三域 + 整机边框 |
| `power_tree.json` | 电源树 | 1→4 分支等间距出线 |
| `signal_chain.json` | AFE 信号链（模块级） | 标签无边框、反馈回路、基准/时钟下接 |
| `camera_board.json` | 工业相机主板 | MIPI/DDR3 高速总线 + 触发隔离 + 对外接口分组 |
| `servo_drive.json` | 伺服驱动器整机 | 整流—母线—逆变功率链 + 控制单元分组 + 多路反馈 |
| `bms_board.json` | BMS 电池管理板 | 电芯采样/均衡模拟域 + SPI 隔离 + CAN |
| `clock_tree.json` | FPGA 时钟树 | 1→4 时钟分配 + 可选备份晶振（虚线） |
| `capture_card.json` | 采集回放卡 + 服务器（综合） | `container` 双分区、`block_arrow` 竖向宽连接线、分组等宽、`exit_at/enter_at` 对齐、`label_side` 方位 |

MD 草稿示例在 `examples/drafts/`（`capture_card.md` 覆盖全部草稿语法：容器分区、宽箭头、包含关系、端口备注），可直接当草稿模板复制。

## 五之二、示例实测（插入 A4 横版，页边距 1.5cm）

| 示例 | 缩放 | 主字号 | 标注 | 分组 |
|---|---|---|---|---|
| system_block | 0.933 | 7.4pt | 6.2pt | 6.6pt |
| soc_board | 0.945 | 7.5pt | 6.2pt | 6.7pt |
| signal_chain | 0.956 | 7.6pt | 6.3pt | 6.7pt |
| servo_drive | 1.000 | 7.9pt | 6.6pt | 7.0pt |
| camera_board / bms_board / clock_tree / power_tree | 1.000 | 7.9pt | 6.6pt | 7.0pt |

同一个图插入 A4 **竖版** 会掉到 4.9~7.3pt（多数不可读）——所以「横版/竖版」必须在画之前问清。

## 六、体检报告怎么读

| 代码 | 含义 | 处置 |
|---|---|---|
| E1 | 连线交叉 | 调 `row` 让相关节点错层，或给边指定 `exit/enter` 走外侧通道 |
| E2 | 连线共线重叠 | 同上；引擎已自动加宽间隙通道并惩罚重叠 |
| E3 | 连线穿过方框 | 必然有 `exit/enter` 配错，改端口方向 |
| E4 | 拐点 > 2（info） | 可接受；若想压到 ≤2 折，调整节点相对位置 |
| E5 | 方框重叠 | 不会出现（布局阶段已顺排）；出现即引擎 bug |
| E6 | 文字溢出 | 增大 `w/h`，或缩短 `text/sub`，或减小 `size` |
| E7 | 标签压框/重叠 | 缩短标签，或调 `row` 留出水平段 |
| E8/E9 | 端口不等距/不居中 | 不会出现（端口分配已强制）；出现即引擎 bug |
| E10 | 越界 | 改 `page:"auto"` 或放大页面 |

## 七、边界与禁忌

- **只画工程框图**：流程图、时序图、状态机、网络拓扑、思维导图请用别的技能。
- 不给 `col/row` 也能出图，但**复杂图（>12 个节点）强烈建议显式给 `col/row`**，自动分层只保证不重叠，
  不保证符合你的"信号流叙事"。
- 不要手工改 `.vsdx` 的 XML；要改就改 spec 重渲染，保证可复现。
- 文字里不要用生僻 Unicode 上下标（Visio 可能显示空框）；用 `CO2`、`×`、`±` 等常见字符。
- 参考风格结论（ADI/TI/Xilinx/ST/华为/研华 + IEEE/IEC/JEDEC 制图惯例）见 `references/style-guide.md`，
  落地时以本文件第三节的硬规则为准。
