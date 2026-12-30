"""Binary parity-check codes, deterministic repeat-accumulate example and min-sum."""
from datetime import datetime, timezone
from functools import lru_cache
import json
import re
import numpy as np

from .model import digest, integer


@lru_cache(maxsize=16)
def _basis(matrix):
    # Pivot from the right so a systematic [A | B] with invertible B keeps its
    # original message order. Dependent checks remain in the decoding graph.
    rows = {}
    operations = 0
    for edges in matrix:
        row = sum(1<<j for j in edges)
        while row:
            pivot = row.bit_length()-1
            if pivot not in rows:
                rows[pivot] = row ^ (1<<pivot)
                break
            row ^= (1<<pivot) | rows[pivot]
            operations += 1
            if operations>4_000_000:
                raise ValueError('校验矩阵消元开销过大，请先转换为稀疏系统形式')
    return tuple(sorted(rows.items()))


def normalize(raw, name=None):
    n = integer(raw.get('N'),'N',2,16384)
    family = raw['family']
    if raw.get('crc') is not None or raw.get('bit_reversal',False) is not False:
        raise ValueError('此码族不能套用极化码的 CRC 或输出逆序参数')
    if any(f in raw for f in ('pac_generator','generator','precoding_matrix','expressions','columns')) or raw.get('support'):
        raise ValueError('非极化码不接受极化预编码参数')
    title = name or raw.get('name') or f'{family.upper()} N{n}'
    desc = raw.get('description','')
    if (not isinstance(title,str) or not 1<=len(title.strip())<=160 or
            not isinstance(desc,str) or len(desc)>4000):
        raise ValueError('名称应为 1～160 字符，描述最多 4000 字符')
    try:
        created = (datetime.fromisoformat(raw['created_at'].replace('Z','+00:00'))
                   if raw.get('created_at') is not None else datetime.now(timezone.utc))
        if created.tzinfo is None:
            raise ValueError()
    except (TypeError,AttributeError,ValueError):
        raise ValueError('created_at 应为含时区的 ISO 8601 时间') from None
    value = dict(schema_version=1,name=title.strip(),description=desc,
                 created_at=created.astimezone(timezone.utc).isoformat().replace('+00:00','Z'),
                 N=n,family=family,crc=None,bit_reversal=False,support={})
    if family in ('ldpc','binary_linear'):
        matrix = raw.get('checks')
        if not isinstance(matrix,list) or not 1<=len(matrix)<=16384:
            raise ValueError('checks 应为 1～16384 行稀疏校验矩阵')
        rows,covered,edges = [],set(),0
        for i,indices in enumerate(matrix):
            if not isinstance(indices,list) or not 2<=len(indices)<=n:
                raise ValueError(f'校验行 {i} 至少含两个不同的位索引')
            row = tuple(sorted(integer(j,'校验位索引',0,n-1) for j in indices))
            if len(row)!=len(set(row)):
                raise ValueError(f'校验行 {i} 出现重复索引')
            edges += len(row)
            if edges>262144:
                raise ValueError('校验矩阵最多支持 262144 条边')
            covered.update(row)
            rows.append(row)
        if len(set(rows))!=len(rows) or len(covered)!=n:
            raise ValueError('禁止重复的校验行，所有码位至少连接一个校验')
        rows.sort()
        pivots = dict(_basis(tuple(rows)))
        positions = [i for i in range(n) if i not in pivots]
        k = len(positions)
        if not k or any(integer(raw.get(f,k),f,1,n)!=k for f in ('K','payload')):
            raise ValueError(f'K 和 payload 应等于 N − rank(H) = {k}，且须大于零')
        if any(field in raw and raw[field]!=positions for field in ('profile','systematic_positions')) or raw.get('systematic',True) is not True:
            raise ValueError('系统位应与校验矩阵的右主元消元结果一致')
        value.update(checks=[list(row) for row in rows],systematic=True,systematic_positions=positions,
                     profile=positions,rank=len(pivots),edges=edges)
        structure = dict(checks=value['checks'],systematic_positions=positions)
    else:
        if not re.fullmatch('x_[a-z][a-z0-9_]{0,43}',family):
            raise ValueError('外部自定义码族使用 x_ 前缀')
        k = integer(raw.get('K'),'K',1,n)
        definition = raw.get('definition')
        if not isinstance(definition,dict) or not definition or len(json.dumps(definition,allow_nan=False))>2**20:
            raise ValueError('自定义码须提供不超过 1 MiB 的 definition 对象')
        positions = raw.get('systematic_positions',[])
        if not isinstance(positions,list) or (positions and
                (len(positions)!=k or len({integer(i,'系统位',0,n-1) for i in positions})!=k)):
            raise ValueError('系统位应为 K 个不同的码位')
        positions = [int(i) for i in positions]
        value.update(systematic=bool(positions),systematic_positions=positions,profile=positions,definition=definition)
        structure = dict(definition=definition,systematic_positions=positions)
    payload = integer(raw.get('payload',k),'payload',1,k)
    value.update(K=k,payload=payload,rate=payload/n,profile_hash=digest([n,positions]),
                 support_hash=digest(structure),code_hash=digest(dict(family=family,N=n,K=k,payload=payload,**structure)))
    if isinstance(raw.get('metadata'),dict):
        value['metadata'] = raw['metadata']
    return value


