"""Canonical task-only RF channels; absent/AWGN preserves legacy snapshots."""
import json
import math
import re
from .model import integer, digest
from .fading_v1 import SAMPLER, SAMPLER_SHA256

MODELS = ('awgn', 'rayleigh', 'rician', 'shadowed_rician', 'nakagami')
NAMES = dict(awgn='AWGN', rayleigh='Rayleigh', rician='Rician', shadowed_rician='Shadowed Rician', nakagami='Nakagami-m')


def number(raw, key, default, low, high):
    value = raw.get(key, default)
    if isinstance(value, bool):
        raise ValueError(f'{key} 应为有限数字')
    try:
        value = float(value)
    except (ValueError, TypeError):
        raise ValueError(f'{key} 应为有限数字') from None
    if not math.isfinite(value) or not low <= value <= high:
        raise ValueError(f'{key} 应在 {low}～{high} 之间')
    return value


def _normalize_v1(raw, n):
    if raw is None:
        return None
    if not isinstance(raw, dict):
        raise ValueError('channel 应为信道配置对象')
    model = raw.get('model', 'awgn')
    if model not in MODELS:
        raise ValueError('信道应为 awgn、rayleigh、rician、shadowed_rician 或 nakagami')
    if model == 'awgn':
        if set(raw)-{'model'}:
            raise ValueError('AWGN 不接受衰落参数')
        return None
    allowed = {'model', 'fading', 'block_symbols', 'K_dB', 'm', 'csi', 'modulation', 'normalization', 'sampler', 'sampler_sha256'}
    if set(raw)-allowed:
        raise ValueError('未知信道参数；当前仅支持独立帧、平坦衰落和完美 CSI')
    fixed = dict(csi='perfect', modulation='bpsk', normalization='unit_mean_power', sampler=SAMPLER, sampler_sha256=SAMPLER_SHA256)
    for key, value in fixed.items():
        if key in raw and raw[key] != value:
            raise ValueError(f'不支持或不匹配的信道 {key}；请使用对应版本继续旧任务')
    mode = raw.get('fading', 'frame')
    if mode not in ('frame', 'symbol', 'block'):
        raise ValueError('fading 应为 frame、symbol 或 block')
    result = dict(model=model, fading=mode, **fixed)
    if mode == 'block':
        size = integer(raw.get('block_symbols', n), '衰落块符号数', 1, n)
        # Scientifically identical endpoints have exactly one canonical identity.
        if size == 1:
            result['fading'] = 'symbol'
        elif size == n:
            result['fading'] = 'frame'
        else:
            result['block_symbols'] = size
    elif 'block_symbols' in raw:
        raise ValueError('只有 block 模式可填写 block_symbols')
    if model in ('rician', 'shadowed_rician'):
        result['K_dB'] = number(raw, 'K_dB', 10, -60, 60)
    elif 'K_dB' in raw:
        raise ValueError('只有 Rician / Shadowed Rician 可设置 K_dB')
    if model in ('nakagami', 'shadowed_rician'):
        result['m'] = number(raw, 'm', 1, .5 if model == 'nakagami' else .01, 1000)
    elif 'm' in raw:
        raise ValueError('只有 Nakagami / Shadowed Rician 可设置 m')
    return result


