# PolarSim v3.1.1 HTTP API 参考

本机默认地址为 `http://127.0.0.1:8787`。除二进制上传、下载和 HTML 文档外，请求和响应使用 UTF-8 JSON。先读 [使用指南](HELP.zh-CN.md) 了解实验术语。使用 Agent 时可从 [MCP 指南](MCP.zh-CN.md) 或 `GET /api/agent/context` 开始。程序与批处理约定见 [接入规范](PROGRAMS.zh-CN.md)。末尾有可检索的完整 HTTP 接口目录。

## 会话、令牌与授权

首次安装推荐从登录页初始化。公开入口包括 `GET /api/health`、`GET /api/auth/status`、`POST /api/auth/setup`、`POST /api/auth/login` 和 `POST /api/auth/register`。只有开放注册时才能自行注册。新账号使用邮箱。旧版管理员尚未绑定邮箱时可先只提交密码。

```http
POST /api/auth/setup
{"token":"first_login.json 中的 setup_token","email":"admin@example.org","password":"替换为至少 10 个字符的密码"}

POST /api/auth/login
{"email":"admin@example.org","password":"替换为自己的密码"}
```

登录返回 `csrf` 和用户标识，并设置 `polar_session` Cookie。网页会话的写请求携带 Cookie 和 `X-CSRF-Token`。没有参数的普通 POST 也要传 `{}`。`POST /api/auth/logout` 结束当前会话。自动化脚本可以使用个人令牌，头部为 `Authorization: Bearer <token>`，按文末范围授权，仍受当前账号权限限制。不要把密码、令牌、Cookie 或初始化码放入 URL、示例文件与日志。跨机器访问时使用经过验证的 HTTPS 连接。

正常返回 HTTP 200，已受理的后台作业按接口返回 202。400 通常表示参数、快照或当前状态不适用。401 表示缺少有效登录，403 表示权限或校验未通过，404 表示对象不可见或不存在，422 表示路径、查询或请求结构错误。检查响应的 `error` 或 `detail`。创建请求在网络中断后先查序列，避免重复提交。

`GET /api/openapi.json` 提供接口和请求字段，`GET /api/code-schema` 提供规范码 JSON。`/api/docs?lang=en` 和 `/help?lang=en` 打开英文页面。语言选择不改变 JSON 字段和数值。

## Agent 与 MCP

在账户页面的「API · MCP」创建带有效期的个人令牌，将 `POLARSIM_API_TOKEN` 配置为本地 MCP 客户端的密钥环境变量，启动 `app\PolarSim.exe --mcp`。首先调用 `start_here`。源码版使用 `.venv\Scripts\python.exe launcher.py --mcp`。管理器应另行运行。默认可离线读取指南、生成样例和静态检查草稿。

令牌按读取、个人模板、运行任务和第三方程序管理分别授权。服务器端只做程序草稿预检和暂存。仅当在本机明确允许受信任代码运行时才使用 `--allow-local-programs`，仍须有程序管理权限。`GET /api/agent/context` 可查实际权限。详见 [MCP 配置、五种开发样例和接入排查](MCP.zh-CN.md)。

### 无需码库的首次 API 调用

登录后用下列脚本预览受控输入。先在账户页生成带 `run` 权限的令牌，保存在本机进程的 `POLARSIM_API_TOKEN` 环境变量。脚本不会创建任务。

```python
import json
import os
from urllib.request import Request, urlopen

def submit(route, body):
    req = Request("http://127.0.0.1:8787/api/" + route,
                  data=json.dumps(body).encode("utf-8"),
                  headers={"Content-Type": "application/json",
                           "Authorization": "Bearer " + os.environ["POLARSIM_API_TOKEN"]})
    with urlopen(req, timeout=60) as response:
        return json.load(response)

experiment = {"config": {"source_bits": 32, "snrs": [0], "adaptive": False, "max_frames": 37,
                         "channel": {"model": "llr-input", "parameters": {"source": "ones", "flips": "1,4"}}},
              "start": False}
plan = submit("experiments/preview", experiment)
assert plan["tasks_count"] == 1 and not plan["invalid_metrics"]
trace = submit("signals/bits", {"experiment": experiment, "frames": 37})
assert (trace["bit_errors"], trace["bit_total"]) == (74, 1184)
```

创建实验时再调用 `submit("experiments", dict(experiment, plan_hash=plan["plan_hash"]))`。`start=false` 让任务停留在暂停状态。`plan_hash` 核对预览到提交之间的变化，同一请求重复调用仍可产生多个实验。

## 统计、对比与可选程序

在「新建序列 → 自由组合」选择统计或对比任务。信道编码、波形收发、物理信道和纠错译码分别开关。预览时，流程图按实际路径标出全零参考、硬判决和统计基准。模板编辑器使用相同开关。

- 仅做波形时，关掉编码与译码，输入每帧位数。保留信道可选 I/Q AWGN、平坦衰落或双径，关闭信道则走无噪声回环。可直接使用「仅波形 · 无噪声回环」「未编码 QAM」或「OFDM / OTFS / AFDM」模板。
- 只开物理信道，普通 LLR 信道用全零参考字和硬判决。此路径沿用快速采样器。选择码会设置码长、码率与译码结构，不执行随机消息编码。
- 同时关闭波形和物理信道，可用「仅编码 · 码字重量」或「仅译码 · 指定 LLR」。选择随机、全 0 或全 1 消息时实际运行已选编码器。选择全零码字直接跳过编码。翻转位置从 0 开始，每帧相同。LLR 绝对值是软信息强度。此方式不测噪声曲线，只用一个实验点，建议固定帧数。
- 关闭译码时，以发送的 N 位为 BER 分母，排除波形填充。启用纠错译码时，以净信息位为分母。内置纠错译码器要求兼容码，第三方程序可声明支持 `x_uncoded`。比较任务禁止混用两种 BER 基准。

`POST /api/experiments/preview` 与 `POST /api/experiments` 继续使用同一请求。`source_bits` 与非空 `code_ids` 互斥。`waveform` 可省略，省略信道仍按原规则默认为 AWGN。要明确跳过物理信道，有波形选 `iq_loopback`，无波形选 `llr-input`。例如 `{"config":{"source_bits":32,"channel":{"model":"llr-input","parameters":{"source":"ones","strength":12,"flips":"1,4"}},"snrs":[0],"max_frames":37,"adaptive":false},"start":false}` 每帧两处硬判决错误，37 帧共 74 / 1184 个错比特，BER 为 0.0625。

`POST /api/signals/bits` 或 MCP `bit_trace` 接受 `task_id` 或 `experiment`，可附 `frames` 1～64。返回首帧前 256 位、接收 LLR、首批各帧重量与译码前错比特。`POST /api/signals/bits.npz` 导出预览帧全部位，不提交任务数据。

统计任务可观察 FER、BER、译码前 BER、SER、EVM、PAPR、采样数、信道功率与耗时。对比任务可共用条件，选择一个基准并切换统计量。FER / BER 图新增 I/Q SNR 横轴，按净信息位与实际发送复采样数换算。Eb 包含前缀和填充，回环无采样信噪比。这里使用独立帧、理想同步和已知信道。
**创建前采样**　将 `{"revision":1,"start":false}` 发给 `POST /api/templates/waveform-loopback/preview`。把响应中的 `sample_request` 对象作为整个请求体，直接发给 `POST /api/signals/bits` 或 `POST /api/signals/trace`，也支持两个 `.npz` 端点。需要 `run` 权限。可在请求体顶层加 `frames`（1～64）。统计实验采样第一个任务，对比实验默认采样基准。改用 `waveforms` 模板，可在 `sample_request` 顶层设 `variant` 为 0、1 或 2，分别预览 OFDM、OTFS 和 AFDM 的第一个点。指定单个任务或统计实验时省略 `variant`。预览不会创建序列。启动模板时使用模板预检响应最外层的 `plan_hash`，内层 `experiment.plan_hash` 用于复核采样。修改设置后请重新预检。

