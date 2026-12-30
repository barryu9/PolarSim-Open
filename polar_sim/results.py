"""Shared result catalog for historical, running and archived simulations."""
import csv
import io
import math

from .measurements import reduce_value
from .scl_diagnostics import COUNTERS


def descriptor(key,zh,en,source,unit='',reduce='value',**options):
    return dict(key=key,label=zh,label_en=en,source=source,unit=unit,reduce=reduce,**options)


STANDARD = [
    descriptor('FER','误帧率','Frame error rate','manager',reduce='ratio',lower=True),
    descriptor('BER','误比特率','Bit error rate','manager',reduce='ratio',lower=True),
    descriptor('ci_lower','FER 置信下界','FER lower confidence bound','manager'),
    descriptor('ci_upper','FER 置信上界','FER upper confidence bound','manager',lower=True),
    descriptor('frames','仿真帧数','Committed frames','manager','frames','sum'),
    descriptor('errors','错误帧数','Frame errors','manager','frames','sum'),
    descriptor('bit_total','统计比特数','Payload bits','manager','bits','sum'),
    descriptor('bit_errors','错误比特数','Bit errors','manager','bits','sum'),
    descriptor('ber_frames','BER 覆盖帧数','BER coverage','manager','frames','sum'),
    descriptor('design.length','码长','Block length','design','bits'),
    descriptor('design.dimension','信息位 K','Dimension K','design','bits'),
    descriptor('design.payload','净信息位','Payload','design','bits'),
    descriptor('design.rate','净码率','Payload rate','design'),
    descriptor('decoder.time_us','平均译码耗时','Mean decoder time','decoder','µs/frame','mean',lower=True),
    descriptor('decoder.fps','译码吞吐量','Decoder throughput','decoder','frames/s','ratio'),
    descriptor('channel.time_us','平均信道耗时','Mean channel time','channel','µs/frame','mean',lower=True),
    descriptor('channel.fps','信道吞吐量','Channel throughput','channel','frames/s','ratio'),
    descriptor('waveform.time_us','平均波形收发耗时','Mean transceiver time','waveform','µs/frame','mean',lower=True),
    descriptor('waveform.fps','波形收发吞吐量','Transceiver throughput','waveform','frames/s','ratio'),
    descriptor('decode_calls','计入的译码调用','Measured decoder calls','manager','calls','sum'),
]
_SCL = [
    ('诊断覆盖','SCL coverage'), ('诊断错误','SCL frame errors'),
    ('剪枝丢失','Correct path pruned'), ('终选失败','Final choice failure'),
    ('候选似然高于真值','Higher likelihood than truth'),
    ('路径度量误选','Path metric misselection'),
    ('选中路径似然高于真值','Selected path above truth'),
    ('度量平局','Path metric ties'), ('CRC 无有效路径','No valid CRC path')
]
for field,(zh,en) in zip(COUNTERS,_SCL,strict=True):
    STANDARD.append(descriptor(field,zh,en,'decoder','frames','sum'))
    if field not in ('scl_frames','scl_errors'):
        STANDARD.append(descriptor(field+'_share',zh+'占错帧比例',en+' / SCL errors','decoder','','ratio'))


def custom_fields(code,config):
    meta=code.get('metadata',{})
    outputs=meta.get('design_outputs',{}) if meta.get('design_hash')==code['code_hash'] else {}
    for kind,schema in [('design',outputs.get('fields',{})),
                        *config.get('outputs',{}).items()]:
        for key,f in schema.items():
            yield descriptor(kind+'.'+key,f.get('label',key),f.get('label_en',key),kind,
                             f.get('unit',''),f['reduce'],custom=True)


