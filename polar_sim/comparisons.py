"""Reproducible comparisons built from ordinary, resumable single-point jobs."""
from collections import defaultdict
import math

from . import naming, results
from .channels import channel_key, channel_label
from .model import digest, integer, normalize_config
from .pairing import stream_key
from .program_routes import check_admission,check_signal_refs
from .programs import decoder_key, decoder_label

DECODER = {'decoder','decoder_version','decoder_parameters','list_size'}
PIPELINE = DECODER | {'code_id','channel','source_bits','waveform'}
AXES = {'decoder':DECODER,'design':{'code_id'},'channel':{'channel'},'waveform':{'waveform'},'pipeline':PIPELINE}
SAMPLING = {'seed','snrs','chunk_size','batch_size','max_frames','timing','alpha'}
REQUEST = {'name','description','note','priority','scheduled','start','axis','variants','common',
           'baseline','metrics','fairness','isolated','plan_hash','auto_name'}


def _only(data, keys, field):
    if not isinstance(data,dict) or set(data)-keys:
        raise ValueError(f'{field} 只允许以下字段：'+', '.join(sorted(keys)))


def _fields(tasks):
    catalogs = [{f['key']:f for f in results.describe(code,cfg)} for code,cfg in tasks]
    if not catalogs:
        return []
    return [f for key,f in catalogs[0].items() if all(
        key in fields and all(fields[key].get(k)==f.get(k) for k in ('unit','reduce','source','custom'))
        for fields in catalogs[1:])]


def curve_id(sid,code,cfg):
    ch=channel_key(cfg.get('channel'))
    return f"{sid}:{code['code_hash']}:{cfg['list_size']}:{decoder_key(cfg)}"+('' if ch=='awgn' else ':'+ch)


def _label(value,letter):
    if value is None:
        return letter
    if not isinstance(value,str) or not 1<=len(value.strip())<=60 or any(ord(c)<32 for c in value):
        raise ValueError('方案名称为 1～60 个单行字符')
    return value.strip()