`POST /api/experiments/preview` 预览统计或对比任务，`POST /api/experiments` 可带回 `plan_hash` 确认。`POST /api/signals/trace` 和 `/api/signals/trace.npz` 接受 `task_id` 或完整统计或对比请求 `experiment`，可指定 `frames`。详见 [波形操作、物理约定、请求示例和批处理接口](WAVEFORMS.zh-CN.md)。

详细请求、几何关系、物理假设与完整脚本参数见 [波形与信号接口](WAVEFORMS.zh-CN.md)。`POST /api/signals/trace` 的 `samples.tx` 和 `rx` 是首帧最多 1024 个 [I,Q]。可用时，`reference` 和 `estimated` 展示本批最多 2048 个符号。`POST /api/signals/trace.npz` 下载完整预览批次。两种预览均不提交样本。

## 模板、版本与启动参数

每个人无需管理员授权就能保存、复制和编辑个人模板。内置模板请先复制。打开「详情」切换历史版本、导出 JSON 或归档，归档后可以恢复。模板 JSON 只含参数和版本引用，不包含码文件、程序源码、样本或权限。导入后先核对本账号下的码和本机程序。编辑、归档不改变既有任务。序列备份保留来源模板标识和版本，个人模板库需另外导出保存。运行任务及安装外部程序分别遵循原有权限。

|请求|内容|
|---|---|
|`GET /api/templates`|本账号的内置与个人模板摘要，包含任务类型、程序、统计量、可改字段、版本和归档状态。|
|`POST /api/templates/check`|提交模板定义，返回规范化的 `definition`、`preview`、`options` 和 `open_code`。检查 `preview.invalid_metrics` 是否为空。|
|`POST /api/templates`|提交定义创建模板。更新时同时传 `id`、最新 `revision`，保存为新版本。|
|`GET /api/templates/{id}?revision=1`|省略查询参数时取最新版本。返回 `history` 和 `latest`。|
|`POST /api/templates/from-sequence`|传 `sequence_id` 和可选的 `task_id`，返回待编辑定义，不创建或运行任务。|
|`POST /api/templates/{id}/availability`|传最新 `revision`、布尔 `archived`，归档或恢复。|
|`POST /api/templates/{id}/preview` 和 `/create`|用同一个请求体依次预览和新建，第二次在顶层追加返回的 `plan_hash`。调用 create 需要计算权限。|

可直接提交 `{"name":"QPSK","recipe":{"task_type":"statistics","config":{"source_bits":128,"waveform":{"model":"single_carrier"},"snrs":[0,2],"adaptive":false,"max_frames":1000,"seed":"724"}},"editable":["snrs","seed","budget"]}`。`recipe` 采用 `/api/experiments` 的统计或对比结构，省略预约、基准任务、逐点覆盖和预览摘要。`schema_version` 为 1。可选 `note`、`pins`。定义不超过 64 KiB。留空码槽时 `editable` 必须包括 `code_ids`。存入的程序指纹在启动前再次核对。

启动示例 `{"revision":1,"start":false,"values":{"snrs":[1,2],"seed":"9223372036854775807","budget":{"max_frames":256}}}`。顶层可设置名称、优先级、备注、描述和预约 Unix 秒。`values` 只允许 `editable` 列出的键。`code_ids`、`list_sizes`、`snrs`、`metrics` 用数组，共用码的对比只选一个码。`batch` 传 `chunk_size,batch_size`，`budget` 传帧数和停止条件的变更，对比只接受 `max_frames,alpha`。其他键包括 `source_bits,timing,decoder_parameters,channel_parameters,waveform_parameters`，参数对象替换原对象。只传实际需覆盖的组。

## 对比任务与统计绘图

在「新建序列 → 对比任务」选译码器与 L、信道、码设计或组合方案。选择 2～16 个方案，标出一个基准。公共条件只需填一次。各方案按相同的信噪比点、种子、固定帧预算、批量和提交块运行。勾选「相同随机样本」会额外核对 N、净信息位、信道和随机流。跨信道或不同码率请选择「仅同种子」，不能据此做逐帧配对。多普勒实验请使用完整片段的整数倍。每个序列最多 2000 个任务。对比创建后可以整体暂停、续跑、备份、归档，不能单独改预算、删一个点或追加方案。

做耗时对比时建议预热 1 次、测量 3 次并保持独占轮换。每个提交块使用同一专用 worker，等待其他仿真批次结束后才开始，按块号和信噪比索引轮换起始方案。进程模式固定一个逻辑核心，线程模式使用同一线程。其他用户在测量块之间仍按权重调度。外部程序负载、硬件温度和中途变更资源仍可能影响结果。推荐固定硬件、资源模式和批量，重复整个实验。常规统计任务默认沿用原并行调度。

在对比序列点「查看对比」，普通序列用「更多操作 → 统计量曲线」。跨序列绘图中勾选已存任务曲线再点「统计量对比」。可切换输出、基准、差值、比值、线图、单点柱形、对数轴及实时刷新。只显示同名、同单位、同聚合方式的公共统计量。原值与覆盖随已提交帧更新，差值和比值要求双方完成、同点、同帧数、完整覆盖。固定码属性无需等待仿真。分母为零或缺失时显示横线，对数轴隐藏非正值。自由跨序列比较不会自动建立同流或控制变量条件。可导出 CSV、SVG、PNG、Python 与 MATLAB。旧 FER / BER 绘图与配对明细继续可用。

接口先用 `POST /api/comparisons/preview`，例如 `{"axis":"decoder","common":{"code_id":"替换为码哈希","snrs":[1,2],"max_frames":10000,"timing":{"warmup":1,"repeats":3}},"variants":[{"label":"SC","list_size":1},{"label":"SCL","list_size":4}],"baseline":0,"metrics":["decoder.time_us","FER","BER"],"isolated":true,"fairness":"paired","start":false}`。确认 `invalid_metrics` 为空，将 `comparison.plan_hash` 作为顶层 `plan_hash` 随原请求发给 `POST /api/comparisons`。`axis` 支持 decoder、design、channel、pipeline，`fairness` 支持 paired 或 seed。`GET /api/comparisons/{id}` 提供实时结果，`GET /api/statistics/curves?sequences=id1,id2` 可列跨序列数据，或 POST 到同一路径提交 `curve_ids` 数组。

## 统一输出、耗时与覆盖

普通仿真任务自动归为统计任务。任务详情打开「输出统计」，按关键词和来源查看 FER、BER、FER 置信区间、码参数、程序自定义量与 SCL 诊断，支持导出统计 CSV。在「程序可视化」选择码设计、信道或译码器。内置星座图展示理想符号位置。缺失数据与零分母显示横线。SCL 分项占比的分母是有诊断记录的错误帧数，部分标志可重叠。逐帧位置、PM、似然等明细仍在 SCL 诊断和逐帧导出里。

新建任务展开「输出统计与耗时」。默认不计时。勾选后可对每个提交块首批做 0～10 次译码预热，对每个输入批次做 1～20 次计时译码。单调时钟测量工作进程中程序及其适配与输出检查耗时，排除调度、首次构建、预热、重复结果核对、稀疏记录整理、落盘与绘图。信道只生成一次。帧数不因重复调用增加。截断时仅把整批调用计入耗时，统计覆盖可能少于已提交帧数。平均微秒每帧按所覆盖帧及重复次数折算。硬件、线程竞争与缓存会影响结果，日常并发任务的耗时只宜作参考。归档、备份和重建保留原始耗时。

