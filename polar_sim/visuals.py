"""Data-only HTML previews with a strict tag list and an opaque-origin document."""
from collections import OrderedDict
from html.parser import HTMLParser
import secrets
from threading import Lock
import time

from fastapi import Request
from fastapi.responses import HTMLResponse

TAGS = frozenset('''div span section article figure figcaption p strong em code pre small b i u sub sup
h1 h2 h3 h4 h5 h6 ul ol li dl dt dd table thead tbody tfoot tr td th caption colgroup col
br hr style details summary svg g rect path circle ellipse polygon polyline line text tspan title desc
defs lineargradient radialgradient stop clippath pattern marker'''.split())
ATTRS = frozenset('''class id lang dir title aria-label role colspan rowspan scope style open viewbox
x y x1 x2 y1 y2 cx cy dx dy r rx ry width height d points fill stroke color opacity fill-opacity
stroke-opacity stroke-width stroke-linecap stroke-linejoin stroke-dasharray transform text-anchor
font-size font-family font-weight dominant-baseline preserveaspectratio xmlns offset stop-color stop-opacity
gradientunits gradienttransform clip-path marker-end marker-start markerwidth markerheight refx refy orient'''.split())
VOID = {'br','hr','col'}
POLICY = ("sandbox; default-src 'none'; style-src 'unsafe-inline'; script-src 'none'; "
          "connect-src 'none'; base-uri 'none'; form-action 'none'; frame-ancestors 'self'")


