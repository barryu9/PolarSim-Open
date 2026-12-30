"""Built-in workflow recipes. The code slot is filled from the caller's own library."""
from copy import deepcopy


def catalog():
    sampling=dict(snrs=[1.5,2.0,2.5],seed='724',max_frames=10000,chunk_size=1000,batch_size=100)
    polar=dict(decoder='scl_fast',channel=dict(model='awgn'),adaptive=False,**sampling)
    fields=['code_ids','list_sizes','snrs','seed','budget','batch']
    records={}

    def preset(key,name,title,note,tip,recipe,editable):
        records[key]=dict(id=key,builtin=True,revision=1,archived=False,schema_version=1,
                          name=name,name_en=title,note=note,note_en=tip,recipe=deepcopy(recipe),
                          editable=editable)

    def stats(config,lists=None,metrics=None):
        return dict(task_type='statistics',config=config,code_ids=[],list_sizes=lists or [1],
                    metrics=metrics or ['FER','BER'],start=True)

    def compare(axis,common,variants,metrics,isolated=False):
        return dict(task_type='comparison',axis=axis,common=common,variants=variants,baseline=0,
                    metrics=metrics,start=True,fairness='paired',isolated=isolated)

    ci=dict(polar,adaptive=True,min_frames=1000,max_frames=100000,auto_extend=True,
            extended_max_frames=500000,relative_halfwidth=.2,alpha=.05)
    preset('polar-sci','极化码 SCI 蒙特卡洛','Polar SCI Monte Carlo',
           '极化码、PAC 或因果子码。SCL 译码，按 FER 置信序列精度停止。',
           'Polar, PAC or subcode. SCL with a sequential FER precision target.',
           stats(ci,[8],['FER','BER','ci_lower','ci_upper']),fields)
    preset('polar-sc','SC 快速验证','SC quick check','单路径 L=1，固定帧数。','One path, L=1 and a fixed frame budget.',
           stats(polar),[x for x in fields if x!='list_sizes'])
    preset('scl-list','SCL 列表扫描','SCL list sweep','同一批码扫描多个 L，保留逐帧错误分析。',
           'Sweep L over selected codes and retain error diagnostics.',stats(polar,[1,4,8]),fields)
    ldpc=dict(polar,decoder='ldpc_minsum',decoder_parameters=dict(iterations=20,scale=.8))
    preset('ldpc','LDPC 归一化最小和','LDPC normalized min-sum',
           '选择支持校验矩阵的码，配置迭代次数和归一化系数。',
           'Choose a parity-check code, set iterations and scaling.',stats(ldpc),
           ['code_ids','decoder_parameters','snrs','seed','budget','batch'])
    preset('decoder-time','译码耗时与误码对比','Decoder timing and errors',
           '同码、同流、隔离轮转测量 SCL 的 L=1、4、8。','Paired SCL L=1, 4 and 8 with isolated rotation.',
           compare('decoder',dict(sampling,timing=dict(warmup=1,repeats=3),channel=dict(model='awgn')),
                   [dict(label=f'L={i}',decoder='scl_fast',list_size=i) for i in (1,4,8)],
                   ['decoder.time_us','decoder.fps','FER','BER'],True),
           ['code_ids','snrs','seed','budget','batch','timing'])
    raw=dict(sampling,source_bits=128,channel=dict(model='iq_awgn'),decoder='hard_bits')
    iq=['BER','waveform.ser','waveform.evm_pct','waveform.papr_db']
    preset('waveform-loopback','仅波形 · 无噪声回环','Waveform only · Noiseless loopback',
           '125 位源数据直接进入 16-QAM OFDM 收发机。检查星座、填充、时域波形与误码。',
           '125 raw bits through 16-QAM OFDM. Inspect the constellation, filler, waveform and recovered bits.',
           stats(dict(source_bits=125,snrs=[0],seed='724',max_frames=128,chunk_size=64,batch_size=16,
                      adaptive=False,decoder='hard_bits',channel=dict(model='iq_loopback'),
                      waveform=dict(model='ofdm',parameters=dict(modulation='qam16',size=16,prefix=2))),
                 metrics=['FER','BER','waveform.pre_ber','waveform.ser','waveform.evm_pct','waveform.papr_db',
                          'waveform.tx_samples']),
           ['source_bits','waveform_parameters','seed','budget','batch','metrics'])
    preset('uncoded-qam','未编码 QAM','Uncoded QAM','源比特直接输入单载波收发，默认 16-QAM。',
           'Raw bits to single carrier, 16-QAM by default.',
           stats(dict(raw,adaptive=False,waveform=dict(model='single_carrier',parameters=dict(modulation='qam16'))),metrics=iq),
           ['source_bits','waveform_parameters','snrs','seed','budget','batch'])
    preset('waveforms','OFDM / OTFS / AFDM','OFDM / OTFS / AFDM',
           '128 位无编码 QPSK，共用双径信道和随机流。','128 uncoded bits, QPSK, two paths and paired streams.',
           compare('waveform',dict(raw,channel=dict(model='iq_echo',parameters=dict(delay=1,echo=.4,offset=.01))),
                   [dict(label=model.upper(),waveform=dict(model=model)) for model in ('ofdm','otfs','afdm')],iq),
           ['source_bits','channel_parameters','snrs','seed','budget','batch'])
    preset('coded-ofdm','极化码 OFDM 链路','Polar-coded OFDM','编码、OFDM、复高斯噪声与 SCL 译码。',
           'Coding, OFDM, complex AWGN and SCL.',
           stats(dict(polar,waveform=dict(model='ofdm'),channel=dict(model='iq_awgn')),[4],
                 ['FER','BER','waveform.pre_ber','waveform.evm_pct']),fields+['waveform_parameters'])
    direct=dict(sampling,snrs=[0],adaptive=False,max_frames=1000,decoder='hard_bits',channel=dict(model='llr-input'))
    preset('channel-bits','仅信道 · 误码统计','Channel-only BER',
           '无需码库和波形，全零参考字经过直接 LLR 信道后硬判决。',
           'No code or waveform. Hard decisions on a zero-word LLR channel.',
           stats(dict(raw,adaptive=False,channel=dict(model='awgn'))),
           ['source_bits','channel_parameters','snrs','seed','budget','batch'])
    preset('encoder-weight','仅编码 · 码字重量','Encoder weights',
           '随机消息经过实际编码，检查码字重量和比特。无波形、无信道、无译码。',
           'Encode random messages, then inspect bits and Hamming weights. No waveform, propagation or decoder.',
           stats(direct,metrics=['channel.source_weight','channel.codeword_weight']),
           ['code_ids','channel_parameters','seed','budget','batch'])
    preset('decoder-input','仅译码 · 指定 LLR','Decoder with controlled LLR',
           '选择极化码结构，直接输入全零参考字的 LLR，默认翻转第 0 位。',
           'Use the polar code as a profile. The zero word bypasses encoding. Flip position 0 by default.',
           stats(dict(direct,decoder='scl_fast',channel=dict(model='llr-input',
                    parameters=dict(source='zero_word',strength=12.,flips='0'))),[4],
                 ['channel.input_ber','FER','BER','scl_errors']),
           ['code_ids','list_sizes','channel_parameters','seed','budget','batch'])
    return records