新程序使用清单 `outputs` 和 `batch:"numpy-v1"`。详见「程序管理 → 接入规范」及 `PROGRAMS.zh-CN.md`。所有新安装需通过批接口与实测速度验收，旧任务继续按其原指纹运行。

API 可在 `config.timing` 传 `true`（零次预热、一次测量）或 `{"warmup":1,"repeats":3}`。`GET /api/statistics` 列出标准指标，`GET /api/tasks/{id}/statistics` 返回任务的字段、单位、值、覆盖帧数与完整性。`GET /api/tasks/{id}/statistics.csv` 与 `GET /api/sequences/{id}/statistics.csv` 导出长表。`POST /api/programs/preview` 接受 `kind,task_id` 或 `kind,id,version,parameters` 和可选 `code_id,list_size,snr`。

## FER、BER 与 SCL 错误分析

`points` 的 `BER` 缺失时是 null。`ber_complete=false` 表示仅有部分帧具备计数。仅以 `bit_errors / bit_total` 计算 BER，历史空缺不补零。有纠错译码时分母通常是 `ber_frames × payload`，硬判决使用 `ber_frames × N`。`bit_reference` 指示统计基准。FER 的自适应置信序列不代表 BER 的置信区间。

所有结果 CSV 新增 EsN0_BPSK_dB、EsN0_QPSK_dB、BER、bit_errors、bit_total、ber_frames、ber_complete。EsN0_dB 仍表示 BPSK。QPSK=EbN0_dB+10log10(2*payload/N)。导入 CSV 可只有 FER 或 BER，至少一种有值。
绘图 snapshot.metric 为 fer（缺省）或 ber。axes.xaxis 为 eb、es（BPSK）、es_qpsk 或 sample（波形名义采样 SNR）。BER 模式 points.fer 为绘图纵坐标值，bit_errors/bit_total 保留实际计数，frames 为 BER 覆盖帧数，ci_known=false。代码与配套 CSV 的 metric/value 指明实际纵轴。BER 模式 FER 列留空。axes 的范围及缩放边界独立保存，绘图方案新增 ber_axes，缺省采用自动范围。

GET /api/tasks/{task_id} 及序列详情的任务 points 可包含 SclDiagnostics 字段。旧数据缺失时不补零。累计导出 CSV 新增 scl_frames、scl_errors、scl_pruned、scl_competition、scl_ml_higher_than_truth、scl_metric_misselection、scl_selected_ml_higher、scl_pm_ties、scl_crc_empty_list、scl_complete。定义、重叠关系、覆盖范围及真实 BI-AWGN 似然单位见使用指南的 SCL 诊断部分。

GET /api/tasks/{task_id}/scl-errors.csv 下载已提交 chunks 快照中的逐错误帧记录，需登录。包括 task_id、code_hash、snr_index、EbN0_dB、L、seed、chunk、frame_in_point、frame、cause、first_pruned_bit、flags、valid_paths、selected_pm、truth_pm、selected_log_likelihood_ratio、best_valid_log_likelihood_ratio、cause_name、独立标志列及 scl_kernel_sha256。cause=1 为剪枝，2 为终端竞争。first_pruned_bit=-1 表示发送路径保留至终端。flags 位掩码为 1:合法候选似然高于发送码字。2:合法列表最佳似然高于选中候选。4:选中合法候选似然高于发送码字。8:终端 PM 与保留的发送路径相等。16:终端 CRC 合法列表为空。无合法路径时 best_valid_log_likelihood_ratio 留空。发送路径已剪枝时 truth_pm 留空。

逐帧 CSV 按提交快照读取，导出期间任务可以继续运行。未提交/后提交的批次不包含在该次导出中。服务器逐 chunk 写临时下载文件，导出结束自动清理，避免把全部错误帧加载到内存。无诊断数据时只导出表头。原始明细不可读时请先还原归档或重建，旧删除任务可能返回 400，累计结果仍可导出。所有原有 JSON/NPZ 和历史 CSV 保留。

## 程序兼容性、更新与卸载

“程序管理”支持码设计、波形、信道和译码程序的搜索、说明、收藏、备注、停用及导入。使用 `GET /api/programs` 查看版本，`GET /api/programs/contract` 查看接入规范。`POST /api/programs/import` 接受单个 ZIP，最多 3 MiB。先在服务器审阅源码，并通过 ImportProgram.cmd 的兼容性测试。已建任务固定原版本。迁移时单独备份 programs 目录。
在“码生成器”选择 IRA-LDPC，设置码长、维数、度数和构造种子，可查看校验矩阵与校验方程。使用 ldpc_minsum 译码，L=1，迭代次数和归一化因子可调。极化码仍沿用原工作流程。

「程序管理」里，四类内置程序随应用升级，不能单独更新或卸载。管理员可停用某一版本，限制新建任务。第三方程序的导入、更新和卸载仅对管理员和有导入权限的组开放，影响共享程序库。

- 更新时选择同一类型、同一 ID、版本高于本机该程序所有版本的 ZIP。浏览器只预检和暂存。核对来源及代码后，在服务器运行 `ImportProgram.cmd` 完成兼容性和速度测试，再点「重新扫描」。新旧版本并存。新任务可以选新版，原任务和模板保持原来的版本。
- 卸载时核对程序名、版本和指纹，勾选确认。所有账号的新建列表都会移除此版本。引用它的模板需重新选版或恢复原版。已保存的独立码定义仍可使用，需要外部编码器的波形新任务要有对应版本。
- 卸载保留运行文件供旧任务续跑、导出和归档重建，无法释放这些文件占用的磁盘空间。恢复时导入原始清单、源码和附带说明，重新验收。改过内容必须换版本号。迁移时请另行备份完整的 `programs` 目录，包含 `compatibility.json` 和可选的 `registration.json`，不要自行改写。

接口 `POST /api/programs/import` 接收 ZIP。可同时提供查询参数 `previous_key` 和 `previous_sha256` 预检更新。卸载先用 `POST /api/programs/uninstall/preview` 提交 `kind,id,version,sha256`。同一会话在 180 秒内向 `POST /api/programs/uninstall` 提交原字段、返回的 `token` 及 `confirm`（值为返回的 `program`）。确认仅生效一次。

## 码生成、导入和编辑

管理器生成的码可以在 `metadata.construction.valid_for_code_hash` 中记录原构造标识。与当前 `code_hash` 不一致时，界面将原构造标为历史信息。eBCH 距离下界还会核对 `distance_certificate.valid_for_code_hash`。导入的元数据仅供说明，不参与科学身份或采样校验。

| 接口 | 用法 |
|---|---|
| GET /api/codes | 当前码库，科学哈希为 identity |
| POST /api/codes | `{"json":单码/数组/JSON文本}`，可选 name、description。整批重复时不导入 |
| POST /api/codes/normalize | `{"code":对象}` 或 `{"json":文本}`，解析并规范化，不保存 |
| POST /api/codes/save | json/code 加可选 original_id，修改既有码。省略时新建并查重 |
| GET /api/codes/{hash}/export | 规范码 JSON |
| POST /api/codes/generate | N、payload、method、family 和必要参数，可选 save=true |

method 为 pw、rm_pw、bec、ga、rm_ga、5g。PW/RM-PW 使用 beta，BEC 使用 erasure_probability，GA/RM-GA 使用 design_snr_db。GA 按 payload/N 的 BI-AWGN 初始均值 4R×10^(EbN0/10)。family 仅选择冻结模板，polar 全零，pac 需要 pac_generator，polar_subcode 使用 expressions。所有信息位方法都可用于各类模板。

