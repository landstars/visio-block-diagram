---
name: visio-block-diagram
description: "工程框图绘制：把整机/设备、板卡、电路模块的连接关系画成 Visio .vsdx 原生框图。适用于整机系统原理框图、设备内模块连接图、板卡内电路模块连接图、电源树、时钟树、信号链框图。当用户说「画一张系统框图」「画板卡原理框图」「画整机框图」「画模块连接关系图」「用 Visio 画框图」「出 .vsdx 框图」「画电源树/时钟树」时触发。输出扁平化、宋体+Times New Roman、连线横平竖直不交叉的工程图风格（参考 ADI/TI/Xilinx/ST/华为 datasheet 与 IEEE/IEC 工程制图惯例）。支持先写 MD 草稿做元素/连线/包含关系统计与布线评估再转 Visio。不用于流程图、时序图、网络拓扑、思维导图。"
version: 1.5.1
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
- **布局引擎二选一**（v1.5.0 起）：`classic`（默认，自研网格+车道路由，零依赖）与
  `elk`（Eclipse Layout Kernel 分层+正交布线，需 Node ≥16 且在 skill 根目录 `npm i elkjs`）。
  spec 写 `"engine": "elk"` 或命令行 `--engine elk` 启用；ELK 负责跨分组对齐、层距、
  正交通道与端口排序，"固定模块"（分组标 `"data": {"fixed": true}`，如 SoM）由 Python
  预排内部堆叠后作为一个带边框端口的大节点参与全局布局——模块内 0 折直连、
  模块间交给 ELK，两全。ELK 不可用时自动回退 classic。
  **注意（v1.5.1）**：ELK 首版在 `som_carrier` 上实测出现两处退化（M.2 Key E 线出钩、
  40-pin 从 SoM 边框穿出且箭头压标签），该图已回退 classic；ELK 目前定位为**实验后端**，
  迁移逐图验证后再转正。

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
2.5. **先评估复杂度，选标准流程**（`scripts/complexity.py`，详见 `references/complexity-workflow.md`）：
   ```bash
   python scripts/complexity.py examples/xxx.json           # 详细：score + 档位 + 推荐流程
   python scripts/complexity.py examples/xxx.json --brief   # 一行结论
   ```
   - **低**（<21）：直出，默认令牌，交叉 ≤1 可接受，不需要 lane。
   - **中**（21~32）：显式 `col/row` + 紧凑令牌 + **每个并行分组给 `lane:[r0,r1]` 独占行带**；交叉 ≤2。
   - **高**（≥32）：先判是否拆图 → 全部分组给 lane + `span` 汇流条 + `exit/enter/align` +
     极紧令牌 + 看图 2 轮；交叉 ≤3 且可区分，**E2 共线重叠 / E11 分组交叠 必须 0**。
   - **交叉口径**：不是「绝对不能交叉」，是「尽量不交叉且可区分」——ST 框图本身就有交叉；
     红线是**共线重叠（E2）、分组交叠（E11）、方框重叠（E5）**，这三项必须 0。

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
| 3 扁平化配色 | `apple-flat` 调色板（默认）：白底 + 低饱和浅填充 + 中饱和描边，无渐变无立体；另备 `st-framework`（ST datasheet 风格：浅蓝灰处理器 + 浅绿模拟/射频 + 灰蓝总线矩阵 + 暖黄存储 + 灰蓝连线 + 组框纯白底）、`telecom`、`mono`；语义色区分 处理器/模拟/射频/电源/时钟/存储/接口 |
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

### 3.1.1 布线质量与可读性硬约束（2026-12-31 修订 18）

