"""Portable code schema and the existing anytime-valid FER protocol."""
from decimal import Decimal, InvalidOperation
from datetime import datetime, timezone
from functools import lru_cache
import hashlib
import json
import math
import numbers
import re

from scipy.optimize import brentq
from scipy.special import betaln, xlogy


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(',', ':'),
                                     ensure_ascii=True, allow_nan=False).encode('ascii')).hexdigest()


def integer(value, name, minimum=0, maximum=2**63-1):
    if isinstance(value, bool) or not isinstance(value, (str, numbers.Integral)):
        raise ValueError(f'{name} 必须是整数')
    try:
        result = int(value, 0) if isinstance(value, str) and value.lower().startswith('0x') else int(value)
    except (ValueError, TypeError):
        raise ValueError(f'{name} 不是有效整数') from None
    if not minimum <= result <= maximum:
        raise ValueError(f'{name} 必须在 {minimum}～{maximum} 之间')
    return result


def pac_columns(n, profile, generator):
    if not generator or generator[0] != 1 or any(type(g) is not int or g not in (0, 1) for g in generator):
        raise ValueError('PAC generator 必须是以 1 开头的二进制数组')
    inverse = [1] + [0]*(n-1)
    for delay in range(1, n):
        inverse[delay] = sum(generator[j]*inverse[delay-j]
                             for j in range(1, min(delay+1, len(generator)))) & 1
    info, representations, columns = set(profile), [], []
    for j in range(n):
        if j in info:
            representations.append(1 << j)
            columns.append(0)
        else:
            expression = 0
            for delay in range(1, j+1):
                if inverse[delay]:
                    expression ^= representations[j-delay]
            representations.append(expression)
            columns.append(expression)
    return columns


@lru_cache(maxsize=128)
def detect_pac(n,profile,columns):
    """Find an equivalent causal convolution (up to 64 delays), then verify it.

    Solve GF(2) equations for g[1:] using u-position representations. Free
    variables are zero. A candidate is advertised only after every constraint
    equals the fully expanded PAC construction, so hints cannot alter a code.
    """
    if not any(columns):return None
    info=set(profile)
    def matches(generator):
        inverse=[1];representations=[]
        for j in range(n):
            if j:
                inverse.append(sum(generator[d]*inverse[j-d] for d in range(1,min(j+1,len(generator))))&1)
            if j in info:representations.append(1<<j)
            else:
                value=0
                for d in range(1,j+1):
                    if inverse[d]:value^=representations[j-d]
                if value!=columns[j]:return False
                representations.append(value)
        return True
    # Common short kernels first; expand every frozen constraint to verify.
    common=((1,1),(1,1,1),(1,0,1,1,0,1,1))
    for generator in common:
        if len(generator)<=n and matches(generator):return generator
    memory=min(64,n-1);info=set(profile)
    representations=[1<<j if j in info else columns[j] for j in range(n)]
    basis={};checked=0
    for j in range(n):
        if j in info:continue
        equations={}
        for d in range(1,min(j,memory)+1):
            bits=representations[j-d]
            while bits:
                bit=bits&-bits;bits^=bit
                equations[bit]=equations.get(bit,0)^(1<<(d-1))
        if not equations and not columns[j]:continue
        checked+=1
        for bit in set(equations)|{1<<i for i in profile if columns[j]>>i&1}:
            row=equations.get(bit,0);rhs=int(bool(columns[j]&bit))
            while row:
                pivot=(row&-row).bit_length()-1
                if pivot not in basis:
                    basis[pivot]=(row,rhs);break
                b,r=basis[pivot];row^=b;rhs^=r
            if not row and rhs:return None
        if len(basis)==memory or checked>=128:break
    solution=0
    for pivot,(row,rhs) in sorted(basis.items(),reverse=True):
        if rhs^((row&solution).bit_count()&1):solution|=1<<pivot
    # Equations identify inverse-convolution coefficients, not g itself.
    inverse=[1]+[(solution>>i)&1 for i in range(solution.bit_length())]
    generator=[1]+[0]*(n-1)
    for j in range(1,n):generator[j]=sum(inverse[d]*generator[j-d] for d in range(1,min(j+1,len(inverse))))&1
    while len(generator)>1 and not generator[-1]:generator.pop()
    if matches(generator):return tuple(generator)
    # Search short convolutions when a truncated inverse is underdetermined.
    for memory in range(1,min(10 if n<=2048 else 7,n-1)+1):
        for middle in range(1<<(memory-1)):
            candidate=(1,)+tuple((middle>>i)&1 for i in range(memory-1))+(1,)
            if candidate not in common and matches(candidate):return candidate
    return None