5g 信息位支持 N=32/64/128/256/512/1024，采用 TS 38.212 通用可靠性序列，不包括具体信道冻结排除、交织、PC 位、CRC 掩码、速率匹配及母码长度选择。5G profile 与 PAC 组合不代表完整标准 NR 编码。metadata.construction.full_nr_chain=false 明确标记范围。

- GET /api/crc-suggestions?width=24，返回 width、options（name、polynomial、expression、source）、note。

## 极化码的规范 JSON

```json
{
  "schema_version": 1,
  "name": "因果冻结示例",
  "description": "所有码使用同一表达方式",
  "created_at": "2026-10-08T00:00:00Z",
  "N": 8,
  "payload": 4,
  "profile": [1, 3, 5, 7],
  "support": {"4": [1, 3], "6": [3]},
  "crc": null
}
```

profile 是自然 Polar 输入索引，从 0 开始。非 profile 位置全部冻结。support 的索引数组表示异或，未列出的冻结位等于 0。允许导入更早冻结位引用，规范输出消元到更早信息位。也可用 `expressions` 文本，`u[4] = u[1] ^ u[3]`。不支持常数 1、非因果约束、约束信息位或非线性关系。

传统 Polar 是 support 为空的特例。PAC 可以输入 `pac_generator=[1,0,1,1,0,1,1]`，随后展开为同一套 support。如果同时给出 support，必须完全一致。规范输出中的 family 自动推导，仅是显示标签。检测到完全等价的卷积时输出 pac_generator 简写。表示切换不改变科学哈希。显式 PAC 生成器支持长度到 N，自动识别只在完整关系通过核验后提供提示。

规范输出自动补充 K、rate、family、frozen_convention、profile_hash、support_hash、code_hash。frozen_convention 固定为 causal_linear_GF2_missing_is_zero。schema_version 仅为 1。

CRC 为 `{"width":8,"polynomial":"0x107"}`，也可输入 x^8+x^2+x+1。支持 1～32 位，非反射，初值/终值异或为零，完整多项式包含最高项与常数项。K=profile 数量，payload+CRC width=K。无 CRC 时 payload=K。

哈希算法为 SHA-256，使用按键排序、无空白、ASCII 转义 JSON，profile_hash 对 `{N,profile}`。support_hash 对 `{N,columns_hex}`，columns_hex 为展开约束的十六进制掩码。未启用系统码和位反转时 code_hash 对 `{N,profile,columns_hex,payload,crc}`。名称、描述、时间、family、生成提示和 metadata 不改变科学身份。相同构造不能重复保存。

码 JSON schema_version 仍为 1，新增可选 systematic=false、bit_reversal=false、systematic_positions（K 个输出索引）。关闭两项时保持旧 code_hash。systematic_positions 仅在 systematic=true 时有效，子矩阵须可逆。消息位包含 CRC。BER 仅统计 payload 个净信息位。
- POST /api/codes/from-matrix，{matrix,name,systematic,bit_reversal,crc}。matrix 是 K×N 二进制数组或 Z 文本。检查满行秩并返回因果规范码，K 由行数决定、payload=K-CRC.width。
- POST /api/codes/encode，{code,message}。message 是 K 个二进制位（调用方预先附加 CRC），返回 codeword、systematic_positions、bit_reversal。输出使用 F 的 Kronecker 幂，bit_reversal 对输出索引重排。

## 扩展 BCH 构造

POST /api/codes/generate 接受 family="ebch"。这是生成请求的模板名，返回码的 family 仍由 profile/support 自动推导为 polar、pac 或 polar_subcode，schema_version=1 保持兼容。

```json
{"family":"ebch","N":1024,"payload":512,"ebch_distance":28,"method":"ga","design_snr_db":2,"ebch_polynomial":"0x409","bit_reversal":true,"systematic":false,"save":false}
```

ebch_distance，偶数，2～N，默认28，指定严格距离下界。ebch_polynomial，完整本原多项式，包含最高项和常数项，接受整数、0x字符串或空值。空值按长度自动选择。位排列跟随实际输出 bit_reversal，输出位置对应标准二进制数序的有限域元素。method 支持既有全部六种排序。未指定时 eBCH 默认 ga，其他旧模板默认保持不变。目标 K 含 CRC。母码维数不足、本原元无效或同时提供非空自定义 expressions/PAC 时返回400。生成后可在编辑器自由修改。

metadata.construction 记录 template、reference、design_distance、parent_dimension、parent_check_rank、primitive_polynomial、field_basis、code_locators、polar_transform、moment_exponent_range、mother_free_positions、additional_zero_frozen_positions、dynamic_frozen_count、dynamic_terms、basis_optimized=false、distance_lower_bound、exact_minimum_distance=null。distance_certificate.valid_for_code_hash 绑定本次规范生成码。若科学哈希变化，旧证书失效。母码选择和有限域基不参与当前数据目录迁移，历史任务快照与原始 chunks 保持不变。

## 经典 LLR 信道与批量扫描

信道属于 SimulationConfig，不写入码 JSON。单一信道在 config.channel 设置。缺省或 {"model":"awgn"} 规范化后不增加旧 config 字段。任务不可变 config.channel 保存完整参数、csi=perfect、modulation=bpsk、normalization=unit_mean_power、sampler=flat_coherent_bpsk_v1 及 sampler_sha256。归一化针对总体平均功率，横轴是平均净信息 Eb/N0。

```json
{
  "code_ids": ["填写码库中的完整 code_hash"],
  "list_sizes": [8, 32],
  "config": {
    "snrs": [0, 2, 4], "seed": "123456", "adaptive": true,
    "channel": {"model": "shadowed_rician", "K_dB": 10, "m": 1,
                "fading": "block", "block_symbols": 128}
  },
  "start": false
}
```

也可在 BatchRequest 顶层传 channels 数组（1～32 项），与码、L、SNR 做笛卡尔积。此时不能同时传 config.channel。例，channels=[{"model":"awgn"},{"model":"rayleigh","fading":"frame"},{"model":"rician","K_dB":10,"fading":"frame"}]。原有 preview/batch 路由保留。每个序列最多 2000 个任务，拒绝相同码/SNR/L/规范信道的重复任务。AWGN 及 B=1/B=N 的等价表达也会判重。不同信道不影响全局资源池。

model 支持 awgn、rayleigh、rician、shadowed_rician、nakagami。fading 支持 frame（默认）、symbol、block。block_symbols 仅 block 有效，整数 1～N，尾块可不足长度。帧间独立。K_dB 仅 Rician/Shadowed Rician 有效，-60～60，默认 10。m 仅 Nakagami/Shadowed Rician 有效，默认 1，范围分别 0.5～1000/0.01～1000。K_dB=0 是线性 K=1。默认值不是标准环境预设。AWGN 只接受 model。未知/无效参数、未实现的 CSI/调制设置返回 400。v1.4.0 的 QPSK / Doppler 参数见下一节。

GET /api/tasks/{id} 新增派生 channel_id/channel_label，不改写科学快照。GET /api/plot-curves 按码/L/译码器/channel_id 分曲线，并包含 channel、channel_id、channel_label。旧 AWGN 曲线 ID 保持。新曲线追加信道身份。CSV 导出追加 channel_model、channel_id、channel_label、channel_fading、channel_block_symbols、channel_K_dB、channel_m、channel_csi、channel_modulation、channel_normalization、channel_sampler、channel_sampler_sha256、channel_json。旧字段位置不变，旧 BER/诊断缺失仍留空。export-selected ZIP 按码/L/信道分别生成 CSV。

绘图 snapshot.curves[].channel 可携带规范信道配置。Python 内嵌代码保留配置对象，MATLAB 内嵌代码保留 channel_json/channel_label。CSV 模式的配套文件同样包含参数，两种语言读取时保留它们。CSV 导入通过 channel_json 区分信道，旧 CSV 缺失时按 AWGN。绘图只读取元数据，不执行未知的历史采样器。真实任务续跑须匹配采样器 SHA-256。

