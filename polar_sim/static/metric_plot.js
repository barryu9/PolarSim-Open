'use strict';

function metricBoardButtons(){
    $('plot-statistics').textContent=bi('统计量对比','Compare metrics');
    $('plot-statistics').dataset.tip=bi('比较勾选曲线的共同输出，支持自定义统计量与计时','Compare shared outputs, including custom metrics and timing');
    $('detail-compare').dataset.tip=bi('核对公共条件，按基准方案查看差值与比值','Review common conditions, differences and ratios');
}
document.addEventListener('polar-language',metricBoardButtons);
metricBoardButtons();
$('detail-compare').classList.add('primary');
$('detail-statistics').onclick=$('detail-compare').onclick=()=>{
    $('detail-statistics').closest('details').open=false;
    openMetricBoard(app.selected);
};
$('plot-statistics').onclick=()=>{
    const ids=app.comparison.filter(c=>app.curveSelection.has(c.id)).map(c=>c.id);
    if(!ids.length||app.imported.some(c=>app.curveSelection.has(c.id))){
        toast(bi('请仅勾选已保存的任务曲线。导入的 CSV 可使用原 FER / BER 图。','Choose stored task curves only. Imported CSVs use the FER / BER plot.'));return;
    }
    openMetricBoard(null,ids);
};
function metricColor(i){
    return ['#265ac7','#078477','#b45309','#9a46b1','#db3654','#485bb3','#2480ad','#586e2d'][i%8];
}
function metricPoint(m,p,b,field){
    const ref=b?.metrics[field.key];
    const x=m?.value,y=ref?.value;
    const ok=m?.complete&&ref?.complete&&(field.source==='design'||
        (p.frames===b.frames&&p.frames>0&&p.status==='completed'&&b.status==='completed'));
    const delta=ok?x-y:null,ratio=ok&&y?x/y:null;
    return {raw:x,delta:Number.isFinite(delta)?delta:null,ratio:Number.isFinite(ratio)?ratio:null};
}
function metricResults(data,state){
    const field=data.fields.find(x=>x.key===state.key);
    const base=data.series[state.base];
    const refs=new Map(base.points.map(p=>[p.snr,p]));
    return data.series.map((s,i)=>{
        const points=s.points.filter(p=>state.chart!=='bar'||p.snr===state.snr).map(p=>{
            const b=refs.get(p.snr),m=p.metrics[field.key];
            const values=metricPoint(m,p,b,field);
            const y=values[state.transform];
            return {...p,...values,y:Number.isFinite(y)&&(!state.log||y>0)?y:null,
                covered:m.frames,complete:m.complete,paired:b?.stream===p.stream};
        });
        return {i,label:(state.multi?s.sequence_name+' / ':'')+s.label,points};
    }).filter(s=>!state.hidden.has(s.i));
}
function metricAbbr(n){
    if(!n)return '0';
    return Math.abs(n)>=1e5||Math.abs(n)<1e-3?n.toExponential(2):String(+n.toPrecision(4));
}
function metricGraphic(series,state,heading,exportView=false){
    const bar=state.chart==='bar',pts=series.flatMap(s=>s.points);
    const ys=pts.filter(p=>p.y!=null).map(p=>state.log?Math.log10(p.y):p.y);
    const xs=[...new Set(pts.map(p=>p.snr))].sort((a,b)=>a-b);
    const small=!exportView&&window.innerWidth<580;
    const w=small?388:768,h=small?320:364,left=small?73:91,right=w-22,top=42,bottom=h-51;
    const elements=[],tips=[];
    const extra=exportView?24*series.length+12:0;
    let low=Math.min(...ys),high=Math.max(...ys);
    if(!ys.length){low=0;high=1;}
    if(!state.log&&bar){low=Math.min(0,low);high=Math.max(0,high);}
    if(low===high){const d=state.log?.5:(Math.abs(low)||1)*.12;low-=d;high+=d;}
    else {const d=(high-low)*.08;if(!bar||low||state.log)low-=d;if(!bar||high||state.log)high+=d;}
    const transformY=v=>bottom-(bottom-top)*(v-low)/(high-low);
    const y=v=>transformY(state.log?Math.log10(v):v);
    const x=v=>xs.length<2?(left+right)/2:left+(right-left)*(v-xs[0])/(xs.at(-1)-xs[0]);
    const step=(right-left)/Math.max(series.length,1),bw=Math.min(step*.65,72);
    const line=(x1,y1,x2,y2,color='#dce4ef',dash='')=>`<line x1="${x1}" y1="${y1}" x2="${x2}" y2="${y2}" stroke="${color}" stroke-dasharray="${dash||'none'}"/>`;
    const txt=(cx,cy,t,anchor='middle',style='')=>`<text x="${cx}" y="${cy}" text-anchor="${anchor}" ${style}>${esc(t)}</text>`;
    const short=(v,n)=>[...v].length<=n?v:[...v].slice(0,n-1).join('')+'…';
    elements.push(txt(left,21,short(heading,small?22:52),'start','font-size="14" font-weight="600"'));
    for(let i=0;i<=5;i++){
        const v=low+(high-low)*i/5,cy=transformY(v);
        elements.push(line(left,cy,right,cy),txt(left-9,cy+4,metricAbbr(state.log?10**v:v),'end'));
    }
    if(!bar){
        const maxTicks=small?4:9;
        let last=-Infinity;
        for(const n of xs){
            const cx=x(n);
            if(cx-last<(right-left)/maxTicks)continue;
            last=cx;elements.push(txt(cx,bottom+18,metricAbbr(n)),line(cx,bottom,cx,bottom+5,'#9caec2'));
        }
    }
    elements.push(txt((left+right)/2,h-9,bar?`Eb/N₀ = ${state.snr} dB`:'Eb/N₀ (dB)'));
    if(state.transform!=='raw'){
        const v=state.transform==='ratio'?1:0;
        if((!state.log||v>0)&&y(v)>=top&&y(v)<=bottom)elements.push(line(left,y(v),right,y(v),'#657389','4 3'));
    }
    for(const [index,s] of series.entries()){
        const color=metricColor(s.i),cx=left+(index+.5)*step;
        const dash=['none','7 3','3 3','10 3 2 3'][Math.floor(s.i/8)%4];
        if(!bar){
            let path='',draw=false;
            for(const p of s.points){
                if(p.y==null){draw=false;continue;}
                path+=(draw?'L':'M')+x(p.snr)+','+y(p.y);draw=true;
            }
            if(path)elements.push(`<path d="${path}" stroke="${color}" stroke-width="2" fill="none" stroke-dasharray="${dash}"/>`);
        }else if(step>19)elements.push(txt(cx,bottom+18,'#'+(s.i+1)));
        for(const p of s.points){
            if(p.y==null)continue;
            const cy=y(p.y);
            const text=`#${s.i+1} · ${s.label} · ${p.snr} dB · ${formatMetric(p.y)} · ${fmt(p.frames)} ${bi('帧','frames')}`;
            const tip=exportView?'':`tabindex="0" data-index="${tips.length}" aria-label="${esc(text)}"`;
            tips.push(text);
            if(bar){
                const start=state.log?bottom:y(0);
                elements.push(`<rect x="${cx-bw/2}" y="${Math.min(cy,start)}" width="${bw}" height="${Math.max(1,Math.abs(start-cy))}" rx="2" fill="${color}" ${tip}><title>${esc(text)}</title></rect>`);
                if(step>85)elements.push(txt(cx,cy+(p.y<0?15:-7),metricAbbr(p.y)));
            }else elements.push(`<circle cx="${x(p.snr)}" cy="${cy}" r="4.1" stroke="white" stroke-width="1.3" fill="${color}" ${tip}><title>${esc(text)}</title></circle>`);
        }
        if(exportView)elements.push(line(left,h+17+24*index,left+27,h+17+24*index,color,dash),
            txt(left+34,h+21+24*index,short('#'+(s.i+1)+' · '+s.label,53),'start'));
    }
    if(!ys.length)elements.push(txt((left+right)/2,(top+bottom)/2,bi('没有可绘制的数据','No plottable values')));
    return {tips,svg:`<svg xmlns="http://www.w3.org/2000/svg" width="${w}" height="${h+extra}" viewBox="0 0 ${w} ${h+extra}" role="img" aria-label="${esc(heading)}" font-family="Segoe UI, Microsoft YaHei UI, sans-serif" font-size="12" fill="#354863"><rect width="${w}" height="${h+extra}" fill="white"/>${elements.join('')}</svg>`};
}

