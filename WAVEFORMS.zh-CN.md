# 复基带实验与批处理接口 · iq_chain_v1

## 第一条波形曲线

已有计算权限时，打开“仿真模板 → 仅波形 · 无噪声回环 → 使用模板”。点“比特预览”检查判决，点“预览波形”看收发和星座。默认每帧 125 个源比特，填充 3 位，形成 32 个 16-QAM 符号。两段各 16 点 OFDM，分别加 2 点前缀，得到 36 个复采样。收发图采用同一纵轴刻度。星座上蓝点是估计值，橙圈是发送符号，理想回环时两者重合。

打开「新建序列 → 自由组合」，选择统计任务，开启波形收发，暂不启用编码和译码。先设每帧 125 位，选择 OFDM、16-QAM、块长 16、前缀 2。用 Loopback 预览，发送和恢复的星座应重合。再选 I/Q AWGN，设 Eb/N₀ 为 0、2、4 dB。可下载第一批样本或新建序列，等到有块提交后打开统计量绘图。查看实时覆盖帧数，避免把尚无数据的点看成零错误。

要模拟编码链路，勾选「信道编码」与「纠错译码」，从码库选择码和兼容译码器，按需设置 L 和参数。关闭纠错译码会按发送的码字位统计差错。波形发送和接收共用一个程序，传播可以用无噪声回环跳过。保留原先的直接 LLR 仿真入口，适用于无波形的全零码字快速实验。无编码时无需生成单位码，任务中的 Raw bits 记录仅用于冻结帧宽。

## 选择数据经过的程序

- 要从源比特直接进入波形，给 `config.source_bits` 传入每帧 2～16384 位。省略 `code_ids` 和 `decoder` 即按发送位判决。可选支持 `x_uncoded` 的第三方接收算法，此时传入其 `decoder` 和 `decoder_version`。输入是平移至全零坐标后的软信息，符合常规译码器约定。需要真实星座、相位、频率或时域信号的算法应放在波形接收接口中。
- 需要编码但不需要译码，传入 `code_ids`、`list_sizes:[1]` 和 `config.decoder="hard_bits"`。BER 分母为 N，净信息位数仍用于 Eb。需要 SCL 或 LDPC 译码时选择匹配的码与相应译码器。码、程序版本以及输入参数都在创建时固定。
- 不选波形时，可以直接选普通 LLR 信道，或用 `channel.model="llr-input"` 跳过物理信道。普通 LLR 信道按全零参考字采样。直接输入使用独立的 `reference_llr_v1`。`parameters.source` 可取 `random`、`zeros`、`ones` 或 `zero_word`。前三种是消息，有码就实际编码。最后一种直接使用全零码字，选码仅用于固定结构。`strength` 是 0.000001～10000 的真实 LLR 绝对值，默认 12。`flips` 是逗号分隔的发送位序号字符串，最多 256 字符。下标从 0 到 N−1，不得重复，空串表示不翻转。
- 无波形的直接输入只设一个实验点，数值只作标签。真实 LLR 在发送位为 0 时取正，随后翻转指定位置的符号，使用纠错译码前按发送位平移再除以 2R。源消息与波形采样使用相同的消息随机域。改变批量、提交块、点序号可能改变消息序列。单批 B·N ≤ 2097152。`channel.source_weight`、`channel.codeword_weight`、`channel.input_ber` 分别统计每帧平均消息重量、发送位重量和译码前误码率。`channel.time_us` 在这里包括消息生成、可选编码、观测及软信息准备，不能解释为纯编码耗时。
- `POST /api/signals/bits` 与 `POST /api/signals/bits.npz` 接受和波形预览相同的参数，适用于三条路径。JSON 的 `source`、`bits`、`llr` 与 `wrong` 为第一帧前 256 位及其中错误下标。`bit_errors` 与 `bit_total` 覆盖实际预览的全部帧。NPZ 内 `source` 为 [B,payload]，`bits`、`llr` 为 [B,N]，不含波形填充。正的真实 LLR 偏向 0。NPZ 导出首批，不是整段实验的 I/Q 录像。

## 请求示例

带登录凭据调用 `POST /api/experiments/preview`，检查 `tasks_count`、`examples`、`invalid_metrics` 和 `plan_hash`。向 `POST /api/experiments` 提交相同内容，在顶层加上预览返回的 `plan_hash`。示例创建暂停的任务，开始执行前可核对种子。如需立即排队，请在预览前设 `start=true`。使用十进制字符串传递大种子。

