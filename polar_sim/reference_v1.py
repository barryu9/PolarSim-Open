"""Frame-addressed bit sources, optional batched encoding and controlled LLR injection."""
from hashlib import sha256
from pathlib import Path
import re

import numpy as np

from . import signal_codec_v1 as codec
from .model import digest
from .signal_chain_v1 import SHA as SIGNAL_SHA, check_code, raw_frame, uncoded

# The hyphen reserves an ID outside the third-party namespace of all previous releases.
ID = 'llr-input'
VERSION = '1.0.0'
SAMPLER = 'reference_llr_v1'
RNG = 'reference_llr_v1(seed,snr_index,absolute_batch_start,domain)'
SHA = digest([SAMPLER, sha256(Path(__file__).read_bytes()).hexdigest(), SIGNAL_SHA,
              sha256(Path(__file__).with_name('linear_codes.py').read_bytes()).hexdigest()])


def entry():
    from .programs import parameter
    def output(key, label, en, unit='bits'):
        return dict(key=key, type='number', reduce='mean', label=label, label_en=en, unit=unit)
    return dict(
        kind='channel', id=ID, version=VERSION, name='LLR · Direct input', api=1,
        builtin=True, batch='numpy-v1', interface='reference-v1', bypass=True, sha256=SHA,
        parameters=[
            parameter('source', '消息或参考字', 'Message or reference', 'random',
                      choices=['random', 'zeros', 'ones', 'zero_word'],
                      help='random 随机消息，zeros / ones 固定消息，zero_word 直接给出全零码字并跳过编码。',
                      help_en='random, zeros and ones produce messages. zero_word skips encoding and supplies the all-zero word.'),
            parameter('strength', 'LLR 绝对值', 'LLR magnitude', 12., .000001, 10000.),
            dict(key='flips', type='text', default='', max_length=256, label='翻转位置（从 0 起）',
                 label_en='Flip positions (zero-based)', help='留空或填 0,3,5 这样的发送比特下标。每帧相同。',
                 help_en='Leave blank or enter transmitted bit indices such as 0,3,5. Repeated for each frame.')],
        outputs=[output('source_weight', '消息汉明重量', 'Message Hamming weight'),
                 output('codeword_weight', '发送比特汉明重量', 'Transmitted Hamming weight'),
                 output('input_ber', '输入硬判决误比特率', 'Input hard-decision BER', '')],
        readme={'zh-CN':'跳过波形与物理信道。指定正的软信息幅度和固定翻转位置。选 zero_word 时无需执行编码。'
                        '仅使用一个实验点，横坐标只是标签。输入耗时含消息生成、可选编码、观测及软信息准备。',
                'en':'Bypass waveform and propagation. Choose an LLR magnitude and fixed sign flips. '
                     'zero_word skips encoding. Use a single point whose coordinate is only a label. '
                     'Input time includes messages, optional encoding, observations and LLR preparation.'})


def positions(value, n):
    if not value.strip():
        return []
    fields = re.split(r'[,，]', value)
    if any(not re.fullmatch(r'[0-9]{1,5}', field.strip()) for field in fields):
        raise ValueError('翻转位置用逗号分隔，例如 0,3,5。留空表示不翻转')
    result = [int(field) for field in fields]
    if len(set(result)) != len(result) or max(result) >= n:
        raise ValueError(f'翻转位置应在 0～{n-1} 之间且不能重复')
    return sorted(result)


def normalize(raw, n, archived=False):
    from .programs import HASH, parameters, resolve
    if raw.get('model') != ID or set(raw) - {'model', 'version', 'parameters', 'sampler', 'sampler_sha256'}:
        raise ValueError('直接输入仅允许 model、version 和 parameters')
    spec = resolve('channel', ID, raw.get('version'))
    opts = parameters(spec, raw.get('parameters', {}))
    opts['flips'] = ','.join(map(str, positions(opts['flips'], n)))
    fingerprint = raw.get('sampler_sha256', SHA)
    if (raw.get('sampler', SAMPLER) != SAMPLER or not isinstance(fingerprint, str)
            or not HASH.fullmatch(fingerprint) or (not archived and fingerprint != SHA)):
        raise ValueError('直接输入采样器指纹不匹配，请恢复原程序版本')
    return dict(model=ID, version=VERSION, sampler=SAMPLER, sampler_sha256=fingerprint, parameters=opts)


def validate(config):
    if len(config['snrs']) != 1:
        raise ValueError('直接输入不使用噪声，请只填一个实验点，例如 0')
    if config['N'] * min(config['batch_size'], config['max_frames']) > 2097152:
        raise ValueError('请减小批量，直接输入每批最多 2097152 个发送比特')


def check_reference(config, code):
    if raw_frame(code):
        if code['code_hash'] != uncoded(code['N'])['code_hash']:
            raise ValueError('原始比特帧结构不匹配')
    elif config['channel']['parameters']['source'] != 'zero_word':
        check_code(config, code)


def build_sampler(config, code, index, chunk, absolute, observations=None, trace=None):
    from .measurements import validate_values
    n, k = code['N'], code['payload']
    opts = config['channel']['parameters']
    flips = positions(opts['flips'], n)
    source = opts['source']
    encode = None if source == 'zero_word' or raw_frame(code) else codec.build(code)
    seed, domain = int(config['seed']), config.get('rng_snr_index', index)
    sign = np.full(n, opts['strength'], dtype=np.float64)
    sign[flips] *= -1.
    # Both native and extension decoders operate in all-zero coordinates, in LLR/(2R) units.
    centered = sign if config['decoder'] == 'hard_bits' else sign * (n / (2 * k))

    def draw(offset, count):
        if n * count > 2097152:
            raise ValueError('直接输入超出批量上限')
        if source == 'random':
            rng = np.random.default_rng(np.random.SeedSequence([seed, domain, absolute + offset, 0x50534951, 0]))
            message = codec.random_bits(rng, count, k)
        else:
            message = np.full((count, k), int(source == 'ones'), dtype=np.uint8)
        if encode is not None:
            message.flags.writeable = False
            bits = encode(message)
        elif source == 'zero_word':
            bits = np.zeros((count, n), dtype=np.uint8)
        else:
            bits = message
        if bits.shape != (count, n) or bits.dtype != np.uint8:
            raise ValueError('编码结果与直接输入帧不匹配')
        values = dict(source_weight=message.sum(axis=1), codeword_weight=bits.sum(axis=1),
                      input_ber=np.full(count, len(flips) / n))
        if observations is not None:
            observations.record('channel', offset, count, values)
        else:
            validate_values('channel', config['outputs']['channel'], values, count)
        if trace is not None:
            trace.update(source=message, bits=bits, llr=sign * (1. - 2. * bits), channel_outputs=values)
        return np.broadcast_to(centered, (count, n)).copy()

    return draw