def describe(code,config):
    for field in STANDARD:
        k=field['key']
        if k.startswith('scl_') and config['decoder']!='scl_fast':continue
        if config['decoder']=='hard_bits' and (k.startswith('decoder.') or k=='decode_calls'):continue
        if k.startswith('waveform.') and 'waveform' not in config.get('programs',{}):continue
        if (k.endswith(('.time_us','.fps')) or k=='decode_calls') and not config.get('timing'):continue
        if (config.get('channel') or {}).get('model')=='llr-input':
            if k=='channel.time_us':field=dict(field,label='平均输入准备耗时（含可选编码）',label_en='Mean input preparation incl. optional encoding')
            if k=='channel.fps':field=dict(field,label='输入准备吞吐量',label_en='Input preparation throughput')
        yield field
    yield from custom_fields(code,config)


def snapshot(code,config,p):
    n=p['frames']
    cal=p.get('measurements',{})
    timing=cal.get('timing',{})
    measured=timing.get('n',0)
    diagnostics=p.get('scl_frames',0)
    error_count=p.get('scl_errors',0)
    ber_n=p.get('ber_frames',0)
    values=dict(design_length=code['N'],design_dimension=code['K'],design_payload=code['payload'],
                design_rate=code['payload']/code['N'])
    values={k.replace('_','.',1):v for k,v in values.items()}
    values.update(code.get('metadata',{}).get('design_outputs',{}).get('values',{}))
    values.update(FER=None,BER=None,ci_lower=None,ci_upper=None)
    if n:
        values.update(FER=p.get('FER'),BER=p.get('BER'))
        if p.get('confidence_sequence'):
            values.update(ci_lower=p['confidence_sequence'][0],ci_upper=p['confidence_sequence'][1])
    if timing:
        values['decode_calls']=timing['calls']
        timers=[('decoder','decode_ns',config['timing']['repeats']),('channel','channel_ns',1)]
        if 'waveform_ns' in timing:timers.append(('waveform','waveform_ns',1))
        for kind,key,repeats in timers:
            us=timing[key]/(measured*1000*repeats)
            values[kind+'.time_us']=us
            values[kind+'.fps']=1e6/us if us>0 else None
    data={}
    for field in describe(code,config):
        key=field['key']
        value=values.get(key,p.get(key))
        count=n
        if field.get('custom') and field['source']!='design':
            value=reduce_value(cal.get(key),field['reduce'])
            count=cal.get(key,{}).get('n',0)
        elif field['source']=='design':
            count=None
        elif key in ('BER','bit_total','bit_errors','ber_frames'):
            count=ber_n
        elif key in ('ci_lower','ci_upper'):
            count=p.get('confidence_frames',n)
        elif key.startswith('scl_'):
            count=diagnostics
            if key.endswith('_share'):
                value=p.get(key[:-6],0)/error_count if error_count else None
        elif key.endswith(('.time_us','.fps')) or key=='decode_calls':
            count=measured
        if value is not None and (type(value) not in (bool,int,float) or not math.isfinite(value)):
            raise ValueError('统计量应为有限数值')
        data[key]=dict(value=value,frames=count,complete=value is not None and (count is None or n==count))
    return data


def task_statistics(task):
    code,config=task['codes'][0],task['config']
    return dict(task_id=task['id'],name=task['name'],task_type=task.get('task_type','statistics'),
                programs=sorted(set(config.get('programs',{}))|({'design'} if code['family']!='x_uncoded' else set())|{'channel','decoder'}),
                bit_reference=config.get('bit_reference','payload'),
                fields=list(describe(code,config)),points=[
                    dict(snr=p['EbN0_dB'],frames=p['frames'],metrics=snapshot(code,config,p)) for p in task['points']])


def export(tasks):
    stream=io.StringIO(newline='')
    writer=csv.writer(stream)
    writer.writerow(['sequence_id','task_id','task_type','snr_db','seed','metric','source','unit','reduce',
                     'value','covered_frames','committed_frames','complete'])
    for task in tasks:
        entry=task_statistics(task)
        for point in entry['points']:
            for field in entry['fields']:
                label=field['key']
                m=point['metrics'][label]
                unit=field['unit']
                if unit.startswith(('=','+','-','@')):unit="'"+unit
                writer.writerow([task['sequence_id'],task['id'],entry['task_type'],point['snr'],task['config']['seed'],
                                 label,field['source'],unit,field['reduce'],m['value'],m['frames'],point['frames'],m['complete']])
    return stream.getvalue().encode('utf-8-sig')


