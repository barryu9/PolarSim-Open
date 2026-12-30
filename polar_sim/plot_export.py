"""Generate editable scientific plotting scripts from a frozen displayed snapshot."""
import csv
import io
import math
import pprint
import re
import zipfile
from .channels import channel_metadata,channel_key,channel_label,channel_csv,CHANNEL_CSV_FIELDS,sample_offset
from .temporal_stats import CI_FIELDS


def number(value, name):
    if isinstance(value,bool):raise ValueError(f'{name} 应为有限数字')
    try:value=float(value)
    except (ValueError,TypeError):raise ValueError(f'{name} 应为有限数字') from None
    if not math.isfinite(value):raise ValueError(f'{name} 应为有限数字')
    return value


def text(value, name, limit=512):
    if not isinstance(value,str) or len(value)>limit:raise ValueError(f'{name} 文本无效或过长')
    return value


def snapshot(raw):
    if not isinstance(raw,dict):raise ValueError('snapshot 应为对象')
    title=text(raw.get('title','FER 曲线'),'标题',160)
    source=raw.get('axes',{})
    if not isinstance(source,dict):raise ValueError('axes 应为对象')
    axes={k:number(source.get(k),k) for k in ('xmin','xmax','ymin','ymax')}
    axes['yscale']=source.get('yscale','log')
    axes['xaxis']=source.get('xaxis','eb')
    axes['metric']=raw.get('metric','fer')
    if axes['metric'] not in ('fer','ber'):raise ValueError('绘图类型应为 FER / BER')
    if axes['xaxis'] not in ('eb','es','es_qpsk','sample'):raise ValueError('横坐标应为 eb、es、es_qpsk 或 sample')
    if axes['yscale'] not in ('log','linear') or not axes['xmin']<axes['xmax'] or not axes['ymin']<axes['ymax'] or axes['yscale']=='log' and axes['ymin']<=0:
        raise ValueError('坐标范围或刻度无效')
    for key,low,high,limit in [('xticks','xmin','xmax',100),('yticks','ymin','ymax',40)]:
        values=source.get(key,[])
        if not isinstance(values,list) or len(values)>limit:raise ValueError('坐标刻度数量无效')
        axes[key]=[number(v,key) for v in values]
        if any(not axes[low]<=v<=axes[high] for v in axes[key]) or axes[key]!=sorted(set(axes[key])):
            raise ValueError('坐标刻度必须有序、唯一且位于范围内')
    curves=raw.get('curves')
    if not isinstance(curves,list) or not 1<=len(curves)<=2000:raise ValueError('请显示至少一条有数据的曲线，最多 2000 条')
    result=[];count=0
    for c in curves:
        if not isinstance(c,dict):raise ValueError('曲线应为对象')
        color=text(c.get('color','#078375'),'颜色',7)
        if not re.fullmatch(r'#[0-9a-fA-F]{6}',color):raise ValueError('曲线颜色应为六位十六进制颜色')
        row=dict(label=text(c.get('label','曲线'),'曲线名称'),color=color,points=[])
        for key in ('id','sequence_name','code_name','decoder','code_hash','sequence_id'):
            row[key]=text(c.get(key,'') or '',key)
        for key in ('N','K','payload','list_size'):
            value=c.get(key)
            if isinstance(value,str) and re.fullmatch(r'\d{1,10}',value):value=int(value)
            row[key]=value if isinstance(value,int) and not isinstance(value,bool) and 0<=value<=10**10 else None
        row['channel']=channel_metadata(c.get('channel'),row['N'] or 16384)
        row['channel_id']=channel_key(row['channel'])
        row['channel_label']=channel_label(row['channel'])
        offset=sample_offset(row['channel'],row['N'],row['payload'])
        sample=axes['xaxis']=='sample'
        if sample and offset is None:raise ValueError('无法为该曲线换算采样信噪比')
        points=c.get('points')
        if not isinstance(points,list) or not points:raise ValueError('曲线没有已绘制的数据点')
        count+=len(points)
        if count>20000:raise ValueError('一次最多导出 20000 个数据点')
        for p in points:
            if not isinstance(p,dict):raise ValueError('数据点应为对象')
            snr,fer=number(p.get('snr'),'SNR'),number(p.get('fer'),'FER')
            ci=p.get('ci')
            if not isinstance(ci,list) or len(ci)!=2:raise ValueError('置信区间应为两个数字')
            low,high=[number(v,'置信区间') for v in ci]
            if not 0<=low<=fer<=high<=1:raise ValueError('FER / 置信区间无效')
            point=dict(snr=snr,fer=fer,low=low,high=high)
            rate=row['payload']/row['N'] if row['payload'] and row['N'] else None
            es=axes['xaxis'] in ('es','es_qpsk');modulation=2 if axes['xaxis']=='es_qpsk' else 1
            if es and rate is None:raise ValueError('Es/N0 曲线需要 N 和 payload，以正确换算净信息码率')
            eb=number(p.get('ebn0') if p.get('ebn0') is not None else snr-(offset if sample else 10*math.log10(rate*modulation) if es else 0),'Eb/N0')
            point['ebn0']=eb;point['esn0']=eb+10*math.log10(rate) if rate else None
            point['esn0_qpsk']=eb+10*math.log10(rate*2) if rate else None
            point['sample_snr']=eb+offset if offset is not None else None
            expected=point['sample_snr'] if sample else point['esn0_qpsk'] if axes['xaxis']=='es_qpsk' else point['esn0'] if es else eb
            if not math.isclose(snr,expected,rel_tol=1e-10,abs_tol=1e-10):raise ValueError('横坐标与 Eb/N0、码率换算不一致')
            for key in ('frames','errors'):
                value=p.get(key)
                limit=2**53-1 if key=='errors' and axes['metric']=='ber' else 10**12
                if value is not None and (isinstance(value,bool) or not isinstance(value,int) or not 0<=value<=limit):raise ValueError('帧数 / 错误数无效')
                point[key]=value
            if axes['metric']=='fer' and point['frames'] is not None and point['errors'] is not None and point['errors']>point['frames']:raise ValueError('错误数不能大于帧数')
            if point['frames']==0:raise ValueError('不能导出尚未采样的点')
            point['ci_known']=p.get('ci_known',True)
            if type(point['ci_known']) is not bool:raise ValueError('ci_known 应为布尔值')
            point['upper_bound']=point['errors']==0 and point['frames'] is not None and point['frames']>0
            point['plot_y']=high if point['upper_bound'] else fer
            if axes['metric']=='ber':
                point.update(upper_bound=False,ci_known=False,bit_errors=p.get('bit_errors'),bit_total=p.get('bit_total'),ber_frames=p.get('frames'))
                for key in ('bit_errors','bit_total'):
                    v=point[key]
                    if v is not None and (isinstance(v,bool) or not isinstance(v,int) or not 0<=v<=2**53-1):raise ValueError('BER 位计数无效')
                if point['bit_errors'] is not None and point['bit_total'] is not None:
                    if point['bit_errors']>point['bit_total'] or point['bit_total']==0:raise ValueError('BER 位错误数/统计比特无效')
                    if not math.isclose(fer,point['bit_errors']/point['bit_total'],rel_tol=1e-10,abs_tol=1e-10):raise ValueError('BER 与位计数不一致')
                point['plot_y']=max(fer,axes['ymin']) if axes['yscale']=='log' else fer
            if axes['yscale']=='log' and point['plot_y']<=0:raise ValueError('对数坐标下需要正 FER 或有效置信上界')
            for key in ('seed','task_id','status'):point[key]=text(p.get(key,'') or '',key)
            point['confidence_basis']=text(p.get('confidence_basis','') or '', 'confidence_basis')
            for key in CI_FIELDS[1:]:
                value=p.get(key)
                if value is not None and (type(value) is not int or not 0<=value<=10**12):raise ValueError('独立片段置信统计无效')
                point[key]=value
            row['points'].append(point)
        row['points'].sort(key=lambda p:p['snr']);result.append(row)
    return dict(title=title,axes=axes,curves=result)


