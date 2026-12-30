# PolarSim 程序接入规范 · API 1

信号级实验使用独立的 [波形与 I/Q 信道批处理规范](WAVEFORMS.zh-CN.md)。下文的全零假设适用于直接产生 LLR 的传统信道。波形收发使用随机消息，按发送码字变换到误差坐标后再调用线性码译码器。

仅管理员或明确授权的用户组可以上传或安装程序。使用 `ImportProgram.cmd` 时在本机输入该账号的邮箱、密码。旧管理员未绑定邮箱可留空。命令行同样要求认证，密码请在交互提示中输入。运行下文示例前先按示例最后一条命令启动隔离实例、初始化管理员并安全退出。

码设计、波形收发、信道与译码器分别版本化。直接 LLR 仿真用全零码字。波形任务支持无编码、仅编码和带纠错译码。外部码设计器的批编码函数在对应的波形任务中运行。

## v2.8 程序更新与卸载

「程序管理」里，四类内置程序随应用升级，不能单独更新或卸载。管理员可停用某一版本，限制新建任务。第三方程序的导入、更新和卸载仅对管理员和有导入权限的组开放，影响共享程序库。

- 更新时选择同一类型、同一 ID、版本高于本机该程序所有版本的 ZIP。浏览器只预检和暂存。核对来源及代码后，在服务器运行 `ImportProgram.cmd` 完成兼容性和速度测试，再点「重新扫描」。新旧版本并存。新任务可以选新版，原任务和模板保持原来的版本。
- 卸载时核对程序名、版本和指纹，勾选确认。所有账号的新建列表都会移除此版本。引用它的模板需重新选版或恢复原版。已保存的独立码定义仍可使用，需要外部编码器的波形新任务要有对应版本。
- 卸载保留运行文件供旧任务续跑、导出和归档重建，无法释放这些文件占用的磁盘空间。恢复时导入原始清单、源码和附带说明，重新验收。改过内容必须换版本号。迁移时请另行备份完整的 `programs` 目录，包含 `compatibility.json` 和可选的 `registration.json`，不要自行改写。

接口 `POST /api/programs/import` 接收 ZIP。可同时提供查询参数 `previous_key` 和 `previous_sha256` 预检更新。卸载先用 `POST /api/programs/uninstall/preview` 提交 `kind,id,version,sha256`。同一会话在 180 秒内向 `POST /api/programs/uninstall` 提交原字段、返回的 `token` 及 `confirm`（值为返回的 `program`）。确认仅生效一次。

## 安装和发布

管理员先审阅源码。程序会以服务进程的权限执行，接口不提供沙箱。只安装可信本地程序，程序目录仅允许维护人员写入。网页上传和恢复备份都不会把可执行源码写入该目录。建议先在独立测试实例核对统计，再发布。

管理器通过测试后发布到安装根目录或独立源码仓库根目录的 `programs/<kind>/<id>/<version>/`。便携版中它与 `app` 和 `data` 同级。也可在启动前用环境变量 `POLARSIM_PROGRAM_DIR` 指定独立的绝对目录。请保留旧版子目录。每版放入四个文件。

| 文件 | 用途 |
| --- | --- |
| manifest.json | UTF-8，最大 64 KiB。提供标识、版本、支持的码族和参数定义 |
| program.py | UTF-8，最大 2 MiB。实现对应入口，使用服务自带的 Python 3.12 和 NumPy |
| README.zh-CN.md | 可选中文说明，最大 128 KiB |
| README.en.md | 可选英文说明，最大 128 KiB。界面按纯文本显示说明，缺失时回退到其他语言 |

