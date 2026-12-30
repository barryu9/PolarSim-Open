"""OpenAPI shape hints for operators, experiment clients and offline readers."""
from .docs import HASH, IDENTITY, obj


def _ref(name):
    return {'$ref': '#/components/schemas/'+name}


def _array(items, **limits):
    return dict(type='array', items=items, **limits)


def extend_inputs(schemas, bodies):
    text = {'type':'string'}
    flag = {'type':'boolean'}
    note = {'type':'string','maxLength':100,'pattern':r'^[^\u0000-\u001f]*$'}
    password = {'type':'string','format':'password','writeOnly':True,'minLength':10,'maxLength':256}
    weight = {'type':'integer','minimum':1,'maximum':16}
    auth = dict(email=dict(type='string',format='email'),password=password)
    account = dict(auth,group=text,priority={'anyOf':[weight,{'type':'null'}]})
    bodies['/api/auth/profile'] = obj(dict(auth,current_password=dict(type='string',format='password',writeOnly=True)),
                                      ['current_password'])
    bodies['/api/admin/accounts'] = obj(account,['email','password'])
    bodies['/api/admin/accounts/{identity}'] = dict(obj(dict(account,disabled=flag)),minProperties=1)
    bodies['/api/admin/groups/{name}'] = obj(dict(can_run=flag,can_import=flag,priority=weight),
                                             ['can_run','can_import','priority'])
    bodies['/api/admin/policy'] = dict(obj(dict(registration=flag,show_activity=flag)),minProperties=1)
    bodies['/api/naming'] = obj(dict(rules=obj(dict(sequence=text,code=text,task=text)),save=flag),['rules'])
    for kind in ('codes','tasks'):
        bodies['/api/'+kind+'/{identity}/note'] = obj(dict(note=note),['note'])
    bodies['/api/seeds/{seed}/preference'] = dict(obj(dict(starred=flag,note=note)),minProperties=1)
    bodies['/api/verification/start'] = obj(dict(mode={'enum':['fast','full'],'default':'full'}))
    bodies['/api/seeds/generate'] = obj(dict(mode={'enum':['random','time'],'default':'random'}))
    for key in ('/api/codes','/api/codes/normalize','/api/codes/save'):
        body = bodies[key]
        body['properties'].update(code={'type':'object'})
        body.pop('required',None)
        body['anyOf'] = [{'required':['json']},{'required':['code']}]
    for key in ('/api/sequences','/api/sequences/{identity}/update'):
        bodies[key]['properties']['note'] = note
    sequence = bodies['/api/sequences']
    sequence['properties']['auto_name'] = flag
    sequence.pop('required',None)
    sequence['anyOf'] = [{'required':['name']},{'required':['auto_name'],'properties':{'auto_name':{'const':True}}}]
    bodies['/api/plots/export-code'] = obj(dict(language={'enum':['python','matlab']},
        data_mode={'enum':['embedded','csv'],'default':'embedded'},
        snapshot=obj(dict(title=text,axes={'type':'object'},curves=_array({'type':'object'})))),['language','snapshot'])
    bodies['/api/backups/restore/confirm'] = dict(obj(dict(token=text,sha256=HASH,cancel=flag),['token']),
        anyOf=[{'required':['sha256']},{'required':['cancel'],'properties':{'cancel':{'const':True}}}])
    action = {'enum':['compressed','statistics','restore','cleanup']}
    archive = '/api/tasks/{task_id}/archive'
    bodies[archive+'/preview'] = obj(dict(action=action),['action'])
    bodies[archive] = dict(obj(dict(action=action,token=text,confirm_name=text,confirm_delete=flag),['token','action']),
        **{'if':{'properties':{'action':{'enum':['statistics','cleanup']}}},
           'then':{'required':['confirm_name','confirm_delete'],'properties':{'confirm_delete':{'const':True}}}})
    pin = _ref('ProgramPin')
    bodies['/api/programs/preference'] = {'allOf':[pin,obj(dict(favorite=flag,note=note),['favorite'])]}
    bodies['/api/programs/availability'] = {'allOf':[pin,obj(dict(enabled=flag),['enabled'])]}
    bodies['/api/programs/visual'] = obj(dict(html=text),['html'])
    shape = schemas['ProgramPin']['properties']
    bodies['/api/programs/preview'] = dict(obj(dict(kind=shape['kind'],task_id=IDENTITY,id=text,
        version=shape['version'],parameters={'type':'object'},code_id=HASH,
        list_size=dict(type='integer',minimum=1,maximum=1024),snr=dict(type='number',minimum=-100,maximum=100)),['kind']),
        anyOf=[{'required':['task_id']},{'required':['id']}])
    for key in ('bits','trace','bits.npz','trace.npz'):
        trace=bodies['/api/signals/'+key]
        trace['properties'].update(experiment=_ref('Experiment'),variant=dict(type='integer',minimum=0,maximum=15,
            description='Comparison variant, zero-based. Defaults to the baseline. Does not modify the experiment.'))
        trace['oneOf'] = [{'required':['task_id']},{'required':['experiment']}]
        trace['dependentSchemas'] = {'variant':{'required':['experiment'],'properties':{'experiment':_ref('ComparisonExperiment')}}}
    schemas['SampleRequest'] = bodies['/api/signals/trace']
    options = schemas['SimulationConfig']['properties']
    pipeline = dict(code_id=HASH,list_size={'type':'integer','minimum':1,'maximum':1024},
        **{k:options[k] for k in ('source_bits','waveform','channel','decoder','decoder_parameters','decoder_version')})
    common = obj(dict(pipeline,**{k:options[k] for k in ('seed','snrs','alpha','chunk_size','batch_size','max_frames','timing')}))
    arm = obj(dict(pipeline,label={'type':'string','minLength':1,'maxLength':60},note=note))
    arm['description'] = 'Supply only fields selected by axis. The pipeline axis permits combinations.'
    for key in ('Comparison','ComparisonExperiment'):
        schema = schemas[key]
        schema['required'] = ['variants']+(['task_type'] if key=='ComparisonExperiment' else [])
        schema['properties'].update(common=common,variants=_array(arm,minItems=2,maxItems=16))
        schema['properties']['axis']['default'] = 'decoder'
    for key in ('BatchRequest','StatisticsExperiment'):
        schema = schemas[key]
        schema['description'] = ('Provide either code_ids or config.source_bits. Omit waveform to work directly '
            'with bit LLRs. To bypass propagation select iq_loopback with a waveform or llr-input without one.')
        schema['properties']['code_ids']['minItems'] = 0
        schema['oneOf'] = [
            {'required':['code_ids'],'properties':{'code_ids':{'minItems':1},'config':{'not':{'required':['source_bits']}}}},
            {'required':['config'],'properties':{'config':{'required':['source_bits']},'code_ids':{'maxItems':0}}}]
    # The batch route defaults to an empty config. Unified experiments require it.
    schemas['BatchRequest']['required'] = ['list_sizes']
    schemas['SimulationConfig']['properties']['decoder'] = dict(type='string',
        description='Defaults to hard_bits for source_bits, scl_fast for a Polar code. Match the code family.')
    # Templates can deliberately leave a code slot open. The launch request,
    # unlike the stored recipe, must supply real code IDs for this slot.
    fields = schemas['StatisticsExperiment']['properties']
    slot = dict(obj({k:v for k,v in fields.items() if k not in
                    ('baseline_task_id','scheduled','plan_hash','overrides')},['config']),
                description='Set editable code_ids to fill a missing code at launch.')
    schemas['StatisticsRecipe'] = slot
    schemas['Template']['properties'].update(name=dict(type='string',minLength=1,maxLength=100),
        recipe={'oneOf':[_ref('StatisticsRecipe'),_ref('ComparisonExperiment')]})
    values = dict(code_ids=_array(HASH,minItems=1,uniqueItems=True),
                  list_sizes=fields['list_sizes'],metrics=fields['metrics'],
                  budget=obj({k:options[k] for k in ('adaptive','alpha','auto_extend','max_frames','min_frames',
                       'extended_max_frames','relative_halfwidth','stop_rule','fer_target')}),
                  batch=obj({k:options[k] for k in ('batch_size','chunk_size')}),
                  **{k:options[k] for k in ('snrs','seed','source_bits','timing')})
    for role in ('channel','decoder','waveform'):
        values[role+'_parameters'] = {'type':'object'}
    schemas['TemplateInputs']['properties']['values'] = dict(obj(values),additionalProperties=False,
        description='Pass only groups enabled in the selected template revision.')
    schemas['Template']['properties']['editable']['items'] = {'enum':sorted(values)}
    bodies['/api/codes/generate']['properties'].update(note=note)
    family = bodies['/api/codes/generate']['properties']['family']
    family['enum'] = [*family['enum'],'ldpc']


