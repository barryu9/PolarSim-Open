"""UTF-8 JSON-RPC stdio binding for the PolarSim MCP tools, resources and prompts."""
from concurrent.futures import ThreadPoolExecutor
import json
import math
import os
import sys
from threading import Event,Lock

from . import __version__
from .agent_programs import DOCS,EXAMPLES,contract,scaffold
from .mcp_tools import GUIDANCE,Manager,TOOLS

MODERN='2026-07-28'
LEGACY=('2025-11-25','2025-06-18','2025-03-26','2024-11-05')
VERSIONS=[MODERN,*LEGACY]
CAPS={'tools':{},'resources':{},'prompts':{}}
INFO={'name':'polarsim','version':__version__}
NAMESPACE='io.modelcontextprotocol/'
MAX_LINE=8*1024*1024
RESOURCES={**{f'polarsim://docs/{k}/{lang}':(f'{k} ({lang})','text/markdown') for k in DOCS for lang in ('en','zh-CN')},
           **{f'polarsim://examples/{k}':(k+' working example','application/json') for k in EXAMPLES}}
PROMPTS={
    'design_program':dict(name='design_program',description='Create and verify a new PolarSim program from a known-good example.',
        arguments=[dict(name='role',description=', '.join(EXAMPLES),required=True),
                   dict(name='goal',description='Physical model, algorithm, parameters and measurements',required=True)]),
    'compare_programs':dict(name='compare_programs',description='Design a fair statistical comparison and inspect paired outcomes.',
        arguments=[dict(name='goal',description='Choices and outputs to compare',required=True)])
}


def resource(uri):
    if not isinstance(uri,str) or uri not in RESOURCES:raise ValueError('Unknown resource. Use resources/list.')
    parts=uri.split('/')
    text=contract(*parts[-2:]) if RESOURCES[uri][1]=='text/markdown' else json.dumps(
        scaffold(parts[-1]),ensure_ascii=False,indent=2)
    return dict(uri=uri,mimeType=RESOURCES[uri][1],text=text)


def prompt(params):
    name=params.get('name')
    args=params.get('arguments',{})
    if (not isinstance(name,str) or name not in PROMPTS or not isinstance(args,dict)
            or set(args)!={x['name'] for x in PROMPTS[name]['arguments']}
            or not all(isinstance(x,str) and 1<=len(x)<=4000 for x in args.values())):
        raise ValueError('Check prompts/list for required string arguments.')
    if name=='design_program':
        role=args['role']
        if role not in EXAMPLES:raise ValueError('Unknown role.')
        text=(f"Create a {role} program. {GUIDANCE} Start from program_scaffold. Read the programs guide"
              +(" and waveforms guide" if role in ('iq_channel','waveform') else "")
              +". Design vectorized deterministic full and partial batches. Include units, ranges, defaults, "
               "a visualization, English and Chinese README text. Validate the manifest and propose a physics "
               "or noiseless check. Never execute or install before the operator trusts the exact source. "
               "Report installed fingerprint, checks, throughput and a short smoke experiment if authorized.")
    else:
        text=(f"{GUIDANCE} Fix payload, Eb/N0, seeds, batch boundaries and frame budget where possible. "
              "Check fairness=paired and common outputs. Use isolated rotation for time measurements. "
              "Preview, explain mismatches, run if authorized, and read matched metric_curves with coverage.")
    return dict(description=PROMPTS[name]['description'],messages=[dict(role='user',
        content=dict(type='text',text=text+'\nGoal: '+args['goal']))])


def fail(key,code,message,**data):
    error=dict(code=code,message=message)
    if data:error['data']=data
    return dict(jsonrpc='2.0',id=key,error=error)


def encode(value):
    return json.dumps(value,ensure_ascii=False,allow_nan=False,separators=(',',':'))


def tool_result(value,version,err=False):
    if not isinstance(value,dict):value=dict(value=value)
    text=encode(value)
    if len(text.encode())>6*1024*1024:
        value=dict(error='Tool result exceeds 6 MiB. Narrow the query, fields or page size, or use the documented HTTP export.')
        text=encode(value)
        err=True
    result=dict(content=[dict(type='text',text=text)],isError=err)
    if version not in LEGACY[2:]:result['structuredContent']=value
    return result


