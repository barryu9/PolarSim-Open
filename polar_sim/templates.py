"""Per-user, declarative experiment recipes with version and launch checks."""
from copy import deepcopy
import json
import re
import time
import uuid

from . import comparisons, experiments, programs
from .access import user_path
from .model import digest, integer
from .naming import short_note
from .template_presets import catalog


ID=re.compile(r'tpl_[0-9a-f]{32}')
BUDGET={'max_frames','min_frames','auto_extend','extended_max_frames','adaptive','alpha',
        'relative_halfwidth','stop_rule','fer_target'}
BATCH={'chunk_size','batch_size'}
STATS=BUDGET|BATCH|{'decoder','decoder_version','decoder_parameters','channel','waveform',
                    'source_bits','snrs','timing','seed'}
META={'name','description','priority','scheduled','note','start','auto_name'}
RECIPE={'schema_version','name','note','recipe','editable','pins'}
MAX_BYTES=65536


def _size(data):
    try:
        raw=json.dumps(data,ensure_ascii=False,allow_nan=False,separators=(',',':')).encode()
    except (TypeError,ValueError,RecursionError):
        raise ValueError('模板必须是有限数值和普通 JSON') from None
    if len(raw)>MAX_BYTES:
        raise ValueError('模板大小上限为 64 KiB')


def _layout(recipe):
    compare=recipe.get('task_type')=='comparison'
    return compare,recipe['common' if compare else 'config']


def _roles(recipe):
    """Find actual program references even when a slot is overridden by an arm."""
    compare,base=_layout(recipe)
    for arm in recipe['variants'] if compare else [{}]:
        cfg=base|arm
        raw='source_bits' in cfg
        yield 'decoder',cfg.get('decoder','hard_bits' if raw else 'scl_fast'),cfg.get('decoder_version')
        wave=cfg.get('waveform')
        if wave is not None:
            if not isinstance(wave,dict):raise ValueError('waveform 应为对象')
            yield 'waveform',wave.get('model'),wave.get('version')
        for ch in recipe.get('channels',[cfg.get('channel')]):
            if ch is None:ch={}
            if not isinstance(ch,dict):raise ValueError('channel 应为对象')
            yield 'channel',ch.get('model','iq_awgn' if wave is not None else 'awgn'),ch.get('version')


def _pins(recipe):
    refs={}
    for kind,key,version in _roles(recipe):
        spec=programs.resolve(kind,key,version)
        refs[kind,key,spec['version']]=dict(kind=kind,**programs.pin(spec))
    return [refs[key] for key in sorted(refs)]


def editable_groups(recipe):
    compare,base=_layout(recipe)
    axis=recipe.get('axis')
    fields=['snrs','seed','budget','batch','metrics']
    if isinstance(base.get('channel'),dict) and base['channel'].get('model')=='llr-input':
        fields.remove('snrs')
    if 'source_bits' in base:fields.append('source_bits')
    elif axis not in ('design','pipeline'):fields.append('code_ids')
    if not compare and base.get('decoder','hard_bits' if 'source_bits' in base else 'scl_fast')!='hard_bits':
        fields.append('list_sizes')
    if base.get('timing'):fields.append('timing')
    for role in ('channel','waveform','decoder'):
        if role not in base or axis in (role,'pipeline'):continue
        ref=base[role]
        if role=='decoder':
            key,version=ref,base.get('decoder_version')
        else:
            if not isinstance(ref,dict):continue
            key,version=ref.get('model'),ref.get('version')
        if programs.resolve(role,key,version)['parameters']:fields.append(role+'_parameters')
    return fields


def _open_slot(recipe):
    compare,base=_layout(recipe)
    if 'source_bits' in base:return False
    if not compare:return not recipe.get('code_ids')
    return recipe.get('axis') not in ('design','pipeline') and not base.get('code_id')