def extend_outputs(document):
    schemas = document['components']['schemas']
    text = {'type':'string'}
    number = {'type':'number'}
    count = {'type':'integer','minimum':0}
    flag = {'type':'boolean'}
    varying = {'type':'object'}
    streams = _array(_array(number,minItems=2,maxItems=2))
    metadata = dict(N=count,payload=count,frames=count,bit_errors=count,channel=text)
    schemas['BitPreview'] = obj(dict(metadata,limit=count,all_zero=flag,encoded=flag,
        decoder=text,bit_reference=text,bit_total=count,source_weight=_array(count),
        codeword_weight=_array(count),source=_array(count),bits=_array(count),llr=_array(number),
        wrong=_array(count)),['N','frames','bit_errors','bit_total','bits','llr','wrong'])
    schemas['SignalPreview'] = obj(dict(metadata,geometry=varying,noise_variance=number,ebn0_db=number,
        waveform=text,samples=obj(dict(tx=streams,rx=streams,reference=streams,estimated=streams),['tx','rx'])),
        ['geometry','frames','samples','bit_errors','noise_variance'])
    schemas['MetricField'] = obj(dict(key=text,label=text,label_en=text,source=text,unit=text,reduce=text),['key'])
    shared = dict(comparison=varying,fields=_array(_ref('MetricField')),invalid_metrics=_array(text),
                  tasks_count=count,total_frames=count)
    schemas['ExperimentPreview'] = obj(dict(shared,task_type={'enum':['comparison','statistics']},
        plan_hash=HASH,examples=_array(varying),max_frames=count,metrics=_array(text),template=varying,
        sample_request=_ref('SampleRequest')),
        ['task_type','plan_hash','tasks_count','total_frames','invalid_metrics'])
    schemas['ComparisonPreview'] = obj(shared,['comparison','tasks_count','total_frames','invalid_metrics'])
    schemas['ExperimentSequence'] = obj(dict(id=IDENTITY,name=text,description=text,note=text,priority=count,
        template=varying,comparison=varying),['id','name'])
    schemas['AgentContext'] = obj(dict(version=text,scopes=_array(text),can_import=flag,roles=_array(text),
        documents=_array(text),languages=_array(text),programs_api=count,template_schema=count,contact=text,
        task_types=_array(text),installation={'anyOf':[HASH,{'type':'null'}]}),['version','roles','scopes'])
    schemas['AgentContract'] = obj(dict(topic=text,lang=text,markdown=text),['topic','lang','markdown'])
    schemas['AgentExample'] = obj(dict(role=text,package=_ref('ProgramDraft')),['role','package'])
    routes = document['paths']
    def content(key,method,kind,schema):
        routes['/api/'+key][method]['responses']['200']['content'] = {kind:{'schema':schema}}
    for key,name in {'agent/context':'AgentContext','agent/contract':'AgentContract','agent/examples':'AgentExample',
                     'signals/trace':'SignalPreview','signals/bits':'BitPreview','experiments/preview':'ExperimentPreview',
                     'templates/{identity}/preview':'ExperimentPreview','comparisons/preview':'ComparisonPreview',
                     'experiments':'ExperimentSequence','templates/{identity}/create':'ExperimentSequence',
                     'comparisons':'ExperimentSequence'}.items():
        content(key,'get' if key.startswith('agent/') else 'post','application/json',_ref(name))
    for key in ('signals/bits.npz','signals/trace.npz'):
        content(key,'post','application/octet-stream',dict(type='string',format='binary'))
    for key in ('docs','signals/contract','mcp/guide','programs/contract','programs/visual/{key}'):
        content(key,'get','text/html',text)
    for key in ('tasks/{task_id}/csv','tasks/{task_id}/scl-errors.csv','tasks/{task_id}/statistics.csv',
                'sequences/{identity}/csv','sequences/{identity}/statistics.csv'):
        content(key,'get','text/csv',text)
    document['components']['securitySchemes']['localControl'] = {
        'type':'apiKey','in':'header','name':'X-Local-Token','description':'Portable launcher on loopback only.'}
    routes['/api/local/stop']['post']['security'] = [{'localControl':[]}]
    for key in ('system/shutdown','local/stop'):
        responses = routes['/api/'+key]['post']['responses']
        responses['202'] = responses.pop('200')
    document['info']['description'] = ('PolarSim experiments, optional signal stages, comparisons and program integration. '
        'Start with GET /api/agent/context or /api/docs?lang=en. 中文说明见 /api/docs 与 /help。')
