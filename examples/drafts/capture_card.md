---
title: 采集回放卡系统组成框图
target_page: A4L
palette: apple-flat
direction: LR
legend: true
---

## 方框

| id | 名称 | 类型 | 分组 | 列 | 行 | 备注 |
|---|---|---|---|---|---|---|
| rx_in | 射频输入 | io:stadium | | 0 | 0 | 宽:0.72 高:0.34 |
| amp_rx | 放大 | rf | g_rx | 1 | 0 | 宽:0.62 高:0.34 |
| flt_rx | 滤波 | rf | g_rx | 2 | 0 | 宽:0.62 高:0.34 |
| mix_rx | 混频 | rf | g_rx | 3 | 0 | 宽:0.62 高:0.34 |
| adc | ADC | analog | g_dig | 4 | 0 | 宽:0.62 高:0.34 |
| raw | 原始数据 | memory | g_dig | 5 | 0 | 宽:0.72 高:0.34 |
| wddc | 宽带DDC | core | g_dig | 5 | 1 | 宽:0.73 高:0.34 |
| nddc | 窄带DDC | core | g_dig | 5 | 2 | 宽:0.73 高:0.34 |
| fft | FFT变换 | core | g_dig | 6 | 1 | 宽:0.69 高:0.34 |
| spec_avg | 频谱平均 | core | g_dig | 7 | 0.62 | 宽:0.72 高:0.34 |
| spec_det | 频谱检测 | core | g_dig | 7 | 1 | 宽:0.72 高:0.34 |
| disc | 出联检测 | core | g_dig | 6 | 2 | 宽:0.72 高:0.34 |
| freq_corr | 频偏校正 | core | g_dig | 7 | 2 | 宽:0.72 高:0.34 |
| feat | 特征值提取 | core | g_dig | 8 | 2 | 宽:0.62 高:0.4 |
| fpga_pack | | core:container | g_dig | 9 | 0 | 跨行:0-4 分区: 采集数据组帧（62） \| 回放数据获取分发（38） |
| ref_in | 外参考输入 | io:stadium | | 0 | 3 | 宽:0.84 高:0.34 |
| clk_mgmt | 时钟管理 | clock | g_freq | 1 | 3 | 宽:0.62 高:0.4 |
| lo1 | 本振1 | clock | g_freq | 2 | 3 | 宽:0.62 高:0.34 |
| lo2 | 本振2 | clock | g_freq | 3 | 3 | 宽:0.62 高:0.34 |
| raw_play | 原始数据 | memory | g_dig | 8 | 3.35 | 宽:0.72 高:0.34 |
| tx_out | 射频输出 | io:stadium | | 0 | 4 | 宽:0.72 高:0.34 |
| amp_tx | 放大 | rf | g_tx | 1 | 4 | 宽:0.62 高:0.34 |
| flt_tx | 滤波 | rf | g_tx | 2 | 4 | 宽:0.62 高:0.34 |
| mix_tx | 混频 | rf | g_tx | 3 | 4 | 宽:0.62 高:0.34 |
| dac | DAC | analog | g_dig | 4 | 4 | 宽:0.62 高:0.34 |
| duc | 数字上变频 | core | g_dig | 5 | 4 | 宽:0.62 高:0.4 |
| base | 基带数据 | memory | g_dig | 8 | 4 | 宽:0.72 高:0.34 |
| pcie_arrow | PCIe X8 | logic:block_arrow | | 4 | 5 | 连接: g_card<->g_srv |
| store | 高速数据存储 | memory | g_srv | 1 | 6.5 | 宽:0.97 高:0.34 |
| read | 高速数据读取 | io | g_srv | 3 | 6.5 | 宽:0.97 高:0.34 |
| ui_wf | 瀑布图/频谱余晖 | io | g_srv | 5 | 6 | 宽:0.88 高:0.4 |
| ui_spec | 频谱图/星座图/眼图 | io | g_srv | 6 | 6 | 宽:0.88 高:0.4 |
| ui_time | 时域图/加窗 | io | g_srv | 7 | 6 | 宽:0.88 高:0.34 |
| cfg | 采集回放参数配置 | io | g_srv | 5 | 7 | 宽:0.72 高:0.4 |
| self_test | 自检/状态监测/远程操控 | io | g_srv | 6 | 7 | 宽:0.88 高:0.4 |
| pcie_drv | PCIe驱动 | io | g_srv | 7 | 7 | 宽:0.72 高:0.34 |

## 连线

| from | to | 方向 | 标签 | 类型 | 备注 |
|---|---|---|---|---|---|
| rx_in | amp_rx | -> | | rf | |
| amp_rx | flt_rx | -> | | rf | |
| flt_rx | mix_rx | -> | | rf | |
| mix_rx | adc | -> | | rf | |
| adc | raw | -> | | analog | |
| raw | wddc | -> | | data | |
| wddc | nddc | -> | | data | |
| wddc | fft | -> | | data | |
| fft | spec_det | -> | | data | 出:right 入:left 对齐 |
| fft | spec_avg | -> | | data | 出:top 入:left |
| spec_avg | fpga_pack | -> | 宽带FFT | data | 出:right 入:left 对齐 |
| raw | fpga_pack | -> | AD原始数据 | data | 出:right 入:left 对齐 |
| nddc | disc | -> | | data | |
| disc | freq_corr | -> | | data | |
| freq_corr | feat | -> | | data | |
| feat | fpga_pack | -> | 检测识别 | data | 出:right 入:left 对齐 |
| nddc | fpga_pack | -> | 窄带DDC | data | 出:bottom 入:left 进:part0:0.97 |
| ref_in | clk_mgmt | -> | | analog | |
| fpga_pack | raw_play | -> | | memory | 出:left 入:right 对齐 |
| fpga_pack | base | -> | | memory | 出:left 入:right 对齐 |
| raw_play | dac | -> | | memory | 出:left 入:top |
| base | duc | -> | | memory | 出:left 入:right |
| duc | dac | -> | | memory | 出:left 入:right |
| dac | mix_tx | -> | | rf | |
| mix_tx | flt_tx | -> | | rf | |
| flt_tx | amp_tx | -> | | rf | |
| amp_tx | tx_out | -> | | rf | |
| adc | mix_rx | <-> | 控制 | control | 上 |
| mix_tx | dac | <-> | 控制 | control | 下 |

## 分组

| id | 标题 | 类型 | 虚线 | 父分组 | 包含 | 备注 |
|---|---|---|---|---|---|---|
| g_card | 采集回放卡 X1 | logic | 否 | | 全部 | 跨列:0-9 跨行:0-4 |
| g_rx | 射频接收（下变频） | rf | 是 | g_card | amp_rx, flt_rx, mix_rx | |
| g_freq | 频率源 | clock | 是 | g_card | clk_mgmt, lo1, lo2 | |
| g_tx | 射频发射（上变频） | rf | 是 | g_card | amp_tx, flt_tx, mix_tx | |
| g_dig | 数字处理 | core | 是 | g_card | adc, raw, wddc, nddc, fft, spec_avg, spec_det, disc, freq_corr, feat, fpga_pack, raw_play, base, dac, duc | |
| g_srv | 高性能服务器 | logic | 否 | | store, read, ui_wf, ui_spec, ui_time, cfg, self_test, pcie_drv | 跨列:0-9 跨行:6-7 |

## 注释

| 文本 |
|---|
| 注：双向箭头为双向数据/控制通路；PCIe X8 为采集回放卡与服务器之间的高速接口。 |