CSV_FIELDS=['curve_index','curve_id','label','color','sequence_name','code_name','N','K','payload','L','decoder','code_hash',
    'x_dB','EbN0_dB','EsN0_dB','FER','CS_lower','CS_upper','frames','errors','seed','task_id','status','ci_known','upper_bound','plot_y',
    'metric','value','BER','bit_errors','bit_total','ber_frames','EsN0_BPSK_dB','EsN0_QPSK_dB',*CHANNEL_CSV_FIELDS,*CI_FIELDS,'sample_snr_db']


def data_csv(data):
    stream=io.StringIO(newline='');w=csv.DictWriter(stream,fieldnames=CSV_FIELDS);w.writeheader()
    for i,c in enumerate(data['curves'],1):
        for p in c['points']:
            row=dict(curve_index=i,curve_id=c['id'],label=c['label'],color=c['color'],sequence_name=c['sequence_name'],code_name=c['code_name'],
                N=c['N'],K=c['K'],payload=c['payload'],L=c['list_size'],decoder=c['decoder'],code_hash=c['code_hash'],
                x_dB=p['snr'],EbN0_dB=p['ebn0'],EsN0_dB=p['esn0'],FER=p['fer'],CS_lower=p['low'],CS_upper=p['high'],frames=p['frames'],errors=p['errors'],
                seed=p['seed'],task_id=p['task_id'],status=p['status'],ci_known=int(p['ci_known']),upper_bound=int(p['upper_bound']),plot_y=p['plot_y'])
            row.update(metric=data['axes']['metric'],value=p['fer'],EsN0_BPSK_dB=p['esn0'],EsN0_QPSK_dB=p['esn0_qpsk'],sample_snr_db=p['sample_snr'])
            row.update(channel_csv(c['channel']))
            row.update({k:p.get(k) for k in CI_FIELDS})
            if data['axes']['metric']=='ber':row.update(FER='',BER=p['fer'],bit_errors=p.get('bit_errors'),bit_total=p.get('bit_total'),ber_frames=p.get('ber_frames'))
            w.writerow(row)
    return stream.getvalue().encode('utf-8-sig')