def _build(store, body):
    _only(body,REQUEST,'comparison')
    axis=body.get('axis','decoder')
    if not isinstance(axis,str) or axis not in AXES:
        raise ValueError('对比变量应为 decoder、design、channel、waveform 或 pipeline')
    variants=body.get('variants')
    if not isinstance(variants,list) or not 2<=len(variants)<=16:
        raise ValueError('请提供 2～16 个对比方案')
    baseline=integer(body.get('baseline',0),'baseline',0,len(variants)-1)
    common=body.get('common',{})
    _only(common,SAMPLING|PIPELINE,'common')
    if 'snrs' in common and (not isinstance(common['snrs'],list) or any(type(n) not in (int,float) for n in common['snrs'])):
        raise ValueError('请提供数值 SNR 点')
    if 'seed' in common and isinstance(common['seed'],int) and common['seed']>2**53-1:
        raise ValueError('大种子请使用十进制字符串传入')
    fairness=body.get('fairness','seed' if axis in ('channel','pipeline') else 'paired')
    if fairness not in ('paired','seed'):
        raise ValueError('请选择同流配对 paired 或同种子 seed')
    priority=integer(body.get('priority',0),'priority',0,100)
    scheduled=body.get('scheduled',0)
    start=body.get('start',True)
    if type(scheduled) not in (float,int) or not 0<=scheduled<10**12 or type(start) is not bool:
        raise ValueError('启动方式或预约时间无效')
    note=naming.short_note(body.get('note',''))
    if (not isinstance(body.get('description',''),str) or len(body.get('description',''))>4000
            or not isinstance(body.get('name',''),str) or len(body.get('name','').strip())>160
            or type(body.get('auto_name',True)) is not bool):
        raise ValueError('请检查名称和描述')
    if not body.get('auto_name',True) and not body.get('name','').strip():
        raise ValueError('名称不能为空')
    labels=set()
    distinct=set()
    arms=[]
    planned=[]
    configs=[]
    streams=[]
    for i,variant in enumerate(variants):
        _only(variant,AXES[axis]|{'label','note'},f'variants[{i}]')
        label=_label(variant.get('label'),chr(65+i))
        if label.casefold() in labels:
            raise ValueError('方案名称不能重复')
        labels.add(label.casefold())
        options={'snrs':[2.0],'max_frames':10000,'chunk_size':1000,'batch_size':1000,'list_size':1,
                 **common,**{k:v for k,v in variant.items() if k in PIPELINE}}
        identity=options.pop('code_id',None)
        if 'source_bits' in options:
            from .signal_chain_v1 import uncoded
            if identity is not None:
                raise ValueError('无编码模式不能同时指定码')
            code=uncoded(options['source_bits'])
            identity=code['code_hash']
            options.setdefault('decoder','hard_bits')
        else:
            code=store._codes.get(identity) if isinstance(identity,str) else None
        if code is None:
            raise ValueError(f'{label} · 请从自己的码库选择一个码')
        if options['batch_size']==1000 and 'batch_size' not in common:
            options['batch_size']=options['chunk_size']
        if integer(options['batch_size'],'batch_size',1)>integer(options['chunk_size'],'chunk_size',1):
            raise ValueError('批量不能大于提交块')
        check_signal_refs(store,[code],options,[options.get('channel')])
        cfg=normalize_config(dict(options,adaptive=False),[code])
        if len(cfg['snrs'])*len(variants)>2000:
            raise ValueError('每个对比序列最多 2000 个任务')
        episode=(cfg.get('channel') or {}).get('episode_frames',1)
        if cfg['max_frames']%episode:
            raise ValueError(f'{label} · 每点帧数应为独立片段长度 {episode} 的整数倍')
        if episode>1:
            cfg['episode_stopping']='complete_episode_v1'
        key=curve_id('',code,cfg)
        if key in distinct:
            raise ValueError(f'{label} · 方案重复，请调整实际参数')
        distinct.add(key)
        if configs and (cfg['decoder']=='hard_bits')!=(configs[0][1]['decoder']=='hard_bits'):
            raise ValueError('译码前和译码后 FER / BER 基准不同，请统一是否跳过译码')
        configs.append((code,cfg))
        arms.append(dict(label=label,code_id=identity,code_name=code['name'],N=code['N'],payload=code['payload'],
                         decoder=decoder_label(cfg),channel=channel_label(cfg.get('channel')),
                         list_size=cfg['list_size'],programs=cfg['programs'],geometry=(cfg.get('channel') or {}).get('geometry')))
        job_note=naming.short_note(variant.get('note',note))
        stream=[]
        for j,snr in enumerate(cfg['snrs']):
            point=dict(cfg,snrs=[snr],rng_snr_index=j)
            stream.append(stream_key(point))
            planned.append(dict(code=code,config=point,variant=i,point_index=j,note=job_note,task_type='comparison',
                                name=f"{label} · {snr:g} dB · L={cfg['list_size']} · {code['name']}"[:160]))
        streams.append(stream)
    check_admission(store,[cfg for _,cfg in configs])
    equal=all(x==streams[baseline] for x in streams)
    if not equal and fairness=='paired':
        raise ValueError('同流配对要求相同码长、净信息位、信道参数和采样流。跨信道请选择同种子。')
    cfg=configs[0][1]
    isolated=body.get('isolated',bool(cfg.get('timing')))
    if type(isolated) is not bool:
        raise ValueError('isolated 应为布尔值')
    fields=_fields(configs)
    available={f['key'] for f in fields}
    timer='decoder.time_us' if cfg['decoder']!='hard_bits' else (
        'waveform.time_us' if 'waveform.time_us' in available else 'channel.time_us')
    metrics=body.get('metrics',([timer] if cfg.get('timing') else [])+['FER','BER'])
    if (not isinstance(metrics,list) or not 1<=len(metrics)<=96 or any(not isinstance(x,str) for x in metrics)
            or len(set(metrics))!=len(metrics)):
        raise ValueError('请选择不重复的输出统计量')
    invalid=[key for key in metrics if key not in available]
    plan=dict(schema_version=1,axis=axis,baseline=baseline,variants=arms,metrics=metrics,
              fairness=fairness,identical_streams=equal,isolated=isolated,
              **{k:cfg[k] for k in sorted(SAMPLING) if k in cfg})
    plan['plan_hash']=digest([plan,[d for _,d in configs],priority,scheduled,start,
                              {k:v for k,v in body.items() if k!='plan_hash'}])
    if body.get('plan_hash',plan['plan_hash'])!=plan['plan_hash']:
        raise ValueError('对比设置或程序版本已变化，请重新预览')
    info=dict(comparison=plan,fields=fields,invalid_metrics=invalid,tasks_count=len(planned),
              total_frames=cfg['max_frames']*len(planned),priority=priority,scheduled=scheduled,start=start)
    return info,planned


