# 三类框图的设计范式（整机 / 设备板卡 / 电路模块）

同一个引擎，三种粒度。**粒度决定节点命名与连线标签，不决定画法。**

## 一、整机（系统）原理框图

- **节点**：功能子系统（射频前端、基带处理、电源、时钟、接口、结构/天线、人机）。
- **分组**：按物理/功能域分组（射频域 / 数字域 / 电源域 / 接口域）。
- **连线标签**：信号类别 + 关键指标（`RF 2.4 GHz`、`LVDS 基带 I/Q`、`千兆以太网`、`多路电源`）。
- **节点数**：6–12；超过 12 就拆成两张（整机总图 + 分系统详图）。
- **布局**：主业务链走中间一行；电源/时钟放下方虚线分组；外设/接口放最右列。
- 参考 `examples/system_block.json`。

## 二、设备（板卡）原理框图

- **节点**：连接器、保护、AFE、主控 FPGA/SoC/MCU、存储（DDR/Flash）、接口芯片、电源轨、时钟源。
- **分组**：按板卡分区（模拟前端 / 处理核心 / 电源与时钟 / 接口区）。
- **连线标签**：接口名 + 位宽/速率（`LVDS ×8`、`DDR3`、`PCIe ×4`、`QSPI`、`1.0 V / 1.8 V`）。
- **总线加粗**：主数据链路（LVDS/DDR/PCIe）用 `bus:true`，控制线细线。
- **布局**：左输入 → 中处理 → 右接口；存储放主控右侧上下分列；电源/时钟放下方分组，
  用 `exit:"top"` 接入主控 `enter:"bottom"`。
- 参考 `examples/soc_board.json`。

## 三、电路模块连接关系图（板卡内模块级）

- **节点**：器件级功能块——运放、仪表放大器、ADC/DAC、基准、时钟缓冲、电平转换、隔离器、
  电源模块、保护器件。
- **连线标签**：信号名（`AIN±`、`VREF`、`SCLK/MOSI/MISO`、`TX±/RX±`）+ 关键参数（增益、带宽、阻抗）。
- **形状**：模拟器件可用 `rect`，连接器/端口用 `stadium`，晶振/振荡器可用 `circle` 或 `rect`。
- **布局**：严格按信号链左→右；偏置/基准放下方；反馈回路从右侧回左侧（`arrow:"end"` 指回）。
- **密度**：模块级可以到 15–20 个节点，此时必须显式给 `col/row`，并利用 `exit/enter` 走上下通道。
- 写法示例（节选）：

```json
{
  "title": "AFE 信号链模块连接图",
  "nodes": [
    {"id": "in", "text": "差分输入", "sub": "±10 V", "kind": "io", "shape": "stadium", "col": 0, "row": 0},
    {"id": "ina", "text": "仪表放大器", "sub": "AD8421 · G=10", "kind": "analog", "col": 1, "row": 0},
    {"id": "adc", "text": "ADC", "sub": "AD7768 · 24-bit", "kind": "analog", "col": 2, "row": 0},
    {"id": "fpga", "text": "FPGA", "sub": "数据接收", "kind": "core", "col": 3, "row": 0},
    {"id": "vref", "text": "基准源", "sub": "ADR4550 · 5 V", "kind": "analog", "col": 2, "row": 1.6},
    {"id": "clk", "text": "时钟", "sub": "低抖动晶振", "kind": "clock", "col": 2, "row": -1.4}
  ],
  "edges": [
    {"from": "in", "to": "ina", "label": "AIN±", "kind": "analog"},
    {"from": "ina", "to": "adc", "label": "差分", "kind": "analog"},
    {"from": "adc", "to": "fpga", "label": "MCLK/DATA", "kind": "data", "bus": true},
    {"from": "vref", "to": "adc", "label": "VREF", "kind": "analog", "exit": "top", "enter": "bottom"},
    {"from": "clk", "to": "adc", "label": "MCLK", "kind": "clock", "exit": "bottom", "enter": "top"}
  ]
}
```

## 四、电源树 / 时钟树（特殊拓扑）

- 1→N 分支：源节点用 `exit:"right"`，所有分支目标 `enter:"left"`，端口自动等间距对称。
- 分支列按负载类型排序（上→下：模拟、IO、辅助、内核），减少交叉。
- 连线 `kind:"power"` 或 `"clock"`，标签写电压/电流或频率。
- 参考 `examples/power_tree.json`。

## 五、常见排版决策清单

1. 主链路永远在同一 row，不要为了让线短而把主链路节点上下错位。
2. 存储/外设放主控同一列的上下两侧（`row` 加减 1），不要放到下一列。
3. 时钟、电源、基准放主链路下方（正 row），反馈放上方（负 row）。
4. 跨组线走外侧通道（`exit/enter` 指定），不要穿过分组中间。
5. 两个节点之间有多条不同信号时，优先合并成一条总线 + 标签（`LVDS ×8`），
   不要画 8 条平行线——除非信号名本身需要逐条区分。
6. 图中超过 5 种语义色时，检查是否滥用 `kind`；同类模块用同一种色。
