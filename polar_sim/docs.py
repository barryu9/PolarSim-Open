"""Canonical output schema and explicit request bodies for the web API."""
from copy import deepcopy

HASH={'type':'string','pattern':'^[0-9a-f]{64}$'}
IDENTITY={'type':'string','pattern':'^(squence|task|plot|batch)_[0-9]{17}$'}
CRC={'type':'object','required':['width','polynomial'],'additionalProperties':False,
     'properties':{'width':{'type':'integer','minimum':1,'maximum':32},
                   'polynomial':{'type':'string','pattern':'^0x[0-9a-f]+$',
                     'description':'包含最高次项和常数项，非反射，初值/终值异或均为零，例如 CRC8 为 0x107'}}}
CODE_SCHEMA={
 '$schema':'https://json-schema.org/draft/2020-12/schema',
 'title':'PolarSim canonical causal code JSON v1','type':'object','additionalProperties':False,
 'required':['schema_version','name','description','created_at','family','N','K','payload','rate','profile','support','crc','profile_hash','support_hash','code_hash','frozen_convention'],
 'properties':{
   'schema_version':{'const':1},'name':{'type':'string','minLength':1,'maxLength':160},
   'description':{'type':'string','maxLength':4000},'created_at':{'type':'string','format':'date-time','pattern':'Z$'},
   'family':{'enum':['polar','pac','polar_subcode']},
   'frozen_convention':{'const':'causal_linear_GF2_missing_is_zero'},
   'N':{'type':'integer','enum':[2**i for i in range(1,15)]},
   'K':{'type':'integer','minimum':1,'maximum':16384},'payload':{'type':'integer','minimum':1,'maximum':16384},
   'rate':{'type':'number','exclusiveMinimum':0,'maximum':1},
   'profile':{'type':'array','minItems':1,'uniqueItems':True,'items':{'type':'integer','minimum':0,'maximum':16383}},
   'support':{'type':'object','propertyNames':{'pattern':'^(0|[1-9][0-9]*)$'},
              'additionalProperties':{'type':'array','minItems':1,'uniqueItems':True,'items':{'type':'integer','minimum':0,'maximum':16383}}},
   'crc':{'anyOf':[CRC,{'type':'null'}]},
   'pac_generator':{'type':'array','minItems':1,'maxItems':16384,'prefixItems':[{'const':1}],'items':{'enum':[0,1]}},
   'systematic':{'type':'boolean','default':False,'description':'系统编码；消息（含 CRC）等于指定输出码位'},
   'bit_reversal':{'type':'boolean','default':False,'description':'输出码位二进制索引反序排列；不翻转 0/1'},
   'systematic_positions':{'type':'array','minItems':1,'uniqueItems':True,'items':{'type':'integer','minimum':0,'maximum':16383}},
   'profile_hash':HASH,'support_hash':HASH,'code_hash':HASH,'metadata':{'type':'object'}
 },
 'allOf':[{'if':{'properties':{'family':{'const':'pac'}}},'then':{'required':['pac_generator']}}],
 'description':'所有码以 profile 与因果 support 统一定义，未列出的冻结位为零。family 自动推导，pac_generator 仅为已核验等价简写。可导入 expressions 文本；规范输出展开到更早的信息位。'
}


# Retain v1 keys and only broaden the code families that need different fields.
_schema = CODE_SCHEMA['properties']
CODE_SCHEMA['title']='PolarSim code definition v1'
CODE_SCHEMA['description']='极化码沿用因果约束定义。二元线性码使用稀疏校验行，自定义码族使用 x_ 前缀与 definition。'
CODE_SCHEMA['required'].remove('frozen_convention')
_schema['family']={'type':'string','pattern':'^(polar|pac|polar_subcode|ldpc|binary_linear|x_[a-z][a-z0-9_]{0,43})$'}
_lengths=_schema['N']
_schema['N']={'type':'integer','minimum':2,'maximum':16384}
_schema['profile'].pop('minItems')
_schema['systematic_positions'].pop('minItems')
_schema.update(checks={'type':'array','items':{'type':'array','minItems':2,'uniqueItems':True,
            'items':{'type':'integer','minimum':0,'maximum':16383}}},
            rank={'type':'integer'},edges={'type':'integer'},definition={'type':'object'})
