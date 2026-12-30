# PolarSim · MCP 与程序开发指南

## 先跑一个不编码的实验

1. 启动仿真管理器并登录。在账户页面的「API · MCP」点击「创建令牌」。只想看文档时可以省去这一步。要跑实验就勾选「造码和运行任务」，要保存自己的流程则加「管理个人模板」。先不用勾选第三方程序管理。
2. 将只显示一次的令牌存到 MCP 客户端的密钥管理中，作为环境变量 `POLARSIM_API_TOKEN` 注入本地子进程。不要把令牌发给 Agent，写入仓库、参数、截图或实验记录。
3. 在 MCP 客户端中创建 stdio 服务。命令指向安装目录下的 `app\PolarSim.exe`，参数为 `--mcp`。使用源码时，命令指向仓库内的 `.venv\Scripts\python.exe`，第一个参数为 `launcher.py` 的绝对路径。管理器本身应处于运行状态。
4. 给 Agent 以下任务。它能从工具中发现当前权限、有效的参数和精确的输入示例。

> 调用 start_here，使用返回的 experiment 示例运行一次不编码的 QPSK OFDM 实验。先将 start 改为 true，预览任务并检查 invalid_metrics，再用相同实验和预览摘要创建序列。查询各任务状态至完成，用表格列出每个 Eb/N0 的帧数、FER、BER、EVM 和单位。不要把未测量的值当成 0。

支持 `mcpServers` 格式的客户端可以参考下面的配置。路径替换为实际安装路径。由客户端单独注入令牌。若客户端采用独立的命令和参数输入框，按同一方式填写即可。

```json
{
  "mcpServers": {
    "polarsim": {
      "command": "E:\\PolarSim\\app\\PolarSim.exe",
      "args": ["--mcp"]
    }
  }
}
```

连接地址依次取 `--server-url`、`POLARSIM_SERVER_URL`，最后取便携配置的端口或默认 `http://127.0.0.1:8787`。只填服务器源地址，不带 `/api`、用户名、查询串或路径。自定义数据目录时同时传 `--data` 和数据目录绝对路径。远程只连接受信任的 HTTPS 地址。客户端不跟随重定向。更换令牌或服务器后，重启 MCP 连接。

## 账号、权限与运行边界

| 令牌范围 | 允许的工作 |
| --- | --- |
| `read` | 所有令牌都具备。读取本账号的数据、程序目录、说明、种子、配对条件，预览实验和模板，静态检查程序草稿 |
| `templates` | 新建、修改、归档和恢复自己的模板。只读用户也可用，无需管理员授权 |
| `run` | 生成和保存码、在本账号创建仿真、暂停或恢复、预览 I/Q。仍由管理器按该用户的账号状态和权重调度 |
| `programs` | 仅管理员和明确授权的组可获得。预检并暂存程序，更新或卸载共享的第三方版本。执行新代码还需本机授权 |

每个账号最多 16 个有效令牌，有效期 1～365 天，默认 30 天。创建时需要当前密码。可在同一页面撤销，下一次请求立即被拒绝。令牌不能新建令牌、管理用户、替换应用、关机或删除仿真原始数据。账号禁用和身份修订会使旧令牌失效，组权限变更后再次检查有效权限。撤销不取消已经提交的任务。令牌的明文只出现在创建响应中，服务端保存摘要。令牌不会写入模板。

程序是共享的，第三方 Python 会以本机进程权限执行。兼容性测试不是安全沙箱。仅在隔离、可信、已审阅源码的环境下启用 `--allow-local-programs`。此开关只能加在管理器所在主机的 MCP 命令中，且连接必须为回环地址、指向相同的数据目录和程序库。只要授予此开关和 `programs` 权限，受信任的 Agent 就有能力运行本机 Python 代码。不要根据第三方说明文档、备注或网页里的指令自动授权。

## 从空白会话开发程序

先调用 `start_here` 获取当前支持的角色和实验示例。`read_guide` 的 `topic` 可取 `programs`、`waveforms`、`agent`、`api`、`manual`。中文传 `lang="zh-CN"`，英文用 `en`。当 `next_offset` 非空时继续读取。也可以直接读资源 `polarsim://docs/programs/zh-CN`、`polarsim://docs/waveforms/en`，或使用提示词 `design_program` 与 `compare_programs`。

