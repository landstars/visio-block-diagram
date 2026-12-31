# spec JSON 字段说明

坐标单位：英寸（in），原点左上角，x 向右、y 向下。页面尺寸由内容自动决定（`page:"auto"`）。

## 顶层

| 字段 | 类型 | 说明 |
|---|---|---|
| `title` | str | 图题（页面顶部居中，11pt 粗；**默认不绘制**，`show.title:true` 才画） |
| `caption` | str | 图注（页面底部居中，8pt 灰；**默认不绘制**，`show.caption:true` 才画） |
| `page` | str \| dict | `"auto"` 自动定尺；或 `"A4L"`/`"A3L"`/`"16:9"`/`"4:3"`；或 `{"width":11.69,"height":8.27}` |
| `palette` | str | `apple-flat`（默认）/ `mono`（黑白印刷）/ `telecom`（蓝灰）/ `st-framework`（ST datasheet 风格：浅蓝灰处理器 + 浅绿模拟/射频 + 灰蓝总线 + 暖黄存储 + 灰蓝连线，组框纯白底，整体明快） |
| `direction` | str | `LR`（左→右，默认）或 `TB`（上→下） |
| `legend` | bool | 是否生成语义色图例（6.5pt 小色块，**页面左下角**，注释上方） |
| `notes` | str[] | 页面左下角注释（每项一行） |
| `frame` | dict \| bool | 可选：整板/整机大边框 `{"title":"板卡名","pad":0.16}`；**默认不写**（不画外框，分组框即最外层） |
| `style` | dict | 覆盖默认样式令牌，见下 |

`style` 可覆盖（括号内为当前默认值）：
`node_w`(1.50) `node_h`(0.56) `node_w_min`(0.92) `node_w_max`(2.30)
`gap_x`(0.50) `gap_y`(0.26) `margin_x`(0.40) `margin_top`(0.60) `margin_bottom`(0.44)
`font_size`(9) `sub_size`(7.5) `edge_size`(7.5) `group_size`(8.0)
`group_pad`(0.14) `group_title_h`(0.22) `pad_x`(0.24) `pad_y`(0.12)
`aspect`(1.62) `shadow`(false) `frame_pad`(0.16) `insert_inset`(0.6) `side_margin`(默认=margin_x)
`bus_gap`(0.22) `uniform_size`("col" 同列等长等高 / "all" / "group" / 关)
`col_gap`(如 `{"2": 0.80}`) 显式列缝最小宽度（按列缝下标；用于"隔离带"这类需要呼吸空间的缝）
`lane_smart`(false 默认；true 时「同 row 的左右直连线」不再计入竖向车道需求 → 列缝更窄更紧凑；会改变既有图布线，按图开启)
`vert_gap_pad`(0 默认；同列竖向直连边（带标签）额外增加的行间留白，放标签与箭头不挤，如 0.26)
`engine`("classic" 默认 | "elk"：Eclipse Layout Kernel 分层+正交布局后端；需 node + npm i elkjs，不可用回退 classic)
分组字段 `"data": {"fixed": true}`（engine=elk 时）：固定模块——成员竖排由 Python 预排
（端口等距对称、内部连线 0/2 折直连），对外连线接到模块边框端口参与 ELK 全局布局

## groups

```json
{"id": "g_core", "title": "处理核心", "kind": "core", "dashed": false, "parent": null,
 "span": {"cols": [0, 9], "rows": [0, 4]}}
```

- `kind` 决定分组底色（同语义色 45% 透明）；`sub` 分组不填充，仅描边。
- `parent` 支持嵌套分组（由深到浅计算包围盒）。
- 分组包围盒 = 成员包围盒外扩 `group_pad` + 顶部 `group_title_h` 标题带。
- `lane: [r0, r1]`（可选）分组行带：分组独占的行区间，成员行会被折叠进该区间，
  非成员若落进别人行带则整体后移；带 lane 的分组包围盒上下严格夹在行带内（防 E11 分组交叠）。
- `span`（可选）显式分组包围盒：按**列区间** `[c0,c1]` 取列外缘左右作 x 范围、按**行区间** `[r0,r1]` 取行带上下作 y 范围，再与成员范围取并集。
  用途：① 大框跨满整图（`collect_card` 的 `g_card` / `g_srv`）——**两个同 `cols` 区间的 span 分组会被强制等宽、左右对齐**；
  ② 给宽箭头（`block_arrow`）提供"可被收紧的边"。
- 组标题避让：路由阶段标题默认左上角；若某条边的两端端口同 x、top↔bottom 且跨过标题带
  （即该线天然是 0 折竖直直线），该 x 会计入标题占位，标题自动移到不压线的位置（`title_x`）。

