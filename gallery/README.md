# 示例图册（35 套 · 已脱敏）

> 通用工程场景（电池管理/光伏/伺服/工业相机/网关/USB-C 扩展坞/服务器主板/飞行控制器等），不含客户名称、项目代号、内部型号。
> 每套 4 个文件：`.png`（预览）/ `.svg`（矢量）/ `.pdf`（打印）/ `.vsdx`（Visio 原生，每模块独立形状）。
> 由 `examples/<name>.json` 直接渲染，重渲染命令见文末。

![35 套总览](00_contact35.png)

| # | 示例 | 标题 | 复杂度 | 分 | 节点 | 边 | 分组 |
|---|---|---|---|---|---|---|---|
| 1 | `sat_transceiver` | 卫星通信收发信机原理框图 | 低 | 20.9 | 14 | 14 | 5 |
| 2 | `bms_board2` | BMS 电池管理板原理框图 | 低 | 20.3 | 15 | 12 | 6 |
| 3 | `thermal_control` | 精密温控系统原理框图 | 低 | 20.1 | 12 | 12 | 4 |
| 4 | `auto_domain` | 自动驾驶域控制器硬件框图 | 低 | 19.9 | 13 | 11 | 4 |
| 5 | `vision_board` | 多相机视觉处理板原理框图 | 低 | 19.7 | 14 | 12 | 4 |
| 6 | `usb_dock` | USB-C 多功能扩展坞原理框图 | 低 | 19.5 | 14 | 15 | 2 |
| 7 | `secure_mcu` | 双核安全 MCU 架构框图 | 低 | 19.0 | 14 | 12 | 4 |
| 8 | `pv_inverter` | 光伏并网逆变器原理框图 | 低 | 18.2 | 12 | 11 | 5 |
| 9 | `camera_board` | 工业相机主板原理框图 | 低 | 12.3 | 8 | 7 | 3 |
| 10 | `soc_board` | 某型数据处理板卡原理框图 | 低 | 12.3 | 9 | 8 | 3 |
| 11 | `servo_drive` | 交流伺服驱动器整机原理框图 | 低 | 11.6 | 11 | 10 | 2 |
| 12 | `power_tree` | 板卡电源树（Power Tree） | 低 | 11.4 | 10 | 9 | 0 |
| 13 | `system_block` | 某型通信终端整机系统原理框图 | 低 | 11.0 | 9 | 7 | 3 |
| 14 | `bms_board` | 电池管理系统（BMS）板卡原理框图 | 低 | 9.7 | 9 | 7 | 2 |
| 15 | `clock_tree` | FPGA 板卡时钟树（Clock Tree） | 低 | 9.2 | 8 | 7 | 0 |
| 16 | `usb_pd_sink` | USB Type-C 受电端电源路径框图 | 低 | 8.4 | 9 | 9 | 0 |
| 17 | `signal_chain` | AFE 信号链模块连接关系图 | 低 | 8.3 | 9 | 8 | 0 |
| 18 | `iot_gateway` | 多协议工业网关硬件框图 | 中 | 31.3 | 19 | 17 | 5 |
| 19 | `soc_media` | 多媒体处理 SoC 系统框图 | 中 | 30.8 | 23 | 21 | 3 |
| 20 | `power_tree2` | 多通道电源树原理框图 | 中 | 27.9 | 14 | 16 | 5 |
| 21 | `radio_unit` | 冗余无线基站射频单元原理框图 | 中 | 27.2 | 13 | 14 | 3 |
| 22 | `servo_drive_unit` | 工业伺服驱动器整机原理框图 | 中 | 25.8 | 20 | 16 | 5 |
| 23 | `clock_tree2` | 多路时钟树原理框图 | 中 | 24.2 | 14 | 15 | 3 |
| 24 | `rf_frontend` | 超外差射频收发前端原理框图 | 中 | 23.1 | 18 | 17 | 3 |
| 25 | `eth_switch` | 工业以太网交换机原理框图 | 中 | 23.0 | 17 | 14 | 4 |
| 26 | `memory_subsys` | 高速存储子系统原理框图 | 中 | 22.5 | 12 | 10 | 4 |
| 27 | `som_carrier` | 核心模块（SoM）与载板接口框图 | 中 | 22.1 | 16 | 15 | 2 |
| 28 | `data_acq_card` | 四通道数据记录卡原理框图 | 中 | 21.7 | 15 | 12 | 5 |
| 29 | `capture_card` | 数据处理卡系统组成框图 | 高 | 38.2 | 35 | 29 | 6 |
| 30 | `st_datacard` | 数据处理卡系统组成框图 | 高 | 38.2 | 35 | 29 | 6 |
| 31 | `mcu_bus_matrix` | 通用微控制器系统框图 | 高 | 37.4 | 24 | 23 | 5 |
| 32 | `fpga_transceiver` | FPGA 高速收发器板卡原理框图 | 高 | 36.3 | 22 | 20 | 6 |
| 33 | `data_converter_card` | 高速数据转换子卡原理框图 | 高 | 35.4 | 21 | 19 | 5 |
| 34 | `server_motherboard` | 服务器主板原理框图 | 高 | 34.4 | 24 | 23 | 6 |
| 35 | `flight_controller` | 飞行控制器主板原理框图 | 高 | 32.9 | 24 | 22 | 4 |

分档口径：`complexity.py`（低 <21 ≤ 中 <32 ≤ 高），分数含几何估算项（交叉/折点）。

v1.4.0 新增的 5 套（#6 `usb_dock` / #16 `usb_pd_sink` / #27 `som_carrier` / #34 `server_motherboard` / #35 `flight_controller`）
在 v1.4.1 重新排版后的实测：`errors=0 warnings=0 crossings=0 overlaps=0`；插入 A4 横版主字号 7.6–8.8pt、标注 6.3–7.3pt（详见 `SKILL.md` 五之二）。

## 重新生成

```bash
python scripts/blockdiagram.py examples/<name>.json --out out/<name> --preview --svg
python scripts/check_vsdx.py out/<name>.vsdx
```