def normalize_code(raw, name=None):
    if isinstance(raw, str):
        raw = json.loads(raw.lstrip('\ufeff'))
    if not isinstance(raw, dict):
        raise ValueError('每个码必须是 JSON 对象')
    meta=raw.get('metadata')
    if isinstance(meta,dict) and 'design_outputs' in meta:
        from .measurements import validate_design_outputs
        validate_design_outputs(meta['design_outputs'])
    if raw.get('schema_version',1) != 1:
        raise ValueError('支持 schema_version=1（包含旧版格式及向下兼容的可选字段）')
    if isinstance(raw.get('family'),str) and (raw['family'] in ('ldpc','binary_linear') or raw['family'].startswith('x_')):
        from .linear_codes import normalize
        return normalize(raw,name)
    if raw.get('precoding_matrix') is not None:
        from .matrix_code import causal_from_matrix,parse_matrix
        derived=causal_from_matrix(parse_matrix(raw['precoding_matrix']))
        if raw.get('N') is not None and integer(raw['N'],'N')!=derived['N']:raise ValueError('N 与预编码矩阵不一致')
        if raw.get('profile') is not None and sorted(raw['profile'])!=derived['profile']:raise ValueError('profile 与矩阵的因果自由位不一致')
        raw=dict(raw,**derived)
    n = integer(raw.get('N'), 'N', 2, 16384)
    if n & (n-1):
        raise ValueError('N 必须是 2 的幂')
    profile_raw = raw.get('profile', raw.get('information_positions'))
    if not isinstance(profile_raw, list) or not profile_raw:
        raise ValueError('profile 必须是非空信息位索引数组（从 0 开始）')
    profile = sorted(integer(i, 'profile 索引', 0, n-1) for i in profile_raw)
    if len(set(profile)) != len(profile):
        raise ValueError('profile 包含重复位置')
    if raw.get('K') is not None and integer(raw['K'], 'K', 1, n) != len(profile):
        raise ValueError('K 应等于 profile 长度；CRC 的净信息维数用 payload 表示')
    generator = raw.get('pac_generator', raw.get('generator'))
    family = raw.get('family', 'pac' if generator else 'polar_subcode')
    if family not in ('polar', 'pac', 'polar_subcode'):
        raise ValueError('family 应为 polar、pac 或 polar_subcode')
    columns = None
    if 'columns' in raw:
        if not isinstance(raw['columns'], list) or len(raw['columns']) != n:
            raise ValueError('columns 应有 N 个整数或十六进制字符串')
        columns = [integer(c, 'columns', 0, (1 << n)-1) for c in raw['columns']]
    supports = raw.get('support', raw.get('supports'))
    if raw.get('expressions') is not None:
        if not isinstance(raw['expressions'],str):raise ValueError('expressions 应为文本')
        supports={}
        for line in raw['expressions'].splitlines():
            if not line.strip():continue
            match=re.fullmatch(r'\s*u\[(\d+)\]\s*=\s*(.*?)\s*',line)
            if not match or match[1] in supports:raise ValueError('冻结表达式格式应为 u[6] = u[1] ^ u[3]，每个位置一行')
            if int(match[1]) in profile:raise ValueError('动态冻结表达式不能赋值给信息位，请先修改 profile')
            terms=match[2].split('^');indices=set()
            for term in terms:
                if term.strip()=='0':continue
                bit=re.fullmatch(r'\s*u\[(\d+)\]\s*',term)
                if not bit:raise ValueError('只支持因果 GF(2) 线性表达式；常数 1 与非线性项不支持')
                i=int(bit[1]);indices.symmetric_difference_update({i})
            supports[match[1]]=sorted(indices)
    if supports is not None:
        derived = [0]*n
        if isinstance(supports, list):
            if len(supports) != n:
                raise ValueError('support 数组必须有 N 行；也可以使用位置到数组的稀疏对象')
            rows = enumerate(supports)
        elif isinstance(supports, dict):
            rows = supports.items()
        else:
            raise ValueError('support 应为数组或稀疏对象')
        for j, row in rows:
            j = integer(j, 'support 位置', 0, n-1)
            if not isinstance(row, list):
                raise ValueError('每条 support 必须是索引数组')
            indices = [integer(i, 'support 索引', 0, n-1) for i in row]
            if len(set(indices)) != len(indices):
                raise ValueError('support 不能包含重复索引')
            derived[j] = sum(1 << i for i in indices)
        expanded=[];representations=[];info=set(profile)
        for j,c in enumerate(derived):
            if c>>j or (j in info and c):raise ValueError(f'位置 {j} 的约束必须只引用更早的位置，信息位不能受约束')
            value=0
            while c:
                bit=c&-c;value^=representations[bit.bit_length()-1];c^=bit
            expanded.append(value);representations.append(1<<j if j in info else value)
        derived=expanded
        if columns is not None and derived != columns:
            raise ValueError('support 与 columns 表示的约束不一致')
        columns = derived
    if generator is not None:
        if not isinstance(generator,list):raise ValueError('PAC generator 应为二进制系数数组')
        if len(generator) > n:
            raise ValueError('PAC generator 长度不能超过 N')
        expected = pac_columns(n, profile, generator)
        if columns is not None and expected != columns:
            raise ValueError('PAC generator 与给定 support 不一致')
        columns = expected
    if columns is None:
        columns = [0]*n
    mask, info = sum(1 << i for i in profile), set(profile)
    for j, c in enumerate(columns):
        if c >> j or c & ~mask or (j in info and c):
            raise ValueError(f'位置 {j} 的约束不是因果约束：只能引用更早的信息位')
    recognized=tuple(generator) if generator is not None and any(columns) else detect_pac(n,tuple(profile),tuple(columns))
    family='polar' if not any(columns) else 'pac' if recognized else 'polar_subcode'
    crc = raw.get('crc')
    if crc is not None and (not isinstance(crc, dict) or not crc):
        raise ValueError('crc 应为 width/polynomial 对象')
    crc_width = integer(crc.get('width'), 'CRC width', 1, 32) if crc else 0
    payload = integer(raw.get('payload', len(profile)-crc_width), 'payload', 1, len(profile))
    if crc:
        if not isinstance(crc, dict):
            raise ValueError('crc 应为 width/polynomial 对象')
        width = integer(crc.get('width'), 'CRC width', 1, 32)
        poly=crc.get('polynomial')
        if isinstance(poly,str) and 'x' in poly.lower() and not poly.lower().startswith('0x'):
            bits=0
            for term in poly.lower().replace(' ','').split('+'):
                match=re.fullmatch(r'(1|x|x\^(\d+))',term)
                if not match:raise ValueError('CRC 表达式应为 x^8+x^2+x+1')
                exponent=0 if term=='1' else 1 if term=='x' else integer(match[2],'CRC 次数',0,32)
                bits^=1<<exponent
            poly=bits
        polynomial = integer(poly, 'CRC polynomial', 1 << width, (1 << (width+1))-1)
        if not polynomial & 1 or payload+width != len(profile):
            raise ValueError('CRC 多项式常数项必须为 1，payload + width 必须等于 K')
        crc = dict(width=width, polynomial=hex(polynomial))
    elif payload != len(profile):
        raise ValueError('无 CRC 时 payload 必须等于 K')
    title = str(name or raw.get('name') or raw.get('label') or raw.get('id') or '未命名码').strip()
    if not title or len(title) > 160:
        raise ValueError('名称长度应为 1～160 个字符')
    support = {str(j): [i for i in profile if c >> i & 1] for j, c in enumerate(columns) if c}
    description = raw.get('description', '')
    if not isinstance(description, str) or len(description) > 4000:
        raise ValueError('description 应为不超过 4000 字符的文本')
    created = raw.get('created_at')
    if created is None:
        created = datetime.now(timezone.utc)
    else:
        try:
            created = datetime.fromisoformat(created.replace('Z', '+00:00'))
            if created.tzinfo is None:
                raise ValueError()
        except (ValueError, TypeError, AttributeError):
            raise ValueError('created_at 应为带时区的 ISO 8601 时间，例如 2026-10-07T12:00:00Z') from None
    canonical = dict(schema_version=1, name=title, description=description,
                     created_at=created.astimezone(timezone.utc).isoformat().replace('+00:00','Z'),
                     family=family, N=n, K=len(profile), payload=payload, rate=payload/n,
                     profile=profile, support=support, crc=crc or None,
                     frozen_convention='causal_linear_GF2_missing_is_zero')
    if recognized is not None:
        canonical['pac_generator'] = list(recognized)
    if crc:
        canonical['crc'] = crc
    for flag in ('systematic','bit_reversal'):
        if type(raw.get(flag,False)) is not bool:raise ValueError(flag+' 必须是布尔值')
        canonical[flag]=raw.get(flag,False)
    if canonical['systematic']:
        if raw.get('systematic_positions') is not None:canonical['systematic_positions']=raw['systematic_positions']
        from .matrix_code import message_map
        message_map(canonical)
    canonical['profile_hash'] = digest(dict(N=n, profile=profile))
    canonical['support_hash'] = digest(dict(N=n, columns_hex=[hex(c) for c in columns]))
    identity=dict(N=n, profile=profile, columns_hex=[hex(c) for c in columns],payload=payload,crc=crc)
    # Default flags keep every existing scientific identity unchanged.
    if canonical['systematic']:identity.update(systematic=True,systematic_positions=canonical['systematic_positions'])
    if canonical['bit_reversal']:identity['bit_reversal']=True
    canonical['code_hash'] = digest(identity)
    if isinstance(raw.get('metadata'), dict):
        canonical['metadata'] = raw['metadata']
    return canonical