采样使用 SeedSequence([seed,rng_snr_index,chunk,0x504f4c43]).spawn(3) 后创建 PCG64，分别用于实高斯噪声、复高斯散射及 Gamma 功率。rho=10^(EbN0/10)、R=payload/N，全零 BPSK 的物理 LLR 是 4*R*rho*|h|²+sqrt(8*R*rho)*|h|*z，z 为标准正态。译码器延续原有 1/(2R) 缩放，诊断似然乘回 2R。噪声不按瞬时 |h|² 改变强度。Shadowed Rician 中平均散射功率为 1/(K+1)、平均 LOS 功率为 K/(K+1)，LOS 功率服从 Gamma(m,Omega/m)。采样器源码 fading_v1.py 应保持不可变。新算法使用新文件及版本号，不能把更改后的实现接续到原任务。

## 调制与多普勒

新 Channel 增加 modulation="bpsk"|"qpsk"（默认 bpsk）。AWGN QPSK 使用 {"model":"awgn","modulation":"qpsk"}。BPSK AWGN 缺省身份继续不写 channel。

例如 config.channel={"model":"rician","modulation":"qpsk","fading":"doppler","K_dB":10,"symbol_rate_hz":1000000,"max_doppler_hz":1000,"los_doppler_hz":200,"episode_frames":16,"sinusoids":32}。

时间参数仅 Doppler 模式有效。LOS 参数仅 Rician/Shadowed Rician。Fs=1～1e9，fd=0～Fs/4，|LOS|<=Fs/4，episode_frames=1～1024，sinusoids 为 8～128 偶数。归一化固定 csi="perfect"、frequency_compensation="perfect"，temporal_model 为 gaussian_sos_jakes_quadrature 或 Nakagami 的 gaussian_copula_sos。新任务冻结 sampler="flat_coherent_iq_v2" 和源码 SHA。旧 BPSK 配置继续 flat_coherent_bpsk_v1。QPSK 的 block_symbols 上限为 N/2。

run_chunk 额外接收 start_frame（绝对累计帧位置）。v2 chunk 标记包含 start_frame。跨帧相关片段长度>1 时还包含累计 temporal_after，恢复时先核对连续前缀，完整校验从 npz 错误位图重算。task.points 增加 confidence_basis、independent_episodes、confidence_frames、incomplete_episode_frames。结果和绘图 CSV 追加以上置信字段，以及 symbol_rate_hz、max_doppler_hz、los_doppler_hz、episode_frames、sinusoids、temporal_model、frequency_compensation。完整 channel_json 保留于 Python/MATLAB 的内嵌和 CSV 模式。

码 JSON 和任务 schema_version 继续为 1，数据更新仅追加新 chunk、版本化结果和可重建统计。科学模型假设及停止规则见使用指南的信道章节。

## 创建序列、批量任务与实时读取

```http
POST /api/sequences
{"name":"N1024 比较","description":"独立实验","priority":0}

POST /api/sequences/{id}/tasks/batch
{
  "code_ids":["完整 code_hash"],
  "list_sizes":[32,256],
  "config":{
    "snrs":[1.5,1.75,2.0],"seed":"2026100587000000",
    "decoder":"scl_fast","chunk_size":5000,"batch_size":5000,
    "min_frames":50000,"max_frames":20000000,
    "extended_max_frames":50000000,"auto_extend":true,
    "alpha":0.05,"relative_halfwidth":0.2
  },
  "start":true,"priority":0,"scheduled":0
}
```

响应是 码或源比特定义 × list_sizes × channels × snrs 的单点任务数组，批量提交标记保证原子可见。每任务一种码或源比特定义、一个 SNR、一个 L，序列最多 2000 个任务，按码、SNR、L、信道与译码配置排重。可用 snr_start、snr_stop、snr_step 替代 snrs，最多 200 点。两种方式互斥，同时提交返回 400。页面通过 SNR 输入方式二选一。seed 为 0～2^63-1 的十进制字符串。L 为已注册译码器允许的 1～1024。SNR 为 -20～40 dB。start=false 保存为暂停，scheduled 为 Unix 秒。

GET /api/sequences 返回摘要。GET /api/sequences/{id} 返回任务和速度/ETA。POST /api/sequences/{id}/update 改名称、描述、优先级。网页 `/sequences/{id}` 是可刷新和直接打开的独立页面。

POST /api/sequences/{id}/pause、resume 和 /api/tasks/{task_id}/pause、resume 使用 `{}`。运行/排队可暂停，暂停/失败才可续跑。正在暂停必须等待。GET /api/tasks/{task_id} 返回快照、预算和计数，POST /api/tasks/{task_id}/priority 调优先级。

- POST /api/sequences/{identity}/tasks/preview，与 tasks/batch 相同请求体，无磁盘写入。返回 sequence_name、tasks 每项 index/code/config/name 及调度信息。overrides={"0":{"adaptive":false,"max_frames":50000}} 逐行覆盖。确认后以同一请求体调用 tasks/batch。

- GET /api/live/sequences 返回已提交状态的轻量汇总。GET /api/live/sequences/{identity}?since=N 返回版本、任务增量与删除项。full 为 true 时整体替换客户端列表。
- 新建与预览批次可提交 baseline_task_id。config.stop_rule 可取 relative 或 fer_upper，后者需要 config.fer_target。

增量响应中的 `removed` 按任务 ID 删除。将 `tasks` 按 ID 更新或插入。`full=true` 时替换整个集合。采样帧数保存在 `points[].frames`，在途帧不计入。重连或更换序列时从完整结果开始。

## 预算、修订与停止条件

```http
POST /api/sequences/{id}/budget
{
  "task_ids":["task_20261008153210602"],
  "expected_revisions":{"task_20261008153210602":0},
  "budget":{"min_frames":50000,"max_frames":30000000,"extended_max_frames":50000000,"auto_extend":true}
}
```

省略 task_ids 调整全序列。单任务也可 POST /api/tasks/{task_id}/budget。budget 只接受示例字段及 adaptive，可仅提交需要改变的字段。expected_revisions 可用于防止并发覆盖，每次成功增加 budget_revision。

预算与采样身份分离，保持 seed、SNR、L、batch、内核、码和精度不变。要求 min_frames ≤ max_frames ≤ extended_max_frames，当前阶段上限不能小于已提交帧数。减少时停止多余分配，在途结果按新上限截断。已提交样本不删除。增加后已结束且未收敛的点自动排队，暂停点仍暂停。想至少跑到指定帧数时同时提高 min_frames。

- SimulationConfig 的 adaptive 默认 true。false 时 min_frames=1、auto_extend=false、extended_max_frames=max_frames。固定模式达到 cap 后 status=fixed_complete。预算接口也接受 adaptive。
- 点统计增加 confidence_level=1-alpha、absolute_halfwidth、relative_halfwidth，保留 anytime-valid confidence_sequence、precision_met。固定模式 precision_met 不作为停止规则。

## 命名、备注、种子与配对

接口支持 `GET /api/naming`，`POST /api/naming` 传入 `rules` 对象和可选 `save:true`。创建序列可传 `auto_name:true`。序列、任务、批量任务与生成码支持 `note`。`POST /api/codes/{id}/note` 和 `POST /api/tasks/{id}/note` 传入 `note`。`GET /api/seeds` 支持 `q,starred,order,offset,limit`，排序为 `recent,frequent,seed`。`POST /api/seeds/{seed}/preference` 支持 `note,starred`。`GET /api/pairing/tasks` 支持 `q,seed,baseline,compatible,offset,limit`，传入 `limit` 返回分页对象，省略则保留旧数组。请用十进制字符串传输 0 至 9223372036854775807 的种子。