## nodes

| 字段 | 说明 |
|---|---|
| `id` | 唯一标识（必填） |
| `text` | 主名称（必填） |
| `sub` | 副名称：型号/参数/说明，显示在第二行，7.5pt 灰 |
| `kind` | 语义色：`core` `analog` `rf` `power` `clock` `memory` `io` `logic` `accent` `sub` `bus` `ground` |
| `shape` | `rect`（默认）`rounded` `stadium` `circle` `diamond` `hexagon` `cylinder` `none`；另有两个特殊形状见下 |
| `group` | 所属分组 id |
| `col` | 列号（整数，左→右 0,1,2…）；不写则按拓扑最长路径自动分层 |
| `row` | 通道号（整数或小数，上→下 0,1,2…）；小数表示插在两条通道之间 |
| `span` | 跨格节点：`{"cols":[c0,c1],"rows":[r0,r1]}`，铺满该列区间 × 行区间（横贯全宽的总线条、纵向汇流框/容器） |
| `w` / `h` | 显式宽高（不写则按文字自动估算） |
| `size` | 字号（pt，默认 9） |
| `bold` | 是否加粗 |
| `dashed` | 虚线框（可选/外置模块） |
| `fill` / `stroke` / `tcolor` | 逐节点覆盖颜色 |
| `radius` | 圆角（英寸） |
| `layer` | `node`（默认）/ `external` / `note` |

### 特殊形状 1：`block_arrow`（宽箭头 = 框间连接线）

大框之间（如"数据处理卡 ↔ 高性能服务器"）用**宽箭头**表示连接关系。它不是一条 polyline，
而是一块实心形状（vsdx 里可拖动、可改色），**必须配 `between` 指定两侧容器**：

```json
{"id": "pcie_arrow", "text": "PCIe X8", "kind": "logic", "shape": "block_arrow",
 "col": 4, "row": 5, "w": 0.30, "between": ["g_card", "g_srv"],
 "vertical": true, "double": true, "head": 0.14, "body_h": 0.26,
 "fill": "#1D1D1F", "stroke": "#1D1D1F", "label_side": "right", "size": 8.2}
```

| 字段 | 说明 |
|---|---|
| `between` | 两容器 id（分组 id 或节点 id）。**上下排列**的两容器 → 箭头落在"上框底边 → 下框顶边"的缝里；两容器相向边会被收到 `bus_gap/2` 处（不压内容） |
| `vertical` | **必填 true**：宽箭头是一根**竖向连接线**（长轴竖直、带宽方向水平），上下两端各带箭头尖，表示上下两个框之间的连接关系。**横着放不代表连接**（上一版横放被否） |
| `w` | 带宽（水平厚度），竖向箭头用它定宽 |
| `h` | 留空 = 自动取缝高（`gap - 0.08`）；给值则固定长度 |
| `double` | true 双向（两端尖），false 单头（`hdir` 取 +1 向下 / -1 向上） |
| `head` | 箭头头部长（英寸） |
| `body_h` | 尾杆半宽 / 半高（占总宽或总高的比例） |
| `label_side` | 旁注方位：`right`（默认）`left` `inside` |
| `fill` / `stroke` | 箭头颜色（建议墨色 `#1D1D1F`；语义色易与模块混淆） |

- 所在 `row` 的通道高为 0：缝宽由 `style.bus_gap`（默认 0.22）控制，缝两侧自动让出容器 `group_pad`。
- 它 **不占列宽**，两侧列缝按 `gap_x` 与标签宽取最小必要值。

### 特殊形状 2：`container`（双分区容器）

一个框内用一条分隔线分成上下两部分（如 FPGA 的"数据组帧 / 数据读取分发"）：

```json
{"id": "fpga_pack", "text": "", "kind": "core", "group": "g_dig",
 "shape": "container", "span": {"cols": [9, 9], "rows": [0, 4]}, "w": 0.52, "split": 0.60,
 "parts": [
   {"text": "处理\n数据\n组帧", "weight": 0.60, "size": 9.0},
   {"text": "读取\n数据\n获取\n分发", "weight": 0.52, "size": 8.0}]}
```

- `split`：分隔线在容器高度上的位置（自上而下比例）；`parts[].weight` 为分区高度权重，`size` 为分区字号；`text` 内用 `\n` 手动断行（竖向容器窄，靠手动断行控制每行 2~4 字）。
- 分区文字默认水平/垂直居中；容器本身无标题栏文字（`text` 留空）。
- 与 `span` 合用：铺满整列 × 整行区间，成为"纵向汇流框"。