| 约束 | 引擎实现 |
|---|---|
| 供电模块在原理框图中作为孤立对象 | 原理框图**不画「供电」线**（`kind=power` 的电源节点 → 非电源节点的边直接不画，电源分配由专门的**电源树**框图表达）；电源节点之间的电源链、控制/信号线、基准/防护/热流/驱动输出照常画。生成 spec 时即按此口径写边，不要事后删线 |
| 核心处理器（FPGA/MCU/DSP）枢纽保底放大 | `kind:"core"` 且**度 ≥ 4**（枢纽）时，框高保底 `0.95in`、宽保底 `1.35in`（只放大不缩小，显式 `w/h` 也抬到下限）；度 1~3 的小块不放大，避免撑散整图。连线主要汇向核心，放大后端口不挤 |
| 同一列缝多根并行线各占车道 | 列缝按「同缝并行折返线数」自动加宽（`≥3` 根时 `min(0.95, 2*0.26+(cnt-1)*0.14)/0.88`）；宽缝里按 0.14in 铺多条竖向车道；同缝并行线按**对端 y 顺序**指派车道（`canon_x`，偏道 +2.0 罚）；top/bottom 同侧扇出 ≥3 条按目标 y 排序给中段横线档位（`vcanon_y`） |
| 能 Z 就 Z、不绕远 | Z 形中心对称惩罚封顶 `ZCENTER_CAP=0.55`（略小于 2×拐点代价），避免 4 折绕行胜过 2 折 Z |
| 标签不骑组框线、不压节点 | 标签框口径与渲染一致（`w=文字宽+0.10`、`h=行高+0.04`）；`group_pad` 下限按 `edge_size` 推出并封顶 `0.16`；候选全撞时在路径包围盒 ±0.85in 内按 0.04in 网格兜底找干净位 |
| 文字/框/线互不重叠 | 微调护栏：上移不得越出分组框、不得压到组标题文字；成员框与组框线/标题带/兄弟节点保持净空 |
| 从模块（分组）边框引出连线 | 边可写 `exit_on:"group"` / `enter_on:"group"`：端点落在**所属分组边框**上（工程图惯例：对外接口线常从模块外框引出，线更短、少拐弯、不穿组内其他模块）；常配 `exit_at:"align"` 让组框出线对齐对端端口成 0 折直线 |
| 分组标题让开正对竖线 | 同一条边两端端口同 x、top↔bottom 且跨组标题带时，该 x 计入标题占位（`vx`），标题自动移到不压线的位置（否则线只能绕 4 折） |
| 隔离带留呼吸空间 | `style.col_gap: {"2": 0.72}` 按列缝下标给最小缝宽（夹在两组之间的隔离器件/双向箭头 + 标签不挤） |
| 分组标题带几何 | 标题高 `max(0.15, size/72*1.55)`、顶距 `gb.y+0.025`；`_apply_scale` 同步缩放 `pad_x/pad_y/group_pad/group_title_h` |
| 竖向直连留白（`style.vert_gap_pad`） | 同列上下两行的竖向直连边（带标签）默认缝 `lh+0.16`，只够放字不够放箭头；`vert_gap_pad` 追加留白（默认 0，不扰既有图），`som_carrier` 设 0.26 → LPDDR4X 与 SoC 之间 0.52in，标签与箭头不再挤在一起 |
| 文字不折行、不溢出（2026-12-31 补） | 框宽估算 `文字宽×1.05 + pad_x + 0.10`（Visio 实测比字符表宽 4~6%）；`– — → ← × · ± ° Ω µ …` 等符号按 Times 实际字宽登记；`fit_text`/E6 可用宽按 Visio 内部口径 `w − pad_x − 0.04`（「电调输出 1–2」「12 V → Vcore / Vccin」曾多折一行压边） |
| 直连线不占车道（`style.lane_smart`） | 同 row 的左右直连线不需求竖向车道；默认关（不扰动既有示例），新图开启后列缝可按真实转弯数收缩（`som_carrier` 9.06→8.88in、`usb_dock` 11.49→9.83in） |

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
可直接复制的图型模板在 `examples/`（**35 个**，覆盖整机/板卡/模块三级 + 电源树/时钟树/信号链 + 高复杂度综合图 + SoM/载板两级；`templates/` 里是与其中 9 个同构的空白骨架）：

| 文件 | 类型 | 看点 |
|---|---|---|
| `soc_board.json` | 数据处理板卡 | 整板大边框 + 3 分组 + 电源/时钟竖直接入 |
| `system_block.json` | 通信终端整机 | 射频/基带/供电三域 + 整机边框 |
| `power_tree.json` | 电源树 | 1→4 分支等间距出线 |
| `signal_chain.json` | AFE 信号链（模块级） | 标签无边框、反馈回路、基准/时钟下接 |
| `camera_board.json` | 工业相机主板 | MIPI/DDR3 高速总线 + 触发隔离 + 对外接口分组 |
| `servo_drive.json` | 伺服驱动器整机 | 整流—母线—逆变功率链 + 控制单元分组 + 多路反馈 |
| `bms_board.json` | BMS 电池管理板 | 电芯采样/均衡模拟域 + SPI 隔离 + CAN |
| `clock_tree.json` | FPGA 时钟树 | 1→4 时钟分配 + 可选备份晶振（虚线） |
| `capture_card.json` | 数据处理卡 + 服务器（综合） | `container` 双分区、`block_arrow` 竖向宽连接线、分组等宽、`exit_at/enter_at` 对齐、`label_side` 方位 |
| `usb_pd_sink.json` | USB PD 受电端（低，8.4） | 最简教学例：一条主链 + PD 落底双向 CC，`aspect` 狭长；A4 主字 7.6pt |
| `usb_dock.json` | USB-C 多功能扩展坞（低，19.5） | 嵌套分组（低速外设 ⊂ 下行接口，虚线）、树形扇出、100 W 供电路径；纵向 6 行压缩到 9.83×5.63in |
| `som_carrier.json` | SoM + 载板两级（中，21.9） | 载板分组 + 内嵌 `g_som`；左列接口自上而下 DC→Type-C→RJ45→摄像头→40-pin（USB 路在 RJ45 上方、PHY 与 SoC 同行直连 0 折）；I2C/复位 竖直走 SoM 内部通道（0 折）；`lane_smart` + `vert_gap_pad:0.26` 给 LPDDR 间距留白；A4 实测 8.6pt |
| `server_motherboard.json` | 服务器主板（高，34.4） | 双枢纽（CPU 上 / PCH 下）+ 左 PCIe + 右 DIMM/SATA/M.2 + 底管理/散热/供电三个虚线域；整数行 + `uniform_size:null` + `exit_at` 控端口顺序；同通道 DIMM 只标一次「DDR5 通道 X」 |
| `flight_controller.json` | 飞控主板（高，32.9） | 传感器左 / 控制核心中（分组只圈 MCU + I/O 协处理器）/ 执行右 / 供电独立虚线域（孤立，不画供电线）；同总线传感器只标一次协议名 |