def _validate_recipe(recipe):
    if not isinstance(recipe,dict):raise ValueError('请提供 recipe')
    mode=recipe.setdefault('task_type','statistics')
    if mode=='statistics':
        comparisons._only(recipe,META|{'task_type','code_ids','list_sizes','config','channels','metrics'},'recipe')
        comparisons._only(recipe.get('config'),STATS,'config')
        if 'channels' in recipe and (not isinstance(recipe['channels'],list) or not 1<=len(recipe['channels'])<=32):
            raise ValueError('channels 应含有 1～32 项')
    elif mode=='comparison':
        comparisons._only(recipe,comparisons.REQUEST-{'plan_hash'}|{'task_type'},'recipe')
        comparisons._only(recipe.get('common'),comparisons.SAMPLING|comparisons.PIPELINE,'common')
        axis=recipe.setdefault('axis','decoder')
        if not isinstance(axis,str) or axis not in comparisons.AXES:raise ValueError('对比变量无效')
        arms=recipe.get('variants')
        if not isinstance(arms,list) or not 2<=len(arms)<=16 or any(not isinstance(a,dict) for a in arms):
            raise ValueError('对比模板需要 2～16 个方案')
    else:raise ValueError('请选择统计或对比任务')
    if recipe.get('scheduled'):raise ValueError('预约时间请在使用模板时指定')
    recipe.pop('scheduled',None)
    compare,base=_layout(recipe)
    if 'seed' in base and type(base['seed']) is int:
        if base['seed']>2**53-1:raise ValueError('大种子请用十进制字符串')
        base['seed']=str(base['seed'])
    if not compare and recipe.get('code_ids') is not None and not isinstance(recipe['code_ids'],list):
        raise ValueError('code_ids 应为数组')
    if 'snrs' in base and (not isinstance(base['snrs'],list) or any(type(n) not in (int,float) for n in base['snrs'])):
        raise ValueError('请提供数值 SNR 点')
    if 'batch_size' in base and 'chunk_size' in base and integer(base['batch_size'],'batch_size',1)>integer(base['chunk_size'],'chunk_size',1):
        raise ValueError('批量不能大于提交块')


class _ExampleLibrary:
    """Overlay a private compatibility fixture without modifying the user's code library."""
    def __init__(self,store,code):
        self._store=store
        self._codes={**store._codes,code['code_hash']:code}

    def __getattr__(self,key):
        return getattr(self._store,key)

    def create_batch(self,*args,**kwargs):
        if not kwargs.get('preview'):raise ValueError('示例码不能用于发布')
        return type(self._store).create_batch(self,*args,**kwargs)


def check(store,body,*,draft=False):
    comparisons._only(body,RECIPE,'template')
    _size(body)
    if type(body.get('schema_version',1)) is not int or body.get('schema_version',1)!=1:
        raise ValueError('不支持的模板格式')
    name=short_note(body.get('name',''))
    if not name:raise ValueError('请填写模板名称')
    recipe=deepcopy(body.get('recipe'))
    _validate_recipe(recipe)
    options=editable_groups(recipe)
    editable=body.get('editable',[k for k in options if k in ('code_ids','snrs','seed','budget')])
    if (not isinstance(editable,list) or any(type(k) is not str or k not in options for k in editable)
            or len(editable)!=len(set(editable))):
        raise ValueError('可修改项需互不重复，且只能选 '+', '.join(options))
    pins=_pins(recipe)
    if body.get('pins',pins)!=pins:raise ValueError('程序版本或内容变化，请检查并重新保存模板')
    test=deepcopy(recipe)
    slot=_open_slot(test)
    with store.lock:
        store.reload(False)
        workspace=store
        if slot:
            if 'code_ids' not in editable:raise ValueError('未选码时请开放选码输入')
            from .program_import import _test_code
            decoder=next(programs.resolve(k,v,r) for k,v,r in _roles(test) if k=='decoder')
            code=_test_code(decoder if decoder['id']!='hard_bits' else programs.resolve('decoder','scl_fast'))
            workspace=_ExampleLibrary(store,code)
            if test['task_type']=='comparison':test['common']['code_id']=code['code_hash']
            else:test['code_ids']=[code['code_hash']]
        preview=experiments.create(workspace,test,preview=True)
    if not draft and preview['invalid_metrics']:
        raise ValueError('请检查输出统计量：'+', '.join(preview['invalid_metrics']))
    result=dict(schema_version=1,name=name,note=short_note(body.get('note','')),recipe=recipe,
                editable=editable,pins=pins)
    _size(result)
    return dict(definition=result,preview=preview,open_code=slot,options=options)