class Diagram(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.stack = []
        self.nodes = 0

    def handle_starttag(self,tag,attrs):
        if tag not in TAGS or any(key not in ATTRS for key,_ in attrs):
            raise ValueError('HTML 仅限静态布局、表格、样式和内联 SVG，禁止链接、脚本和事件属性')
        self.nodes+=1
        if self.nodes>6000 or len(self.stack)>64:
            raise ValueError('HTML 节点过多或嵌套过深')
        if tag not in VOID:
            self.stack.append(tag)

    def handle_endtag(self,tag):
        if tag in VOID:
            return
        if not self.stack or self.stack.pop()!=tag:
            raise ValueError('HTML 标签未正确闭合')

    def handle_decl(self,decl):
        raise ValueError('请返回 HTML 片段，无需文档头')


def validate_html(value):
    if not isinstance(value,str) or not value.strip() or len(value.encode('utf8'))>256*1024:
        raise ValueError('每个 HTML 片段最多 256 KiB')
    parser = Diagram()
    parser.feed(value)
    parser.close()
    if parser.stack:
        raise ValueError('HTML 标签未闭合')
    return value


def attach(app):
    cache = OrderedDict()
    lock = Lock()

    @app.post('/api/programs/visual')
    def make_visual(body:dict,request:Request):
        content = validate_html(body.get('html'))
        key = secrets.token_urlsafe(24)
        now = time.monotonic()
        with lock:
            while cache and (len(cache)>=32 or next(iter(cache.values()))[0]<now):
                cache.popitem(last=False)
            cache[key]=(now+120,request.cookies.get('polar_session'),content)
        return {'src':'/api/programs/visual/'+key}

    @app.get('/api/programs/visual/{key}')
    def visual(key:str,request:Request):
        with lock:
            item = cache.get(key)
            if not item or item[0]<time.monotonic() or item[1]!=request.cookies.get('polar_session'):
                raise KeyError('预览已过期，请重新打开')
            del cache[key]
        html = ('<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width">'
                '<style>body{margin:8px;font:14px/1.6 system-ui;color:#192a40;overflow-wrap:anywhere}'
                'svg,table{max-width:100%}pre{white-space:pre-wrap}*{box-sizing:border-box}</style>'
                '</head><body>'+item[2]+'</body></html>')
        return HTMLResponse(html,headers={'Content-Security-Policy':POLICY,'X-Frame-Options':'SAMEORIGIN',
                                        'Referrer-Policy':'no-referrer','Cache-Control':'no-store'})


def builtin_diagram(spec,code,options,size,snr,stats):
    """Small semantic views. The constellation shows ideal points, never fake samples."""
    from html import escape
    name=escape(spec['id'])
    if spec['kind']=='design':
        if code.get('checks'):
            rows=[]
            budget=65536
            for row in code['checks'][:1024]:
                if len(row)>budget:break
                rows.append(dict(indices=row))
                budget-=len(row)
            return dict(type='matrix',rows=rows,
                        label=f"校验矩阵 H · 前 {len(rows)} 行",label_en=f"H · first {len(rows)} rows")
        return dict(type='groups',label='极化输入位置',label_en='Polar input positions',
            rows=[dict(label='信息位',label_en='Information',indices=code.get('profile',[])),
                  dict(label='动态冻结',label_en='Dynamic frozen',indices=[int(k) for k in code.get('support',{})])])

    def build(en):
        def title(zh,eng):return eng if en else zh
        header=f'<small>N = {code["N"]} · K = {code["K"]} · payload = {code["payload"]} · {float(snr):g} dB</small>'
        style=('<style>body{color:#23436b;text-align:center}strong{display:block;font-size:16px}'
               'small{color:#425575}svg{display:block;width:100%;max-height:145px;margin:10px auto}'
               '.g{background:#edf2f9;border-radius:5px;overflow:hidden}i{display:block;background:#3f68c6;height:9px}</style>')
        if spec['kind']=='waveform':
            from .waveform_v1 import alphabet
            mod=options.get('modulation','qpsk')
            amps,_=alphabet(mod)
            points=[(x,y) for x in amps for y in ([0] if mod=='bpsk' else amps)]
            drawing=('<svg viewBox="0 0 260 150"><g transform="translate(130,75)">'
                     '<path d="M-100 0H100M0 -70V70" stroke="#8496ae"/>'
                     '<text x="104" y="4">I</text><text x="6" y="-60">Q</text>'+
                     ''.join(f'<circle cx="{x*54:.3f}" cy="{-y*54:.3f}" r="2.5" fill="#236ac3"/>' for x,y in points)+
                     '</g></svg>')
            return style+'<strong>'+escape(mod.upper())+' → '+name+' → I/Q → LLR</strong>'+header+drawing+title('理想星座点','Ideal constellation')
        if spec.get('interface')=='iq-v1':
            return style+'<strong>I/Q → '+name+' → I/Q</strong>'+header+'<hr>'+title('在波形实验中预览实际采样。','Open a waveform experiment to inspect actual samples.')
        if spec['kind']=='channel':
            if spec.get('interface')=='reference-v1':
                from .reference_v1 import positions
                n=code['N']
                flipped=positions(options['flips'],n)
                width=min(64,n)
                markers=''.join(f'<path d="M{(i+.5)*240/width:.4f} 43v{30 if i in flipped else -30}" '
                                f'stroke="{"#ba482f" if i in flipped else "#356cb8"}" stroke-width="{.78*240/width:.4f}"/>'
                                for i in range(width))
                label=title('平移到全零坐标后的 LLR 符号','LLR signs in zero-word coordinates')
                return (style+f'<strong>{label} · ±{float(options["strength"]):g}</strong>'+
                        f'<small>N = {n} · {escape(options["source"])}</small>'+
                        f'<svg viewBox="0 0 240 86"><path d="M0 43h240" stroke="#8c9bad"/>{markers}</svg>'+
                        title(f'显示前 {width} 位。每帧固定翻转 {len(flipped)} 位。',f'First {width} bits. {len(flipped)} fixed flips per frame.'))
            q=options.get('modulation')=='qpsk'
            points=[(-40,-40),(40,-40),(-40,40),(40,40)] if q else [(-57,0),(57,0)]
            drawing=('<svg viewBox="0 0 260 150"><g transform="translate(130,75)">'
                     '<circle r="57" stroke="#cdd9f0" fill="none"/>'
                     '<path d="M-100 0H100M0 -70V70" stroke="#8496ae"/>'
                     '<text x="104" y="4">I</text><text x="6" y="-60">Q</text>'+
                     ''.join(f'<circle cx="{x}" cy="{y}" r="5" fill="#236ac3"/>' for x,y in points)+
                     '</g></svg>')
            details=('QPSK' if q else 'BPSK')+' → '+name.upper()+' → LLR'
            if options.get('fading'):details+=' · '+escape(options['fading'])
            return style+'<strong>'+details+'</strong>'+header+drawing+title('理想星座点 · 未叠加信道样本','Ideal constellation · before the channel')
        if spec.get('bypass'):
            return style+'<strong>LLR → '+title('硬判决','Hard decisions')+' → FER / BER</strong><hr>'+title(
                '比较发送的 N 位，不含波形填充。','Compare N transmitted bits, excluding waveform filler.')
        parts=['LLR → '+name+f' · L={size} → FER / BER']
        if 'iterations' in options:parts.append(str(options['iterations'])+title(' 次迭代上限',' max iterations'))
        rows=[]
        for key in ('FER','BER','scl_pruned_share','scl_competition_share'):
            value=stats.get(key,{}).get('value')
            if value is None:continue
            label={'scl_pruned_share':title('剪枝占比','Pruned share'),'scl_competition_share':title('终选占比','Final choice share')}.get(key,key)
            rows.append(f'<div>{label} · {value:.4%}</div><div class="g"><i style="width:{100*value:.4f}%"></i></div>')
        return style+'<strong>'+' · '.join(parts)+'</strong>'+header+'<hr>'+(''.join(rows) or title('运行任务后可查看译码结果。','Run a task to see measured decoder results.'))
    return dict(type='html',html=build(False),html_en=build(True))
