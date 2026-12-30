# <img src="polar_sim/static/polarsim.svg" width="37" alt=""> PolarSim

[English](README.md) · **简体中文**　|　[下载 v3.1.1 Windows x64 便携版](https://github.com/barryu9/PolarSim-Open/releases/download/v3.1.1/PolarSim-v3.1.1-Portable-Windows-x64.zip) · [SHA-256 校验文件](https://github.com/barryu9/PolarSim-Open/releases/download/v3.1.1/PolarSim-v3.1.1-Portable-Windows-x64.zip.sha256) · [发布说明](https://github.com/barryu9/PolarSim-Open/releases/tag/v3.1.1)

PolarSim 是一套面向**信道编码与数字通信研究**的仿真实验管理器。典型用法是把它部署在课题组的 Windows x64 算力服务器上，组内成员通过浏览器提交蒙特卡洛仿真、共用 CPU 算力、跟踪任务进度与比较实验结果。个人电脑也可以直接运行。关闭网页或退出账号后，计算仍会在主机上继续。

研究人员可以在网页里搭建链路，用 HTTP API 批量复现实验，也可以让 AI Agent 通过模型上下文协议（MCP）设计新的码、波形、信道或译码器。三种方式共用同一套程序库、调度器和统计结果。

[第一次实验](#第一次实验) · [服务器和个人电脑部署](#服务器和个人电脑部署) · [Agent 接入](#通过-mcp-接入-agent) · [程序扩展](#开发和导入新程序) · [从源码运行](#从源码运行)

![PolarSim 运行概览，显示实时仿真吞吐量、服务器资源和序列队列](docs/images/dashboard-zh-CN.png)

## 可以做哪些实验

| 想回答的问题 | 建议从这里开始 | 重点查看 |
| --- | --- | --- |
| 波形收发后能否正确恢复符号？ | **仅波形 · 无噪声回环** | 源比特、填充位、时域 I/Q、星座和译码前 BER |
| OFDM、OTFS、AFDM 在相同条件下表现如何？ | **OFDM / OTFS / AFDM** | 配对随机流、帧能量、BER、EVM 和 PAPR |
| 增大 SCL 列表能降低多少错误，代价多大？ | **译码耗时与误码对比** | 固定帧数、隔离轮转、每帧耗时、FER 和 BER |
| 正确路径何时被剪掉？ | **SCL 列表扫描** | 首次剪枝位置、末端竞争与详细错误分析 |
| LDPC 译码的性能对参数有多敏感？ | **LDPC 归一化最小和** | 最大迭代次数、归一化系数和误码曲线 |
| 自己设计的算法是否优于基线？ | **自由组合**或个人模板 | 程序版本、输入参数、自定义统计量及对比基准 |

一个**序列**可以组织多个相关任务。统计任务适合测量某个方案，也可以扫描多个参数点。对比任务将共用条件固定，更换程序或调整参数后进行比较。选定基准、核对配对条件后，可以看绝对值、差值或比值。跨序列绘图可以把不同时间开展的实验放到同一张图上。

## 服务器和个人电脑部署

请下载 [Windows x64 便携包](https://github.com/barryu9/PolarSim-Open/releases/latest)。包内提供应用程序、Python 运行环境、原生译码内核、网页、示例程序和可检索的离线文档。GitHub 自动生成的 **Source code** 压缩包供源码开发使用。

1. 将便携 ZIP 和对应的 `.sha256` 文件下载到运行仿真的主机。用下面的 PowerShell 命令计算哈希值，与校验文件的第一列核对。
2. 完整解压到可写的独立本地目录，运行 `Install.cmd`。如缺少 VC++ 运行库，请从[微软官方下载页](https://learn.microsoft.com/zh-cn/cpp/windows/latest-supported-vc-redist)安装 x64 运行库后再试。
3. 在主机上打开 [http://127.0.0.1:8787/](http://127.0.0.1:8787/)。从本机 `data/first_login.json` 读取一次性 `setup_token`，设置管理员邮箱与密码后登录。登录页和工作台右上角都能切换中英文。
4. 在**计算资源**中配置计算进程或线程数、并行序列数。重启机器后使用 `SafeStart.cmd` 启动，`OpenWeb.cmd` 打开网页。整机备份、移动或升级前，先用 `SafeStop.cmd` 安全停机。

```powershell
Get-FileHash -Algorithm SHA256 -LiteralPath '.\PolarSim-v3.1.1-Portable-Windows-x64.zip'
```

**课题组算力服务器。** 一台主机负责网页服务、CPU 计算和本地数据存储。建议先在本机完成管理员初始化，保留默认回环监听，通过受访问控制的 HTTPS 入口供远程成员使用。请勿公开安装目录、令牌或备份。多个实例各自使用独立端口和数据目录。

管理员可以在**账号与权限**中决定是否开放注册，设置权限组、调度权重和全局运行人数显示。每位研究人员使用自己的账号。程序库由同一安装下的用户共享，只有管理员和获授权的用户组可以导入第三方程序。

**个人 PC。** 保留默认监听地址，在本机浏览器操作即可。建议先用较少的计算线程和较小的帧预算熟悉流程。首次安装的码库为空，可以直接从波形模板开始。

## 第一次实验

打开**仿真模板 → 仅波形 · 无噪声回环 → 使用模板**，分别点击“比特预览”和“预览波形”。创建任务前即可下载首批 NPZ 样本。

默认每帧包含 125 个源比特。补 3 位后形成 32 个 16-QAM 符号。两个 16 点 OFDM 块分别加上 2 点前缀，得到**每帧 36 个复采样**。无噪声回环时，接收星座应与发送符号重合，误码数应为零。统计 BER 时每帧只计 125 个源比特。

![16-QAM OFDM 无噪声回环，收发时域波形一致，星座上的蓝点与橙圈重合](docs/images/waveform-zh-CN.png)

点击“创建序列”可以正式运行并保留统计结果。要观察噪声的影响，可打开**仿真序列 → 新建序列 → 自由组合**，开启波形收发与 I/Q AWGN 信道，关闭信道编码和纠错译码，扫描 `0, 2, 4` dB 三个 Eb/N₀ 点。研究低误码率时，请增加帧预算并检查实际统计精度。

想做编码实验，可以在**码生成器**中以 GA 构造并保存一个 N = 128、净信息位数为 64 的极化码。打开**极化码 SCI 蒙特卡洛**模板，选中该码，将 L 设为 8，再选择仿真信噪比和目标精度。该模板使用 SCL 译码，按 FER 置信序列控制停止条件。单路径 SC 另有“SC 快速验证”模板。

## 搭建链路与对比实验

四类程序均可选配，波形程序同时提供发送端和接收端，物理信道位于两者之间。

```text
源比特 → [编码] → [波形发送] → [信道] → [波形接收] → [译码] → 输出统计量
```

| 环节 | 内置能力 |
| --- | --- |
| 码设计与编码 | 经典极化码、PAC 码、因果极化子码、CRC 辅助极化码、5G NR 可靠度序列、eBCH 构造和 IRA-LDPC |
| 波形收发 | BPSK、QPSK、16/64/256-QAM，配合单载波、OFDM、OTFS 或 AFDM |
| 信道 | I/Q 回环、AWGN、平坦衰落和双径模型。直接软信息路径还支持瑞利、莱斯、阴影莱斯和 Nakagami 模型 |
| 译码 | SC/SCL、归一化最小和、兼容的扩展程序，或关闭纠错译码后做硬判决 |

- **拆开研究单个环节。** 关闭编码可以直接发送源比特。关闭传播可以做无噪声波形回环。直接输入 LLR 时，还能指定符号翻转位置，单独检查译码器。
- **明确统计口径。** 直接 LLR 蒙特卡洛信道使用全零参考字。启用纠错译码时 BER 按净信息位统计，关闭时按发送比特统计，均排除波形填充位。内置 I/Q 模型采用独立帧、理想同步和已知信道状态。
- **设置公平条件。** 核对能量口径、净信息位数、帧预算、批量和信道。相同种子未必产生相同的样本，请查看配对检查结果。预览不同方案不会改变对比基准。
- **保存实验流程。** 从 12 个内置模板开始，也可以复制模板或从已有实验另存。创建者可以决定哪些字段固定，哪些由使用者在启动时填写。个人模板无需管理员授权。

[查看模板界面](docs/images/templates-zh-CN.png) · [详细使用指南](HELP.zh-CN.md) · [波形与能量约定](WAVEFORMS.zh-CN.md)

## 通过 MCP 接入 Agent

没有项目上下文的 Agent 可以先调用 **`start_here`**，读取中英文规范、可修改的程序示例、参数定义和工具说明。Agent 可以查询程序库、预览实验、按账号授权提交任务、跟踪进度和提取曲线，无需先下载本仓库。

1. 启动 PolarSim 服务。在**账号与权限 → API · MCP** 创建令牌。采样和运行实验选择 `run`，管理个人模板选择 `templates`。仅在确需管理第三方程序且账号获授权时添加 `programs`。
2. 通过 MCP 客户端的密钥管理功能，把 `POLARSIM_API_TOKEN` 注入 stdio 进程的环境变量。请勿将令牌放入对话、源码或提交到 Git 的配置。
3. 注册本地 stdio 命令。将下方路径替换成实际安装路径。若计算服务在另一台机器，在参数数组中追加 `"--server-url", "https://sim.example.org"`，换成自己的受信 HTTPS 服务地址。

```json
{
  "mcpServers": {
    "polarsim": {
      "command": "D:\\PolarSim\\app\\PolarSim.exe",
      "args": ["--mcp"]
    }
  }
}
```

**给 Agent 的第一条实验指令**，需要 `run` 权限。

> 先调用 `start_here`。用 `template_preview` 预检 `waveform-loopback` 模板，request 填 `{"revision":1,"start":false}`。把返回的 `sample_request` 分别传给 `bit_trace` 和 `signal_trace`，各取两帧。检查是否合计 250 个有效比特、每帧 36 个采样、零误码。解释填充位的作用。不要创建序列。

**让 Agent 开发新程序。**

> 阅读波形收发接入规范，用脚手架创建 `lab_bpsk` 波形程序，版本 `1.0.0`。增加每帧峰值功率输出并说明单位，提供中英文说明。执行静态检查，展示源码和程序包哈希。先停在这一步，暂不上传或运行新代码。

## 开发和导入新程序

程序包可声明版本、输入参数、输出统计量、自定义可视化和双语说明。信道既可以直接输出 LLR，也可以处理复数 I/Q 采样，因此四类程序提供了五种接口示例。

| 扩展对象 | 主要入口 | 可运行示例 |
| --- | --- | --- |
| 码设计 | `design`，可选批量 `encode` | [重复码](examples/programs/design/repeat_demo/1.1.0) |
| 直接信道 | `channel` | [二元对称信道](examples/programs/channel/bsc_demo/1.1.0) |
| I/Q 信道 | `propagate` | [复加性噪声](examples/programs/channel/iq_noise_demo/1.0.0) |
| 波形收发 | `layout`、`transmit`、`receive` | [BPSK 收发机](examples/programs/waveform/bpsk_iq_demo/1.0.0) |
| 译码器 | `build_decoder` 返回批量处理函数 | [软信息求和译码](examples/programs/decoder/sum_demo/1.1.0) |

先用 `program_search` 检索已有程序，再通过 `program_scaffold` 生成草稿。`program_check` 只做静态检查。审阅后，获授权的用户可以用 `program_stage` 和 `archive_sha256` 暂存对应程序包。在服务器上使用 `ImportProgram.cmd`，或明确启用受信任的本地 MCP 测试与安装。接入测试覆盖接口、可重复性、尾批次、正确性和吞吐量。内置程序受保护，第三方程序升级或卸载后，旧任务仍保留原先固定的运行版本。

> **执行第三方代码前请注意**
>
> 兼容性测试和已安装程序按主机进程的操作系统权限执行 Python，缺少沙箱隔离。请先审查完整代码包。仅在本机明确授权运行可信程序时开启 `--allow-local-programs`。远程 HTTP 可以暂存候选包，不能直接执行上传的代码。

[Agent 配置与权限](MCP.zh-CN.md) · [程序接入规范](PROGRAMS.zh-CN.md) · [波形与 I/Q 接口](WAVEFORMS.zh-CN.md) · [程序管理界面](docs/images/programs-zh-CN.png)

## 通过 HTTP 编写实验脚本

在本机启动服务，并为当前进程设置具有 `run` 权限的 `POLARSIM_API_TOKEN`。下面的 Python 示例会检查相同的无噪声回环，执行后不会创建任务。

```python
import json
import os
from urllib.request import Request, urlopen

def post(path, body):
    request = Request(
        "http://127.0.0.1:8787/api/" + path,
        data=json.dumps(body).encode(),
        headers={"Authorization": "Bearer " + os.environ["POLARSIM_API_TOKEN"],
                 "Content-Type": "application/json"},
    )
    with urlopen(request, timeout=30) as response:
        return json.load(response)

plan = post("templates/waveform-loopback/preview", {"revision": 1, "start": False})
sample = dict(plan["sample_request"], frames=2)
bits = post("signals/bits", sample)
iq = post("signals/trace", sample)
assert (bits["bit_total"], bits["bit_errors"], iq["geometry"]["samples"]) == (250, 0, 36)
```

正式启动时，请将原始模板请求与外层 `plan_hash` 一同传给对应的创建接口。修改任何设置后重新预检。详见 [HTTP API](API.zh-CN.md) 和 [OpenAPI 定义](polar_sim/static/openapi.json)。

## 复现实验与保存数据

PolarSim 会记录程序版本、采样设置和随机种子。可以暂停或恢复任务，为已完成的任务追加帧预算，并检查各统计量的实际覆盖范围。曲线支持导出 CSV、SVG、PNG 以及 Python 和 MATLAB 绘图代码。

已完成或已结束的任务可以压缩并导出逐帧记录，或只保留统计量。**删除原件不可逆。** 重建功能使用匹配的程序版本和采样元数据，重新生成并校验逐帧错误和诊断记录。请保留原程序并另做备份。如果需要 I/Q 原始向量，请另外下载采样预览的 NPZ 文件。

## 从源码运行

使用 Windows x64 与 CPython 3.12 x64。仓库提供 C++ 源码和四个已固定版本的原生扩展。开发实例请使用独立数据目录。

```powershell
git clone https://github.com/barryu9/PolarSim-Open.git
Set-Location PolarSim-Open
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-win312.lock
.\.venv\Scripts\python.exe verify_baseline.py
.\.venv\Scripts\python.exe launcher.py --self-test
.\.venv\Scripts\python.exe launcher.py --host 127.0.0.1 --port 8799 --data .dev-data
```

打开 [http://127.0.0.1:8799/](http://127.0.0.1:8799/)，从 `.dev-data/first_login.json` 读取该实例的初始化码。更多说明见[安装、备份和升级](OPERATIONS.zh-CN.md)、[开发与测试](DEVELOPMENT.zh-CN.md)、[验收记录](VALIDATION.md)和[发布说明](RELEASE-v3.1.1.md)。

## 许可证

PolarSim 自有代码按 [MIT 许可证](LICENSE) 发布。第三方组件沿用各自的许可，详见[第三方声明](THIRD_PARTY.md)。