def _file(store,key):
    if not isinstance(key,str) or not ID.fullmatch(key):raise KeyError('模板不存在')
    root=store._safe(user_path(store.root))
    return store._safe(root/'templates'/(key+'.json'),within=root)


def _record(store,key):
    path=_file(store,key)
    if not path.is_file():raise KeyError('模板不存在')
    record=store._read(path)
    if record.get('id')!=key:raise ValueError('模板标识不一致')
    return record


def _select(record,revision):
    entries=record['versions']
    last=len(entries)
    number=last if revision is None else integer(revision,'revision',1,last)
    return dict(id=record['id'],builtin=False,revision=number,latest=last,archived=record['archived'],
                **entries[number-1])


def get(store,key,revision=None):
    builtin=catalog().get(key)
    if builtin:
        if revision is not None and integer(revision,'revision',1,1)!=1:raise KeyError('内置版本不存在')
        return dict(builtin,latest=1,pins=_pins(builtin['recipe']))
    with store.lock:
        return _select(_record(store,key),revision)


def details(store,key,revision=None):
    with store.lock:
        item=get(store,key,revision)
        versions=[item] if item['builtin'] else _record(store,key)['versions']
        item['history']=[dict(name=v['name'],revision=i+1,updated=v.get('updated')) for i,v in enumerate(versions)]
        return item


def list_items(store):
    with store.lock:
        items=list(catalog().values())
        directory=user_path(store.root)/'templates'
        errors=[]
        if directory.exists():
            for path in sorted(directory.glob('tpl_*.json')):
                try:
                    items.append(_select(_record(store,path.stem),None))
                except (ValueError,KeyError,TypeError,AttributeError,OSError,IndexError):
                    errors.append(path.stem)
        result=[]
        for item in items:
            recipe=item['recipe']
            compare,base=_layout(recipe)
            entry={k:v for k,v in item.items() if k not in ('recipe','pins')}
            modes=[]
            for role,key,version in _roles(recipe):
                if key not in modes:modes.append(key)
            entry.update(task_type=recipe.get('task_type','statistics'),axis=recipe.get('axis'),
                         programs=modes,metrics=recipe.get('metrics',['FER','BER']),
                         open_code=_open_slot(recipe),uncoded='source_bits' in base)
            result.append(entry)
        return dict(items=result,errors=errors)


def _latest(record,revision):
    if type(revision) is not int or revision!=len(record['versions']):
        raise ValueError('模板已更新，请刷新后再保存')


def save(store,body):
    comparisons._only(body,RECIPE|{'id','revision'},'template')
    key=body.get('id')
    required=body.get('revision')
    with store.lock:
        if key is None:
            if required is not None:raise ValueError('新建模板无需 revision')
            key='tpl_'+uuid.uuid4().hex
            record=dict(id=key,archived=False,versions=[])
            if sum(1 for _ in _file(store,key).parent.glob('tpl_*.json'))>=500:
                raise ValueError('个人模板数量已达 500，请复用已有模板')
        else:
            if not isinstance(key,str):raise ValueError('模板标识无效')
            if key in catalog():raise ValueError('请复制内置模板再修改')
            record=_record(store,key)
            _latest(record,required)
            if record['archived']:raise ValueError('请先恢复模板')
        result=check(store,{k:v for k,v in body.items() if k in RECIPE})['definition']
        record['versions'].append(dict(**result,updated=time.time()))
        store._write(_file(store,key),record)
        return _select(record,None)


def archive(store,key,body):
    comparisons._only(body,{'archived','revision'},'availability')
    if key in catalog():raise ValueError('内置模板不能归档')
    with store.lock:
        record=_record(store,key)
        _latest(record,body.get('revision'))
        if type(body.get('archived')) is not bool:raise ValueError('archived 应为布尔值')
        record['archived']=body['archived']
        store._write(_file(store,key),record)
        return _select(record,None)


