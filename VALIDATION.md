# PolarSim v3.1.1 validation

[English overview](README.md) · [项目介绍](README.zh-CN.md) · [Reproduce the checks](DEVELOPMENT.md)

The public snapshot uses the same Windows x64 executable, web assets, numerical extensions and frozen samplers as the tested v3.1.1 application. The public ZIP has its own checksum because it includes the public documentation, MIT license and selected test summaries. It omits the standalone Microsoft redistributable installer and raw test logs.

## Tests repeated for the public package

| Check | Result |
| --- | --- |
| Source | 443 tests passed on 64-bit CPython 3.12 with the locked dependencies. One Starlette TestClient deprecation warning appeared. Both JavaScript suites passed. |
| Numerical baseline | All 13 entries checked by `verify_baseline.py` matched [provenance.json](provenance.json). The 400-frame self-test recorded 14 frame errors, 31 errors in 1,600 bits, 2 pruning events and 12 terminal competition errors. |
| Interrupted execution | After a simulated crash, the job reached 8,192 frames. The four pre-existing sample files were unchanged. Frame errors, bit errors and SCL diagnostics matched the uninterrupted reference. |
| Web UI | 54 checks passed across 12 responsive widths from 320 to 1,440 pixels. The browser reported no layout issues or script errors during these cases. |
| MCP | A local client with program execution enabled discovered 32 tools and 15 resources. It tested all five example packages, rejected invalid code, ran an all-external chain and checked token revocation. |
| README | With only `run` access and local program execution disabled, the MCP preview and both HTTP examples returned 250 valid bits, zero errors and 36 samples per frame. They created zero sequences. The draft waveform with a custom peak-power output passed static checks. |

## Additional v3.1.1 reference tests

The following results come from the original application acceptance runs. The first two sets of reports are also included in the public ZIP.

- **Templates and interfaces.** All 12 built-in templates completed 18 jobs. First-batch source bits and LLR data were compared with task output for 16 sample variants. The OpenAPI checks covered 30 schemas and 43 examples. The bilingual offline index covered 10 guide pages.
- **Uncoded I/Q AWGN.** For four waveform modes, five modulations and two Eb/N₀ values, 40 measured BERs were compared with Gaussian decision-region integrals. Each point used 2,048 frames of 1,536 bits. The largest absolute standardized difference was 2.690 with a test limit of 6. This check covers the stated simulation model and energy convention.
- **Upgrade paths.** Direct upgrade and resume were tested from 23 versions spanning v1.0.0 through v3.1.0. Earlier archives are separate from this snapshot. For v1.0.0, use the new installer with `-TargetDirectory`. Original samples from before v1.1.0 have no BER fields and those from before v1.2.0 have no SCL diagnostics. The application preserves these gaps.

## Check your download

Compare the [release](https://github.com/barryu9/PolarSim-Open/releases/tag/v3.1.1) ZIP with its separate `.sha256` file. The file `PACKAGE_SHA256.json` inside the ZIP lists member digests. `VALIDATION.json` records the included reports and the executable SHA-256, `729bc32b889e9289d715b2c818d91a740f123fddd9228eef310b0a294fa6cba0`. Make a full offline backup before upgrading your own installation.

## 中文验收摘要

公开版沿用 v3.1.1 已验收的应用、前端资源、数值内核和采样器。公开包增加双语说明、MIT 许可及验收摘要，移除了单独的微软运行库安装程序和原始日志。请使用本次发布对应的 SHA-256 校验文件。

- 公开源码重新通过 443 项自动化测试和两组 JavaScript 测试。Starlette 测试客户端有一项弃用警告。13 项数值指纹一致。自检 400 帧出现 14 帧错误，1,600 位中有 31 位错误。
- 便携版模拟中断并续跑至 8,192 帧，原有四份样本文件保持不变。帧错误、比特错误和 SCL 诊断均与连续运行一致。网页在 320 到 1,440 像素的 12 种宽度下通过了 54 项检查。
- 本地授权的 MCP 验收覆盖五个示例程序、非法程序拒绝、全外部程序链路和令牌撤销。仅授予运行权限时，README 的 MCP 与 HTTP 预览都得到 250 个有效比特、零误码、每帧 36 个复采样，没有创建序列。
- 同版应用原始验收还覆盖 12 个模板的 18 个任务、16 组首批样本、40 个 AWGN 理论对照点及从 v1.0.0 至 v3.1.0 的 23 条升级路径。早期版本缺失的 BER 或 SCL 数据继续标为缺失。实际升级前请阅读[维护说明](OPERATIONS.zh-CN.md)，做好整机停服备份。