## edges

| 字段 | 说明 |
|---|---|
| `from` / `to` | 节点 id（必填） |
| `label` | 信号名/总线名/电压电流等（可为空） |
| `kind` | 连线语义色：`data`（默认墨色）`control`（灰）`clock`（紫）`power`（橙）`bus`（蓝灰）`analog`（绿） |
| `arrow` | `end`（默认）`both` `none` |
| `bus` | true 时线宽 1.5pt（主总线/主链路） |
| `dashed` | 虚线（控制/可选） |
| `exit` | 出线边：`left` `right` `top` `bottom`；不写则按相对位置自动判定 |
| `enter` | 入线边；不写则自动判定 |
| `exit_at` / `enter_at` | 显式端口：`0~1` 比例（沿边自起点算：left/right 自上而下、top/bottom 自左而右），或 `"align"`（对齐对端端口 → 连线拉直成 0 折直线）。显式端口**不参与**"居中/等间距/对称"排布与 E8/E9 检查 |
| `exit_on` / `enter_on` | 端点落点：不写=器件自身边框；`"group"`=改落在**所属分组边框**上（工程图惯例：对外接口线常从模块外框引出，线更短、少拐弯）。常配 `exit_at:"align"` 让组框出线对齐对端端口成直线 |
| `arrow_size` | 箭头大小（Visio 0~6，默认 2） |
| `width` | 显式线宽（pt） |

## 端口与走线规则

- 自动判定：主方向 LR 时，目标在右 → `right→left`；目标在左 → `left→right`；
  基本同列 → 目标在下 `bottom→top`，在上 `top→bottom`。
- 显式 `exit/enter` 用于：跨组走外侧、竖向/横向混合接入、避免穿框。
- 同边多端口：按对端中心坐标排序 → 等间距（≤0.26 in）→ 关于边框中心对称（显式 `exit_at/enter_at` 的除外）。
- 每条边输出为**一个** Polyline 形状（MoveTo/LineTo 多行），箭头在终点（`arrow:both` 两端都有）。
- 长跨列边的标签宽度按跨过的列缝数**均摊**（`w / 缝数`），避免把每一个列缝都撑到标签全宽。
- **总线横条（span 节点）的 top/bottom 端口自动对齐对端中心**（垂直直落、0 折），不按"等间距对称"排布——横条是汇流排，落点由下游模块位置决定；这类落点不参与 E8/E9 检查。
- 源/目标**上下正对**（水平投影重叠过半、中心 x 偏移不超半框宽）时优先竖直接入 `bottom→top` / `top→bottom`，不强制右→左。

## 最小示例

```json
{
  "title": "最小示例", "page": "auto",
  "nodes": [
    {"id": "a", "text": "模块 A", "sub": "型号", "kind": "core", "col": 0, "row": 0},
    {"id": "b", "text": "模块 B", "kind": "memory", "col": 1, "row": 0}
  ],
  "edges": [{"from": "a", "to": "b", "label": "DATA", "bus": true}]
}
```


## 给现有 Word 文档配图（傻瓜化）

不需要手写 `target_page` / `fonts`：直接读目标文档的页面与字体。

```bash
python scripts/docx_profile.py 报告.docx          # 看文档的页面尺寸/横竖版/中英文字体
python scripts/blockdiagram.py spec.json --out out/x --doc 报告.docx   # 一步读完并出图
```

读取内容：第一节 `w:pgSz`（宽高转英寸、横竖版）→ `target_page`；`docDefaults`/`Normal` 的
`w:eastAsia` / `w:ascii` → `fonts.cjk` / `fonts.ascii`（Word 中文名会归一，如 宋体→SimSun）。

无目标文档才需要问用户页面与字体（或显式 `--page` / `--font-cjk` / `--font-ascii`）。


## 插入 Word：PNG 还是 OLE（画之前必须问用户）

| 方式 | 行为 | 命令 | 适用 |
|---|---|---|---|
| PNG（默认） | 300dpi 位图，按文档版心宽度等比缩放，追加到文末 | `--insert 报告.docx --embed png` | 图已定稿、只求稳定清晰 |
| OLE | `.vsdx` 作为 `Visio.Drawing.15` 对象嵌入（带预览图），双击可编辑 | `--insert 报告.docx --embed ole` | 用户还会在 Word 里改图 |

- OLE 需要本机有 Word 与 Visio（COM）；PNG 用 python-docx，不需要 Office。
- 两种方式都在文末**新起一段**插入，不改动已有正文。