def bind(item,values,meta):
    comparisons._only(values,set(item['editable']),'values')
    recipe=deepcopy(item['recipe'])
    compare,base=_layout(recipe)
    for key,value in values.items():
        if key=='code_ids':
            if not isinstance(value,list) or not value or any(type(i) is not str for i in value):
                raise ValueError('请选择码')
            if compare:
                if len(value)!=1:raise ValueError('对比模板的公共码只能选一个')
                base['code_id']=value[0]
            else:recipe['code_ids']=value
        elif key in ('metrics','list_sizes'):
            recipe[key]=value
        elif key in ('budget','batch'):
            keys=BATCH if key=='batch' else {'max_frames','alpha'} if compare else BUDGET
            comparisons._only(value,keys,key)
            base.update(value)
            if base.get('stop_rule')=='relative':base.pop('fer_target',None)
        elif key in ('decoder_parameters','channel_parameters','waveform_parameters'):
            role=key.split('_')[0]
            if role=='decoder':
                base[key]=value
            else:
                ref=base[role]
                spec=programs.resolve(role,ref.get('model'),ref.get('version'))
                if spec['builtin'] and role=='channel' and not spec.get('interface'):
                    if not isinstance(value,dict):raise ValueError('信道参数应为对象')
                    comparisons._only(value,{f['key'] for f in spec['parameters']},key)
                    base[role]=dict(value,model=ref['model'])
                else:
                    ref['parameters']=value
        else:
            base[key]=value
    recipe.update(meta)
    _validate_recipe(recipe)
    if _open_slot(recipe):raise ValueError('请先从自己的码库中选择码')
    if _pins(recipe)!=item['pins']:raise ValueError('程序版本已变化，请重新核对模板')
    return recipe


def _sample_request(store,recipe,checked):
    # Browsers serialize 2.0 as 2, while exact planner hashes distinguish
    # those spellings. Keep the template launch guard and saved recipe intact.
    def client_number(token):
        n=float(token)
        return int(n) if n.is_integer() and abs(n)<2**53 else n
    public=json.loads(json.dumps(recipe,allow_nan=False),parse_float=client_number)
    if digest(public)!=digest(recipe):
        checked=experiments.create(store,public,preview=True)
    sample=dict(experiment=dict(public,plan_hash=checked['plan_hash']))
    if checked['task_type']=='comparison':
        sample['variant']=checked['comparison']['baseline']
    return sample


def launch(store,key,body,*,preview):
    comparisons._only(body,META|{'revision','values','plan_hash'},'template request')
    _size(body)
    with store.lock:
        item=get(store,key,body.get('revision'))
        if item['archived']:raise ValueError('模板已归档，请恢复后再使用')
        recipe=bind(item,body.get('values',{}),{k:v for k,v in body.items() if k in META})
        ref=dict(id=key,revision=item['revision'],name=item['name'],
                 sha256=digest({k:v for k,v in item.items() if k in RECIPE}))
        if item['builtin']:ref['name_en']=item['name_en']
        checked=experiments.create(store,recipe,preview=True)
        guard=digest([ref,checked['plan_hash']])
        if body.get('plan_hash',guard)!=guard:raise ValueError('模板或输入已变化，请重新预览')
        if preview:
            # A trace validates the resolved experiment, whereas launch must
            # also verify the template revision. Keep these digests distinct.
            return dict(checked,template=ref,plan_hash=guard,sample_request=_sample_request(store,recipe,checked))
        return experiments.create(store,dict(recipe,plan_hash=checked['plan_hash']),template=ref)


def _selection(task):
    src=task['config']
    cfg={k:deepcopy(v) for k,v in src.items() if k in STATS|{'list_size'}}
    channel=cfg.get('channel') or dict(model='awgn')
    if channel.get('sampler')=='iq_chain_v1':
        cfg['waveform']=channel['waveform']
        cfg['channel']={k:channel[k] for k in ('model','parameters','version','sha256')}
    else:
        cfg['channel']={k:v for k,v in channel.items() if k not in ('sampler','sampler_sha256')}
    code=task['codes'][0]
    if code['family']=='x_uncoded':cfg['source_bits']=code['N']
    else:cfg['code_id']=code['code_hash']
    if 'decoder' in src.get('programs',{}):
        cfg['decoder_version']=src['programs']['decoder']['version']
    return cfg