def normalize_channel(raw, n, *, archived=False):
    if not isinstance(raw, dict):return _normalize_v1(raw, n)
    if raw.get('model')=='llr-input' or raw.get('sampler')=='reference_llr_v1':
        from .reference_v1 import normalize
        return normalize(raw,n,archived)
    if raw.get('sampler')=='iq_chain_v1':
        from .signal_chain_v1 import normalize
        return normalize(raw,n,archived)
    if 'waveform' in raw:
        from .signal_chain_v1 import combine
        return combine({k:v for k,v in raw.items() if k!='waveform'},raw['waveform'],n)
    if raw.get('model','awgn') not in MODELS and ('version' in raw or 'parameters' in raw or raw.get('sampler')=='plugin_v1'):
        from .programs import custom_channel
        return custom_channel(raw,archived=archived)
    if 'version' in raw and raw.get('model','awgn') in MODELS:
        from .programs import resolve
        resolve('channel',raw.get('model','awgn'),raw['version'])
        raw = {k:v for k,v in raw.items() if k!='version'}
    modulation = raw.get('modulation', 'bpsk')
    if modulation not in ('bpsk', 'qpsk'):raise ValueError('modulation 应为 bpsk 或 qpsk')
    if modulation == 'bpsk' and raw.get('fading') != 'doppler':
        if raw == dict(model='awgn', modulation='bpsk'):return None
        return _normalize_v1(raw, n)
    from .fading_v2 import SAMPLER as V2, SAMPLER_SHA256 as SHA2
    model = raw.get('model', 'awgn')
    if model not in MODELS:raise ValueError('未知信道模型')
    allowed = {'model', 'modulation', 'csi', 'normalization', 'sampler', 'sampler_sha256'}
    if model != 'awgn':allowed |= {'fading', 'block_symbols', 'K_dB', 'm', 'symbol_rate_hz', 'max_doppler_hz', 'los_doppler_hz', 'episode_frames', 'sinusoids', 'temporal_model', 'frequency_compensation'}
    if set(raw) - allowed:raise ValueError('未知或不适用的信道参数')
    fixed = dict(csi='perfect', normalization='unit_mean_power', sampler=V2, sampler_sha256=SHA2)
    for k, v in fixed.items():
        if k in raw and raw[k] != v:raise ValueError(f'不匹配的信道 {k}；请使用对应版本续跑')
    result = dict(model=model, modulation=modulation, **fixed)
    if model == 'awgn':return result
    mode = raw.get('fading', 'frame')
    if mode not in ('frame', 'symbol', 'block', 'doppler'):raise ValueError('无效的衰落方式')
    result['fading'] = mode
    symbols = n // (2 if modulation == 'qpsk' else 1)
    if mode == 'block':
        size = integer(raw.get('block_symbols', symbols), '衰落块符号数', 1, symbols)
        if size == 1:result['fading'] = 'symbol'
        elif size == symbols:result['fading'] = 'frame'
        else:result['block_symbols'] = size
    elif 'block_symbols' in raw:raise ValueError('只有 block 可填写 block_symbols')
    if model in ('rician', 'shadowed_rician'):result['K_dB'] = number(raw, 'K_dB', 10, -60, 60)
    elif 'K_dB' in raw:raise ValueError('只有 Rician / Shadowed Rician 可设置 K_dB')
    if model in ('nakagami', 'shadowed_rician'):result['m'] = number(raw, 'm', 1, .5 if model == 'nakagami' else .01, 1000)
    elif 'm' in raw:raise ValueError('只有 Nakagami / Shadowed Rician 可设置 m')
    temporal = {'symbol_rate_hz', 'max_doppler_hz', 'los_doppler_hz', 'episode_frames', 'sinusoids', 'temporal_model', 'frequency_compensation'}
    if mode == 'doppler':
        fs = number(raw, 'symbol_rate_hz', 1e6, 1, 1e9)
        result.update(symbol_rate_hz=fs, max_doppler_hz=number(raw, 'max_doppler_hz', min(1000, fs / 4), 0, fs / 4),
            episode_frames=integer(raw.get('episode_frames', 16), '独立片段帧数', 1, 1024),
            sinusoids=integer(raw.get('sinusoids', 32), '正弦分量数', 8, 128),
            temporal_model='gaussian_copula_sos' if model == 'nakagami' else 'gaussian_sos_jakes_quadrature', frequency_compensation='perfect')
        if result['sinusoids'] % 2:raise ValueError('正弦分量数应为偶数')
        for k in ('temporal_model', 'frequency_compensation'):
            if k in raw and raw[k] != result[k]:raise ValueError(f'不支持的 {k}')
        if model in ('rician', 'shadowed_rician'):
            result['los_doppler_hz'] = number(raw, 'los_doppler_hz', 0, -fs / 4, fs / 4)
        elif 'los_doppler_hz' in raw:raise ValueError('只有带 LOS 的信道可设置 los_doppler_hz')
    elif set(raw) & temporal:raise ValueError('只有 Doppler 模式可设置时变参数')
    return result


def channel_key(channel):
    return digest(channel) if channel else 'awgn'


