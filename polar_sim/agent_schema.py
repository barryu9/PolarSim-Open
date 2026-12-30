"""OpenAPI descriptions shared by the interactive API and offline documentation."""
from copy import deepcopy
import re

from .api_tokens import permitted
from .docs import obj,HASH,IDENTITY


def extend(schemas,bodies):
    text={'type':'string'}
    flag={'type':'boolean'}
    def ref(name):return {'$ref':'#/components/schemas/'+name}
    def integer(a,b):return {'type':'integer','minimum':a,'maximum':b}
    def strings(n=96):return {'type':'array','items':text,'minItems':1,'maxItems':n,'uniqueItems':True}
    version=dict(type='string',pattern=r'^(0|[1-9][0-9]{0,4})(\.(0|[1-9][0-9]{0,4})){2}$')
    schemas['ProgramSelection']=obj(dict(model=text,version=version,parameters={'type':'object'},sha256=HASH),['model'])
    schemas['ProgramPin']=obj(dict(kind={'enum':['decoder','waveform','design','channel']},id=text,version=version,sha256=HASH),
                              ['kind','id','version','sha256'])
    schemas['ProgramDraft']=obj(dict(manifest=dict(type='object',required=['api','id','name','version','kind']),
        source=dict(type='string',description='UTF-8 program.py, at most 2 MiB. Static inspection only over HTTP.'),
        readme=obj({'zh-CN':text,'en':text})),['manifest','source'])
    schemas['DirectInput']=obj(dict(model={'const':'llr-input'},version=version,
        parameters=obj(dict(source={'enum':['random','zeros','ones','zero_word']},
            flips=dict(type='string',maxLength=256,description='Comma-separated zero-based transmitted bit indices.'),
            strength=dict(type='number',minimum=1e-6,maximum=10000)))),['model'])
    schemas['AnyChannel']['anyOf'].extend([ref('DirectInput'),ref('ProgramSelection')])
    schemas['SimulationConfig']['properties'].update(source_bits=integer(2,16384),waveform=ref('ProgramSelection'),
        timing={'anyOf':[flag,obj(dict(warmup=integer(0,10),repeats=integer(1,20)))]})
    metadata=dict(name=text,note=dict(type='string',maxLength=100),description=text,auto_name=flag,priority=integer(0,100),
                  scheduled=dict(type='number',minimum=0),start=flag)
    schemas['BatchRequest']['properties']['note']=metadata['note']
    schemas['BatchRequest']['required']=['list_sizes','config']
    fields=deepcopy(schemas['BatchRequest']['properties'])
    fields.update(metadata,task_type={'const':'statistics','default':'statistics'},metrics=strings(),plan_hash=HASH)
    schemas['StatisticsExperiment']=obj(fields,['config'])
    schemas['Comparison']=obj(dict(metadata,common=dict(type='object',description='Shared code_id or source_bits, program selections and fixed sampling options.'),
        axis={'enum':['design','decoder','channel','waveform','pipeline']},
        variants=dict(type='array',minItems=2,items={'type':'object'}),baseline=dict(type='integer',minimum=0),
        metrics=strings(),fairness={'enum':['paired','seed']},isolated=flag,plan_hash=HASH),['variants','axis','common'])
    schemas['ComparisonExperiment']=obj(dict(schemas['Comparison']['properties'],task_type={'const':'comparison'}),
                                        ['task_type','variants','axis','common'])
    schemas['Experiment']={'oneOf':[ref('StatisticsExperiment'),ref('ComparisonExperiment')]}
    schemas['Template']=obj(dict(schema_version={'const':1},id=text,revision=dict(type='integer',minimum=1),
        name=text,note=metadata['note'],recipe=ref('Experiment'),editable=dict(type='array',items=text,uniqueItems=True),
        pins=dict(type='array',items=ref('ProgramPin'))),['name','recipe'])
    schemas['TemplateInputs']=obj(dict(metadata,revision=dict(type='integer',minimum=1),values={'type':'object'},plan_hash=HASH))
    for name in ('/api/experiments','/api/experiments/preview'):bodies[name]=ref('Experiment')
    for name in ('/api/comparisons','/api/comparisons/preview'):bodies[name]=ref('Comparison')
    for name in ('/api/templates','/api/templates/check'):bodies[name]=ref('Template')
    for name in ('preview','create'):bodies['/api/templates/{identity}/'+name]=ref('TemplateInputs')
    bodies['/api/templates/from-sequence']=obj(dict(sequence_id=IDENTITY,task_id=IDENTITY),['sequence_id'])
    bodies['/api/templates/{identity}/availability']=obj(dict(archived=flag,revision=dict(type='integer',minimum=1)),['revision','archived'])
    for name in ('/api/signals/trace','/api/signals/trace.npz','/api/signals/bits','/api/signals/bits.npz'):
        bodies[name]=obj(dict(task_id=IDENTITY,frames=integer(1,64),experiment=ref('StatisticsExperiment')))
    bodies['/api/tokens']=obj(dict(name=dict(type='string',minLength=1,maxLength=60),days=integer(1,365),
        password=dict(type='string',format='password',writeOnly=True),
        scopes=dict(type='array',uniqueItems=True,items={'enum':['read','templates','run','programs']})),['name','password'])
    bodies['/api/agent/programs/check']=obj(dict(package=ref('ProgramDraft')),['package'])
    bodies['/api/agent/programs/stage']=obj(dict(package=ref('ProgramDraft'),archive_sha256=HASH,previous_key=text,
        previous_sha256=HASH),['package','archive_sha256'])
    bodies['/api/programs/uninstall/preview']=ref('ProgramPin')
    bodies['/api/programs/uninstall']={'allOf':[ref('ProgramPin'),obj(dict(token=text,confirm=text),['token','confirm'])]}
    bodies['/api/statistics/curves']=obj(dict(curve_ids=strings(200)),['curve_ids'])
    for name in ('/api/auth/login','/api/auth/setup'):bodies[name]['properties']['email']=text
    bodies['/api/auth/register']=obj(dict(email=text,password=dict(type='string',format='password',writeOnly=True)),['email','password'])
    bodies['/api/codes']['required']=[]
    bodies['/api/codes']['properties']['code']={'type':'object'}


def annotate(operation,method,path):
    # Derive the credential grant from the same allow-list used at request time.
    example=re.sub(r'{[^}]+}', '1',path)
    grants=[k for k in ('read','templates','run','programs') if permitted({'scopes':[k]},method.upper(),example)]
    if grants and operation['security']:
        operation['security'].append({'polarToken':[]})
        operation['x-polarsim-scope']=grants[0]
