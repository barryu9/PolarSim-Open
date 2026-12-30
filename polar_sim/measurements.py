"""Protocol for typed per-frame observations, reduction and versioned measurements.

Only reduced statistics are stored. Keep per-frame observations transient until
the manager knows the exact committed prefix. Timing always refers to complete
calls; never invent timing for a fraction of a batch.
"""
import math
import re

import numpy as np

TYPES = ('number','integer','boolean')
REDUCTIONS = ('mean','sum','min','max','rms')
MAX_ABS = 1e100
RESERVED = {'__proto__','prototype','constructor','FER','BER','elapsed_us','time_us','fps','length','dimension','payload','rate'}


def descriptors(kind, fields):
    if not isinstance(fields,list) or len(fields)>16:
        raise ValueError('outputs 必须是至多 16 项的数组')
    result={}
    for raw in fields:
        if not isinstance(raw,dict) or set(raw)-{'key','type','reduce','label','label_en','unit','help','help_en'}:
            raise ValueError('输出描述包含未知字段')
        key=raw.get('key')
        if (not isinstance(key,str) or not re.fullmatch('[a-z][a-z0-9_]{0,39}',key)
                or key in RESERVED or key in result):
            raise ValueError('输出 key 重复、保留或格式无效')
        for name,limit in (('label',80),('label_en',80),('unit',24),('help',300),('help_en',300)):
            v=raw.get(name,'')
            if not isinstance(v,str) or len(v)>limit or any(ord(c)<32 for c in v):
                raise ValueError(f'{key}.{name} 需要不超过 {limit} 个字符的单行文本')
        data_type=raw.get('type','number')
        reduction=raw.get('reduce','value' if kind=='design' else 'mean')
        if data_type not in TYPES or reduction not in (('value',) if kind=='design' else REDUCTIONS):
            raise ValueError(f'{kind}.{key} 的类型或聚合规则无效')
        result[key]=dict(raw,type=data_type,reduce=reduction)
    return result


def validate_values(kind,schema,raw,count=None):
    if not isinstance(raw,dict) or set(raw)!=set(schema):
        raise ValueError(f'{kind} 的输出与清单不符，要求 {", ".join(schema)}')
    values={}
    for key,field in schema.items():
        a=np.asarray(raw[key])
        expected=() if count is None else (count,)
        kinds={'integer':'iu','boolean':'b','number':'ifu'}[field['type']]
        if (a.shape!=expected or a.dtype.kind not in kinds or not np.isfinite(a).all()
                or (a.size and (a.max()>MAX_ABS or a.min()<-MAX_ABS))):
            raise ValueError(f'{kind}.{key} 必须为 {field["type"]}，形状 {expected}，且有限、绝对值 ≤ 1e100')
        if field['type']=='integer' and a.size and (int(a.max())>2**53-1 or int(a.min())<1-2**53):
            raise ValueError('整数观测值必须在 JSON 安全整数范围内')
        values[key]=a.item() if count is None else np.array(a,dtype=np.float64,copy=True)
    return values


def timing_options(raw):
    if raw is None or raw is False:return {}
    if raw is True:raw={}
    if not isinstance(raw,dict) or set(raw)-{'warmup','repeats'}:
        raise ValueError('timing 应为布尔值或包含 warmup 和 repeats 的对象')
    result=dict(warmup=raw.get('warmup',0),repeats=raw.get('repeats',1))
    if (type(result['warmup']) is not int or not 0<=result['warmup']<=10
            or type(result['repeats']) is not int or not 1<=result['repeats']<=20):
        raise ValueError('预热应为 0～10 次，测量应为 1～20 次')
    return result


def bind(config,raw,source,decoder,wave=None):
    schema={}
    for kind,program in (('channel',source),('decoder',decoder),('waveform',wave)):
        if program is None:continue
        fields=descriptors(kind,program.get('outputs',[]))
        if fields:schema[kind]=fields
    if schema:
        if sum(map(len,schema.values()))*config['chunk_size']>4194304:
            raise ValueError('逐帧输出缓存将超过 32 MiB，请减小提交块帧数')
        config['outputs']=schema
    if 'outputs' in raw and raw['outputs']!=schema:
        raise ValueError('输出字段由所选程序定义')
    timing=timing_options(raw.get('timing'))
    if timing:
        if math.ceil(config['chunk_size']/config['batch_size'])>100000:
            raise ValueError('计时调用次数过多，请增大批量或减小提交块')
        config['timing']=timing