POST /api/seeds/generate 使用 {"mode":"random"} 或 {"mode":"time"}，返回精确十进制字符串 seed。生成本身不登记。批量任务成功创建时，把最终规范化 seed 登记到当前用户的种子库。GET /api/seeds?q=&offset=0&limit=25 搜索种子及最近使用序列名称，返回 items、total、offset、limit。已删除任务的种子仍可复用。接口省略 seed 时也登记最终默认值。页面要求填写明确的 seed。

- GET /api/pairing/tasks 列出可搜索的基线任务。GET /api/pairing/compare?a=任务A&b=任务B 比较已提交的共同随机样本。

使用 `baseline_task_id` 时继承可配对的采样条件，核对 `rng_snr_index`、每批帧数、每块帧数及程序版本。相同 seed 仍可能对应不同噪声流。

## 资源、负载与绘图导出

GET /api/system 返回硬件推荐、CPU 总负载/每核负载、内存、磁盘、数据目录、译码器和 runtime。runtime 含 pending、assignments、scheduler_alive、heartbeat_at、last_commit_at、activity 与 error。CPU 包含其他程序。chunk 在途期间统计帧数可能暂不变。
POST /api/resources 使用 mode=process/thread、workers、core_count、max_active_sequences。跨序列共享动态池，先排空在途工作再切换资源。空闲 worker 用于剩余任务。首轮/扩展屏障只影响本序列。

- POST /api/resources 允许 scheduling=balanced 或 legacy，并可设置 disk_reserve_mib。

GET /api/plot-curves?sequences=id1,id2 返回指定序列集合的曲线。未指定集合返回空数组，一次最多 100 个不同序列。GET/POST /api/plots 读取/保存绘图方案。POST /api/plots/import-csv 使用 csv 文本与 name。CSV 至少含 EbN0_dB 以及 FER 或 BER，可含 label、L、CS_lower/CS_upper、frames、errors。

曲线点包含 seed（字符串）、task_id、status、task_status 和 ci_known，曲线包含 N/K/payload/list_size/decoder/sequence_name。外部 CSV 中缺失 frames/errors 返回 null。缺失置信区间则 ci_known=false，不伪造样本量。

POST /api/plots/export-code 接收当前可见绘图快照，鉴权与 CSRF 要求同其他写接口。language 为 python/matlab。data_mode 为 embedded/csv。内嵌方式返回 UTF-8 .py/.m，CSV 方式返回 ZIP（plot.py 或 polarsim_plot.m、plot_data.csv、plot_snapshot.json、README.txt）。文件名由 Content-Disposition 提供。

```json
{
  "language": "matlab", "data_mode": "csv",
  "snapshot": {
    "title": "我的 FER 曲线",
    "axes": {"xmin": 0, "xmax": 3, "ymin": 0.0001, "ymax": 1, "yscale": "log", "xticks": [0, 1, 2, 3], "yticks": [0.0001, 0.001, 0.01, 0.1, 1]},
    "curves": [{"id": "curve1", "label": "示例 L=8", "color": "#078375", "list_size": 8,
      "points": [{"snr": 1, "fer": 0, "ci": [0, 0.001], "ci_known": true, "frames": 10000, "errors": 0, "seed": "9223372036854775807", "task_id": "task_20261008120000000", "status": "frame_cap_unconverged"}]}]
  }
}
```

只提交选中且未隐藏的曲线。前端排除 frames=0 的未采样点，其他点即使位于坐标范围外也保留。最多 2000 条曲线、20000 点。坐标必须有限且有序，对数下绘制值须为正。frames/errors 为整数或 null，seed 为字符串。零错误点 FER 保留 0，plot_y 为置信上界，upper_bound=true。未知计数保持 null。CSV 中布尔值使用 0/1，空计数保持空值。导出只根据冻结快照生成代码，不启动仿真。

