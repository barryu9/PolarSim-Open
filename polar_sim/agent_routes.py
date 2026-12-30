"""Machine-readable onboarding and program packaging. Static work only on HTTP."""
import hashlib
from pathlib import Path

from fastapi import Request

from . import __version__,programs
from .access import require_import
from .agent_programs import DOCS,EXAMPLES,check,contract,scaffold
from .api_tokens import allowed
from .program_import import stage_upload


def installation(data):
    return hashlib.sha256((str(Path(data).resolve())+'\n'+str(programs.directory())).encode()).hexdigest()


def attach(app,store):
    from fastapi.responses import FileResponse
    from .web import STATIC

    @app.get('/api/mcp/guide')
    def mcp_guide(lang:str='zh-CN'):
        return FileResponse(STATIC/('mcp.en.html' if lang=='en' else 'mcp.html'),media_type='text/html')

    @app.get('/api/agent/context')
    def agent_context(request:Request):
        session=request.state.session
        scopes=session.get('scopes',allowed(session['user']))
        return dict(version=__version__,scopes=scopes,can_import='programs' in scopes,
                    roles=list(EXAMPLES),documents=list(DOCS),languages=['en','zh-CN'],
                    contact='HTTP accepts data only. Use an explicitly enabled local MCP process or ImportProgram.cmd to execute trusted code.',
                    programs_api=1,template_schema=1,task_types=['statistics','comparison'],
                    installation=installation(store.root) if 'programs' in scopes else None)

    @app.get('/api/agent/contract')
    def agent_contract(topic:str='programs',lang:str='en'):
        return dict(topic=topic,lang=lang,markdown=contract(topic,lang))

    @app.get('/api/agent/examples')
    def agent_example(role:str,identity:str|None=None,version:str='1.0.0'):
        return dict(role=role,package=scaffold(role,identity,version))

    @app.get('/api/agent/programs')
    def find_programs(role:str='',query:str='',offset:int=0,limit:int=30,details:bool=False):
        if role and role not in EXAMPLES or len(query)>160 or offset<0 or not 1<=limit<=100:
            raise ValueError('Invalid role, filter or page size.')
        from .program_routes import listing
        data=listing(store)
        matches=[]
        for p in data['items']:
            actual='iq_channel' if p.get('interface')=='iq-v1' else p['kind']
            if role and actual!=role:continue
            fields=' '.join((p['name'],p['key'],p['note'],p['sha256'],*p.get('families',[]),
                             *(f['key'] for f in p['parameters']),*(f['key'] for f in p.get('outputs',[])))).casefold()
            if not all(w in fields for w in query.casefold().split()):continue
            pub=dict(role=actual,**{k:p[k] for k in ('kind','id','version','key','name','enabled','builtin','sha256','note')})
            if details:
                pub.update({k:p[k] for k in ('families','parameters','outputs','interface','max_list_size','batch','compatibility') if k in p})
            matches.append(pub)
        end=offset+limit
        return dict(items=matches[offset:end],total=len(matches),next_offset=end if len(matches)>end else None,errors=data['errors'])

    @app.post('/api/agent/programs/check')
    def check_package(body:dict):
        return check(body.get('package'),store.root/'exports')[0]

    @app.post('/api/agent/programs/stage')
    def stage_package(body:dict):
        require_import()
        report,blob=check(body.get('package'),store.root/'exports')
        if body.get('archive_sha256')!=report['archive_sha256']:
            raise ValueError('Package changed. Run the static check and confirm its archive_sha256.')
        return stage_upload(store,blob,body.get('previous_key'),body.get('previous_sha256'))
