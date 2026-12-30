# PolarSim v3.1.1

## 仅波形模板和逐方案预览

- 从“仿真模板 → 仅波形 · 无噪声回环”直接体验 16-QAM OFDM。125 位有效源数据加 3 个填充位，每帧 36 个复采样。默认 128 帧，保留种子、批量、波形和输出统计量选项。
- 模板和自由组合可预览第一个点的首批比特、LLR、波形和星座，下载 NPZ。切换预览方案不会改变实验基准。波形图采用相同收发刻度，标明实际显示数，橙圈代表发送符号，蓝点代表估计值。
- HTTP 和 MCP 模板预检返回 `sample_request`。可以原样传给采样接口，也可以在对比任务中指定 `variant`。预览需要计算权限，采样不会创建序列。
- 从 v1.0.0 升级请在单独解压的新版目录执行 `Install.cmd -UpgradeZip`，使用 `-TargetDirectory` 指向旧安装根目录。详见 [维护说明](OPERATIONS.zh-CN.md)。保留旧版缺失 BER、SCL 记录的原始覆盖范围。

## Waveform-only template and per-variant previews

- Start with Waveform only · Noiseless loopback. The template sends 125 bits through 16-QAM OFDM. Three filler bits yield 36 complex samples per frame including both prefixes.
- Inspect source bits, LLR and I/Q before launch. Export the first batch as NPZ. Preview any comparison arm without changing the baseline. The time plots share a vertical scale. The constellation uses orange reference rings and blue estimate dots.
- Forward `sample_request` from a template preview directly to HTTP or MCP sampling. Set `variant` for comparisons. Sampling requires compute access and creates no jobs.
- For v1.0.0, use the new installer's `-TargetDirectory` after backing up and stopping the old server. See the [upgrade instructions](HELP.en.md). Historical BER and SCL coverage is preserved.

## 升级与兼容

升级前备份完整数据目录和本机配置。沿用原始采样快照、随机流和数值内核。已发布的旧版本保持不变。[验收说明](VALIDATION.md)记录了测试环境、升级路径和兼容性范围。便携包内的 `VALIDATION.json` 记录程序摘要和检查项目。
