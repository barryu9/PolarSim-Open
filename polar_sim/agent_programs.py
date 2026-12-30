"""Data-only program authoring. No request handler imports or evaluates a draft."""
import ast
import hashlib
from io import BytesIO
import json
from pathlib import Path
import sys
import tempfile
import zipfile

from . import programs
from .program_import import FILES,MAX_PACKAGE,stage

INSTALL_ROOT=Path(sys.executable).resolve().parent.parent if getattr(sys,'frozen',False) else Path(__file__).resolve().parents[1]
SOURCES=INSTALL_ROOT/'source' if getattr(sys,'frozen',False) else INSTALL_ROOT
EXAMPLES={
    'design':'design/repeat_demo/1.1.0',
    'decoder':'decoder/sum_demo/1.1.0',
    'channel':'channel/bsc_demo/1.1.0',
    'iq_channel':'channel/iq_noise_demo/1.0.0',
    'waveform':'waveform/bpsk_iq_demo/1.0.0'
}
DOCS=dict(programs='PROGRAMS',waveforms='WAVEFORMS',api='API',agent='MCP',manual='HELP')
REQUIRED={
    'design':dict(design=1),
    'decoder':dict(build_decoder=3),
    'channel':dict(channel=2),
    'iq_channel':dict(propagate=3),
    'waveform':dict(layout=2,transmit=3,receive=4)
}


def contract(topic,lang='en'):
    if not isinstance(topic,str) or topic not in DOCS or lang not in ('en','zh-CN'):
        raise ValueError('Choose programs, waveforms, api, agent or manual and language en or zh-CN.')
    return (INSTALL_ROOT/(DOCS[topic]+'.'+lang+'.md')).read_text(encoding='utf-8-sig')


def scaffold(role,identity=None,version='1.0.0'):
    if not isinstance(role,str) or role not in EXAMPLES:
        raise ValueError('Use one of '+', '.join(EXAMPLES))
    base=SOURCES/'examples/programs'/EXAMPLES[role]
    def text(name):
        return programs._read(base,name,FILES[name]).decode('utf-8-sig')
    manifest=json.loads(text('manifest.json'))
    if identity is None:identity='my_'+role
    programs._key(manifest['kind'],identity,version)
    if (manifest['kind'],identity) in programs.builtins():
        raise ValueError('Choose a non-built-in ID.')
    original,original_version=manifest['id'],manifest['version']
    manifest.update(id=identity,version=version,name=identity.replace('_',' ').title())
    return dict(manifest=manifest,source=text('program.py'),readme={
        lang:text('README.'+lang+'.md').replace(original,identity).replace(original_version,version) for lang in ('en','zh-CN')})


def pack(package):
    if not isinstance(package,dict) or set(package)-{'manifest','source','readme'}:
        raise ValueError('Expected a package object with manifest, source and optional readme.')
    manifest,source,docs=package.get('manifest'),package.get('source'),package.get('readme',{})
    if (not isinstance(manifest,dict) or not isinstance(source,str) or not isinstance(docs,dict)
            or set(docs)-{'zh-CN','en'} or any(not isinstance(t,str) for t in docs.values())):
        raise ValueError('Use a manifest object, Python source string and readme.en/readme.zh-CN strings.')
    members={'manifest.json':json.dumps(manifest,ensure_ascii=False,allow_nan=False,indent=2,sort_keys=True)+'\n',
             'program.py':source,**{'README.'+k+'.md':v for k,v in docs.items()}}
    output=BytesIO()
    with zipfile.ZipFile(output,'w') as bundle:
        for name,value in sorted(members.items()):
            data=value.encode('utf-8')
            if len(data)>FILES[name]:raise ValueError(f'{name} exceeds {FILES[name]} bytes.')
            bundle.writestr(zipfile.ZipInfo(name,date_time=(2000,1,1,0,0,0)),data,compress_type=zipfile.ZIP_DEFLATED)
    if len(output.getvalue())>MAX_PACKAGE:raise ValueError('ZIP exceeds 3 MiB.')
    return output.getvalue()


def check(package,workspace):
    data=pack(package)
    with tempfile.TemporaryDirectory(dir=workspace,prefix='program-check-') as tmp:
        key,item=stage(Path(tmp).resolve(),data)
    role='iq_channel' if item.get('interface')=='iq-v1' else item['kind']
    try:
        tree=ast.parse(package['source'].removeprefix('\ufeff'),filename='program.py')
        compile(tree,'program.py','exec',dont_inherit=True)
    except (SyntaxError,RecursionError,ValueError) as exc:
        raise ValueError('program.py syntax error at line '+str(getattr(exc,'lineno','?'))+': '+str(exc)[:220]) from exc
    defs={node.name:node for node in tree.body if isinstance(node,ast.FunctionDef)}
    warnings=[]
    for name,n in REQUIRED[role].items():
        if name not in defs:
            # The execution gate makes the final decision for decorated and dynamically bound callables.
            warnings.append(f'No top-level def {name} found. Ensure the module exports a callable taking {n} positional arguments.')
            continue
        args=defs[name].args
        bound=len(args.posonlyargs)+len(args.args)
        if (n<bound-len(args.defaults) or (n>bound and not args.vararg) or None in args.kw_defaults):
            raise ValueError(f'{name} must be callable with {n} positional arguments and no keyword arguments.')
    if item.get('batch')!='numpy-v1':
        warnings.append('New programs should declare batch="numpy-v1" and process full and partial NumPy batches.')
    if set(package.get('readme',{}))!={'en','zh-CN'}:
        warnings.append('Consider providing both English and Chinese README text.')
    return dict(program=key,role=role,fingerprint=item['sha256'],archive_sha256=hashlib.sha256(data).hexdigest(),
                checks=['manifest','syntax','signature_hints'],warnings=warnings,status='static_only',
                executed=False,installed=False),data