CODE_SCHEMA['allOf'].extend([
    {'if':{'properties':{'family':{'enum':['polar','pac','polar_subcode']}}},
     'then':{'required':['frozen_convention'],'properties':{'N':_lengths,'profile':{'minItems':1}}}},
    {'if':{'properties':{'family':{'enum':['ldpc','binary_linear']}}},
     'then':{'required':['checks','systematic_positions','rank','edges']}},
    {'if':{'properties':{'family':{'pattern':'^x_'}}},'then':{'required':['definition']}}])


def obj(properties,required=()):
    return {'type':'object','properties':properties,'required':list(required)}


def configure_openapi(app):
    original=app.openapi
    def document():
        if app.openapi_schema:return app.openapi_schema
        schema=original()
        schemas=schema.setdefault('components',{}).setdefault('schemas',{})
        schemas['Code']=deepcopy(CODE_SCHEMA)
        from .scl_diagnostics import COUNTERS
        schemas['SclDiagnostics']=obj({**{k:{'type':'integer','minimum':0} for k in COUNTERS},
            'scl_complete':{'type':'boolean','description':'诊断是否覆盖全部已提交帧；旧批次不补零'}})
        schemas['SclDiagnostics']['description']='任务 points 的可选累计诊断字段。剪枝与终端竞争互斥；ML 类标志可重叠，仅检查错误帧的最终合法列表。'
        schemas['Channel']=obj({
          'model':{'enum':['awgn','rayleigh','rician','shadowed_rician','nakagami'],'default':'awgn'},
          'fading':{'enum':['frame','symbol','block','doppler'],'default':'frame','description':'Doppler 为片段内跨帧连续、片段间独立；其余模式帧间独立'},
          'block_symbols':{'type':'integer','minimum':1,'maximum':16384,'description':'仅 block 模式；BPSK <=N，QPSK <=N/2，以调制符号计'},
          'K_dB':{'type':'number','minimum':-60,'maximum':60,'default':10,'description':'仅 Rician / Shadowed Rician，平均 LOS/散射功率比的 dB 值'},
          'm':{'type':'number','minimum':.01,'maximum':1000,'default':1,'description':'Shadowed Rician >=0.01，Nakagami >=0.5'},
          'csi':{'const':'perfect'},'modulation':{'enum':['bpsk','qpsk'],'default':'bpsk'},'normalization':{'const':'unit_mean_power'},
          'symbol_rate_hz':{'type':'number','minimum':1,'maximum':1e9,'default':1e6},
          'max_doppler_hz':{'type':'number','minimum':0,'default':1000,'description':'Doppler 模式，<=symbol_rate_hz/4；0 为片段内静态随机衰落'},
          'los_doppler_hz':{'type':'number','default':0,'description':'Doppler 模式 Rician/Shadowed Rician，相对散射谱中心的 LOS 频移；绝对值 <= Fs/4'},
          'episode_frames':{'type':'integer','minimum':1,'maximum':1024,'default':16},
          'sinusoids':{'type':'integer','minimum':8,'maximum':128,'multipleOf':2,'default':32},
          'temporal_model':{'enum':['gaussian_sos_jakes_quadrature','gaussian_copula_sos']},
          'frequency_compensation':{'const':'perfect'},
          'sampler':{'enum':['flat_coherent_bpsk_v1','flat_coherent_iq_v2']},'sampler_sha256':HASH})
        schemas['Channel']['additionalProperties']=False
        schemas['Channel']['description']='信道属于任务，不改变码 JSON。缺省/BPSK AWGN 保持旧 config；QPSK 或 Doppler 使用 v2 冻结采样器。完美 CSI / 理想频偏补偿。K/m 为自定义统计参数，非标准场景。'
        schemas['PluginChannel']=obj({'model':{'type':'string','pattern':'^[a-z][a-z0-9_]{0,47}$'},
            'version':{'type':'string'},'parameters':{'type':'object'},'sampler':{'const':'plugin_v1'},
            'sampler_sha256':HASH},('model','version','parameters'))
        schemas['AnyChannel']={'anyOf':[{'$ref':'#/components/schemas/Channel'},{'$ref':'#/components/schemas/PluginChannel'}]}
        schemas['SimulationConfig']=obj({
          'decoder_version':{'type':'string'},'decoder_parameters':{'type':'object'}, 'programs':{'type':'object'},
          'snrs':{'type':'array','minItems':1,'maxItems':200,'uniqueItems':True,'items':{'type':'number','minimum':-20,'maximum':40}},
          'snr_start':{'type':'number','default':1.5},'snr_stop':{'type':'number','default':2.5},'snr_step':{'type':'number','exclusiveMinimum':0,'default':.25},
          'seed':{'type':'string','pattern':'^[0-9]+$','default':'2026100587000000','description':'0 到 2^63-1，字符串避免 JS 精度丢失'},
          'decoder':{'type':'string','default':'scl_fast'},'chunk_size':{'type':'integer','minimum':1,'maximum':1000000,'default':5000},
          'batch_size':{'type':'integer','minimum':1,'maximum':1000000,'default':5000},
          'adaptive':{'type':'boolean','default':True,'description':'false 时按 max_frames 精确累计，不按精度提前结束，不扩展'},
          'min_frames':{'type':'integer','minimum':1,'maximum':10**12,'default':50000},
          'max_frames':{'type':'integer','minimum':1,'maximum':10**12,'default':20000000},
          'extended_max_frames':{'type':'integer','minimum':1,'maximum':10**12,'default':50000000},
          'auto_extend':{'type':'boolean','default':True},'alpha':{'type':'number','exclusiveMinimum':0,'exclusiveMaximum':1,'default':.05},
          'relative_halfwidth':{'type':'number','exclusiveMinimum':0,'exclusiveMaximum':1,'default':.2}})
        schemas['SimulationConfig']['properties'].update(channel={'$ref':'#/components/schemas/AnyChannel'},
            stop_rule={'enum':['relative','fer_upper'],'default':'relative'},
            fer_target={'type':'number','exclusiveMinimum':0,'exclusiveMaximum':1})
        config={'$ref':'#/components/schemas/SimulationConfig'}
        batch=obj({'code_ids':{'type':'array','minItems':1,'uniqueItems':True,'items':HASH},
                   'list_sizes':{'type':'array','minItems':1,'uniqueItems':True,'items':{'type':'integer','minimum':1,'maximum':1024}},
                   'config':config,'priority':{'type':'integer','minimum':0,'maximum':100},
                   'channels':{'type':'array','minItems':1,'maxItems':32,'uniqueItems':True,'items':{'$ref':'#/components/schemas/AnyChannel'},'description':'多个信道配置与码/SNR/L 笛卡尔积，和 config.channel 二选一；禁止科学等价重复'},
                   'scheduled':{'type':'number','minimum':0,'description':'Unix 秒，0 为立即'},'start':{'type':'boolean','default':True},
                   'overrides':{'type':'object','description':'按 preview 返回的 index 覆盖逐任务模式和上限','additionalProperties':obj({'adaptive':{'type':'boolean'},'max_frames':{'type':'integer','minimum':1,'maximum':10**12}})}},['code_ids','list_sizes'])
        batch['properties']['baseline_task_id']=IDENTITY
        schemas['BatchRequest']=batch
        title={'type':'string','minLength':1,'maxLength':160}
        description={'type':'string','maxLength':4000}
        generator=obj({'design':{'type':'string','default':'polar_design'},'design_version':{'type':'string'},
          'parameters':{'type':'object','description':'外部码设计器或 ldpc_ira 的专属参数'},'N':{'type':'integer','default':1024},'payload':{'type':'integer','default':512},
          'family':{'enum':['polar','pac','polar_subcode','ebch'],'default':'polar'},'ebch_distance':{'type':'integer','minimum':2,'maximum':16384,'multipleOf':2,'default':28,'description':'eBCH 设计距离下界，目标 K（含 CRC）不能超过母码维数'},'ebch_polynomial':{'description':'GF(2^m) 本原多项式，整数或 0x 字符串；空值自动选择并验证本原元循环'},'method':{'enum':['pw','rm_pw','bec','ga','rm_ga','5g']},
          'expressions':{'type':'string','description':'自定义因果 GF(2) 冻结表达式；5G 信息位也可搭配 PAC 或自定义约束'},
          'design_snr_db':{'type':'number','minimum':-20,'maximum':40,'default':2},
          'beta':{'type':'number','minimum':1,'maximum':4,'default':2**.25},
          'erasure_probability':{'type':'number','exclusiveMinimum':0,'exclusiveMaximum':1,'default':.5},
          'pac_generator':CODE_SCHEMA['properties']['pac_generator'],'crc':CODE_SCHEMA['properties']['crc'],
          'systematic':{'type':'boolean','default':False},'bit_reversal':{'type':'boolean','default':False},
          'systematic_positions':CODE_SCHEMA['properties']['systematic_positions'],
          'name':title,'description':description,'save':{'type':'boolean','default':False}})
        budget=obj({'budget':obj({k:schemas['SimulationConfig']['properties'][k] for k in ['adaptive','min_frames','max_frames','extended_max_frames','auto_extend']}),
            'task_ids':{'type':'array','minItems':1,'uniqueItems':True,'items':IDENTITY},
            'expected_revisions':{'type':'object','additionalProperties':{'type':'integer','minimum':0}}},['budget'])
        bodies={
          '/api/auth/setup':obj({'token':{'type':'string'},'password':{'type':'string','minLength':10,'maxLength':256}},['token','password']),
          '/api/auth/login':obj({'password':{'type':'string'}},['password']),
          '/api/codes':obj({'json':{'description':'单码对象、数组、codes 包装或原始 JSON 文本；也可使用 code 字段'},'name':title,'description':description},['json']),
          '/api/codes/normalize':obj({'json':{},'name':title},['json']),
          '/api/codes/generate':generator,
          '/api/codes/from-matrix':obj({'matrix':{'description':'K×N 二进制数组或含 SC aimed precoding matrix Z 的文本'},'name':title,'systematic':{'type':'boolean'},'bit_reversal':{'type':'boolean'},'crc':CODE_SCHEMA['properties']['crc']},['matrix']),
          '/api/codes/encode':obj({'code':{'$ref':'#/components/schemas/Code'},'message':{'type':'array','items':{'enum':[0,1]},'description':'K 个比特，包含 CRC 位'}},['code','message']),
          '/api/updates/apply':obj({'token':{'type':'string'}},['token']),
          '/api/codes/save':obj({'json':{},'code':{},'original_id':{'anyOf':[HASH,{'type':'null'}]}}),
          '/api/sequences/{identity}/export-selected':obj({'task_ids':{'type':'array','minItems':1,'uniqueItems':True,'items':IDENTITY},'format':{'enum':['csv','zip']}},['task_ids']),
          '/api/plots':obj({'plot':{'type':'object'},'id':IDENTITY},['plot']),
          '/api/plots/import-csv':obj({'csv':{'type':'string'},'name':{'type':'string'}},['csv']),
          '/api/sequences':obj({'name':title,'description':description,'priority':{'type':'integer','minimum':0,'maximum':100}},['name']),
          '/api/sequences/{identity}/update':obj({'name':title,'description':description,'priority':{'type':'integer','minimum':0,'maximum':100}}),
          '/api/sequences/{identity}/tasks/batch':{'$ref':'#/components/schemas/BatchRequest'},
          '/api/sequences/{identity}/tasks/preview':{'$ref':'#/components/schemas/BatchRequest'},
          '/api/backups/sequences/prepare':obj({'sequence_ids':{'type':'array','minItems':1,'maxItems':100,'items':IDENTITY}},['sequence_ids']),
          '/api/backups/sequences':obj({'sequence_ids':{'type':'array','items':IDENTITY}},['sequence_ids']),
          '/api/backups/import-codes':obj({'json':{},'skip_duplicates':{'type':'boolean','default':False}},['json']),
          '/api/tasks':obj({'sequence_id':IDENTITY,'code_id':HASH,'snr':{'type':'number','minimum':-20,'maximum':40},
             'list_size':{'type':'integer','minimum':1,'maximum':1024,'default':32},'config':config,'name':title,
             'priority':{'type':'integer','minimum':0,'maximum':100},'scheduled':{'type':'number','minimum':0},'start':{'type':'boolean','default':True}},['sequence_id','code_id','snr']),
          '/api/tasks/{task_id}/priority':obj({'priority':{'type':'integer','minimum':0,'maximum':100}},['priority']),
          '/api/tasks/{task_id}/budget':budget,
          '/api/sequences/{identity}/budget':budget,
          '/api/resources':obj({'mode':{'enum':['process','thread']},'workers':{'type':'integer','minimum':1},'core_count':{'type':'integer','minimum':1},'max_active_sequences':{'type':'integer','minimum':1},'scheduling':{'enum':['balanced','legacy']},'disk_reserve_mib':{'type':'integer','minimum':64,'maximum':1048576}}),
          '/api/backups/jobs':obj({'rate_mib_s':{'type':'integer','minimum':0,'maximum':4096,'default':64},'sequence_ids':{'type':'array','minItems':1,'maxItems':100,'items':IDENTITY}},['sequence_ids']),
          '/api/compactions/jobs':obj({'sequence_ids':{'type':'array','minItems':1,'uniqueItems':True,'items':IDENTITY}},['sequence_ids']),
          '/api/compactions/jobs/{key}/delete-originals':obj({'sequence_ids':{'type':'array','minItems':1,'uniqueItems':True,'items':IDENTITY},'confirmation_token':{'type':'string'}},['sequence_ids','confirmation_token']),
          '/api/delete-intents':obj({'kind':{'enum':['sequence','task','chunks','results','code']},'id':{'type':'string'}},['kind','id']),
          '/api/delete-confirm':obj({'token':{'type':'string'},'confirm_name':{'type':'string'}},['token','confirm_name'])}
        schema['components']['securitySchemes']={'session':{'type':'apiKey','in':'cookie','name':'polar_session'},'csrf':{'type':'apiKey','in':'header','name':'X-CSRF-Token'}}
        from .agent_schema import extend,annotate
        extend(schemas,bodies)
        from .guide_schema import extend_inputs,extend_outputs
        extend_inputs(schemas,bodies)
        schema['components']['securitySchemes']['polarToken']={'type':'http','scheme':'bearer',
            'description':'Personal access token. Required grant per route is listed as x-polarsim-scope.'}
        public={'/api/health','/api/auth/status','/api/auth/setup','/api/auth/login','/api/auth/register'}
        for path,methods in schema['paths'].items():
            for method,operation in methods.items():
                if method not in ('get','post'):continue
                operation['security']=[] if path in public or not path.startswith('/api/') else [{'session':[],**({'csrf':[]} if method=='post' else {})}]
                annotate(operation,method,path)
                if method=='post' and path not in bodies and path!='/api/local/stop':
                    bodies[path]=obj({})
                if path in bodies and method=='post':
                    operation['requestBody']={'required':True,'content':{'application/json':{'schema':bodies[path]}}}
                if path in ('/api/backups/restore','/api/updates/upload','/api/programs/import') and method=='post':operation['requestBody']={'required':True,'content':{'application/zip':{'schema':{'type':'string','format':'binary'}}}}
                if path.startswith('/api/'):
                    for status,meaning in [(400,'参数或操作状态无效'),(401,'未登录'),(403,'CSRF/密码/权限校验失败'),(404,'对象不存在')]:
                        operation['responses'][str(status)]={'description':meaning}
        extend_outputs(schema)
        app.openapi_schema=schema
        return schema
    app.openapi=document
