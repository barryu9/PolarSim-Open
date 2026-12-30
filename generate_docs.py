"""Generate machine-readable and offline-readable documentation from the actual API."""
import html
import json
import re
from pathlib import Path
import tempfile

from polar_sim import __version__
from polar_sim.docs import CODE_SCHEMA
from polar_sim.web import create_app

ROOT=Path(__file__).resolve().parent
STATIC=ROOT/'polar_sim/static'
(STATIC/'code.schema.json').write_text(json.dumps(CODE_SCHEMA,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
with tempfile.TemporaryDirectory(prefix='.polar-api-docs-', dir=ROOT) as data:
    app=create_app(data,start_engine=False)
    document=app.openapi()
(STATIC/'openapi.json').write_text(json.dumps(document,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
# Generate an operator-readable directory from the same operations that clients see.
GROUPS = (
    (('auth','tokens','admin'), '账号与权限', 'Accounts and permissions'),
    (('agent','mcp','openapi.json','docs','code-schema'), 'Agent 与规范', 'Agents and contracts'),
    (('programs',), '程序管理', 'Programs'),
    (('codes','crc-suggestions'), '码设计', 'Code design'),
    (('templates','experiments','signals','comparisons'), '模板、实验与信号预览', 'Templates, experiments and signal previews'),
    (('live','sequences','tasks'), '序列、任务与导出', 'Sequences, tasks and downloads'),
    (('statistics','plots','plot-curves'), '统计与绘图', 'Metrics and plots'),
    (('seeds','pairing','naming','events'), '种子、配对、命名与事件', 'Seeds, pairing, naming and events'),
    (('archives','compactions','backups','delete-intents','delete-confirm'), '归档、备份与整理', 'Archives, backups and compaction'),
    (('system','verification','files','resources','updates','health','local'), '运行与维护', 'Runtime and maintenance'),
)


def route_directory(lang):
    en = lang == 'en'
    rows = {}
    for path, methods in document['paths'].items():
        if not path.startswith('/api/'):
            continue
        group = next((i for i,(keys,_,_) in enumerate(GROUPS) if path.split('/')[2] in keys),None)
        if group is None:
            raise ValueError('Missing route directory group for '+path)
        for method, operation in methods.items():
            if method not in ('get','post'):
                continue
            grant = operation.get('x-polarsim-scope')
            if not operation['security']:
                grant = 'Public' if en else '公开入口'
            elif 'localControl' in operation['security'][0]:
                grant = 'Local control' if en else '本机控制'
            elif not grant:
                grant = 'Session' if en else '网页会话'
            rows.setdefault(group,[]).append((path,method.upper(),grant))
    sections = []
    header = '| Method | Path | Access |' if en else '| 方法 | 路径 | 访问方式 |'
    for i,(_,zh,english) in enumerate(GROUPS):
        lines = ['### '+(english if en else zh),'',header,'|---|---|---|']
        lines += [f'| {method} | `{path}` | {grant} |' for path,method,grant in sorted(rows[i])]
        sections.append('\n'.join(lines))
    return '\n\n'.join(sections)+'\n'


def sync_api_index(lang):
    path = ROOT/f'API.{lang}.md'
    source = path.read_text(encoding='utf8')
    marker = '<!-- generated-routes -->'
    if marker not in source:
        raise ValueError('Missing API directory marker in '+path.name)
    updated = source.split(marker,1)[0]+marker+'\n\n'+route_directory(lang)
    if source != updated:
        ending = '\r\n' if b'\r\n' in path.read_bytes() else '\n'
        path.write_bytes(updated.replace('\n',ending).encode('utf8'))


for language in ('zh-CN','en'):
    sync_api_index(language)

# Small dependency-free renderer: retain every line/code example, without executing content.
def inline(line):
    value=html.escape(line)
    paths={'MCP':'/api/mcp/guide','WAVEFORMS':'/api/signals/contract','PROGRAMS':'/api/programs/contract','API':'/api/docs','HELP':'/help'}
    def doc_link(match):
        label,kind,lang=match.groups()
        return f'<a href="{paths[kind]}?lang={lang}">{label}</a>'
    value=re.sub(r'\[([^\]]+)\]\((WAVEFORMS|PROGRAMS|API|HELP|MCP)\.(zh-CN|en)\.md\)',doc_link,value)
    value=re.sub(r'\[([^\]]+)\]\((https://[^\s)]+)\)',r'<a href="\2" rel="noopener">\1</a>',value)
    value=re.sub(r'`([^`]+)`',r'<code>\1</code>',value)
    return re.sub(r'\*\*([^*]+)\*\*',r'<strong>\1</strong>',value)

def document_page(title, markdown, links, lang, filename):
    nav, back, toc = (('Documentation', 'Back to PolarSim', 'Contents') if lang == 'en'
                      else ('文档导航', '返回管理器', '章节目录'))
    parts, contents = [], []
    code = table = False
    section = None
    subindex = 0
    rows = []
    search_heading = 'Search all guides' if lang=='en' else '搜索全部文档'
    docs = [('help','/help','使用说明','User guide'),('api','/api/docs','接口','API'),
            ('programs','/api/programs/contract','程序规范','Programs'),
            ('waveforms','/api/signals/contract','波形与链路','Waveforms'),
            ('mcp','/api/mcp/guide','MCP','MCP')]
    current = filename.split('.')[0]
    tabs = []
    for key, path, zh, en in docs:
        active = key==current
        if active:
            alternate = path+'?lang='+('zh-CN' if lang=='en' else 'en')
            label = en if lang=='en' else zh
        status = ' aria-current="page"' if active else ''
        tabs.append(f'<a href="{path}?lang={lang}"{status}>{en if lang=="en" else zh}</a>')
    splitter = '中文' if lang=='en' else 'English'
    shortcut = 'Search five guides · /' if lang=='en' else '搜索五份文档 · /'
    suffix = '.en' if lang=='en' else ''
    for line in markdown.splitlines():
        if line=='<!-- generated-routes -->':
            continue
        if section and line.strip() and not line.startswith('```') and (code or not line.startswith(('## ', '### '))):
            rows[-1][4].append(re.sub(r'[`*]', '', line.strip('| -')))
        if table and not line.startswith('|'):
            parts.append('</tbody></table></div>')
            table = False
        if line.startswith('```'):
            parts.append('</code></pre>' if code else '<pre><code>')
            code = not code
        elif code:
            parts.append(html.escape(line)+'\n')
        elif line.startswith('#'):
            level = min(4,len(line)-len(line.lstrip('#')))
            heading = inline(line.lstrip('# '))
            anchor = ''
            if level == 2:
                section = 'section-'+str(len(contents)+1)
                subindex = 0
                contents.append(f'<a href="#{section}">{heading}</a>')
            elif level == 3 and contents:
                subindex += 1
                section = f'section-{len(contents)}-{subindex}'
            if section and level in (2,3):
                anchor = f' id="{section}"'
                rows.append([current, label, section, line.lstrip('# '), []])
            parts.append(f'<h{level}{anchor}>{heading}</h{level}>')
        elif line.startswith('|'):
            cells = [cell.strip() for cell in line.strip('|').split('|')]
            if all(re.fullmatch(r':?-+:?',cell) for cell in cells):
                continue
            if not table:
                parts.append('<div class="doc-table"><table><tbody>')
                table = True
                parts.append('<tr>'+''.join('<th scope="col">'+inline(cell)+'</th>' for cell in cells)+'</tr>')
            else:
                parts.append('<tr>'+''.join('<td>'+inline(cell)+'</td>' for cell in cells)+'</tr>')
        elif line:
            parts.append('<p>'+inline(line)+'</p>')
    if table:
        parts.append('</tbody></table></div>')
    for row in rows:
        row[-1]=' '.join(row[-1]) or row[3]
    indices[lang].extend(rows)
    tools = (f'<div class="doc-tools" hidden><label><span>{search_heading}</span>'
             f'<input id="guide-find" type="search" autocomplete="off" maxlength="128" placeholder="{shortcut}" '
             f'aria-controls="guide-matches"></label><output aria-live="polite" id="guide-count"></output>'
             f'<div id="guide-matches" hidden></div></div>')
    return (f'<!doctype html><html lang="{lang}"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
            f'<title>PolarSim {title}</title><link rel="stylesheet" href="/style.css"><link rel="stylesheet" href="/doc-theme.css">'
            f'<script src="/api/guide-index{suffix}.js" defer></script><script src="/guide.js" defer></script>'
            f'<body class="api-document" data-guide="{current}"><main>'
            f'<nav aria-label="{nav}"><a href="/">← {back}</a><a class="doc-lang" href="{alternate}">{splitter}</a>'
            f'<div class="doc-tabs">{"".join(tabs)}</div>{links}</nav>{tools}'
            f'<details class="doc-contents"><summary>{toc}</summary><div>'+''.join(contents)+'</div></details>'
            +''.join(parts)+'</main></body></html>')


indices={'zh-CN':[], 'en':[]}
api_links = '<a href="code.schema.json" download>JSON Schema</a><a href="openapi.json" download>OpenAPI JSON</a>'
for stem, source, zh, en in (
        ('help', 'HELP', '使用帮助', 'User guide'),
        ('api', 'API', '接口文档', 'API reference'),
        ('programs', 'PROGRAMS', '程序接入规范', 'Integration guide'),
        ('waveforms', 'WAVEFORMS', '波形与 I/Q 信道', 'Waveforms and I/Q channels'),
        ('mcp', 'MCP', 'Agent 与 MCP', 'Agents and MCP')):
    for lang, suffix, title in [('zh-CN','',zh),('en','.en',en)]:
        filename=stem+suffix+'.html'
        page=document_page(title,(ROOT/f'{source}.{lang}.md').read_text('utf8'),api_links if stem=='api' else '',lang,filename)
        (STATIC/filename).write_text(page,encoding='utf8')
for lang, suffix in [('zh-CN',''),('en','.en')]:
    data=json.dumps(indices[lang],ensure_ascii=False,separators=(',',':')).replace('<',r'\u003c')
    (STATIC/f'guide-index{suffix}.js').write_text('const guideSections='+data+';\n',encoding='utf8')
print(json.dumps({'api_routes':len(document['paths']),'schema_version':1,'sections':{k:len(v) for k,v in indices.items()}}))