PY_RENDER='''
# Retain actual FER=0 in the data; its displayed coordinate is the confidence upper bound.
fig, ax = plt.subplots(figsize=(10, 6), dpi=120)
for curve in CURVES:
    points = curve["points"]
    x = [p["snr"] for p in points]
    y = [p["plot_y"] for p in points]
    ax.plot(x, y, "-o", color=curve["color"], label=curve["label"], linewidth=1.8, markersize=4)
    known = [p for p in points if p["ci_known"]]
    if known:
        lower = [max(0, p["plot_y"] - (max(p["low"], AXES["ymin"]) if AXES["yscale"] == "log" else p["low"])) for p in known]
        upper = [max(0, p["high"] - p["plot_y"]) for p in known]
        ax.errorbar([p["snr"] for p in known], [p["plot_y"] for p in known], yerr=[lower, upper], fmt="none", ecolor=curve["color"], alpha=0.5, capsize=0)
    bounds = [p for p in points if p["upper_bound"]]
    if bounds:
        ax.plot([p["snr"] for p in bounds], [p["plot_y"] for p in bounds], "v", color=curve["color"], markersize=6, linestyle="none")
ax.set_yscale(AXES["yscale"])
if AXES["xticks"]:
    ax.set_xticks(AXES["xticks"], [f"{x:.2f}" for x in AXES["xticks"]])
if AXES["yticks"]:
    ax.set_yticks(AXES["yticks"])
ax.set_xlim(AXES["xmin"], AXES["xmax"])
ax.set_ylim(AXES["ymin"], AXES["ymax"])
ax.set_xlabel("I/Q sample SNR (dB)" if AXES["xaxis"] == "sample" else r"$E_s/N_0$ (QPSK, dB)" if AXES["xaxis"] == "es_qpsk" else r"$E_s/N_0$ (BPSK, dB)" if AXES["xaxis"] == "es" else r"$E_b/N_0$ (dB)")
ax.set_ylabel(AXES.get("metric","fer").upper())
ax.set_title(TITLE)
ax.grid(True, which="major", axis="y", alpha=0.25)
ax.legend()
fig.tight_layout()
fig.savefig(Path(__file__).resolve().with_name("polar_plot.png"), dpi=200)
if __name__ == "__main__":
    plt.show()
'''