function metricExport(series,state,heading,kind){
    const safe=String(state.key).replace(/[^a-zA-Z0-9_]/g,'_');
    const save=(content,ext,type='text/plain')=>downloadBlob(new Blob([content],{type}),`polarsim_${safe}_${state.transform}.${ext}`);
    if(kind==='svg'||kind==='png'){
        const {svg}=metricGraphic(series,state,heading,true);
        if(kind==='svg')return save(svg,'svg','image/svg+xml');
        const image=new Image();
        image.onload=()=>{
            const canvas=document.createElement('canvas');
            canvas.width=image.naturalWidth*2;canvas.height=image.naturalHeight*2;
            canvas.getContext('2d').drawImage(image,0,0,canvas.width,canvas.height);
            canvas.toBlob(blob=>{if(blob)downloadBlob(blob,'polarsim_'+safe+'.png');});
        };
        image.onerror=()=>{toast(bi('导出失败','Export failed'));};
        const reader=new FileReader();
        reader.onload=()=>{image.src=reader.result;};
        reader.onerror=image.onerror;
        reader.readAsDataURL(new Blob([svg],{type:'image/svg+xml'}));return;
    }
    if(kind==='csv'){
        const lines=[['index','variant','baseline_index','task_id','ebn0_db','metric','unit','value','delta','ratio','coverage','frames','complete','same_stream','status']];
        for(const s of series)for(const p of s.points)lines.push([s.i+1,s.label,state.base+1,p.task_id,p.snr,state.key,state.unit,p.raw,p.delta,p.ratio,p.covered,p.frames,p.complete,p.paired,p.status]);
        const quote=x=>'"'+(typeof x==='string'&&/^\s*[=+\-@]/.test(x)?"'":'')+String(x??'').replaceAll('"','""')+'"';
        return save('\ufeff'+lines.map(row=>row.map(quote).join(',')).join('\r\n')+'\r\n','csv','text/csv;charset=utf-8');
    }
    const bar=state.chart==='bar',xlabel=bar?`Eb/N₀ = ${state.snr} dB`:'Eb/N₀ (dB)';
    const rows=series.map(s=>[s.label,s.points.map(p=>p.snr),s.points.map(p=>p.y)]);
    if(kind==='python'){
        // User text remains UTF-8 data even when a label contains executable-looking text.
        const data=new TextEncoder().encode(JSON.stringify([heading,xlabel,rows]));
        return save(`# Python 3, matplotlib\nimport json\nimport matplotlib.pyplot as plt\nheading, xlabel, rows = json.loads(bytes([${data}]))\nfig, ax = plt.subplots(figsize=(9, 5))\nfor i, (name, x, y) in enumerate(rows):\n    values = [float('nan') if t is None else t for t in y]\n    ${bar?"if values: ax.bar(i+1, values[0], label=name)":"ax.plot(x, values, marker='o', label=name)"}\n${state.log?"ax.set_yscale('log')\n":""}ax.set(xlabel=xlabel, ylabel=heading)\nax.grid(axis="y", alpha=.2)\nax.legend()\nfig.tight_layout()\nplt.show()\n`,'py');
    }
    const str=v=>`native2unicode(uint8([${new TextEncoder().encode(v)}]),'UTF-8')`;
    const vec=a=>'['+a.map(x=>x==null?'NaN':String(x)).join(' ')+']';
    const lines=['figure; hold on;'];
    for(const [i,[label,x,y]] of rows.entries()){
        lines.push((bar?`bar(${i+1},${y[0]??'NaN'}`:`plot(${vec(x)},${vec(y)},'-o'`)+`,'DisplayName',${str(label)});`);
    }
    if(state.log)lines.push("set(gca,'YScale','log');");
    lines.push(`xlabel(${str(xlabel)},'Interpreter','none');`,`ylabel(${str(heading)},'Interpreter','none');`,
        "lgd = legend('show'); lgd.Interpreter = 'none'; grid on; hold off;");
    save(lines.join('\n')+'\n','m');
}
function openMetricBoard(id,ids=null){
    if($('metric-board'))return;
    const d=document.createElement('dialog');
    d.id='metric-board';d.className='workflow-dialog';
    d.setAttribute('aria-labelledby','metric-title');
    d.innerHTML=`<form><div class="dialog-heading"><h2 id="metric-title">${bi('输出统计与对比','Metrics & comparisons')}</h2>
        <button type="button" data-close="metric-board" aria-label="${bi('关闭','Close')}">×</button></div>
        <div class="dialog-body"><div class="board-hint"><span id="metric-policy"></span>
        <label class="check"><input type="checkbox" name="live" checked>${bi('实时更新','Live')}</label></div>
        <div class="error" id="board-error" role="alert"></div>
        <div class="wf-line">
            <label>${bi('统计量','Metric')}<select name="metric"></select></label>
            <label>${bi('图形','Chart')}<select name="chart"><option value="line">${bi('曲线','Lines')}</option><option value="bar">${bi('单点柱形','Bars at SNR')}</option></select></label>
            <label hidden>Eb/N₀ (dB)<select name="snr"></select></label>
            <label>${bi('相对基准','Relative to')}<select name="base"></select></label>
            <label>${bi('比较方式','Show')}<select name="transform"><option value="raw">${bi('原值','Values')}</option><option value="delta">${bi('差值','Difference')}</option><option value="ratio">${bi('比值','Ratio')}</option></select></label>
            <label class="check"><input name="log" type="checkbox">${bi('对数 Y 轴','Log Y')}</label>
        </div>
        <div class="board-figure"><div id="metric-svg"></div><div id="metric-legend"></div></div>
        <div id="metric-hover" role="status">${bi('正在读取…','Loading…')}</div>
        <div class="wf-title"><span class="small muted" id="metric-explain"></span><div class="actions">
        ${['CSV','SVG','PNG','Python','MATLAB'].map(t=>`<button type="button" data-result-export="${t.toLowerCase()}">${t}</button>`).join('')}</div></div>
        <div class="board-rows"><table><thead><tr><th>${bi('方案','Variant')}</th><th>dB</th><th>${bi('原值','Value')}</th><th>Δ</th><th>×</th><th>${bi('覆盖 / 帧','Covered / frames')}</th><th>${bi('状态','State')}</th></tr></thead><tbody id="metric-rows"></tbody></table></div>
        <small class="muted">${bi('差值 = 当前 − 基准，比值 = 当前 ÷ 基准。要求同一信噪比、等帧数、双方已完成且覆盖完整。分母为零、无数据或条件不符显示横线。','Difference = current − baseline. Ratio = current ÷ baseline. Uses finished points with equal SNR and frame count and full coverage. Dashes indicate missing values, mismatches or zero denominators.')}</small>
        </div></form>`;
    document.body.append(d);d.showModal();
    const form=d.querySelector('form'),f=form.elements,legend=$('metric-legend');
    const hidden=new Set();
    let data,timer,busy=false,signature='',current;
    function controls(){
        const plan=data.comparison;
        $('metric-policy').textContent=plan?comparisonSummary(plan)+' · '+bi('种子 ','Seed ')+plan.seed:
            bi('探索性比较 · 同一 SNR 不代表采样条件相同。','Exploratory view · Matching SNR does not imply matching samples.');
        const sig=JSON.stringify([data.fields,data.series.map(s=>s.id),uiLocale]);
        if(signature===sig)return;
        signature=sig;
        const keys=plan?.metrics||data.selected_metrics||['FER','BER'];
        const sortIdx=x=>keys.includes(x.key)?keys.indexOf(x.key):100;
        f.metric.replaceChildren(...[...data.fields].sort((a,b)=>sortIdx(a)-sortIdx(b)).map(m=>
            new Option((keys.includes(m.key)?'★ ':'')+metricLabel(m)+' · '+m.key,m.key)));
        f.base.replaceChildren(...data.series.map((s,i)=>new Option('#'+(i+1)+' · '+s.label,i)));
        f.base.value=String(plan?.baseline||0);
        const snrs=[...new Set(data.series.flatMap(s=>s.points.map(p=>p.snr)))].sort((a,b)=>a-b);
        f.snr.replaceChildren(...snrs.map(n=>new Option(n,n)));
        f.chart.value=snrs.length===1?'bar':'line';
        legend.innerHTML=data.series.map((s,i)=>`<label><input type="checkbox" value="${i}" checked>
            <svg width="14" height="14" aria-hidden="true"><circle cx="7" cy="7" r="5" fill="${metricColor(i)}"/></svg>
            <span><b>#${i+1} ${esc(s.label)}</b><small>${esc(ids?s.sequence_name:s.code_name+' · '+s.decoder+' · L='+s.list_size+' · '+s.channel)}</small></span></label>`).join('');
        hidden.clear();
    }

    function redraw(){
        if(!data?.series.length||!data.fields.length)return;
        f.snr.closest('label').hidden=f.chart.value!=='bar';
        const m=data.fields.find(x=>x.key===f.metric.value);
        if(!m)return;
        const state={base:+f.base.value,key:m.key,unit:m.unit,multi:!!ids,hidden,log:f.log.checked,chart:f.chart.value,
            snr:+f.snr.value,transform:f.transform.value};
        const series=metricResults(data,state);
        const heading=[metricLabel(m),state.transform==='ratio'?'':m.unit,
            state.transform==='raw'?'':(state.transform==='delta'?'Δ':bi('相对于','Ratio to'))+' #'+(state.base+1),state.log?'log':''].filter(Boolean).join(' · ');
        const graphic=metricGraphic(series,state,heading);
        current={series,state,heading};
        const host=$('metric-svg'),hint=$('metric-hover');
        htmlIfChanged(host,graphic.svg);
        const explain=bi('悬停或聚焦数据点查看读数。','Hover or focus a point for details.')+
            (state.log?bi(' 对数坐标不绘制零或负值。',' Log axes omit non-positive values.'):'');
        hint.textContent=explain;
        host.onmouseover=host.onfocusin=e=>{hint.textContent=graphic.tips[e.target.dataset.index]||explain;};
        host.onmouseleave=()=>{hint.textContent=explain;};
        const pts=series.flatMap(s=>s.points);
        $('metric-explain').textContent=bi('基准 ','Baseline ')+'#'+(state.base+1)+' · '+m.reduce+' · '+fmt(pts.length)+bi(' 个点',' points')+
            (pts.some(p=>!p.paired)?bi(' · 存在非同流点',' · Different sample streams'):'');
        const lines=series.map(s=>s.points.map(p=>`<tr><td data-tip="${esc(s.label)}">#${s.i+1} · ${esc(s.label)}</td><td>${p.snr}</td>
            <td data-tip="${esc(p.raw??'—')}">${formatMetric(p.raw)}</td><td>${formatMetric(p.delta)}</td><td>${formatMetric(p.ratio)}</td>
            <td>${p.covered==null?'—':fmt(p.covered)+' / '+fmt(p.frames)}</td><td>${pill(p.status)}</td></tr>`).join('')).join('');
        if($('metric-rows').lastHTML!==lines){
            const rows=$('metric-rows');
            rows.innerHTML=lines;
            rows.lastHTML=lines;
            const headers=[...rows.closest('table').querySelectorAll('th')];
            for(const row of rows.rows)for(const cell of row.cells)cell.dataset.column=headers[cell.cellIndex].textContent;
        }
        for(const button of d.querySelectorAll('[data-result-export]'))button.disabled=!pts.length;
    }
    async function load(){
        if(busy||!d.open||document.hidden)return;
        busy=true;
        try{
            const fresh=ids?await api('/api/statistics/curves',{curve_ids:ids}):await api('/api/statistics/curves?sequences='+encodeURIComponent(id));
            if(!d.open)return;
            if(!fresh.series.length||!fresh.fields.length)throw Error(bi('还没有可比较的任务','No tasks to compare yet'));
            data=fresh;controls();redraw();
            $('board-error').textContent='';
        }catch(err){if(d.open){$('board-error').textContent=err.message;$('metric-hover').textContent='';}}
        finally{busy=false;}
    }
    form.onsubmit=e=>e.preventDefault();
    form.onchange=e=>{
        if(legend.contains(e.target)){
            if(e.target.checked)hidden.delete(+e.target.value);else hidden.add(+e.target.value);
        }
        if(e.target===f.transform&&e.target.value==='delta')f.log.checked=false;
        if(e.target===f.live&&f.live.checked)load();
        redraw();
    };
    form.onclick=e=>{
        const button=e.target.closest('[data-result-export]');
        if(current&&button)metricExport(current.series,current.state,current.heading,button.dataset.resultExport);
    };
    load();
    timer=setInterval(()=>{if(f.live.checked)load();},2500);
    window.addEventListener('resize',redraw);
    d.onclose=()=>{clearInterval(timer);window.removeEventListener('resize',redraw);d.remove();};
}