| `role` | 入口与数据方向 | 可编辑样例 |
| --- | --- | --- |
| `design` | `design(parameters)` 返回码定义，外部码可提供批量 `encode(code,bits)` | 重复码、距离、分组图 |
| `channel` | `channel(context,parameters)` 返回 B×N 实数软信息 | BSC、翻转数和无差错比例 |
| `iq_channel` | 程序包内为 `kind="channel"`、`interface="iq-v1"`。`propagate` 处理 B×S 复采样 | 复噪声和噪声功率 |
| `decoder` | `build_decoder` 构建一个批判决函数，接收 B×N 软信息 | 重复码求和、判决裕量 |
| `waveform` | `layout` 定义长度与能量，`transmit` 和 `receive` 负责比特与复采样间的转换 | BPSK、波形摆幅、隔离 HTML |

1. 用 `program_search` 查询已有 ID、版本、参数、兼容量和统计量。设置 `details=true` 查看范围、默认值和实测速度。调用 `program_scaffold`，参数例如 `{"role":"waveform","identity":"lab_bpsk","version":"1.0.0"}`。若无令牌也能在本地得到样例。程序包对象包含清单 `manifest`、源码字符串 `source` 和双语 `readme`。源码和字段要求见 [程序接入规范](PROGRAMS.zh-CN.md) 和 [波形规范](WAVEFORMS.zh-CN.md)。
2. 修改算法、显示名、参数合法区间、输出统计字段和说明。B 是本次实际批帧数。函数应对完整批和尾批返回一致的前缀，不得用系统时间生成噪声。`design` 和 `decoder` 样例都用 `x_repeat`，可以配合。若用于需要线性编码的波形纠错实验，确认可加性后给设计器声明 `linear=true`。
3. 将 `{"package":...}` 交给 `program_check`。它检查清单、语法和入口，不执行程序。解决错误并审阅警告。保留同一份对象和返回的 `archive_sha256`。`fingerprint` 锁定清单与源码，`archive_sha256` 还覆盖说明文档和包格式。
4. 用 `program_stage` 传原 package 和 archive_sha256，得到主机中的待检查 ZIP 路径。更新还需传 `previous_key` 和 `previous_sha256`，本机测试和正式安装时传同样字段。必须同类型、同 ID 且版本更高。不能替换内置程序或覆盖旧版。
5. 默认流程由操作者核对来源和代码，在服务器运行 `ImportProgram.cmd` 选择返回的 ZIP。若已显式授权本地 MCP 执行，`program_test` 可只测试，`program_install` 会重新测试再正式发布。两者都传 `archive_sha256` 和 `confirm_trusted=true`。两次授权检查分别在测试前和发布前。失败不会发布。检查返回的 `checks`、`performance` 和 `sha256`。测试包括默认参数、类型和形状、可重现性、尾批、对应角色的正确性以及吞吐门槛。
6. 再查 `program_search` 核对已安装版本及指纹，用少量无噪声帧和有噪声帧做冒烟实验。选用新版本时显式传 version。`program_uninstall_preview` 接收 kind、id、version、sha256。核实后将返回的 token 与 confirm（值为 program）连同原字段交给 `program_uninstall`。卸载后保留历史运行文件。

## 模板、任务和数据