将单个版本的文件压成 ZIP，放在根层或同一个顶层文件夹中。选择“程序管理 → 导入程序”预检并暂存。上传不执行代码。核对摘要和源码后，在服务器运行 `ImportProgram.cmd` 并选取该包，也可直接将本机可信目录或 ZIP 拖到该命令上。源码环境可用 `python launcher.py --program-import <包或目录>`。管理器在独立进程中进行最长 60 秒的兼容性测试。通过后原子发布并生成与版本及指纹绑定的 compatibility.json。测试失败不会发布，未通过测试的程序不可选。点击“重新扫描”刷新。兼容性测试验证协议，不能证明代码可信或统计模型正确。请在服务器处理完毕后妥善保管暂存包。

自定义译码器在清单内提供 `test_code`，内容为可经规范化的最小码定义。测试检查无噪声判决、FER/BER 一致性、尾批和复现性。纯信道可用 test_code 指定测试长度，检查默认参数下两次分批调用的一致性及数值有限性。设计器检查规范化和重复生成结果，自定义编码接口还需通过全零与全一消息测试。

程序 ID 使用小写英文字母开头，后接小写字母、数字或下划线，共 1～48 字符。版本使用三段非负十进制数，每段不超过五位，无多余前导零。目录名与清单必须一致，内置 ID 保留。允许并存多个版本，任务须明确选择外部版本。

清单和程序源码共同决定 SHA-256 指纹。说明和短备注不计入。修改算法、参数语义和默认值时发布新版本。停用只限制新建。缺失或改变的旧程序会阻止混合采样，恢复原版后才能继续。备份和迁移时应单独复制程序目录及运行环境。不得通过修改历史指纹绕过核验。

## 十分钟接入示例

仓库及便携包的 `source` 中均有 `examples/programs`。在全新测试目录运行下列命令，用示例作为临时程序目录。仿真管理器不会自动扫描未安装的示例。

```powershell
$env:POLARSIM_PROGRAM_DIR = (Join-Path (Get-Location) '.dev-data-programs-extensions')
Get-ChildItem -LiteralPath '.\examples\programs' -Recurse -Filter manifest.json | ForEach-Object {
    .\.venv\Scripts\python.exe launcher.py --data .\.dev-data-programs --program-import $_.Directory.FullName
}
.\.venv\Scripts\python.exe launcher.py --data .\.dev-data-programs --port 8898
```

选择 `repeat_demo` 生成长度 7 的重复码。新建任务时选择 `bsc_demo`、交叉概率 0.1、`sum_demo`、L=1、单个 0 dB 点，固定 10000 帧。此例的交叉概率直接决定信道，Eb/N₀ 不改变它。对照可用同一种子，改变译码器限幅。K=1 时应有 FER = BER，导出的逐帧错比特计数只会为 0 或 1。

## 清单与参数

```json
{"api":1,"kind":"decoder","id":"sum_demo","version":"1.0.0","name":"Repetition · LLR sum","families":["x_repeat"],"max_list_size":1,"parameters":[{"key":"clip","type":"number","min":0.01,"max":10000,"default":100,"label":"LLR 限幅","label_en":"LLR clipping"}]}
```

`kind` 为 `design`、`channel` 或 `decoder`。`name` 为 1～100 字符。码设计和译码器须提供支持的 `families` 数组。译码器还须声明整数 `max_list_size`，取 1～1024，无列表填 1。每个程序最多声明 32 个参数。键名遵守与程序 ID 相同的规则，同一清单内不可重名。

| type | 必需项和取值 |
| --- | --- |
| integer | min、max、default 均为整数，取值含边界 |
| number | min、max、default 为有限数字，绝对值不超过 2⁵³−1 |
| boolean | default 使用 JSON 的 true 或 false |
| enum | choices 为 1～64 个不重复的非空字符串，default 为其中一项 |

可填写 `label`、`label_en`（各 80 字符以内）、`help`、`help_en`（各 360 字符以内）。未传值时应用默认值。未知键和越界输入会被拒绝。表单、接口和工作进程共用参数规范。涉及多个参数的约束由程序再次判断，失败时抛出说明明确的 ValueError。

## 码设计程序