def channel_metadata(raw, n=16384):
    """Read plotting metadata without pretending to run an archived sampler."""
    if raw is None:return None
    if not isinstance(raw,dict):raise ValueError('曲线 channel 应为对象')
    if raw.get('sampler') in ('plugin_v1','iq_chain_v1','reference_llr_v1'):
        return normalize_channel(raw,n,archived=True)
    sampler = {k:raw[k] for k in ('sampler','sampler_sha256') if k in raw}
    result = normalize_channel({k:v for k,v in raw.items() if k not in sampler}, n)
    if not result:return None
    for key,value in sampler.items():
        if not isinstance(value,str) or not re.fullmatch('[a-zA-Z0-9_]{1,64}' if key=='sampler' else '[0-9a-f]{64}',value):
            raise ValueError('曲线采样器元数据无效')
        result[key]=value
    return result


def sample_offset(channel, n, payload):
    """Nominal mean TX energy per complex sample divided by N0, relative to Eb/N0."""
    if not n or not payload or payload>n:return None
    c=channel or {}
    if c.get('sampler')=='plugin_v1' or c.get('model') in ('iq_loopback','llr-input'):return None
    if c.get('sampler')=='iq_chain_v1':
        samples=c.get('geometry',{}).get('samples')
        if type(samples) is not int or not 1<=samples<=65536:return None
    else:
        samples=n/(2 if c.get('modulation')=='qpsk' else 1)
    return 10*math.log10(payload/samples)


def channel_label(channel):
    if not channel:
        return 'AWGN'
    if channel.get('sampler')=='iq_chain_v1':
        wave=channel['waveform']
        return ' · '.join(filter(None,[wave['model'].upper(),wave['parameters'].get('modulation','').upper(),
                                      channel['model'],channel_key(channel)[:8]]))
    if channel.get('sampler')=='reference_llr_v1':
        params=channel['parameters']
        return f"LLR ±{params['strength']:g} · {params['source']} · {channel_key(channel)[:8]}"
    if channel.get('sampler')=='plugin_v1':
        return f"{channel['model']} v{channel['version']} · {channel_key(channel)[:8]}"
    parts = [NAMES[channel['model']]]
    if 'K_dB' in channel:
        parts.append(f'K={channel["K_dB"]:g} dB')
    if 'm' in channel:
        parts.append(f'm={channel["m"]:g}')
    if channel['model'] == 'awgn':return 'AWGN · QPSK' if channel.get('modulation') == 'qpsk' else 'AWGN'
    mode = channel['fading']
    parts.append('整码字块衰落' if mode == 'frame' else '逐符号独立衰落' if mode == 'symbol' else f'时变 fd={channel["max_doppler_hz"]:g} Hz · Fs={channel["symbol_rate_hz"]:g} · {channel["episode_frames"]} 帧/片段 · M={channel["sinusoids"]}' if mode == 'doppler' else f'{channel["block_symbols"]} 符号/块')
    if mode == 'doppler' and 'los_doppler_hz' in channel:parts.append(f'LOS={channel["los_doppler_hz"]:g} Hz')
    if channel.get('modulation') == 'qpsk':parts.append('QPSK')
    return ' · '.join(parts)


CHANNEL_CSV_FIELDS = ['channel_model', 'channel_id', 'channel_label', 'channel_fading', 'channel_block_symbols', 'channel_K_dB', 'channel_m', 'channel_csi', 'channel_modulation', 'channel_normalization', 'channel_sampler', 'channel_sampler_sha256', 'channel_json', 'symbol_rate_hz', 'max_doppler_hz', 'los_doppler_hz', 'episode_frames', 'sinusoids', 'temporal_model', 'frequency_compensation']


def channel_csv(channel):
    c = channel or dict(model='awgn')
    return dict(zip(CHANNEL_CSV_FIELDS, [c['model'], channel_key(channel), channel_label(channel), c.get('fading', ''),
        c.get('block_symbols', ''), c.get('K_dB', ''), c.get('m', ''), *(['','',''] if c.get('sampler') in ('plugin_v1','iq_chain_v1','reference_llr_v1') else ['perfect',c.get('modulation','bpsk'),'unit_mean_power']),
        c.get('sampler', 'legacy_awgn'), c.get('sampler_sha256', ''), json.dumps(c, sort_keys=True, ensure_ascii=False, separators=(',', ':')),
        *[c.get(k,'') for k in CHANNEL_CSV_FIELDS[13:]]]))