def create(store,body,*,preview=False,template=None):
    with store.lock:
        store.reload(False)
        info,planned=_build(store,body)
        if preview:
            return info
        if info['invalid_metrics']:
            raise ValueError('各方案必须均提供相同单位和聚合方式的统计量：'+', '.join(info['invalid_metrics']))
        seq=naming.create_sequence(store,{'auto_name':True,**body})
        sid=seq['id']
        plan=info['comparison']
        changes=dict(task_type='comparison',comparison=plan)
        if template:
            changes['template']=template
        try:
            store.update_sequence(sid,**changes)
            store.publish_plan(seq,planned,plan['snrs'],info['priority'],info['scheduled'],info['start'])
        except Exception:
            # Never roll back a durably published group.
            if not any(store.sequence_dir(sid).glob('batch_*.json')):
                store.delete('sequence',sid)
            raise
        return store.get_sequence(sid,False)


def isolated(row,seqs):
    return row.get('task_type')=='comparison' and seqs.get(row['sequence_id'],{}).get('comparison',{}).get('isolated')


def rotation(row,plan):
    """Cycle the starting arm per chunk and SNR. Resume at the committed prefix."""
    chunk=row['points'][0]['next_chunk']
    point=row['point_index']
    return chunk,point,(row['variant']-chunk-point)%len(plan['variants'])