def from_sequence(store,body):
    """Copy declarative inputs only. Never imply an exact continuation of an old stream."""
    comparisons._only(body,{'sequence_id','task_id'},'from-sequence')
    if not isinstance(body.get('sequence_id'),str):raise ValueError('请选择序列')
    seq=store.get_sequence(body.get('sequence_id'))
    focus=body.get('task_id')
    rows=[r for r in seq['tasks'] if focus is None or r['id']==focus]
    if not rows:raise ValueError('序列中没有可复制的任务')
    plan=seq.get('comparison')
    name=seq['name'][:100]
    if plan and not focus:
        axis=plan['axis']
        recipe={k:deepcopy(plan[k]) for k in ('axis','baseline','metrics','fairness','isolated')}
        fixed={k:plan[k] for k in comparisons.SAMPLING if k in plan}
        arms=[]
        for index,variant in enumerate(plan['variants']):
            task=next((r for r in rows if r.get('variant')==index),None)
            if task is None:raise ValueError('原对比序列缺少方案')
            options=_selection(task)
            arm={'label':variant['label']}
            for key in comparisons.PIPELINE:
                if key in options:
                    (arm if key in comparisons.AXES[axis] else fixed)[key]=options[key]
            arms.append(arm)
        recipe.update(task_type='comparison',common=fixed,variants=arms)
    else:
        codes,lists,channels,snrs=[],[],[],[]
        reference=None
        for task in rows:
            config=_selection(task)
            for key,items in (('code_id',codes),('list_size',lists),('channel',channels)):
                entry=config.pop(key,None)
                if entry is not None and entry not in items:items.append(entry)
            for snr in config.pop('snrs'):
                if snr not in snrs:snrs.append(snr)
            if reference is None:reference=config
            elif config!=reference:raise ValueError('序列中有多种采样或译码条件，请选择其中一个任务作为模板')
        if max(1,len(codes))*len(lists)*len(channels)*len(snrs)!=len(rows):
            raise ValueError('各点未组成完整扫描，请选择单个任务以免额外生成组合')
        reference['snrs']=sorted(snrs,key=lambda n:seq.get('noise_domains',snrs).index(n) if n in seq.get('noise_domains',[]) else len(snrs))
        recipe=dict(task_type='statistics',config=reference,code_ids=codes,list_sizes=lists,
                    metrics=seq.get('metrics') if not focus and isinstance(seq.get('metrics'),list) else ['FER','BER'])
        if len(channels)==1:reference['channel']=channels[0]
        else:recipe['channels']=channels
    recipe['start']=False
    return dict(schema_version=1,name=name,note=seq.get('note',''),recipe=recipe,
                editable=[k for k in editable_groups(recipe) if k in ('code_ids','list_sizes','seed','snrs','budget')])


def attach(app,store):
    from fastapi.responses import FileResponse
    from .web import STATIC

    @app.get('/templates',include_in_schema=False)
    def template_page():
        return FileResponse(STATIC/'index.html',media_type='text/html')

    @app.get('/api/templates')
    def list_templates():
        """List built-ins and this account's personal simulation templates."""
        return list_items(store)

    @app.post('/api/templates/check')
    def check_template(body:dict):
        """Validate a declarative recipe. An empty code slot uses a temporary example."""
        return check(store,body,draft=True)

    @app.post('/api/templates/from-sequence')
    def derive_template(body:dict):
        """Copy a sequence or one task to a draft without running or saving it."""
        return from_sequence(store,body)

    @app.post('/api/templates')
    def save_template(body:dict):
        """Save a personal template. Include id and the latest revision to append a revision."""
        return save(store,body)

    @app.get('/api/templates/{identity}')
    def read_template(identity:str,revision:int|None=None):
        """Get one recipe, program fingerprints and revision history."""
        return details(store,identity,revision)

    @app.post('/api/templates/{identity}/availability')
    def archive_template(identity:str,body:dict):
        """Set archived to true or false for this account's template."""
        return archive(store,identity,body)

    @app.post('/api/templates/{identity}/preview')
    def preview_template(identity:str,body:dict):
        """Validate user inputs, pinned programs, full task count and frame budget."""
        return launch(store,identity,body,preview=True)

    @app.post('/api/templates/{identity}/create')
    def use_template(identity:str,body:dict):
        """Create one sequence, optionally confirming a plan_hash from preview."""
        from .access import principal
        if not (principal.get() or {}).get('can_run'):raise PermissionError('当前账号没有仿真权限')
        return launch(store,identity,body,preview=False)