class Protocol:
    def __init__(self,manager):
        self.manager=manager
        self.legacy=None
        self.ready=False

    def handle(self,msg,cancelled=lambda:False):
        if not isinstance(msg,dict) or msg.get('jsonrpc')!='2.0' or not isinstance(msg.get('method'),str):
            return fail(None,-32600,'Invalid Request')
        method=msg['method']
        if 'id' not in msg:
            if method=='notifications/initialized' and self.legacy:self.ready=True
            return None
        key=msg['id']
        if type(key) not in (int,str):return fail(None,-32600,'Use an integer or string request ID.')
        params=msg.get('params',{})
        if not isinstance(params,dict) or not isinstance(params.get('_meta',{}),dict):
            return fail(key,-32602,'Invalid params')
        meta=params.get('_meta',{})
        modern=NAMESPACE+'protocolVersion' in meta
        if modern:
            version=meta[NAMESPACE+'protocolVersion']
            if not isinstance(version,str) or not isinstance(meta.get(NAMESPACE+'clientCapabilities'),dict):
                return fail(key,-32602,'Expected a protocolVersion string and clientCapabilities object in _meta.')
            if version!=MODERN:return fail(key,-32022,'Unsupported protocol version',supported=VERSIONS,requested=version)
        else:
            version=self.legacy
        if method=='initialize' and not modern:
            if not isinstance(params.get('protocolVersion'),str) or not isinstance(params.get('capabilities'),dict):
                return fail(key,-32602,'Provide protocolVersion and client capabilities.')
            if self.legacy:return fail(key,-32600,'Session already initialized')
            self.legacy=params['protocolVersion'] if params['protocolVersion'] in LEGACY else LEGACY[0]
            result=dict(serverInfo=INFO,protocolVersion=self.legacy,capabilities=CAPS,instructions=GUIDANCE)
        elif method=='server/discover' and modern:
            result=dict(supportedVersions=VERSIONS,capabilities=CAPS,instructions=GUIDANCE)
        elif method=='ping':
            result={}
        elif not modern and not self.ready:
            return fail(key,-32602,'Send modern _meta with protocolVersion and clientCapabilities, or complete legacy initialization.')
        else:
            try:
                if method in ('tools/list','resources/list','resources/templates/list','prompts/list') and params.get('cursor'):
                    raise ValueError('There is no further page.')
                if method=='tools/list':result=dict(tools=self.manager.tools())
                elif method=='resources/list':
                    result=dict(resources=[dict(uri=uri,name=name,mimeType=mime) for uri,(name,mime) in RESOURCES.items()])
                elif method=='resources/templates/list':result=dict(resourceTemplates=[])
                elif method=='resources/read':
                    uri=params.get('uri')
                    if not modern and isinstance(uri,str) and uri not in RESOURCES:
                        return fail(key,-32002,'Resource not found',uri=uri)
                    result=dict(contents=[resource(uri)])
                elif method=='prompts/list':result=dict(prompts=list(PROMPTS.values()))
                elif method=='prompts/get':result=prompt(params)
                elif method=='tools/call':
                    name=params.get('name')
                    args=params.get('arguments',{})
                    if not isinstance(name,str) or name not in TOOLS or not isinstance(args,dict):
                        raise ValueError('Unknown tool or invalid arguments. Use tools/list.')
                    try:
                        result=tool_result(self.manager.call(name,args,cancelled),version)
                    except (ValueError,PermissionError,KeyError,TypeError,OSError,OverflowError,RecursionError) as exc:
                        hint=('Read the relevant guide. Validate frame shapes, version, batch prefix and units before retrying.'
                              if name.startswith('program_') else 'Check start_here, input fields, permissions and the latest preview.')
                        result=tool_result(dict(error=str(exc)[:850],hint=hint),version,True)
                else:return fail(key,-32601,'Method not found')
            except (ValueError,KeyError,TypeError) as exc:
                return fail(key,-32602,str(exc)[:500])
        if modern:
            result=dict(result,resultType='complete',_meta={NAMESPACE+'serverInfo':INFO})
        return dict(jsonrpc='2.0',id=key,result=result)


def _number(value):
    number=float(value)
    if not math.isfinite(number):raise ValueError('Expected a finite JSON number')
    return number


def run(protocol,source,sink):
    writes=Lock()
    lock=Lock()
    active={}
    def reply(response):
        if response is None:return
        encoded=(encode(response)+'\n').encode('utf-8','backslashreplace')
        with writes:
            sink.write(encoded)
            sink.flush()

    def process(msg,event):
        key=msg['id']
        try:
            if event.is_set():return
            try:response=protocol.handle(msg,event.is_set)
            except Exception:response=fail(key,-32603,'Internal error')
            if not event.is_set():reply(response)
        finally:
            with lock:active.pop(key,None)

    with ThreadPoolExecutor(max_workers=4,thread_name_prefix='mcp') as pool:
        while True:
            line=source.readline(MAX_LINE+1)
            if not line:break
            if len(line)>MAX_LINE:
                while line and not line.endswith(b'\n'):line=source.readline(MAX_LINE+1)
                reply(fail(None,-32600,'Message exceeds 8 MiB.'))
                continue
            try:msg=json.loads(line.decode('utf-8'),parse_constant=_number,parse_float=_number)
            except (ValueError,RecursionError):
                reply(fail(None,-32700,'Parse error'))
                continue
            if not isinstance(msg,dict) or type(msg.get('id')) not in (str,int):
                if (isinstance(msg,dict) and 'id' not in msg and msg.get('jsonrpc')=='2.0'
                        and msg.get('method')=='notifications/cancelled' and isinstance(msg.get('params'),dict)):
                    target=msg['params'].get('requestId')
                    with lock:
                        if type(target) in (str,int) and target in active:active[target].set()
                reply(protocol.handle(msg))
                continue
            key=msg['id']
            if msg.get('method') in ('initialize','ping','server/discover'):
                reply(protocol.handle(msg))
                continue
            with lock:
                if key in active or len(active)>=32:
                    reply(fail(key,-32600,'Request ID in use or too many active requests.'))
                    continue
                event=active[key]=Event()
            pool.submit(process,msg,event)


def serve(root,args):
    url=args.server_url or os.environ.get('POLARSIM_SERVER_URL')
    if not url:
        config=root/'portable.json'
        port=json.loads(config.read_text(encoding='utf-8-sig')).get('port',8787) if config.is_file() else 8787
        if type(port)!=int or not 1<=port<=65535:raise ValueError('Invalid local port.')
        url='http://127.0.0.1:'+str(port)
    token=os.environ.pop('POLARSIM_API_TOKEN','')
    manager=Manager(url,token,args.data,local=args.allow_local_programs)
    try:run(Protocol(manager),sys.stdin.buffer,sys.stdout.buffer)
    finally:manager.close()