def native_design(code):
    columns = [0]*code['N']
    for j, row in code['support'].items():
        columns[int(j)] = sum(1 << i for i in row)
    result = dict(code, columns=columns)
    if code.get('crc'):
        result['crc'] = dict(width=code['crc']['width'], polynomial=int(code['crc']['polynomial'], 0))
    return result


def normalize_config(raw, codes, *, archived=False):
    if not isinstance(raw, dict) or not codes:
        raise ValueError('请选择至少一个码')
    if len({(c['N'], c['payload']) for c in codes}) != 1:
        raise ValueError('同一序列的码必须有相同 N 和 payload，以使用同一噪声和能量归一化')
    snrs = raw.get('snrs')
    if (isinstance(raw.get('channel'),dict) and raw['channel'].get('model')=='llr-input'
            and not any(k in raw for k in ('snrs','snr_start','snr_stop','snr_step'))):
        snrs=[0.]
    if snrs is not None and any(k in raw for k in ('snr_start','snr_stop','snr_step')):
        raise ValueError('SNR 范围和指定点只能二选一，不能同时提交')
    if snrs is None:
        try:
            start, stop, step = (Decimal(str(raw.get(k, v))) for k, v in
                                 [('snr_start', 1.5), ('snr_stop', 2.5), ('snr_step', .25)])
            if not all(v.is_finite() for v in (start, stop, step)) or step <= 0 or stop < start or (stop-start)/step > 199:
                raise ValueError('SNR 范围无效，最多 200 个点')
            snrs = [float(start+i*step) for i in range(int((stop-start)/step)+1)]
        except (InvalidOperation, TypeError):
            raise ValueError('SNR 必须是有效数字') from None
    if not isinstance(snrs, list) or not 1 <= len(snrs) <= 200:
        raise ValueError('snrs 应为 1～200 个信噪比的数组')
    try:snrs = [float(s) for s in snrs]
    except (ValueError,TypeError):raise ValueError('SNR 必须是有效数字') from None
    if len(set(snrs)) != len(snrs) or not all(math.isfinite(s) and -20 <= s <= 40 for s in snrs):
        raise ValueError('SNR 应为 -20～40 dB 的有限值且不能重复')
    decoder = str(raw.get('decoder', 'scl_fast'))
    from .programs import resolve, pin_config
    max_list = 1024 if archived else resolve('decoder',decoder,raw.get('decoder_version'))['max_list_size']
    try:
        alpha=float(raw.get('alpha',.05))
        relative=float(raw.get('relative_halfwidth',.2))
    except (TypeError,ValueError):raise ValueError('置信水平/相对半宽无效') from None
    config = dict(decoder=decoder, snrs=snrs, seed=str(integer(raw.get('seed', '2026100587000000'), 'seed', 0, 2**63-1)),
        list_size=integer(raw.get('list_size', min(32,max_list)), 'L', 1, max_list),
        chunk_size=integer(raw.get('chunk_size', 5000), 'chunk_size', 1, 1_000_000),
        batch_size=integer(raw.get('batch_size', 5000), 'batch_size', 1, 1_000_000),
        min_frames=integer(raw.get('min_frames', 50000), 'min_frames', 1, 10**12),
        max_frames=integer(raw.get('max_frames', 20_000_000), 'max_frames', 1, 10**12),
        extended_max_frames=integer(raw.get('extended_max_frames', 50_000_000), 'extended_max_frames', 1, 10**12),
        auto_extend=raw.get('auto_extend', True), adaptive=raw.get('adaptive',True), alpha=alpha,
        relative_halfwidth=relative,
        all_zero_codeword=True, shared_noise=True, arithmetic='float64_min_sum',
        N=codes[0]['N'], payload=codes[0]['payload'], rng='PCG64(seed + snr_index*10^12 + chunk_index)')
    if type(config['adaptive']) is not bool:raise ValueError('adaptive 应为布尔值')
    if not config['adaptive']:
        config.update(min_frames=1,auto_extend=False,extended_max_frames=config['max_frames'])
    if type(config['auto_extend']) is not bool or not 0 < config['alpha'] < 1 or not 0 < config['relative_halfwidth'] < 1:
        raise ValueError('auto_extend/置信水平/相对半宽无效')
    if config['max_frames'] < config['min_frames'] or config['extended_max_frames'] < config['max_frames']:
        raise ValueError('应满足 min_frames ≤ max_frames ≤ extended_max_frames')
    if config['batch_size'] > config['chunk_size']:
        config['batch_size'] = config['chunk_size']
    if 'rng_snr_index' in raw:
        config['rng_snr_index'] = integer(raw['rng_snr_index'], '随机流 SNR 索引', 0, 1999)
    from .channels import normalize_channel
    raw_channel=raw.get('channel')
    if 'waveform' in raw:
        from .signal_chain_v1 import combine
        raw_channel=combine(raw_channel,raw['waveform'],config['N'])
    channel = normalize_channel(raw_channel, config['N'], archived=archived)
    if channel:
        config['channel'] = channel
        config['rng'] = 'PCG64(SeedSequence(seed,snr_index,chunk,0x504f4c43); independent noise/scatter/power streams)'
        if channel['sampler'] == 'flat_coherent_iq_v2':
            config['rng'] = 'PCG64(SeedSequence(seed,snr_index,absolute_frame_or_episode,0x504f4c32,domain); frame-addressed noise and episode-addressed channel)'
    if channel and channel.get('modulation')=='qpsk' and config['N']%2:
        raise ValueError('QPSK 需要偶数码长')
    pin_config(config,raw,archived=archived)
    if not archived:
        from .programs import check_codes
        check_codes(config,codes)
    rule = raw.get('stop_rule', 'relative')
    if rule not in ('relative', 'fer_upper'):
        raise ValueError('停止准则应为相对精度或 FER 上界')
    if rule == 'fer_upper':
        try:
            target = float(raw['fer_target'])
        except (KeyError, TypeError, ValueError):
            raise ValueError('请输入 0 与 1 之间的目标 FER') from None
        if not 0 < target < 1:
            raise ValueError('目标 FER 必须在 0 与 1 之间')
        config.update(stop_rule=rule, fer_target=target)
    if 'episode_stopping' in raw:
        if raw['episode_stopping'] != 'complete_episode_v1':
            raise ValueError('未知的独立片段判停规则')
        config['episode_stopping'] = raw['episode_stopping']
    return config


