"""Compare only the common prefix of confirmed identical channel draws."""
import io
import numpy as np


def stream_key(config):
    channel = config.get('channel') or {}
    key = {
        'N': config['N'], 'payload': config['payload'], 'EbN0_dB': config['snrs'][0],
        'channel': channel, 'rng': config['rng'], 'seed': str(config['seed']),
        'rng_snr_index': config.get('rng_snr_index', 0),
    }
    if channel.get('sampler') != 'flat_coherent_iq_v2':
        key['chunk_size'] = config['chunk_size']
    if channel.get('sampler')=='iq_chain_v1':
        # Only known IQ channels have a guaranteed waveform-independent
        # random stream. Require equal physical frame size and energy.
        from .signal_chain_v1 import CHANNELS
        key['batch_size']=config['batch_size']
        key['bit_reference']=config.get('bit_reference','payload')
        if channel['model'] in CHANNELS:
            key['channel']={k:v for k,v in channel.items() if k not in ('waveform','geometry')}
            key['channel']['geometry']={k:channel['geometry'][k] for k in ('samples','energy')}
    if config.get('bit_reference'):
        key['bit_reference']=config['bit_reference']
    if channel.get('sampler') in ('plugin_v1','reference_llr_v1'):
        key['batch_size']=config['batch_size']
    return key


def inherit_stream(config, baseline):
    source = baseline['config']
    config = dict(config, seed=source['seed'], rng_snr_index=source.get('rng_snr_index', 0))
    differences = [k for k, v in stream_key(config).items() if v != stream_key(source).get(k)]
    differences.extend(sorted(set(stream_key(source))-set(stream_key(config))))
    if differences:
        raise ValueError('基线与新任务的随机样本条件不匹配：' + '、'.join(differences))
    return config


def _flags(store, task):
    for index in range(task['points'][0]['next_chunk']):
        record = store.chunk_record(task['id'], index)
        meta = record.metadata()
        with np.load(io.BytesIO(record.archive_bytes(meta)), allow_pickle=False) as archive:
            flags = np.unpackbits(archive['packed_errors'], bitorder='little')[:meta['frames']]
        if len(flags) != meta['frames'] or int(flags.sum()) != meta['errors']:
            raise ValueError('配对读取的错误位图与已提交统计不一致')
        yield flags


def compare(store, a, b):
    if a['id'] == b['id']:
        raise ValueError('请选择两个不同的任务')
    keys = stream_key(a['config']), stream_key(b['config'])
    differences = [k for k in keys[0].keys() | keys[1].keys() if keys[0].get(k) != keys[1].get(k)]
    if differences:
        return dict(compatible=False, differences=sorted(differences))
    if a['chunks_deleted'] or b['chunks_deleted']:
        raise ValueError('配对需要两个任务均保留逐帧 chunks')
    sources = _flags(store, a), _flags(store, b)
    episode = keys[0]['channel'].get('episode_frames', 1)
    absolute = keys[0]['channel'].get('sampler') == 'flat_coherent_iq_v2'
    limit = min(a['points'][0]['frames'], b['points'][0]['frames'])
    limit -= limit % episode
    frames = a_only = b_only = both = 0
    boundary_mismatch = False
    left = right = np.empty(0, dtype=np.uint8)
    while frames < limit:
        if not len(left):
            left = next(sources[0], None)
        if not len(right):
            right = next(sources[1], None)
        if left is None or right is None:
            raise ValueError('已提交帧数大于可读取的样本前缀')
        take = min(len(left), len(right), limit - frames)
        if not take:
            raise ValueError('空 chunk')
        x, y = left[:take], right[:take]
        joint = int(np.count_nonzero(x & y))
        both += joint
        a_only += int(x.sum()) - joint
        b_only += int(y.sum()) - joint
        frames += take
        left, right = left[take:], right[take:]
        if not absolute and frames < limit and bool(len(left)) != bool(len(right)):
            boundary_mismatch = True
            break
    return dict(compatible=True, frames=frames, only_a=a_only, only_b=b_only,
                both=both, neither=frames-a_only-b_only-both, rng_snr_index=keys[0]['rng_snr_index'],
                episode_frames=episode, boundary_mismatch=boundary_mismatch,
                available_frames=[a['points'][0]['frames'], b['points'][0]['frames']])
