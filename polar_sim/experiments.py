"""Preview and publish a complete statistical sequence, or compare variants."""
from io import BytesIO

import numpy as np

from . import comparisons,naming,programs
from .model import digest,integer


KEYS={'name','note','description','priority','scheduled','start','auto_name','code_ids','list_sizes',
      'config','channels','overrides','baseline_task_id','metrics','plan_hash'}


def _plan(store,body):
    comparisons._only(body,KEYS,'experiment')
    config=body.get('config')
    if not isinstance(config,dict):
        raise ValueError('请填写 config')
    if type(config.get('seed')) is int and config['seed']>2**53-1:
        raise ValueError('大种子请使用十进制字符串传入')
    if (not isinstance(body.get('name',''),str) or len(body.get('name','').strip())>160 or
            not isinstance(body.get('description',''),str) or len(body.get('description',''))>4000 or
            type(body.get('auto_name',True)) is not bool):
        raise ValueError('请检查名称、备注与描述')
    plan=store.create_batch(None,body.get('code_ids'),body.get('list_sizes',[1]),config,
        body.get('priority',0),body.get('scheduled',0),body.get('start',True),body.get('overrides'),
        preview=True,channels=body.get('channels'),baseline_task_id=body.get('baseline_task_id'),note=body.get('note',''))
    pairs=[(t['code'],t['config']) for t in plan['tasks']]
    fields=comparisons._fields(pairs)
    keys={f['key'] for f in fields}
    chosen=body.get('metrics',['FER','BER'])
    if not isinstance(chosen,list) or not 1<=len(chosen)<=96 or any(not isinstance(k,str) for k in chosen) or len(set(chosen))!=len(chosen):
        raise ValueError('请选择 1～96 个不重复的统计量')
    invalid=[k for k in chosen if k not in keys]
    plan_hash=digest([[c['code_hash'],cfg] for c,cfg in pairs]+[{k:v for k,v in body.items() if k!='plan_hash'}])
    if plan_hash!=body.get('plan_hash',plan_hash):
        raise ValueError('仿真设置或程序版本已变化，请重新预览')
    summary=dict(task_type='statistics',tasks_count=len(pairs),plan_hash=plan_hash,
        total_frames=sum(cfg['max_frames'] for c,cfg in pairs),
        max_frames=sum(cfg['extended_max_frames'] if cfg['auto_extend'] else cfg['max_frames'] for c,cfg in pairs),
        examples=[dict(code_name=c['name'],config=cfg) for c,cfg in pairs[:4]],
        fields=fields,metrics=chosen,invalid_metrics=invalid)
    return summary,plan


def create(store,body,*,preview=False,template=None):
    body=dict(body)
    mode=body.pop('task_type','statistics')
    if mode=='comparison':
        result=comparisons.create(store,body,preview=preview,template=template)
        if preview:
            plan=result['comparison']
            result.update(task_type=mode,plan_hash=plan['plan_hash'],metrics=plan['metrics'],
                          max_frames=result['total_frames'])
        return result
    if mode!='statistics':
        raise ValueError('请选择 statistics 或 comparison')
    with store.lock:
        store.reload(False)
        summary,plan=_plan(store,body)
        if preview:return summary
        if summary['invalid_metrics']:
            raise ValueError('不存在的输出统计量：'+', '.join(summary['invalid_metrics']))
        seq=naming.create_sequence(store,{'auto_name':True,**body})
        sid=seq['id']
        try:
            changes=dict(metrics=summary['metrics'])
            if template:changes.update(template=template)
            store.update_sequence(sid,**changes)
            domains=[]
            for i,t in enumerate(plan['tasks']):
                snr=t['config']['snrs'][0]
                if snr not in domains:domains.append(snr)
                t['name']=naming.task_name(naming.rules(store).get('task'),t['name'],seq,t['code'],t['config'],i)
            store.publish_plan(seq,plan['tasks'],domains,plan['priority'],plan['scheduled'],plan['start'])
        except Exception:
            if not any(store.sequence_dir(sid).glob('batch_*.json')):
                store.delete('sequence',sid)
            raise
        return store.get_sequence(sid,False)


def _trace_target(store,body):
    if ('task_id' in body)==('experiment' in body):
        raise ValueError('请指定一个 task_id 或 experiment')
    if 'task_id' in body:
        if 'variant' in body:raise ValueError('已指定任务时不能另选方案')
        job=store.get_task(body['task_id'])
        code,cfg=job['codes'][0],job['config']
    else:
        with store.lock:
            store.reload(False)
            experiment=body.get('experiment')
            if not isinstance(experiment,dict):raise ValueError('需要 experiment 或 task_id')
            experiment=dict(experiment)
            mode=experiment.pop('task_type','statistics')
            if mode=='comparison':
                # Use the same planner and random-point index as the future task.
                # Changing the previewed arm must never change the baseline.
                info,planned=comparisons._build(store,experiment)
                plan=info['comparison']
                index=integer(body.get('variant',plan['baseline']),'variant',0,len(plan['variants'])-1)
                job=next(t for t in planned if t['variant']==index and t['point_index']==0)
            elif mode=='statistics':
                if 'variant' in body:raise ValueError('只有对比实验才能选择方案')
                _,plan=_plan(store,experiment)
                job=plan['tasks'][0]
            else:
                raise ValueError('请选择 statistics 或 comparison')
            code,cfg=job['code'],job['config']
    programs.check_config(cfg)
    programs.check_codes(cfg,[code])
    count=min(integer(body.get('frames',4),'frames',1,64),cfg['batch_size'],cfg['max_frames'])
    return code,cfg,count