class Measurements:
    def __init__(self,config,frames):
        self.schema=config.get('outputs',{})
        self.timing=config.get('timing')
        self.arrays={kind+'.'+k:np.empty(frames,dtype=np.float64)
                     for kind,fields in self.schema.items() for k in fields}
        self.durations=[]

    def record(self,kind,offset,count,raw):
        values=validate_values(kind,self.schema.get(kind,{}),raw,count)
        for key,array in values.items():
            self.arrays[kind+'.'+key][offset:offset+count]=array

    def finish(self,frames):
        reduced={}
        for key,array in self.arrays.items():
            data=array[:frames]
            reduced[key]=dict(n=len(data),total=float(data.sum()),squares=float(np.square(data).sum()),
                              low=float(data.min()),high=float(data.max()))
        if self.timing:
            kept=[d for d in self.durations if d[0]<=frames]
            if kept:
                reduced['timing']=dict(n=kept[-1][0],batches=len(kept),
                    decode_ns=sum(d[1] for d in kept),channel_ns=sum(d[2] for d in kept),
                    calls=len(kept)*self.timing['repeats'])
                if len(kept[0])==4:
                    reduced['timing']['waveform_ns']=sum(d[3] for d in kept)
        return reduced


def finalize(result):
    observations=result.pop('_observations',None)
    if observations is None:return
    reduced=observations.finish(result['frames'])
    if reduced:result['measurements']=reduced


def validate(part,config):
    stats=part.get('measurements',{})
    keys={kind+'.'+key for kind,fields in config.get('outputs',{}).items() for key in fields}
    if not isinstance(stats,dict) or set(stats)-{'timing'}!=keys:
        raise ValueError('批次的输出统计量与程序快照不符')
    for key,value in stats.items():
        if not isinstance(value,dict) or type(value.get('n')) is not int or not 0<value['n']<=part['frames']:
            raise ValueError('输出统计量覆盖帧数无效')
        if key=='timing':
            expected={'n','batches','decode_ns','channel_ns','calls'}
            if 'waveform' in config.get('programs',{}):expected.add('waveform_ns')
            if (not config.get('timing') or set(value)!=expected
                    or any(type(v) is not int or v<0 for v in value.values())
                    or not 1<=value['batches']<=value['n']
                    or value['calls']!=value['batches']*config['timing']['repeats']):
                raise ValueError('译码计时记录无效')
        elif (set(value)!={'n','total','low','high','squares'} or value['n']!=part['frames']
              or any(type(v) not in (float,int) or not math.isfinite(v) for v in value.values())
              or value['squares']<0 or not -MAX_ABS<=value['low']<=value['high']<=MAX_ABS):
            raise ValueError('输出统计量包含无效数据')


def merge(point,part):
    if not part.get('measurements'):return
    combined=point.setdefault('measurements',{})
    for key,row in part['measurements'].items():
        stats=combined.setdefault(key,{})
        for k,v in row.items():
            if k=='low':stats[k]=min(v,stats.get(k,v))
            elif k=='high':stats[k]=max(v,stats.get(k,v))
            else:stats[k]=stats.get(k,0)+v


def reduce_value(stats,rule):
    if not stats or not stats.get('n'):return None
    if rule=='mean':return stats['total']/stats['n']
    if rule=='sum':return stats['total']
    if rule=='rms':return math.sqrt(stats['squares']/stats['n'])
    return stats['low' if rule=='min' else 'high']


def validate_design_outputs(data):
    if (not isinstance(data,dict) or not isinstance(data.get('fields'),dict)
            or not isinstance(data.get('values'),dict)):
        raise ValueError('设计统计量格式无效')
    schema=descriptors('design',list(data['fields'].values()))
    if data['fields']!=schema or set(data['values'])!={'design.'+key for key in schema}:
        raise ValueError('设计统计量字段与声明不一致')
    validate_values('design',schema,{k:data['values']['design.'+k] for k in schema})