def python_code(data,mode):
    header='# -*- coding: utf-8 -*-\n# PolarSim snapshot. Run: python plot.py (dependency: python -m pip install matplotlib)\nfrom pathlib import Path\nimport matplotlib.pyplot as plt\nplt.rcParams["font.sans-serif"] = ["Microsoft YaHei", "SimHei", "DejaVu Sans"]\nplt.rcParams["axes.unicode_minus"] = False\n'
    head='TITLE = '+repr(data['title'])+'\nAXES = '+pprint.pformat(data['axes'],sort_dicts=False)+'\n'
    if mode=='embedded':load='CURVES = '+pprint.pformat(data['curves'],sort_dicts=False,width=100)+'\n'
    else:load='''import csv, json
# Change this path to read another exported plotting CSV; keep the column names.
CSV_PATH = Path(__file__).resolve().with_name("plot_data.csv")
groups = {}
with CSV_PATH.open(encoding="utf-8-sig", newline="") as stream:
    for row in csv.DictReader(stream):
        curve = groups.setdefault(row["curve_index"], {"label": row["label"], "color": row["color"], "channel": json.loads(row["channel_json"]), "channel_label": row["channel_label"], "points": []})
        curve["points"].append(dict(snr=float(row["x_dB"]), ebn0=float(row["EbN0_dB"]), esn0=float(row["EsN0_dB"]) if row["EsN0_dB"] else None, fer=float(row["value"]), low=float(row["CS_lower"]), high=float(row["CS_upper"]),
            frames=int(row["frames"]) if row["frames"] else None, errors=int(row["errors"]) if row["errors"] else None,
            seed=row["seed"], task_id=row["task_id"], status=row["status"], ci_known=row["ci_known"] == "1",
            upper_bound=row["upper_bound"] == "1", plot_y=float(row["plot_y"]), confidence_basis=row["confidence_basis"],
            independent_episodes=int(row["independent_episodes"]) if row["independent_episodes"] else None,
            confidence_frames=int(row["confidence_frames"]) if row["confidence_frames"] else None,
            incomplete_episode_frames=int(row["incomplete_episode_frames"]) if row["incomplete_episode_frames"] else None))
CURVES = list(groups.values())
for curve in CURVES:
    curve["points"].sort(key=lambda p: p["snr"])
'''
    return header+head+load+PY_RENDER


def mtext(s):
    # MATLAB single-quoted literals are data, including apostrophes and percent signs.
    if any(ord(c)<32 or ord(c)==127 for c in s):
        raw=s.encode('utf-16-le');return 'char(['+' '.join(str(int.from_bytes(raw[i:i+2],'little')) for i in range(0,len(raw),2))+'])'
    return "'"+s.replace("'","''")+"'"


def marray(values):return '['+' '.join(repr(float(v)) for v in values)+']'