def point_summary(errors, frames, config, cap, temporal=None):
    interval,relative,converged,status = _point_summary(errors,frames,config['alpha'],config['min_frames'],config['relative_halfwidth'],cap)
    from .temporal_stats import episode_size, confidence
    size = episode_size(config)
    extra = dict(confidence_basis='independent_frame_beta_binomial_mixture')
    if size > 1:
        interval,relative = confidence(temporal, errors, frames, config['alpha'])
        converged = frames >= config['min_frames'] and frames % size == 0 and relative is not None and relative <= config['relative_halfwidth']
        status = 'converged' if converged else 'frame_cap_unconverged' if frames >= cap else 'running'
        extra = dict(confidence_basis='independent_episode_empirical_bernstein', independent_episodes=(temporal or {}).get('completed',0), confidence_frames=(temporal or {}).get('completed',0)*size, incomplete_episode_frames=frames%size)
    if config.get('stop_rule') == 'fer_upper':
        converged = (frames >= config['min_frames'] and frames % size == 0
                     and interval[1] < config['fer_target'])
        status = 'converged' if converged else 'frame_cap_unconverged' if frames >= cap else 'running'
    if not config.get('adaptive',True):status='fixed_complete' if frames>=cap else 'running'
    estimate=errors/frames if frames else 0.
    return dict(frames=frames, errors=errors, FER=estimate,
                confidence_sequence=list(interval),confidence_level=1-config['alpha'],
                absolute_halfwidth=max(estimate-interval[0],interval[1]-estimate),
                relative_halfwidth=relative,precision_met=converged,status=status,
                stop_reason=(('fer_upper_target' if config.get('stop_rule') == 'fer_upper' else 'relative_precision')
                             if status == 'converged' else status),**extra)


@lru_cache(maxsize=32768)
def _point_summary(errors,frames,alpha,min_frames,relative_halfwidth,cap):
    if frames == 0:
        interval = [0., 1.]
    else:
        p = errors/frames
        log_integral = betaln(errors+.5, frames-errors+.5)-betaln(.5, .5)
        def boundary(x):
            return log_integral-xlogy(errors, x)-xlogy(frames-errors, 1-x)-math.log(1/alpha)
        lo = 0. if errors == 0 else brentq(boundary, 1e-300, p, xtol=1e-16)
        hi = 1. if errors == frames else brentq(boundary, p, 1-1e-15, xtol=1e-16)
        interval = [float(lo), float(hi)]
    estimate = errors/frames if frames else 0.
    relative = max(estimate-interval[0], interval[1]-estimate)/estimate if errors else None
    converged = frames >= min_frames and relative is not None and relative <= relative_halfwidth
    return tuple(interval),relative,converged,'converged' if converged else 'frame_cap_unconverged' if frames >= cap else 'running'
