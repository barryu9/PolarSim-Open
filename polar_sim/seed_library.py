"""Seed annotations and task-level discovery without reading any frame files."""

import time
from collections import defaultdict
from unicodedata import normalize

from .access import user_path, visible
from .channels import channel_label
from .model import integer
from .pairing import stream_key
from .program_routes import short_note
from .programs import decoder_label


def words(query):
    if not isinstance(query,str) or len(query)>200:
        raise ValueError('搜索内容上限为 200 字符')
    return normalize('NFKC',query).casefold().split()


def matches(tokens, *parts):
    if not tokens:
        return True
    value=normalize('NFKC',' '.join(str(x) for x in parts if x is not None)).casefold()
    return all(k in value for k in tokens)


def _record(row,seq):
    cfg=row['document']['config']
    code=row['document']['codes'][0]
    return dict(id=row['id'],name=row['name'],note=row.get('note',''),status=row['status'],
                sequence=seq['name'],sequence_id=seq['id'],sequence_note=seq.get('note',''),
                code=code['name'],code_hash=code['code_hash'],family=code['family'],
                code_note=code.get('metadata',{}).get('note',''),seed=cfg['seed'],snr=cfg['snrs'][0],
                N=cfg['N'],K=code['K'],payload=cfg['payload'],list_size=cfg['list_size'],created=row['created'],
                channel=channel_label(cfg.get('channel')),decoder=decoder_label(cfg),
                chunk_size=cfg['chunk_size'],batch_size=cfg['batch_size'],
                rng_snr_index=cfg.get('rng_snr_index',0),frames=row['points'][0]['frames'],
                archived=bool(row.get('chunks_deleted')))


def _matches(tokens,row,seq):
    if not tokens:return True
    t=_record(row,seq)
    return matches(tokens,*t.values(),f"L={t['list_size']} N{t['N']} K{t['K']} payload={t['payload']} {t['snr']:g}dB")


def _read(store):
    path=user_path(store.root)/'seeds.json'
    return path,store._read(path) if path.exists() else dict(schema_version=1,seeds={})


def _snapshot(store):
    with store.lock:
        store.reload(False)
        groups=defaultdict(list)
        _,registry=_read(store)
        known=registry['seeds']
        seqs={i:s for i,s in store._seqs.items() if visible(s)}
        for row in store._rows.values():
            if row['sequence_id'] in seqs:
                groups[row['document']['config']['seed']].append(row)
        # Rebuild missing registration from durable rows after interrupted publication.
        missing=[]
        for key,rows in groups.items():
            if key not in known:
                missing.extend(dict(config=dict(seed=key),created=r['created'],sequence_id=r['sequence_id'])
                               for r in rows)
        if missing:
            store.remember_seeds(sorted(missing,key=lambda item:item['created']))
            _,registry=_read(store)
        return registry['seeds'],groups,seqs


def search(store,query='',offset=0,limit=25,starred=False,order='recent'):
    tokens=words(query)
    if offset<0 or not 1<=limit<=100 or order not in ('recent','frequent','seed'):
        raise ValueError('种子查询参数无效')
    known,groups,seqs=_snapshot(store)
    values=[]
    for seed,record in known.items():
        if starred and not record.get('starred'):continue
        seq=seqs.get(record['sequence_id'])
        rows=groups.get(seed,[])
        value=dict(record,current_tasks=len(rows),sequences=len({r['sequence_id'] for r in rows}))
        if seq:value['sequence_name']=seq['name']
        common=[seed,record.get('note','')]
        if not matches(tokens,*common,value['sequence_name'],record['sequence_id']):
            local=[t for t in tokens if not matches([t],*common)]
            if not any(_matches(local,r,seqs[r['sequence_id']]) for r in rows):continue
        values.append(value)
    values.sort(key=lambda v: (not v.get('starred',False),
                -v['uses'] if order=='frequent' else int(v['seed']) if order=='seed' else -v['last_used'],
                -v['last_used'],v['seed']))
    return dict(items=values[offset:offset+limit],total=len(values),offset=offset,limit=limit)


def annotate(store,seed,body):
    key=str(integer(seed,'seed'))
    if set(body)-{'note','starred'} or not body:
        raise ValueError('种子只可设置备注与收藏')
    if 'starred' in body and type(body['starred']) is not bool:
        raise ValueError('收藏应为布尔值')
    with store.lock:
        path,registry=_read(store)
        record=registry['seeds'].get(key)
        if not record:raise KeyError('尚未使用该种子')
        if 'note' in body:record['note']=short_note(body['note'])
        if 'starred' in body:record['starred']=body['starred']
        record['updated']=time.time()
        store._write(path,registry)
        return record


def find_tasks(store,query='',seed=None,baseline=None,compatible=False,offset=0,limit=None):
    tokens=words(query)
    if offset<0 or (limit is not None and not 1<=limit<=200) or (compatible and not baseline):
        raise ValueError('任务查询参数无效')
    seed=None if seed in (None,'') else str(integer(seed,'seed'))
    with store.lock:
        store.reload(False)
        reference=stream_key(store.get_task(baseline)['config']) if baseline else None
        seqs={i:s for i,s in store._seqs.items() if visible(s)}
        rows=[r for r in store._rows.values() if r['sequence_id'] in seqs and r['id']!=baseline]
    result=[]
    for r in sorted(rows,key=lambda v:v['created'],reverse=True):
        cfg=r['document']['config']
        if seed and cfg['seed']!=seed:continue
        seq=seqs[r['sequence_id']]
        if not _matches(tokens,r,seq):continue
        extra={}
        if reference:
            key=stream_key(cfg)
            diffs=sorted(k for k in reference.keys()|key.keys() if reference.get(k)!=key.get(k))
            if compatible and diffs:continue
            extra.update(compatible=not diffs,differences=diffs)
        result.append((r,seq,extra))
    selected=result[offset:offset+limit if limit else None]
    items=[dict(_record(r,seq),**extra) for r,seq,extra in selected]
    if limit is None:return items
    return dict(total=len(result),items=items,offset=offset,limit=limit)