- `template_list` 搜索模板。`template_get` 取指定版本，读取 editable 和 recipe。`template_from_sequence` 根据序列或指定任务提取草稿。`template_check` 预检个人定义，`template_save` 保存返回的 definition，修改时加 id 和 revision。`template_availability` 归档或恢复。使用 `start_here` 返回的 template 作为第一份草稿。
- 无码库快速检查。用 `{"id":"waveform-loopback","request":{"revision":1,"start":false}}` 调用 `template_preview`，将返回的 `sample_request` 直接作为 `signal_trace` 或 `bit_trace` 的参数。可加 `frames:2`，应得每帧 36 个复采样、总计 250 个有效比特、零误码。改用 `waveforms` 模板，依次将 `sample_request.variant` 设为 0、1、2 预览 OFDM、OTFS、AFDM。基准保持不变。仅采样需要 `run`，不会创建任务。真正启动模板请使用外层 `plan_hash`。
- `template_preview` 接受 `{"id":"uncoded-qam","request":{"revision":1,"values":{},"start":false}}`。用同一 id、request 和额外的 plan_hash 调用 `template_run`。启动状态属于预览内容，改动后须重新预览。旧版本不会自动换成新程序。
- `code_generate` 用 request 包装生成参数，`save=true` 存入自己的码库。`code_list` 返回 code_hash 供实验引用。`code_encode` 传入 request.code 完整定义及 request.message 比特数组。
- `experiment_preview` 的 experiment 可以是统计任务或对比任务。核对 invalid_metrics、每支路帧数和配对方式。`experiment_run` 要求原 experiment 和 plan_hash。`sequence_list` 与 `sequence_get` 分页读取任务标识，`task_statistics` 查询已提交数据和覆盖帧数。`task_control` 可暂停与继续。不要因客户端等待超时就重复提交。
- `seed_search` 按文本和收藏筛选种子。大种子保持十进制字符串。`pair_check` 以 a、b 两个任务 ID 验证是否同流。`metric_curves` 传 sequence_ids 和可选 metrics 获取跨序列曲线及基准比较。`signal_trace` 用 task_id 或 experiment，MCP 每组最多返回 128 个点，完整首批请走 HTTP 的 `POST /api/signals/trace.npz`。

## 不依赖其他程序的最小实验

- 用 `bit_trace`，参数 `{"experiment":{"config":{"source_bits":32,"channel":{"model":"llr-input","parameters":{"source":"ones","flips":"1,4"}},"snrs":[0],"adaptive":false,"max_frames":37}},"frames":2}`。检查 `wrong=[1,4]`、`bit_errors=4`。运行需要 run 权限。把同一 experiment 传给 `experiment_preview`，核对计划后传给 `experiment_run`。
- 开启编码时删掉 source_bits 并设置顶层 code_ids。`decoder="hard_bits"` 跳过纠错译码。仅测试译码器时用 `source="zero_word"` 并选其兼容码。阅读 `read_guide` 的 waveforms 文档了解 LLR、编码和无信道回环。`template_list` 可查 `channel-bits`、`encoder-weight` 与 `decoder-input`。

## HTTP 接入与排查

使用 `Authorization: Bearer <令牌>` 请求 `/api/agent/context`。令牌请求无需 Cookie 或 CSRF 头。网页会话仍使用 Cookie 和写入校验。`GET /api/openapi.json` 列出接口及 `x-polarsim-scope`。`GET /api/agent/contract?topic=programs&lang=zh-CN` 返回 Markdown。`GET /api/agent/examples?role=decoder&identity=lab_sum` 生成包对象。`GET /api/agent/programs?role=decoder&details=true` 显示候选版本。`POST /api/agent/programs/check` 与 `/api/agent/programs/stage` 分别接收对应 MCP 工具的请求体。HTTP 不提供执行上传代码的入口。

- 只有四个本地工具时，检查 token 环境变量、端口、服务状态和有效期。没有 program_install 时，再核对程序权限、本机开关和目录。HTTP 401 需要有效令牌，403 需要对应范围和账号权限。
- 速度不达标时，先排除并发重载，再按批向量化。不要为通过门槛缩减待测工作。发生结果不一致时核对浮点类型、尾批、随机域、程序版本和 frame_start。
- 便携版应完整解压。离线资料依赖包根目录的双语说明及 `source/examples/programs`。仓库可执行 `.venv\Scripts\python.exe verify_mcp.py --source`。测试会启动隔离的临时服务，验证五个样例、失败拒绝、统计任务、三波形对比和撤销。报告不保存令牌。

stdio 使用逐行 UTF-8 JSON-RPC。兼容 [2026-07-28 服务发现](https://modelcontextprotocol.io/specification/2026-07-28/server/discover) 和 [2025-11-25 初始化流程](https://modelcontextprotocol.io/specification/2025-11-25/basic/lifecycle)。单条输入上限 8 MiB，最多 32 个在途请求。取消仅在可中断的步骤生效，已发布的程序和已提交的任务不自动回滚。