MATLAB_RENDER='''
% FER=0 stays zero in the data; zero-error markers show the confidence upper bound.
fig = figure('Color','w'); ax = axes(fig); hold(ax,'on');
set(ax,'YScale',y_scale);
for i = 1:numel(curves)
    s = curves(i);
    plot(ax,s.x,s.plot_y,'-o','Color',s.color,'LineWidth',1.8,'MarkerSize',4,'DisplayName',s.label);
    known = logical(s.ci_known);
    if any(known)
        lower = s.low(known);
        if strcmp(y_scale,'log'), lower = max(lower,y_limits(1)); end
        errorbar(ax,s.x(known),s.plot_y(known),max(0,s.plot_y(known)-lower),max(0,s.high(known)-s.plot_y(known)), ...
            'LineStyle','none','Color',s.color,'CapSize',0,'HandleVisibility','off');
    end
    upper = logical(s.upper_bound);
    if any(upper), plot(ax,s.x(upper),s.plot_y(upper),'v','Color',s.color,'LineStyle','none','HandleVisibility','off'); end
end
if ~isempty(x_ticks), xticks(ax,x_ticks); xticklabels(ax,compose('%.2f',x_ticks)); end
if ~isempty(y_ticks), yticks(ax,y_ticks); end
xlim(ax,x_limits); ylim(ax,y_limits);
xlabel(ax,x_label,'Interpreter','none'); ylabel(ax,y_label,'Interpreter','none');
title(ax,plot_title,'Interpreter','none'); legend(ax,'Location','best','Interpreter','none');
set(ax,'YGrid','on','XGrid','off'); box(ax,'on');
print(fig,fullfile(fileparts(mfilename('fullpath')),'polar_plot.png'),'-dpng','-r200');
'''


def matlab_code(data,mode):
    a=data['axes'];head='% PolarSim plotting snapshot. Save this UTF-8 file, then run it in MATLAB.\n% CSV mode uses built-in import options and preserves seed as text.\n'
    head+='plot_title = '+mtext(data['title'])+';\ny_scale = '+mtext(a['yscale'])+';\n'
    head+='x_label = '+mtext('I/Q sample SNR (dB)' if a['xaxis']=='sample' else 'Es/N₀ (QPSK, dB)' if a['xaxis']=='es_qpsk' else 'Es/N₀ (BPSK, dB)' if a['xaxis']=='es' else 'Eb/N₀ (dB)')+';\n'
    head+='y_label = '+mtext(a['metric'].upper())+';\n'
    head+='x_limits = '+marray([a['xmin'],a['xmax']])+';\ny_limits = '+marray([a['ymin'],a['ymax']])+';\n'
    head+='x_ticks = '+marray(a['xticks'])+';\ny_ticks = '+marray(a['yticks'])+';\ncurves = struct([]);\n'
    if mode=='embedded':
        load=''
        for i,c in enumerate(data['curves'],1):
            rgb=[int(c['color'][k:k+2],16)/255 for k in (1,3,5)]
            load+=f'curves({i}).label = '+mtext(c['label'])+';\n'+f'curves({i}).color = '+marray(rgb)+';\n'
            load+=f'curves({i}).channel_json = '+mtext(channel_csv(c['channel'])['channel_json'])+';\n'
            load+=f'curves({i}).channel_label = '+mtext(c['channel_label'])+';\n'
            for out,key in [('x','snr'),('fer','fer'),('low','low'),('high','high'),('plot_y','plot_y'),('ci_known','ci_known'),('upper_bound','upper_bound')]:
                load+=f'curves({i}).{out} = '+marray([p[key] for p in c['points']])+';\n'
            # Keep full point metadata, without converting 63-bit seeds to double.
            for key in ('seed','task_id','status','confidence_basis'):
                load+=f'curves({i}).{key} = '+'{'+', '.join(mtext(p[key]) for p in c['points'])+'};\n'
            for key in ('frames','errors',*CI_FIELDS[1:]):
                load+=f'curves({i}).{key} = ['+' '.join('NaN' if p[key] is None else str(p[key]) for p in c['points'])+'];\n'
    else:
        strings=['curve_id','label','color','sequence_name','code_name','decoder','code_hash','seed','task_id','status','metric','confidence_basis',*[k for k in CHANNEL_CSV_FIELDS if k not in ('channel_block_symbols','channel_K_dB','channel_m','symbol_rate_hz','max_doppler_hz','los_doppler_hz','episode_frames','sinusoids')]]
        numeric=[k for k in CSV_FIELDS if k not in strings]
        load="% Change csv_path to read another plotting CSV with the same columns.\ncsv_path = fullfile(fileparts(mfilename('fullpath')),'plot_data.csv');\nopts = detectImportOptions(csv_path,'FileType','text','Delimiter',',','Encoding','UTF-8');\n"
        load+="opts = setvartype(opts,{"+','.join(mtext(k) for k in strings)+"},'string');\n"
        load+="opts = setvartype(opts,{"+','.join(mtext(k) for k in numeric)+"},'double');\nT = readtable(csv_path,opts);\nids = unique(T.curve_index,'stable');\n"
        load+='''for i = 1:numel(ids)
    rows = find(T.curve_index == ids(i)); [~,order] = sort(T.x_dB(rows)); rows = rows(order);
    curves(i).label = T.label(rows(1));
    curves(i).channel_json = T.channel_json(rows(1));
    curves(i).channel_label = T.channel_label(rows(1));
    hex = char(T.color(rows(1))); curves(i).color = hex2dec(reshape(hex(2:end),2,[])')'/255;
'''
        for out,key in [('x','x_dB'),('fer','value'),('low','CS_lower'),('high','CS_upper'),('plot_y','plot_y'),('ci_known','ci_known'),('upper_bound','upper_bound'),('frames','frames'),('errors','errors'),('seed','seed'),('task_id','task_id'),('status','status')]:
            load+=f'    curves(i).{out} = T.{key}(rows)\';\n' if key not in ('seed','task_id','status') else f'    curves(i).{out} = T.{key}(rows);\n'
        load+='end\n'
        for key in CI_FIELDS:load+=f"for i=1:numel(ids), rows=find(T.curve_index==ids(i)); [~,order]=sort(T.x_dB(rows)); curves(i).{key}=T.{key}(rows(order)); end\n"
    return head+load+MATLAB_RENDER