def trace(store,body,*,bits=False):
    """Reproducible first-batch preview. No samples are committed."""
    from .signal_chain_v1 import SAMPLER,build_sampler
    code,cfg,count=_trace_target(store,body)
    sampler=(cfg.get('channel') or {}).get('sampler')
    data={}
    if sampler==SAMPLER:
        build_sampler(cfg,code,0,0,0,None,data)(0,count)
    elif not bits:
        raise ValueError('该任务未启用波形收发')
    elif sampler=='reference_llr_v1':
        from .reference_v1 import build_sampler as reference
        reference(cfg,code,0,0,0,None,data)(0,count)
    else:
        # Native and plugin LLR sources supply zero-word coordinates scaled by 1/(2R).
        count=min(count,2097152//code['N'])
        values=programs.channel_batches(cfg,code,0,0,0)(0,count)
        data.update(source=np.zeros((count,code['payload']),dtype=np.uint8),
                    bits=np.zeros((count,code['N']),dtype=np.uint8),
                    llr=values*(2*code['payload']/code['N']))
    return code,cfg,data


def bit_summary(code,cfg,data,limit=256):
    bits,src,llr=(data[k] for k in ('bits','source','llr'))
    channel=cfg.get('channel') or {}
    wrong=(llr<0)!=bits
    return dict(N=code['N'],payload=code['payload'],frames=len(bits),limit=limit,
                channel=channel.get('model','awgn'),all_zero=cfg['all_zero_codeword'],
                encoded=not cfg['all_zero_codeword'] and code['family']!='x_uncoded',
                decoder=cfg['decoder'],bit_reference=cfg.get('bit_reference','payload'),
                bit_errors=int(wrong.sum()),bit_total=int(bits.size),
                source_weight=src.sum(axis=1).tolist(),codeword_weight=bits.sum(axis=1).tolist(),
                source=src[0,:limit].tolist(),bits=bits[0,:limit].tolist(),
                llr=llr[0,:limit].tolist(),wrong=np.flatnonzero(wrong[0,:limit]).tolist())


def summary_trace(code,cfg,data):
    def iq(a,limit):
        a=a.flatten()[:limit]
        return np.column_stack((a.real,a.imag)).tolist()
    shape=cfg['channel']['geometry']
    series={name:iq(data[name],2048) for name in ('reference','estimated') if name in data}
    series.update({name:iq(data[name][0],1024) for name in ('tx','rx')})
    return dict(geometry=shape,noise_variance=data['noise_variance'],ebn0_db=cfg['snrs'][0],
                frames=len(data['tx']),samples=series,bit_errors=int(np.count_nonzero((data['llr']<0)!=data['bits'])),
                N=code['N'],payload=code['payload'],channel=cfg['channel']['model'],waveform=cfg['channel']['waveform']['model'])


def attach(app,store,attachment):
    from fastapi.responses import Response

    @app.post('/api/experiments/preview')
    def preview_experiment(body:dict):
        """Validate a complete statistics or comparison sequence without creating it."""
        return create(store,body,preview=True)

    @app.post('/api/experiments')
    def create_experiment(body:dict):
        """Publish validated jobs as one sequence. Include plan_hash to guard against changes."""
        return create(store,body)

    @app.post('/api/signals/trace')
    def signal_trace(body:dict):
        """First-batch baseband preview with actual source and transmitted bits."""
        return summary_trace(*trace(store,body))

    @app.post('/api/signals/bits')
    def bit_trace(body:dict):
        """Inspect the first frame (up to 256 bits), true LLR signs and weights of the first batch."""
        return bit_summary(*trace(store,body,bits=True))

    @app.post('/api/signals/bits.npz')
    def bit_data(body:dict):
        """Download messages, transmitted bits and LLR before translation to error coordinates."""
        return download(body,True)

    @app.post('/api/signals/trace.npz')
    def signal_data(body:dict):
        """Download the first batch including I/Q, LLR, transmitted and source bits."""
        return download(body,False)

    def download(body,bits):
        code,cfg,data=trace(store,body,bits=bits)
        if bits:data={k:data[k] for k in ('source','bits','llr')}
        stream=BytesIO()
        np.savez_compressed(stream,**{k:v for k,v in data.items() if not isinstance(v,dict)},
                            ebn0_db=cfg['snrs'][0],seed=np.int64(cfg['seed']))
        return Response(stream.getvalue(),media_type='application/octet-stream',headers=attachment('polarsim-bits.npz' if bits else 'polarsim-iq.npz'))