`design(parameters: dict) -> dict` 返回 JSON 码定义。可返回规范极化码、稀疏校验矩阵或自定义码族。生成结果保留设计程序版本、参数与结构指纹。算法标识请写入定义，名称、描述和备注不改变码身份。

| 码族 | 输入 |
| --- | --- |
| polar / pac / polar_subcode | 延用原版 N、profile、support、pac_generator、CRC 等规范，见 code.schema.json。5G NR 选位适用母码可靠度表 |
| ldpc / binary_linear | N 为 2～16384。checks 每行给出 H 的非零列索引，从 0 开始。每行至少两个位置，禁止重复边和重复行，须覆盖所有码位。最多 16384 行和 262144 条边。右主元消元决定系统位与 K，净信息位数等于 K |
| x_ 前缀自定义码族 | N、K、payload 及非空 definition 对象。可给 K 个 systematic_positions。definition 最多 1 MiB，必须包含重现所需的所有科学参数。配套译码器须声明同一码族 |

自定义码可实现 `encode(code, bits)`，输入为规范码及 uint8 的 [M,K] 二进制数组，输出为 [M,N] 码字。`POST /api/codes/encode` 接受单条或批量消息。仿真采样使用全零码字，要求信道和码族满足相应的对称条件。设计器不得声称能由全零实验代表不对称系统的均值。

```json
{"design":"ldpc_ira","design_version":"1.0.0","parameters":{"length":72,"dimension":36,"degree":3,"seed":42}}
```

向 `POST /api/codes/generate` 发送上述 JSON 可预览内置 IRA-LDPC。此示例没有实现 5G NR LDPC 的速率匹配或基图流程。

## 可选设计图形接口

提供 `visualize(code)` 可将设计专属图形连同规范码保存。界面仅在码身份仍匹配时展示。返回下列一种数据。跨语言预览使用 label_en 或 html_en，缺省时使用原文。

- 矩阵或分组图返回 `{"type":"groups","label":"信息位","label_en":"Information","rows":[{"label":"A","indices":[0,1]}]}`。行内索引唯一且在 [0,N) 内。groups 最多 32 行，matrix 最多 1024 行，总点数不超过 65536。
- 自定义布局可直接返回 HTML 字符串，或返回 `{"type":"html","html":"<strong>校验矩阵</strong>","html_en":"<strong>Parity checks</strong>"}`。每种语言上限 256 KiB，6000 个节点。支持常用文本、表格、details、style、内联 CSS 和 SVG 形状与文本。使用闭合标签，省略文档头。管理器隔离预览并禁止脚本、事件属性、外部请求、表单、链接及嵌入页面。动态交互可用内置分组、矩阵或原生 details。

## 信道程序

`channel(context: dict, parameters: dict) -> numpy.ndarray`。返回 C 顺序可转换的 float64 数组 [count,N]，不允许 NaN 或无穷。正值偏向比特 0。与原 SCL 兼容的单位为真实信道 LLR 除以 2R，R = payload/N。输入符号按编码输出次序排列。

| context 键 | 含义 |
| --- | --- |
| N, payload, rate | 码长、净信息位数、R |
| ebn0_db, rho | Eb/N₀ 的 dB 值与线性值 |
| seed, snr_index | 0～2⁶³−1 的整数种子和固定的随机流域索引 |
| chunk, frame_start, offset, count | 从 0 开始的采样块号、这次调用的绝对首帧、块内偏移和帧数 |

在每次调用内按输入构造确定性随机流。勿使用全局随机状态、系统时间、任务 ID、线程或进程号。参数完全相同应逐位重现。配对时比较信道、版本、种子、随机流域、信噪比、码长、净信息位数和分批边界。API 1 的外部信道按独立帧统计。跨帧相关性只能使用内置已声明独立片段的模式。

## 译码器程序

`build_decoder(code: dict, list_size: int, parameters: dict) -> callable`。构造时获取规范码的独立副本。返回的函数可以被工作线程缓存并重复调用，不得依赖前一批帧的可变状态。