def series_data(store,identities,curve_ids=None):
    if not identities or len(identities)>100 or len(set(identities))!=len(identities):
        raise ValueError('请选择 1～100 个不同序列')
    groups={}
    definitions=[]
    seqs=[]
    n=0
    with store.lock:
        store.reload(False)
        # Use the COW snapshots, not repeated deep copies of large frozen codes.
        from .access import check_owner
        from .live_view import _task
        selected=set(identities)
        rows=defaultdict(list)
        for r in store._rows.values():
            if r['sequence_id'] in selected:
                rows[r['sequence_id']].append(r)
        for identity in identities:
            seq=store._seqs.get(identity)
            if not seq:
                raise KeyError('序列不存在')
            check_owner(seq)
            seqs.append(seq)
            n+=len(rows[identity])
        if n>5000:
            raise ValueError('一次最多查询 5000 个仿真点，请减少序列数')
    for seq in seqs:
        sid=seq['id']
        plan=seq.get('comparison')
        for r in rows[sid]:
            task=_task(r)
            code=r['document']['codes'][0]
            cfg=task['config']
            key=curve_id(sid,code,cfg)
            if curve_ids is not None and key not in curve_ids:
                continue
            p=task['points'][0]
            variant=r.get('variant')
            if plan:
                if type(variant) is not int or not 0<=variant<len(plan['variants']):
                    raise ValueError('对比序列缺少方案标识')
                if (cfg['adaptive'] or cfg['max_frames']!=plan['max_frames'] or
                        cfg['seed']!=plan['seed'] or cfg['batch_size']!=plan['batch_size'] or
                        cfg['chunk_size']!=plan['chunk_size'] or cfg.get('timing')!=plan.get('timing') or
                        plan['variants'][variant]['code_id']!=code['code_hash']):
                    raise ValueError('方案与已冻结的对比条件不一致')
            if key not in groups:
                label=(plan['variants'][variant]['label'] if plan else
                       f"{code['name']} · {decoder_label(cfg)} · L={cfg['list_size']} · {task['channel_label']}")
                groups[key]=dict(id=key,sequence_id=sid,sequence_name=seq['name'],variant=variant,label=label,
                                 code_name=code['name'],decoder=decoder_label(cfg),channel=task['channel_label'],
                                 list_size=cfg['list_size'],points=[])
            definitions.append((code,cfg))
            groups[key]['points'].append(dict(task_id=r['id'],snr=p['EbN0_dB'],frames=p['frames'],status=r['status'],
                                              seed=cfg['seed'],cap=task['cap'],stream=digest(stream_key(cfg)),
                                              metrics=results.snapshot(code,cfg,p)))
    series=list(groups.values())
    for item in series:
        item['points'].sort(key=lambda p:p['snr'])
    if curve_ids is not None and groups.keys()!=curve_ids:
        raise ValueError('所选曲线已变化，请重新加载')
    plan=seqs[0].get('comparison') if len(seqs)==1 and curve_ids is None else None
    fields=_fields(definitions)
    if plan:
        series.sort(key=lambda x:x['variant'])
        if ([s['variant'] for s in series]!=list(range(len(plan['variants']))) or
                any([p['snr'] for p in s['points']]!=sorted(plan['snrs']) for s in series)):
            raise ValueError('对比序列缺少仿真点，请核对数据校验结果')
        base=series[plan['baseline']]
        for item in series:
            for p,b in zip(item['points'],base['points'],strict=True):
                if plan['fairness']=='paired' and p['stream']!=b['stream']:
                    raise ValueError('对比任务的同流条件已变化')
                for f in fields:
                    k=f['key']
                    m,ref=p['metrics'][k],b['metrics'][k]
                    valid=(m['complete'] and ref['complete'] and
                           (f['source']=='design' or p['frames']==b['frames']==plan['max_frames']))
                    diff=m['value']-ref['value'] if valid else None
                    ratio=m['value']/ref['value'] if valid and ref['value'] else None
                    m.update(delta=diff if diff is not None and math.isfinite(diff) else None,
                             ratio=ratio if ratio is not None and math.isfinite(ratio) else None)
    preferred=seqs[0].get('metrics') if len(seqs)==1 and isinstance(seqs[0].get('metrics'),list) else None
    return dict(comparison=plan,fields=fields,series=series,selected_metrics=preferred)


def attach(app,store):
    @app.post('/api/comparisons/preview')
    def preview_comparison(body:dict):
        """Validate held variables, sample streams, version pins and common metrics."""
        return create(store,body,preview=True)

    @app.post('/api/comparisons')
    def create_comparison(body:dict):
        """Create a new, fixed-frame comparison. Pass plan_hash from the preview to pin it."""
        return create(store,body)

    @app.get('/api/comparisons/{identity}')
    def comparison_results(identity:str):
        """Read live measurements and complete, matched results relative to the baseline."""
        data=series_data(store,[identity])
        if not data['comparison']:
            raise ValueError('该序列为统计任务')
        return data

    @app.get('/api/statistics/curves')
    def metric_series(sequences:str):
        """Read the compatible output catalog and points for selected sequences."""
        return series_data(store,sequences.split(','))

    @app.post('/api/statistics/curves')
    def selected_metric_series(body:dict):
        """Read compatible fields for only the selected /api/plot-curves identifiers."""
        ids=body.get('curve_ids')
        if not isinstance(ids,list) or not 1<=len(ids)<=200 or any(not isinstance(x,str) for x in ids):
            raise ValueError('请选择 1～200 条曲线')
        return series_data(store,list(dict.fromkeys(x.split(':',1)[0] for x in ids)),set(ids))