def export_code(body):
    language,mode=body.get('language'),body.get('data_mode','embedded')
    if language not in ('python','matlab') or mode not in ('embedded','csv'):raise ValueError('请选择 Python / MATLAB 和内嵌 / CSV 数据方式')
    data=snapshot(body.get('snapshot'));ext='py' if language=='python' else 'm'
    script=(python_code(data,mode) if language=='python' else matlab_code(data,mode)).encode('utf-8')
    if mode=='embedded':return script,'text/plain; charset=utf-8',ext
    content=io.BytesIO()
    with zipfile.ZipFile(content,'w',zipfile.ZIP_DEFLATED) as z:
        script_name='plot.py' if language=='python' else 'polarsim_plot.m'
        z.writestr(script_name,script);z.writestr('plot_data.csv',data_csv(data))
        z.writestr('plot_snapshot.json',json_snapshot(data))
        z.writestr('README.txt',('完整解压到同一目录。\n'+('运行 python plot.py；需要 Matplotlib：python -m pip install matplotlib。\n' if language=='python' else '在 MATLAB 中运行 polarsim_plot.m；CSV 导入使用 detectImportOptions/setvartype/readtable。\n')+
            '代码读取同目录 plot_data.csv，可修改代码中的 CSV_PATH / csv_path。\n仅包含导出时显示的曲线，保留全部数据点和当前坐标范围；未采样点不导出。\nFER 保留真实值；已知零错误点的 plot_y 为置信上界，upper_bound=1。缺失计数留空，seed 保留字符串。\n').encode('utf-8'))
    return content.getvalue(),'application/zip','zip'


def json_snapshot(data):
    import json
    return (json.dumps(data,ensure_ascii=False,indent=2)+'\n').encode('utf-8')