```json
{
  "task_type": "statistics",
  "name": "125 bits · 16-QAM · OFDM",
  "config": {
    "source_bits": 125,
    "waveform": {"model":"ofdm","parameters":{"modulation":"qam16","size":16,"prefix":2}},
    "channel": {"model":"iq_awgn"},
    "snrs": [0,2,4],
    "seed": "724",
    "max_frames": 5000,
    "adaptive": false,
    "chunk_size": 1000,
    "batch_size": 100
  },
  "metrics": ["FER","BER","waveform.pre_ber","waveform.ser","waveform.evm_pct","waveform.papr_db"],
  "start": false
}
```

125 位加 3 位随机填充得到 32 个符号，加两段前缀后发 36 个复采样点。使用编码时，删去 `config.source_bits`，在请求顶层设置 `code_ids` 与 `list_sizes`，在 `config` 中设置 `decoder` 和 `decoder_parameters`。仅编码使用 `hard_bits` 且 L=1。程序对象接受 `model`、`version`、`parameters` 和可选的 `sha256`。读取 `GET /api/programs` 查询可用程序和约束。

下例按相同的源数据和噪声流对比三种波形。默认 QPSK，四块各 16 个符号和 2 个前缀采样点，共 72 个采样点。`baseline` 从 0 开始。改变前缀、帧宽或信道导致无法同流时，可重新设计帧宽，或改用 `fairness="seed"` 并注明仅共享种子。保存配置、种子、批大小、提交块大小和程序版本，避免将不同的随机样本误认为逐帧配对。

```json
{
  "task_type":"comparison",
  "axis":"waveform",
  "common":{
    "source_bits":128, "snrs":[0,2,4], "seed":"724",
    "max_frames":10000, "chunk_size":1000, "batch_size":100,
    "channel":{"model":"iq_echo","parameters":{"delay":1,"echo":0.4,"offset":0.01}}
  },
  "variants":[
    {"label":"OFDM","waveform":{"model":"ofdm"}},
    {"label":"OTFS","waveform":{"model":"otfs"}},
    {"label":"AFDM","waveform":{"model":"afdm"}}
  ],
  "fairness":"paired", "baseline":0, "start":false,
  "metrics":["BER","waveform.evm_pct","waveform.papr_db","channel.noise_power"]
}
```

`POST /api/signals/trace` 请求体为 `{"task_id":"…","frames":4}`，也可将 `task_id` 换成 `experiment` 并传入上面的统计或对比请求。也可直接转发模板预检返回的 `sample_request`。统计任务取第一个任务的首批。对比任务在顶层用 `variant` 指定从 0 开始的方案序号，默认取基准，预览第一个信噪比点。预览范围为 1～64 帧且受每批帧数和最大帧数限制。`samples.tx/rx` 是首帧前 1024 点，每点为 [I,Q]。内置收发另含前 2048 个参考和估计符号。`POST /api/signals/trace.npz` 取相同请求体，返回该批完整数组 `source,bits,tx,rx,llr,noise_variance,ebn0_db,seed` 和可用的 `reference,estimated`。用 `numpy.load(path,allow_pickle=False)` 读取。实时任务长期保存统计与逐帧错误记录。预览按固定版本重算，归档重建针对历史帧记录，不会存储整个实验的 I/Q 样本。

## 内置模型与能量