Python 运行环境需要 Matplotlib。MATLAB CSV 导入使用内置函数。服务器本身不依赖绘图库。参见 [Matplotlib errorbar](https://matplotlib.org/stable/api/_as_gen/matplotlib.axes.Axes.errorbar.html) 和 [MATLAB readtable](https://www.mathworks.com/help/matlab/ref/readtable.html)。

- CSV 增加实际 rng_snr_index、stop_rule、fer_target、stop_reason、episode_stopping、chunk_size、frame_start、frame_end_exclusive。

## 事件、下载和删除

GET /api/events 和 GET /api/sequences/{id}/events 返回 {items,next_cursor,has_more,scanned_bytes}。参数为 cursor（字节位置）、limit（1～100，默认25）、level（info/warning/error）、category（task/progress/configuration/storage/lifecycle）和 q（最多200字符）。全局接口可另传 sequence_id、task_id。条目包含 at、kind、level、category、sequence_id/name、task_id/name、message，任务日志附 sampling，部分条目附 details。日志倒序、游标分页，每请求最多扫描512 KiB。筛选无命中但 has_more=true 时可继续上一页。追加新日志不改变旧页游标。
日志文件为 data/events/events.jsonl 和各序列目录 events.jsonl。进度每活跃序列最多30秒一条，重复相同错误30秒内合并。页面仅打开日志视图时每10秒刷新最新页，历史页保持。/api/system 的 log_error 报告写入错误。日志读取不扫描 chunks。
序列下载使用“序列名称_完整17位时间戳[_范围].csv/zip”，替换 Windows 不允许的文件名字符，保留中文。Content-Disposition 的 filename* 使用 UTF-8。所选导出也遵循响应文件名。绘图方案可保存 sequence_ids、curve_ids、imported 与 axes。

| 接口 | 内容 |
|---|---|
| GET /api/sequences/{id}/csv | 全序列 CSV |
| POST /api/sequences/{id}/export-selected | task_ids 与 format=csv/zip。ZIP 按码/L 分组 |
| GET /api/sequences/{id}/export?scope=results/all | 结果、构造和任务快照，可含全部 chunks |
| GET /api/tasks/{id}/csv | 单点 CSV |
| GET /api/tasks/{id}/export?scope=results/all/chunks | 单任务结果/全部或指定 chunks。first/last 为含端点编号 |
| GET /api/tasks/{id}/chunks | code_hash、snr_index=0、offset、limit，返回批次元数据 |
| POST /api/delete-intents | kind=sequence/task/chunks/results/code，id。返回 token、confirm_name |
| POST /api/delete-confirm | token 与完整 confirm_name，二次删除确认 |

导出 ZIP 含 export_manifest.json 的 SHA-256。已提交 chunks 为不可变文件，NPZ 含 packed_errors 与 frames，bitorder=little。运行/排队/暂停处理中或正在导出的对象不能删除。删除单任务/chunks 不影响同码其他点。旧版直接删除 chunks 会失去可靠重建依据。需要将来恢复时选用下文的统计归档，避免直接删除。results 只删除码组的派生 CSV，可重新生成。

## 原始帧归档、重建与还原

在序列的任务详情中选择“归档”。已完成、失败或已暂停且不再计算的任务有两种归档方式。压缩保留完整的逐帧文件，可单独下载 ZIP。“仅保留统计”会按原种子重新仿真，逐批与原文件比对，通过后才永久删除原始帧。此操作不可逆，需要输入完整任务名并勾选确认。两种方式均保留全部累计和批次统计。管理归档时可解压或重建，逐批匹配 SHA-256 后才恢复明细、追加预算与续跑能力。重建需要原程序、采样快照与兼容的数值环境。旧版已经删除且未保存批次边界和哈希的任务没有可靠的重建依据。归档前请备份重要数据。这里的原始帧指实际保存的错帧标志、位错数及可用的 SCL 逐错帧记录。

`POST /api/tasks/{task_id}/archive/preview` 传 `action`，可选 `compressed`、`statistics`、`restore`、`cleanup`。将相同操作与返回的 `token` 发给同路径去掉 `/preview` 的接口。不可逆操作还要填 `confirm_name` 和 `confirm_delete=true`。用 `GET /api/archives/jobs/{key}` 查询，提交前可以向 `/cancel` 发空对象。下载使用 `GET /api/tasks/{task_id}/archive/download`。序列备份包含归档，上传到 `POST /api/backups/restore?preview=true` 查看恢复空间与 SHA-256，5 分钟内向 `POST /api/backups/restore/confirm` 发送返回的 `token` 和 `sha256`，取消时附 `cancel=true`。不传 preview 保持旧版直接恢复接口。

## 备份、完整性检查与维护

- POST /api/backups/jobs 接收 sequence_ids 和可选的 rate_mib_s（默认 64，0 表示不限速），以 HTTP 202 返回后台作业编号。GET /api/backups/jobs 列出作业，GET /api/backups/jobs/{key} 获取进度，POST /api/backups/jobs/{key}/cancel 提交取消请求，GET /api/backups/jobs/{key}/download 下载完成的备份。

- GET /api/backups/codes，完整码库 JSON 附件。
- POST /api/backups/import-codes，{"json":{"codes":[...]},"skip_duplicates":true}，返回 imported 和 skipped。跳过仅按科学哈希，不只按名称。
- POST /api/backups/sequences/prepare，{"sequence_ids":["squence_..."]}，支持运行中序列，等待打包后返回一次性 download_url。GET 该地址按流下载 ZIP。
- POST /api/backups/sequences，同上请求体，直接返回 ZIP（脚本客户端可用）。
- POST /api/backups/restore，Content-Type: application/zip，Cookie、X-CSRF-Token，二进制 ZIP 请求体。返回 restored 与 id_mapping。恢复到新目录，其他序列不受影响。

GET /api/verification 返回 status、mode、origin、tasks_total/tasks_done、chunks_total/chunks_done、reused、metadata_read、archives_checked、elapsed_seconds、current_task/current_name、errors。chunks_total 是当前已发现的批次总数，随任务核验推进增长。GET /api/system 的 runtime.verification 返回同一快照，页面复用现有轮询。

POST /api/verification/start，JSON {"mode":"full"}，需登录及 CSRF。所有任务必须暂停或结束且没有在途批次。同时只允许一个校验作业。返回 started/tasks/mode，后台执行，不改变暂停状态。fast 为增量恢复模式，full 逐个验证归档 SHA-256、FER/BER/SCL。失败任务停止续跑，errors 记录原因。带归档的任务仍校验归档，旧版已直接删除 chunks 的任务保留统计并跳过帧核验。

CLI --check-structure 只检查结构、配置及科学快照。--check-data 完整检查所有保留 chunks，输出限频进度及最终 JSON，失败退出码非零。CLI 检查需服务已安全退出，受数据目录独占锁保护。

## 旧样本分段整理

- POST /api/compactions/jobs 接收 sequence_ids，创建后台整理作业并返回 202。GET /api/compactions/jobs 列出作业，GET /api/compactions/jobs/{id} 查询单项。校验结果包含涉及的序列、逻辑 chunk、帧数、原文件数和字节数。
- 状态为 awaiting_confirmation 时，POST /api/compactions/jobs/{id}/keep-originals 可保留原件。只有 POST /api/compactions/jobs/{id}/delete-originals 携带本次 confirmation_token 和原 sequence_ids 才能请求清理。清理请求受登录态、CSRF 及已校验范围保护。
- POST /api/compactions/jobs/{id}/cancel 取消尚在准备或整理的作业。状态变为 failed 或 interrupted 时保留错误信息，可重新提交以核对剩余数据。

## 存储与刷新

任务的科学快照、已提交分段和归档决定可复验的结果。进度索引或缓存可重建。序列沿用 `sequences/squence_时间戳` 的历史拼法。码组包含 `code.json`、`tasks.json` 和 `chunks`。旧的 JSON/NPZ 与新版分段可以并存。请通过接口编辑名称、描述、备注、预算和设置。不要手工改写采样哈希、旧分段、归档或索引。维护时可由管理员调用 `POST /api/files/reload` 刷新并查看错误。

## 账号、权限与服务控制

管理员可添加用户组、设置 1～16 的调度权重、开放或关闭注册，决定是否显示全局运行人数及任务数。注册默认关闭，开放时注册用户进入研究员组。管理员可以管理非管理员账号，包括改组、重置密码、设置个人权重、停用或重新启用。不能更改其他管理员，提升权限前请确认。停用账号会在在途批次提交后暂停任务。程序库共享，只有管理员及明确获授权的组可导入。注册开放期间请用单独的组授予导入权。个人工作区的序列、码、统计、种子、日志、备份、绘图和程序备注彼此独立。
登录用 `POST /api/auth/login`，提供 `email` 与 `password`。`GET /api/auth/status` 可获取本人信息、CSRF 和注册状态。公开注册用 `POST /api/auth/register`。管理员在 `/api/admin/accounts` 查询或创建账号，在 `/api/admin/accounts/{id}` 调整非管理员，在 `/api/admin/groups/{name}` 设置 `priority`、`can_run` 和 `can_import`，在 `/api/admin/policy` 提交 `registration` 和 `show_activity`。登录后修改操作使用会话 Cookie 及 `X-CSRF-Token`。

- POST /api/system/shutdown，{}，202。停止分配并等在途批次提交，服务退出。
- POST /api/local/stop，只允许回环地址加 X-Local-Token，与 data/local_control.json 当前 PID/create-time 对应。供便携入口使用，无需管理员会话，禁止网络客户端。

- POST /api/updates/upload，Content-Type: application/zip 的原始 ZIP，沿用管理员 cookie 与 X-CSRF-Token。返回版本、校验文件数及当前会话的短期 token，不启动更新。
- POST /api/updates/apply，{token}。再次验证 ZIP 后启动独立 Windows 更新器，安全停止、更新并启动。仅冻结便携版提供自动更新。

## HTTP 接口目录

下表由 OpenAPI 自动生成。`read`、`templates`、`run` 和 `programs` 是个人令牌授权范围。带这些标识的接口也可以使用有对应权限的网页会话。标有“网页会话”的入口仅接受会话，部分还需管理员权限。“本机控制”供本机启停脚本使用。参数路径 `{identity}` 等要替换为实际标识。

<!-- generated-routes -->

### 账号与权限

| 方法 | 路径 | 访问方式 |
|---|---|---|
| GET | `/api/admin/accounts` | 网页会话 |
| POST | `/api/admin/accounts` | 网页会话 |
| POST | `/api/admin/accounts/{identity}` | 网页会话 |
| POST | `/api/admin/groups/{name}` | 网页会话 |
| POST | `/api/admin/policy` | 网页会话 |
| POST | `/api/auth/login` | 公开入口 |
| POST | `/api/auth/logout` | 网页会话 |
| POST | `/api/auth/profile` | 网页会话 |
| POST | `/api/auth/register` | 公开入口 |
| POST | `/api/auth/setup` | 公开入口 |
| GET | `/api/auth/status` | 公开入口 |
| GET | `/api/tokens` | 网页会话 |
| POST | `/api/tokens` | 网页会话 |
| POST | `/api/tokens/{identity}/revoke` | 网页会话 |

### Agent 与规范

| 方法 | 路径 | 访问方式 |
|---|---|---|
| GET | `/api/agent/context` | read |
| GET | `/api/agent/contract` | read |
| GET | `/api/agent/examples` | read |
| GET | `/api/agent/programs` | read |
| POST | `/api/agent/programs/check` | read |
| POST | `/api/agent/programs/stage` | programs |
| GET | `/api/code-schema` | read |
| GET | `/api/docs` | 网页会话 |
| GET | `/api/mcp/guide` | read |
| GET | `/api/openapi.json` | read |

### 程序管理

| 方法 | 路径 | 访问方式 |
|---|---|---|
| GET | `/api/programs` | read |
| POST | `/api/programs/availability` | 网页会话 |
| GET | `/api/programs/contract` | read |
| POST | `/api/programs/import` | programs |
| POST | `/api/programs/preference` | 网页会话 |
| POST | `/api/programs/preview` | run |
| POST | `/api/programs/uninstall` | programs |
| POST | `/api/programs/uninstall/preview` | programs |
| POST | `/api/programs/visual` | read |
| GET | `/api/programs/visual/{key}` | 网页会话 |

### 码设计

| 方法 | 路径 | 访问方式 |
|---|---|---|
| GET | `/api/codes` | read |
| POST | `/api/codes` | run |
| POST | `/api/codes/encode` | run |
| POST | `/api/codes/from-matrix` | run |
| POST | `/api/codes/generate` | run |
| POST | `/api/codes/normalize` | read |
| POST | `/api/codes/save` | run |
| GET | `/api/codes/{identity}/export` | 网页会话 |
| POST | `/api/codes/{identity}/note` | run |
| GET | `/api/crc-suggestions` | read |

### 模板、实验与信号预览

| 方法 | 路径 | 访问方式 |
|---|---|---|
| POST | `/api/comparisons` | run |
| POST | `/api/comparisons/preview` | read |
| GET | `/api/comparisons/{identity}` | read |
| POST | `/api/experiments` | run |
| POST | `/api/experiments/preview` | read |
| POST | `/api/signals/bits` | run |
| POST | `/api/signals/bits.npz` | run |
| GET | `/api/signals/contract` | read |
| POST | `/api/signals/trace` | run |
| POST | `/api/signals/trace.npz` | run |
| GET | `/api/templates` | read |
| POST | `/api/templates` | templates |
| POST | `/api/templates/check` | read |
| POST | `/api/templates/from-sequence` | read |
| GET | `/api/templates/{identity}` | read |
| POST | `/api/templates/{identity}/availability` | templates |
| POST | `/api/templates/{identity}/create` | run |
| POST | `/api/templates/{identity}/preview` | read |

### 序列、任务与导出

| 方法 | 路径 | 访问方式 |
|---|---|---|
| GET | `/api/live/sequences` | read |
| GET | `/api/live/sequences/{identity}` | read |
| GET | `/api/sequences` | read |
| POST | `/api/sequences` | run |
| GET | `/api/sequences/{identity}` | read |
| POST | `/api/sequences/{identity}/budget` | run |
| GET | `/api/sequences/{identity}/csv` | read |
| GET | `/api/sequences/{identity}/events` | read |
| GET | `/api/sequences/{identity}/export` | 网页会话 |
| POST | `/api/sequences/{identity}/export-selected` | 网页会话 |
| POST | `/api/sequences/{identity}/pause` | run |
| POST | `/api/sequences/{identity}/resume` | run |
| GET | `/api/sequences/{identity}/statistics.csv` | read |
| POST | `/api/sequences/{identity}/tasks/batch` | run |
| POST | `/api/sequences/{identity}/tasks/preview` | read |
| POST | `/api/sequences/{identity}/update` | run |
| GET | `/api/tasks` | read |
| POST | `/api/tasks` | 网页会话 |
| POST | `/api/tasks/{identity}/note` | run |
| GET | `/api/tasks/{task_id}` | read |
| POST | `/api/tasks/{task_id}/archive` | 网页会话 |
| GET | `/api/tasks/{task_id}/archive/download` | 网页会话 |
| POST | `/api/tasks/{task_id}/archive/preview` | 网页会话 |
| POST | `/api/tasks/{task_id}/budget` | run |
| GET | `/api/tasks/{task_id}/chunks` | read |
| GET | `/api/tasks/{task_id}/csv` | read |
| GET | `/api/tasks/{task_id}/export` | 网页会话 |
| POST | `/api/tasks/{task_id}/pause` | run |
| POST | `/api/tasks/{task_id}/priority` | run |
| POST | `/api/tasks/{task_id}/resume` | run |
| GET | `/api/tasks/{task_id}/scl-errors.csv` | read |
| GET | `/api/tasks/{task_id}/statistics` | read |
| GET | `/api/tasks/{task_id}/statistics.csv` | read |

### 统计与绘图

| 方法 | 路径 | 访问方式 |
|---|---|---|
| GET | `/api/plot-curves` | read |
| GET | `/api/plots` | read |
| POST | `/api/plots` | 网页会话 |
| POST | `/api/plots/export-code` | 网页会话 |
| POST | `/api/plots/import-csv` | 网页会话 |
| GET | `/api/statistics` | read |
| GET | `/api/statistics/curves` | read |
| POST | `/api/statistics/curves` | read |

### 种子、配对、命名与事件

| 方法 | 路径 | 访问方式 |
|---|---|---|
| GET | `/api/events` | 网页会话 |
| GET | `/api/naming` | 网页会话 |
| POST | `/api/naming` | 网页会话 |
| GET | `/api/pairing/compare` | read |
| GET | `/api/pairing/tasks` | read |
| GET | `/api/seeds` | read |
| POST | `/api/seeds/generate` | run |
| POST | `/api/seeds/{seed}/preference` | run |

### 归档、备份与整理

| 方法 | 路径 | 访问方式 |
|---|---|---|
| GET | `/api/archives/jobs` | 网页会话 |
| GET | `/api/archives/jobs/{key}` | 网页会话 |
| POST | `/api/archives/jobs/{key}/cancel` | 网页会话 |
| GET | `/api/backups/codes` | 网页会话 |
| POST | `/api/backups/import-codes` | 网页会话 |
| GET | `/api/backups/jobs` | 网页会话 |
| POST | `/api/backups/jobs` | 网页会话 |
| GET | `/api/backups/jobs/{key}` | 网页会话 |
| POST | `/api/backups/jobs/{key}/cancel` | 网页会话 |
| GET | `/api/backups/jobs/{key}/download` | 网页会话 |
| POST | `/api/backups/restore` | 网页会话 |
| POST | `/api/backups/restore/confirm` | 网页会话 |
| POST | `/api/backups/sequences` | 网页会话 |
| GET | `/api/backups/sequences/download/{token}` | 网页会话 |
| POST | `/api/backups/sequences/prepare` | 网页会话 |
| GET | `/api/compactions/jobs` | 网页会话 |
| POST | `/api/compactions/jobs` | 网页会话 |
| GET | `/api/compactions/jobs/{key}` | 网页会话 |
| POST | `/api/compactions/jobs/{key}/cancel` | 网页会话 |
| POST | `/api/compactions/jobs/{key}/delete-originals` | 网页会话 |
| POST | `/api/compactions/jobs/{key}/keep-originals` | 网页会话 |
| POST | `/api/delete-confirm` | 网页会话 |
| POST | `/api/delete-intents` | 网页会话 |

### 运行与维护

| 方法 | 路径 | 访问方式 |
|---|---|---|
| POST | `/api/files/reload` | 网页会话 |
| GET | `/api/health` | 公开入口 |
| POST | `/api/local/stop` | 本机控制 |
| POST | `/api/resources` | 网页会话 |
| GET | `/api/system` | 网页会话 |
| POST | `/api/system/shutdown` | 网页会话 |
| POST | `/api/updates/apply` | 网页会话 |
| POST | `/api/updates/upload` | 网页会话 |
| GET | `/api/verification` | 网页会话 |
| POST | `/api/verification/start` | 网页会话 |