def generate_ira(options):
    n,k,degree = options['length'],options['dimension'],options['degree']
    m = n-k
    if not 1<=k<n or not 2<=degree<=m:
        raise ValueError('LDPC 应满足 1 ≤ K < N，且 2 ≤ 信息位度数 ≤ N − K')
    rng = np.random.default_rng(options['seed'])
    rows = [[k+i-1,k+i] if i else [k] for i in range(m)]
    for j in range(k):
        for i in rng.choice(m,size=degree,replace=False):
            rows[int(i)].append(j)
    if len(rows[0])<2:
        rows[0].append(int(rng.integers(k)))
    return dict(family='ldpc',N=n,K=k,name=f'IRA-LDPC N{n} K{k} d{degree} s{options["seed"]}',
                checks=rows,metadata={'construction':{'method':'ira','degree':degree,'seed':options['seed']}})


def encode(code, bits):
    basis = _basis(tuple(tuple(r) for r in code['checks']))
    output = []
    for msg in np.atleast_2d(bits):
        value = sum(int(b)<<p for p,b in zip(code['systematic_positions'],msg))
        for pivot,mask in basis:
            value |= ((value & mask).bit_count() & 1)<<pivot
        output.append(np.unpackbits(np.frombuffer(value.to_bytes((code['N']+7)//8,'little'),dtype=np.uint8),
                                    bitorder='little')[:code['N']])
    result = np.asarray(output,dtype=np.uint8)
    return result[0] if bits.ndim==1 else result


class MinSum:
    """Flooding normalized min-sum. Stop each word at its first valid syndrome."""
    def __init__(self,code,options):
        matrix = code['checks']
        self.start = np.cumsum([0]+[len(r) for r in matrix[:-1]])
        self.variable = np.array([j for row in matrix for j in row],dtype=np.int32)
        self.check = np.repeat(np.arange(len(matrix)),[len(r) for r in matrix])
        self.order = np.argsort(self.variable,kind='stable')
        self.offset = np.cumsum(np.r_[0,np.bincount(self.variable)[:-1]])
        self.positions = code['systematic_positions']
        self.iterations = options['iterations']
        self.factor = options['scale']

    def _decode(self, llr):
        channel = np.clip(llr,-1e6,1e6)
        active = np.arange(len(channel))
        q = channel[:,self.variable]
        bits = np.zeros(len(channel),dtype=np.uint32)
        for step in range(self.iterations):
            neg = q < 0
            parity = np.logical_xor.reduceat(neg,self.start,axis=1)
            mag = np.abs(q)
            first = np.minimum.reduceat(mag,self.start,axis=1)
            hit = mag == first[:,self.check]
            unique = np.add.reduceat(hit,self.start,axis=1)==1
            second = np.minimum.reduceat(np.where(hit,np.inf,mag),self.start,axis=1)
            values = np.where(hit & unique[:,self.check],second[:,self.check],first[:,self.check])
            message = self.factor * np.where(neg ^ parity[:,self.check],-values,values)
            post = channel[active]+np.add.reduceat(message[:,self.order],self.offset,axis=1)
            hard = post < 0
            bits[active] = hard[:,self.positions].sum(axis=1)
            bad = np.logical_xor.reduceat(hard[:,self.variable],self.start,axis=1).any(axis=1)
            if not bad.any() or step+1==self.iterations:
                break
            q = np.clip(post[bad][:,self.variable]-message[bad],-1e6,1e6)
            active = active[bad]
        return bits

    def statistics(self,llr):
        # Bound intermediate arrays independent of the total simulation batch size.
        width = max(1,min(1024,300000//len(self.variable)))
        bits = np.concatenate([self._decode(llr[i:i+width]) for i in range(0,len(llr),width)])
        return bits>0,bits