|选择|参数、约定和限制|
|---|---|
|`single_carrier`|单载波，每个映射符号对应一个复采样点。|
|`ofdm`|正交归一 IFFT，逐块添加循环前缀。|
|`otfs`|矩形脉冲，延迟×多普勒网格按列串行化。沿多普勒轴做正交归一 IFFT，等价于 ISFFT 后逐时隙 OFDM 调制。这里每时隙加循环前缀。`slots` 为 2～256，默认 4。参见 [OTFS 的矩阵表达式 (1)–(2)](https://arxiv.org/pdf/2005.02192#page=2)。|
|`afdm`|IDAFT，时域和仿射域分别乘正相位二次啁啾。`c1,c2` 各在 [-1,1]，默认 0.03125、0.0037。前缀含负时间的啁啾相位修正，参见 [AFDM 公式 (18)–(19)](https://arxiv.org/pdf/2204.12798#page=8)。|
|`iq_loopback`|原样返回，方差为零。Eb/N₀ 输入仅用来标记任务。|
|`iq_awgn`|独立同分布复高斯噪声。|
|`iq_flat`|逐帧独立平坦衰落。`law` 取 rayleigh 或 rician，后者 `k_db` 为 -60～60 dB。|
|`iq_echo`|直达径加一条延迟、旋转的回波，按 1/√(1+echo²) 归一。`delay` 为 1～256 个采样，不能超过前缀。幅度 `echo` 为 0～0.95。只支持内置分块波形，块长 ≤256 且块数×块长² ≤262144。|

星座 `modulation` 取 `bpsk,qpsk,qam16,qam64,qam256`，默认 qpsk。方形 QAM 在 I、Q 轴分别用 Gray 映射，I 在前，最高位在前，0 对应正半轴。软判决按最大对数近似，LLR 为正支持 0。分块波形的 `size` 为 2～4096，默认 16。`prefix` 为 0～size，默认 2。平坦与双径的 `offset` 为 [-0.5,0.5] 周/复采样，乘 exp(+j2π·offset·t)，双径只对回波施加。帧间独立，假定理想定时和已知 CSI。双径接收采用时域迫零和变换后各符号的边际噪声方差。没有模拟同步搜索、信道估计或模拟射频前端。

内置星座按均匀符号平均能量 1 标定。用随机比特补到整符号和完整块或网格。设总采样数 S、帧内净源位数 K、声明总能量 E（内置 E=S），则复噪声方差 N₀=E/(K·10^(EbN₀_dB/10))，每个实分量方差 N₀/2。不按每帧实测功率缩放。横轴 `sample` 对应标称发射采样信噪比 EbN₀_dB+10log₁₀(K/S)，含填充和前缀，对应 CSV `sample_snr_db`。历史 `es`、`es_qpsk` 为指定 BPSK、QPSK 的理论换算。

`waveform.papr_db` 是离散含前缀功率峰均比的逐帧 dB 均值。`waveform.evm_pct` 用平均单位能量为参考，取均方根百分比。`waveform.ser` 包含填充符号。`waveform.pre_ber` 与直接判决的 BER 均不含填充。纠错译码时 FER/BER 对净信息位计数，线性码接收 LLR 先按发送位翻转符号并换算到现有译码器尺度。`waveform.tx_samples` 为含前缀采样数。`channel.noise_power,channel.rx_power` 为每复采样点功率。计时按收发、信道与译码分别统计，波形计时含内置波形统计计算，不含传播和编码。比较耗时时保持批量相同并使用隔离轮转。

## 第三方程序接口

遵循 [程序接入规范](PROGRAMS.zh-CN.md) 的权限、包结构、参数、统计量、可视化和不可变版本规则。工作样例在 `examples/programs/waveform/bpsk_iq_demo/1.0.0` 和 `examples/programs/channel/iq_noise_demo/1.0.0`。`manifest.json` 中 `kind="waveform"`，或 `kind="channel"` 且 `interface="iq-v1"`。两者都要求 `api=1`、`batch="numpy-v1"`。程序以服务账号权限执行，导入前要审查代码。

```python
# waveform
def layout(n, params): ...
def transmit(bits, ctx, params): ...
def receive(samples, side, ctx, params): ...

# channel
def propagate(samples, ctx, params): ...
```

- B 是实际批帧数，N 为传给发射机的位数，S 为复采样数。`layout` 只返回 `{"samples":S,"energy":E}`，1 ≤ S ≤ min(65536,16N+512)，1e-9 ≤ E ≤ 1e9。每批 B·max(N,S) ≤ 2097152。未编码 N 取 2～16384。
- `transmit` 输入 uint8[B,N] 比特，返回 complex128[B,S]。`propagate` 接受该批，返回三元组 (complex128[B,S], side, outputs)。`side` 必须含非负标量 `noise_variance`，可含 complex128[B,1] 的 `gain`，模长至少 1e-12。内置平坦衰落还向接收端提供逐采样复数 `rotation`。
- `receive` 输入接收样本和 side，返回 (float64[B,N] 的真实比特 LLR, outputs)。LLR 定义为 log(P(0)/P(1))，无需按发送比特翻转。outputs 依照 manifest 每个键返回长度 B 的逐帧数值，空声明返回 {}。全部数值须有限，禁止修改输入。
- `ctx` 含 N、payload、ebn0_db、noise_variance、count、snr_index、frame_start、samples。信道另有 seed、chunk、offset。接收应使用 side 的实际噪声方差。内置源、填充、噪声、衰落使用按种子、信噪比域、绝对批起点、0x50534951 和流号 0～3 分离的 SeedSequence。保持固定顺序，避免跨批状态。
- 接入测试以默认参数和 128 位随机消息运行整批 256 帧，并精确核对 1、3、255 帧前缀。波形要求无噪声零错、非零 LLR，实测平均能量与声明偏差至多 20%。默认吞吐至少为同机内置 QPSK 对应整链的 8%，且波形和信道各不低于 10000/(32+N)、200000/(32+N) 帧/秒。门槛覆盖默认测试场景，特定参数需实测。
- 自定义码设计若用于波形，须提供批量 encode，且 payload=K。使用纠错译码时还须声明 `linear=true` 并满足线性假设。内置系统极化映射的 K 上限为 2048。