def attach(app,store,attachment):
    from fastapi.responses import Response
    from . import programs
    from .program_routes import require_enabled

    @app.get('/api/statistics')
    def statistics_catalog():
        from .measurements import REDUCTIONS,TYPES
        return dict(schema_version=1,fields=STANDARD,reductions=REDUCTIONS,types=TYPES,
                    note='Custom fields are defined by installed manifests. Use a task to inspect its frozen outputs.')

    @app.get('/api/tasks/{task_id}/statistics')
    def statistics(task_id:str):
        return task_statistics(store.get_task(task_id))

    @app.get('/api/tasks/{task_id}/statistics.csv')
    def csv_task(task_id:str):
        return Response(export([store.get_task(task_id)]),media_type='text/csv',
                        headers=attachment('statistics-'+task_id+'.csv'))

    @app.get('/api/sequences/{identity}/statistics.csv')
    def csv_sequence(identity:str):
        return Response(export(store.get_sequence(identity)['tasks']),media_type='text/csv',
                        headers=attachment('statistics-'+identity+'.csv'))

    @app.post('/api/programs/preview')
    def preview(body:dict):
        from .model import integer
        from .program_import import _test_code
        kind=body.get('kind')
        if kind not in programs.KINDS:raise ValueError('程序类型无效')
        stats={}
        if body.get('task_id'):
            task=store.get_task(body['task_id'])
            code,cfg=task['codes'][0],task['config']
            ref=cfg.get('programs',{}).get(kind)
            if kind=='waveform' and not ref:raise ValueError('该任务未启用波形收发')
            if kind=='design':
                if code['family']=='x_uncoded':raise ValueError('该任务无信道编码')
                ref=code.get('metadata',{}).get('design')
                if not ref:
                    ref=programs.pin(programs.resolve('design','polar_design'))
            if not ref:
                name=cfg['decoder'] if kind=='decoder' else (cfg.get('channel') or {}).get('model','awgn')
                ref=programs.pin(programs.resolve(kind,name))
            spec=programs.resolve(kind,ref['id'],ref['version'])
            if programs.pin(spec)!=ref:raise ValueError('预览程序与任务快照不一致')
            size=cfg['list_size']
            snr=cfg['snrs'][0]
            opts=(cfg.get('channel') or {}).get('parameters',{}) if kind=='channel' else cfg.get('decoder_parameters',{})
            if kind=='channel' and spec['builtin'] and not spec.get('interface'):opts=cfg.get('channel') or {}
            if kind=='waveform':opts=cfg['channel']['waveform']['parameters']
            stats=task_statistics(task)['points'][0]['metrics']
        else:
            spec=require_enabled(store,kind,body.get('id'),body.get('version'))
            opts=programs.parameters(spec,body.get('parameters',{}))
            if kind=='design':
                from .generator import generate
                code=generate(dict(design=spec['id'],design_version=spec['version'],parameters=opts)
                              if spec['id']!='polar_design' else dict(N=128,payload=64))
            else:
                if 'code_id' in body:
                    code=next((c for c in store.codes() if c['code_hash']==body['code_id']),None)
                    if not code:raise KeyError('找不到预览所用的码')
                else:code=_test_code(spec)
                if kind=='decoder' and code['family'] not in spec['families']:
                    raise ValueError('译码器不支持所选码族')
            size=integer(body.get('list_size',1),'L',1,spec.get('max_list_size',1024))
            try:snr=float(body.get('snr',0))
            except (TypeError,ValueError):raise ValueError('SNR 无效') from None
            if not math.isfinite(snr) or not -100<=snr<=100:raise ValueError('SNR 超出范围')
        visual=programs.program_visual(spec,code,opts,list_size=size,snr=snr,statistics=stats)
        return dict(program=programs.pin(spec),N=code['N'],visualization=visual)