**35 个示例按 `complexity.py` 实测分档**（阈值 低 <21 / 中 <32 / 高；分数含几何估算项，与上表 9 个基础例有重叠）：
- **高（7）**：`capture_card`（38.2）、`st_datacard`（38.2）、`mcu_bus_matrix`（37.4）、`fpga_transceiver`（36.3）、`data_converter_card`（35.4）、`server_motherboard`（34.4）、`flight_controller`（32.9）
- **中（11）**：`iot_gateway`（31.3）、`soc_media`（30.8）、`power_tree2`（27.9）、`radio_unit`（27.2）、`servo_drive_unit`（25.8）、`clock_tree2`（24.2）、`rf_frontend`（23.1）、`eth_switch`（23.0）、`memory_subsys`（22.5）、`som_carrier`（21.9）、`data_acq_card`（21.7）
- **低（17）**：`sat_transceiver`（20.9）、`bms_board2`（20.3）、`thermal_control`（20.1）、`auto_domain`（19.9）、`vision_board`（19.7）、`usb_dock`（19.5）、`secure_mcu`（19.0）、`pv_inverter`（18.2）、`camera_board`（12.3）、`soc_board`（12.3）、`servo_drive`（11.6）、`power_tree`（11.4）、`system_block`（11.0）、`bms_board`（9.7）、`clock_tree`（9.2）、`usb_pd_sink`（8.4）、`signal_chain`（8.3）

35 套渲染成品（png/svg/pdf/vsdx）在 `gallery/`（已脱敏，可直接在 GitHub 预览）。

**新增/修改示例时的自查顺序**（本轮复盘沉淀）：
1. `python scripts/complexity.py examples/x.json --brief` 定档；
2. `python scripts/draft_check.py`（若写 MD 草稿）或直接 `blockdiagram.py`；
3. 看体检：`errors=0`；`E1` 交叉可接受但要能区分；`E2/E5/E11` 必须 0；
4. 看图：①文字/框/线互不重叠 ②0~2 折为主、无多余拐弯 ③核心处理器框够大不挤 ④供电线不画 ⑤标签不骑组框线。

MD 草稿示例在 `examples/drafts/`（`capture_card.md` 覆盖全部草稿语法：容器分区、宽箭头、包含关系、端口备注），可直接当草稿模板复制。

## 五之二、示例实测（插入 A4 横版，页边距 1.5cm）

| 示例 | 缩放 | 主字号 | 标注 | 分组 |
|---|---|---|---|---|
| system_block | 0.933 | 7.4pt | 6.2pt | 6.6pt |
| soc_board | 0.945 | 7.5pt | 6.2pt | 6.7pt |
| signal_chain | 0.956 | 7.6pt | 6.3pt | 6.7pt |
| servo_drive | 1.000 | 7.9pt | 6.6pt | 7.0pt |
| camera_board / bms_board / clock_tree / power_tree | 1.000 | 7.9pt | 6.6pt | 7.0pt |
| usb_pd_sink（低 8.4） | 0.959 | 7.6pt | 6.3pt | 6.8pt |
| usb_dock（低 19.5） | 1.000 | 7.9pt | 6.6pt | 7.0pt |
| som_carrier（中 21.9） | 1.000 | 8.6pt | 7.2pt | 7.7pt |
| flight_controller（高 32.9） | 0.956 | 8.2pt | 6.5pt | 6.9pt |
| server_motherboard（高 34.4） | 0.903 | 8.1pt | 6.6pt | 7.0pt |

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
- 参考风格结论（ADI/TI/Xilinx/ST/华为/研华 + IEEE/IEC/JEDEC 制图惯例）见 `references/style-guide.md`；
  40 张样本（低13/中14/高13，TI/ADI/NVIDIA/Advantech/华为/Renesas/Intel/ST）的布局·走线·风格·配色蒸馏见
  `references/style-samples-40.md`（先看结论再落笔）。落地时以本文件第三节的硬规则为准。