`evaluate(llr) -> (flags, bit_errors)` 的输入形状为 [M,N]。返回 bool[M] 和整数[M]。净信息位错误数范围为 0～payload，`flags == (bit_errors > 0)`。自定义译码器不产生 SCL 专属诊断。解码应独立处理每一帧。输入输出错误会中断该批，不会提交无效统计。

## 可选链路与参考输入

- 波形收发和 I/Q 信道的 `transmit`、`propagate`、`receive`、能量、批量和验证规范见 `WAVEFORMS.zh-CN.md`。四类程序使用同一版本、双语 README、可视化、导入、更新和卸载机制。内置直连适配器 `llr-input` 与 `hard_bits` 为受保护的保留标识。普通信道仍按全零码字输出 LLR / (2R)。
- 译码器可声明 `families:["x_uncoded"]` 接收未编码帧，管理器自动生成 N=K=payload 的帧描述用于兼容性测试和任务快照。译码器仍接收已移到全零参考下的软信息，返回等长错帧标记和每帧错比特数，不需要读取发送消息。若算法需要绝对符号或真实采样，应在 `receive` 中实现。
- 对真实消息做编码时，自定义码族需要批量 `encode(code,bits)` 接口并满足 K=payload。管理器以 [B,K] 的 uint8 只读消息作为输入，返回 [B,N] 比特。使用纠错译码时设计器还需声明 `linear:true` 并通过可加性测试。只使用全零参考进行译码可跳过编码。请使用 `POST /api/signals/bits` 或 `bit_trace` 核对首帧和翻转位置。

## 批量任务与验证

提前用 `POST /api/sequences/{id}/tasks/preview` 核对参数。外部信道使用 `config.channel.model`、`version` 和 `parameters`。译码器使用 `config.decoder`、`decoder_version` 和 `decoder_parameters`。从 `GET /api/programs` 读取可用版本和约束。任务提交后，种子、信道与译码器版本固定。预算修改不改变已提交样本。

开发环境可运行 `python -m pytest -q tests/test_programs.py`。测试会复制示例到独立临时目录，验证进程池与直接调用、错误返回、同版篡改、重复实验及断点校验。

## 批处理与输出规范 · 兼容性测试 2

新程序在清单加入 `"batch":"numpy-v1"`，原版 API 1 省略该字段仍使用同一批处理约定。安装检查必须通过，已有任务继续使用原始版本及指纹。旧凭据只适用于此前的接口。不要复制兼容性凭据给其他版本。

