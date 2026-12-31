# 复杂度评估与标准流程（低 / 中 / 高 三档）

> 出处：对 20 张新复杂配图 + 既有的 10 张示例做复杂度评估后归纳；
> **画图前先评估，再走对应流程**。评估工具：`scripts/complexity.py`。

---

## 1. 先评估：复杂度分怎么算

```bash
python scripts/complexity.py examples/xxx.json          # 详细报告 + 推荐流程
python scripts/complexity.py examples/*.json --table    # 批量表格
python scripts/complexity.py examples/xxx.json --brief  # 一行结论
python scripts/complexity.py examples/xxx.md            # 草稿 MD 也支持
python scripts/complexity.py examples/xxx.json --fast   # 只按结构算（不渲染，0.1s）
```

评分（连续分，越大越难画）：

| 维度 | 指标 | 权重 |
|---|---|---|
| 结构规模 | 节点 N / 边 E / 分组 G / 嵌套深度 | 0.35 / 0.30 / 0.90 / 1.60 |
| 布局压力 | 单列最大节点数 / 跨列 span 条 / 特殊形状（宽箭头·容器） | 0.60 / 1.50 / 1.50 |
| 走线压力 | 扇出（单节点最大度数）/ **实测交叉数** / 折点总数 | 0.25 / 1.40 / 0.20 |

**分档阈值**：低 `< 21`、中 `21 ~ 32`、高 `≥ 32`（`LEVEL_LOW/LEVEL_HIGH` 可改）。

参照点（实测）：`signal_chain 8.0`（低）、`eth_switch 25.1`（中）、`capture_card 38.6`（高）。

> `--fast` 不含几何项（交叉/折点），只适合先粗筛；正式判定请用带渲染的评估。

---

## 2. 三档标准流程

### 低复杂度（score < 21）——「直出」

1. 草稿三表（方框 / 连线 / 分组）→ `draft_check.py` 0 error
2. `blockdiagram.py` 直出，**默认令牌**即可（gap_x 0.5 / gap_y 0.26 / node_w 1.5）
3. 体检：`0 error`；**交叉 ≤ 1 可接受**（能区分就不算错）
4. 不需要分组行带（lane）

### 中复杂度（21 ~ 32）——「半自动」

1. 草稿三表 + **每列 / 每行显式分派**（`col` / `row` 由你定，不靠自动分层）
2. `draft_check.py` 注意 D7 行列冲突、D10 布线路预估
3. 多个并行分组 → 每个分组给 **`lane: [r0, r1]` 独占行带**（防分组框交叠 E11）
4. 用**紧凑令牌**：`gap_x 0.28~0.32 / gap_y 0.13~0.16 / group_pad 0.08 / group_title_h 0.16`
5. 渲染 → 体检；**E2 共线重叠必须 0**；交叉 ≤ 2 且交叉处不压字即可
6. 看图 1 轮：补 `exit/enter` 或 `label_side`

### 高复杂度（score ≥ 32）——「精修」

1. **先判是否拆图**：节点 > 35 或插入 A4 后有效字号 < 6.5pt → 拆成 2 张
2. 草稿三表 + 全部分组给 `lane` + **跨组边单独过一遍**（哪些必须直、哪些允许交叉）
3. 显式 `col/row` + `span` 汇流条 + 关键边 `exit/enter/align`
4. **极紧令牌**：`gap_x 0.14~0.20 / gap_y 0.09~0.12 / group_pad 0.05~0.07 / edge_size 8.2`
5. 渲染 → 体检：**只允许「可区分的少量交叉」，E2 共线重叠必须 0，E11 分组交叠必须 0**
6. 看图 2 轮：按 lint 点位逐个砍折点 / 改端口；最后核对 A4 有效字号 ≥ 6.5pt

---

## 3. 交叉到底允不允许？（重要口径修正）

**不是「绝对不能交叉」**。要求是「**尽量不要交叉**」——交叉可以存在，但必须：

- 交叉处**不是共线重叠**（E2 共线重叠 = 两条线贴在一起看不出来，这才是「看不清」的根因，必须 0）；
- 交叉后**仍能一眼分辨走向**（正交十字、不斜穿、不压字/压框）；
- 总数克制：低档 ≤1、中档 ≤2、高档 ≤3 处。

参照真实厂商：**ST 的 STM32 框图本身就有交叉**（外设挂总线、时钟树多路扇出），
大厂 datasheet 配图也常见正交十字交叉——只要不重叠、不压字，就是可接受的美观。

> 所以体检里 E1（交叉）是 **warn 不是 error**；E2（共线重叠）/E11（分组交叠）/E5（方框重叠）
> 才是 error 级红线。

---

## 4. 复杂度与「分组行带（lane）」的关系

多分组图（分组数 ≥ 3，或分组彼此上下叠放）必须给每个分组 `lane: [r0, r1]`：

- 分组成员的行会被折叠/重排进 `[r0, r1]` 的整数行；
- 非成员若落进别人的行带，整体挪到所有行带之后；
- 带 lane 的分组**包围盒上下严格夹在本行带内**（标题带不再越界），
  E11「分组框交叠」从几何上被消除。

示例（`examples/eth_switch.json` 这类多分组图）：
```json
"groups": [
  {"id": "g_port", "title": "用户端口", "kind": "io", "dashed": true, "lane": [0, 5]},
  {"id": "g_sw",   "title": "交换核心", "kind": "core", "lane": [1, 2]},
  {"id": "g_mgmt", "title": "管理子系统", "kind": "logic", "dashed": true, "lane": [3, 5]},
  {"id": "g_pwr",  "title": "供电", "kind": "power", "dashed": true, "lane": [7, 7]}
]
```

---

## 5. 快速对照表

| 复杂度 | 令牌 | 行带 | 交叉容忍 | 看图轮次 |
|---|---|---|---|---|
| 低 | 默认 | 不必须 | ≤ 1 | 0~1 |
| 中 | 紧凑 | 每个并行分组 | ≤ 2 | 1 |
| 高 | 极紧 | 全部 + span 汇流条 | ≤ 3，且可区分 | 2 |

## 6. 新 20 张复杂配图的复杂度分布（5 : 10 : 5）

按 `complexity.py` 实测：

- **高（5）**：`mcu_bus_matrix`、`iot_gateway`、`fpga_transceiver`、`soc_media`、`servo_drive_unit`
- **中（10）**：`data_converter_card`、`power_tree2`、`radio_unit`、`eth_switch`、`memory_subsys`、
  `clock_tree2`、`auto_domain`、`sat_transceiver`、`data_acq_card`、`rf_frontend`
- **低（5）**：`bms_board2`、`vision_board`、`secure_mcu`、`thermal_control`、`pv_inverter`