- 一次调用处理一批输入，M 可以为 1、任意正数或不足批量的尾批。信道生成 [M,N] 连续 float64，译码器接收只读 [M,N] float64。第 i 行严格对应第 i 帧，不改变顺序、不复用其他帧状态。硬件内部的补零帧须在返回前移除。相同随机流、块号、绝对起始帧和块内偏移下，短批结果必须逐元素等于长批对应前缀。更换 API 1 外部程序批量可能改变后续随机流，配对时须保持批量一致。
- 单次 `build_decoder` 可以预计算常量和分配可复用的缓冲区。不要在帧循环中访问磁盘、启动进程或解释参数。优先使用 NumPy 向量化或本地扩展。自定义 `encode(code,bits)` 一次接收 uint8[M,K]，返回二进制 [M,N] 数组。管理器对全零码字仿真，无需每帧执行构造或编码。独立编码器的结果不参与当前的随机样本。
- 每个参数可用 integer、number、boolean、enum、text、integer_array 或 number_array。text 是单行字符串。向量是非空 JSON 数组，数值上下界字段 min 和 max 对每项生效。文本和向量可用 `max_length` 设置 1～256 的长度上限，默认 256。输入参数必须有合法 default。界面提供逗号分隔输入，API 请传数组。
- 清单的 `outputs` 是最多 16 个对象组成的数组。每个对象的 `key` 以小写字母开始，总长 1～40，仅小写字母、数字和下划线。勿用内置字段及保留名 `constructor prototype length dimension payload rate elapsed_us time_us fps`。支持 `type` 为 `number`、`integer` 或 `boolean`，默认 number。可附中英文 label、label_en、help、help_en 及最多 24 字符的 unit。数值须有限，绝对值 ≤ 10¹⁰⁰，整数绝对值 ≤ 2⁵³−1。
- 设计器在返回的码对象顶层附 `outputs` 字典，每项一个标量，`reduce` 固定为 `value`。信道返回 `(llr,outputs)`，译码器返回 `(flags,bit_errors,outputs)`。后两类输出字典中每项都是形状 [M] 的同名向量，不接受标量广播。`reduce` 可选 `mean`（默认）、`sum`、`min`、`max` 或 `rms`。布尔值按 0 和 1 计算。未声明 outputs 时沿用原返回签名。请勿返回非确定性的计时信息，耗时由管理器独立测量。
- 管理器使用 `design.key`、`channel.key`、`decoder.key` 区分来源。仅对最终提交的连续前缀聚合。均值按实际帧数加权，均方根为平方和除以覆盖帧数后开平方。自定义输出保存统计摘要，原始帧文件继续保存原有错帧位图、误比特计数和适用的 SCL 记录。每块自定义输出向量合计最多 4,194,304 个值。超限请减小 chunk_size。
- 两类运行程序都能实现 `visualize(context)`。context 含 `kind,program,code,N,payload,parameters,list_size,ebn0_db,statistics`。程序说明页使用默认参数和 test_code，statistics 为空。任务预览使用实际快照与已提交统计。与 `visualize(code)` 相同，返回分组、矩阵或隔离的 HTML 片段，支持 html_en。可视化仅在预览和接入验证时调用。不要依赖外部脚本、网络或动态事件。
- 样例位于 `examples/programs`，请同时选择 `repeat_demo`、`bsc_demo` 和 `sum_demo` 的 `1.1.0` 版。它们给出三种返回签名、向量权重、判决裕量、最小距离、翻转统计和双语图。`1.0.0` 保留原始接口。

### 速度验收

兼容性检查使用默认参数和 test_code，批量 `min(256,max(4,65536//N))`。先检查完整批次与尾批，再预热，交替运行被测与参考程序 5 轮。若两者耗时中位数均不超过 5 ms 且任一方的中位绝对偏差超过其中位数的 12%，扩展至 11 轮。按全部观测的每次耗时中位数计算吞吐量。设计测量构造及规范化，参考 PW。译码器参考 SCL L=1，参考极化码长取不小于 N 的最近二次幂并限制为 16～2048。信道参考同长度 AWGN。自定义编码器参考复制首位。计算不含磁盘载入、构建、调度和落盘。

| 类别 | 最低参考占比 | 绝对下限 |
| --- | --- | --- |
| design | 5% | 每秒 1 次构造 |
| channel | 8% | 每秒 200000/(32+N) 帧 |
| decoder、encoder | 5% | 每秒 10000/(32+N) 帧 |

两个条件须同时满足。管理员可在执行导入前用 `POLARSIM_MIN_DESIGN_RATIO`、`POLARSIM_MIN_CHANNEL_RATIO`、`POLARSIM_MIN_DECODER_RATIO` 或 `POLARSIM_MIN_ENCODER_RATIO` **提高**门槛，例如 0.5 表示达到对应参考的 50%，最大 100。导入子进程超时 60 秒也会拒绝该包。`compatibility.performance` 报告参考、实测、门槛、码长和批量。门槛是该主机、参数和实现的准入基线，不能推断所有工作负载下的速度。科研对比应在目标参数上复测。`benchmark_programs.py --repeats 7` 可复现仓库内的吞吐与逐帧一致性测试。
