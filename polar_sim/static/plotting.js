'use strict';
function noiseBypass(channel){return ['iq_loopback','llr-input'].includes(channel?.model);}
function channelDescription(c){
    if(c?.model==='llr-input'){
        const p=c.parameters||{};
        return [bi('直接输入','Direct input'),'LLR ±'+p.strength,p.source,
            p.flips?bi('翻转 ','Flip ')+p.flips:''].filter(Boolean).join(' · ');
    }
    if(c?.waveform)return [c.waveform.model.toUpperCase(),c.waveform.parameters.modulation?.toUpperCase(),c.model,'v'+c.version].filter(Boolean).join(' · ');
    if(c?.sampler==='plugin_v1'||c?.parameters)return c.model+' v'+c.version+' · '+Object.entries(c.parameters||{}).map(([k,v])=>k+'='+v).join(' · ');
    if(!c||c.model==='awgn')return c?.modulation==='qpsk'?'AWGN · QPSK':'AWGN';
    const names={rayleigh:'Rayleigh',rician:'Rician',shadowed_rician:'Shadowed Rician',nakagami:'Nakagami-m'},parts=[names[c.model]||c.model];
    if(c.K_dB!=null)parts.push('K='+Number(c.K_dB)+' dB');
    if(c.m!=null)parts.push('m='+Number(c.m));
    parts.push(c.fading==='doppler'?`${bi("时变","Doppler")} fd=${c.max_doppler_hz} Hz · Fs=${c.symbol_rate_hz} · ${c.episode_frames} ${bi("帧/片段","frames/episode")} · M=${c.sinusoids}`:c.fading==='symbol'?tr('逐符号独立衰落'):c.fading==='block'?c.block_symbols+tr(' 符号/块'):tr('整码字块衰落'));
    if(c.fading==='doppler'&&c.los_doppler_hz!=null)parts.push('LOS='+c.los_doppler_hz+' Hz');
    if(c.modulation==='qpsk')parts.push('QPSK');
    return parts.join(' · ');
}
function channelCurveSuffix(channel,id){return channel?':'+(id||JSON.stringify(channel)):'';}

function axisLabel(value){return value==='sample'?'I/Q SNR':value==='es_qpsk'?'Es/N₀ (QPSK)':value==='es'?'Es/N₀ (BPSK)':'Eb/N₀';}
// All point metadata and script exports use the same visible curve snapshot.
function curveLabel(curve) {
    if(!curve.sequence_id||!curve.code_name||!curve.list_size) return curve.label;
    return curve.sequence_name+' / '+curve.code_name+(typeof decoderSuffix==='function'?decoderSuffix(curve):'')+(curve.decoder==='hard_bits'?'':' · L='+curve.list_size)+' · '+channelDescription(curve.channel);
}
function exportChartImage() {
    const source=$('fer-chart'),scale=devicePixelRatio||1,metric=app.metric||'fer';
    const curves=series().filter(s=>!app.plot.hidden.includes(s.id)&&s.points.some(pointCanPlot));
    if(!curves.length) return;
    const canvas=document.createElement('canvas'),width=source.width/scale;
    const context=canvas.getContext('2d');
    context.font='13px system-ui';
    const lines=[];
    const wrap=(text,color)=>{
        let current='';
        for(const character of String(text)) {
            if(current&&context.measureText(current+character).width>width-64) {
                lines.push({text:current,color});
                current=''; color=null;
            }
            current+=character;
        }
        lines.push({text:current,color});
    };
    const title=app.view==='plots'?$('plot-name').value.trim():app.detail?.name;
    wrap([title,metric.toUpperCase()].filter(Boolean).join(' · '));
    for(const curve of curves) wrap(curve.label,curve.color);
    if(source.height+(32+lines.length*21)*scale>16384) {
        toast(bi('图例过长，请减少可见曲线或导出绘图脚本。','The legend is too long. Show fewer curves or export a plotting script.'));
        return;
    }
    canvas.width=source.width;
    canvas.height=source.height+(32+lines.length*21)*scale;
    context.fillStyle='white';
    context.fillRect(0,0,canvas.width,canvas.height);
    context.drawImage(source,0,0);
    context.scale(scale,scale);
    context.font='13px system-ui';
    lines.forEach(({text,color},i)=>{
        const y=source.height/scale+24+i*21;
        if(color) {
            context.fillStyle=color;
            context.fillRect(22,y-6,12,3);
        }
        context.fillStyle='#172a38';
        context.fillText(text,44,y);
    });
    canvas.toBlob(blob=>{
        if(blob) downloadBlob(blob,'polarsim_'+metric+'.png');
        else toast(tr('导出失败'));
    });
}
function rawChartSeries(){if(app.view==='plots')return [...app.comparison,...app.imported].filter(c=>app.curveSelection.has(c.id)).map((c,i)=>({...c,label:curveLabel(c),channel_label:c.channel?channelDescription(c.channel):c.channel_label,color:palette[i%palette.length],points:c.points.map(p=>({...p,EbN0_dB:p.snr,FER:p.fer,confidence_sequence:p.ci,errors:p.errors??null,frames:p.frames??null}))}));
    const groups=new Map();for(const t of app.detail?.tasks||[])for(const p of t.points){const c=t.codes[0],id=p.code_hash+':'+t.config.list_size+':'+(t.decoder_id||t.config.decoder)+channelCurveSuffix(t.config.channel,t.channel_id);if(!groups.has(id))groups.set(id,{id,label:p.name+(typeof decoderSuffix==='function'?decoderSuffix(t):'')+(t.config.decoder==='hard_bits'?'':' · L='+t.config.list_size)+' · '+channelDescription(t.config.channel),channel:t.config.channel||null,channel_id:t.channel_id||'awgn',channel_label:channelDescription(t.config.channel),sequence_id:app.detail.id,sequence_name:app.detail.name,code_name:c.name,N:c.N,K:c.K,payload:c.payload,list_size:t.config.list_size,decoder:t.config.decoder,code_hash:c.code_hash,points:[]});groups.get(id).points.push({...p,seed:t.config.seed,task_id:t.id,task_status:t.status,ci_known:true});}
    return [...groups.values()].map((s,i)=>({...s,color:palette[i%palette.length],points:s.points.sort((a,b)=>a.EbN0_dB-b.EbN0_dB)}));
}
function chartSeries(){
    const axis=app.plot.xaxis,es=['es','es_qpsk'].includes(axis),sample=axis==='sample';
    return rawChartSeries().map(c=>{
        const rate=Number(c.payload)/Number(c.N),known=Number.isFinite(rate)&&rate>0&&rate<=1;
        const ch=c.channel||{},count=ch.sampler==='iq_chain_v1'?ch.geometry?.samples:c.N/(ch.modulation==='qpsk'?2:1);
        const valid=known&&!noiseBypass(ch)&&ch.sampler!=='plugin_v1'&&Number.isFinite(count)&&count>0;
        const relative=known?10*Math.log10(rate*(axis==='es_qpsk'?2:1)):null;
        const offset=valid?10*Math.log10(c.payload/count):null;
        const why=es&&noiseBypass(ch)?' (Es/N₀ — N/A)':es&&!known?tr('（缺少 N/payload，无法换算 Es）'):sample&&!valid?' (I/Q SNR — N/A)':'';
        return {...c,label:c.label+why,points:why?[]:c.points.map(p=>({...p,actual_EbN0_dB:p.EbN0_dB,
            EsN0_dB:known&&!noiseBypass(ch)?p.EbN0_dB+relative:null,sample_snr_db:valid?p.EbN0_dB+offset:null,
            EbN0_dB:p.EbN0_dB+(sample?offset:es?relative:0)}))};
    });
}
function chartBounds(curves=series()) {
    let xmin=Infinity,xmax=-Infinity,smallest=1e-5;
    for(const curve of curves) {
        if(app.plot.hidden.includes(curve.id)) continue;
        for(const p of curve.points) {
            if(!pointCanPlot(p)) continue;
            xmin=Math.min(xmin,p.EbN0_dB);
            xmax=Math.max(xmax,p.EbN0_dB);
            const y=pointPlotY(p);
            if(y>0&&y<smallest) smallest=y;
            for(const value of p.confidence_sequence) if(value>0&&value<smallest) smallest=value;
        }
    }
    if(!Number.isFinite(xmin)) {xmin=0; xmax=1;}
    if(xmax===xmin) {xmin-=.25; xmax+=.25;}
    const autoMin=app.plot.yscale==='linear'?0:Math.max(1e-16,10**Math.floor(Math.log10(smallest)));
    return {xmin:app.plot.xmin??xmin,xmax:app.plot.xmax??xmax,ymin:app.plot.ymin??autoMin,ymax:app.plot.ymax??1};
}
// Keep the allowed Y domain separate from the currently zoomed viewport.
function boundedZoomY(g,factor,fy){const limits=app.plot.zoomYLimits||{ymin:0,ymax:1},min=g.log?(limits.ymin>0?limits.ymin:1e-16):limits.ymin,max=limits.ymax,lo=g.log?Math.log10(min):min,hi=g.log?Math.log10(max):max,span=Math.min(hi-lo,Math.max((g.hi-g.lo)*factor,Number.EPSILON*Math.max(1,Math.abs(lo),Math.abs(hi))*8)),center=g.hi-(g.hi-g.lo)*fy;let low=center-span*(1-fy);low=Math.max(lo,Math.min(hi-span,low));const high=Math.min(hi,low+span);return {ymin:Math.max(min,g.log?10**low:low),ymax:Math.min(max,g.log?10**high:high)};}
function renderScientificChart(){if(!app.detail&&app.view!=='plots'){hidePlotPoint();return;}const curves=series(),canvas=$('fer-chart'),width=Math.max(200,canvas.clientWidth),
        height=canvas.closest('dialog[open]')?480:340,dpr=devicePixelRatio||1,b=bounds(curves),log=app.plot.yscale!=='linear',pad={left:68,right:24,top:24,bottom:48},w=width-pad.left-pad.right,h=height-pad.top-pad.bottom;
    if(canvas.width!==Math.round(width*dpr))canvas.width=Math.round(width*dpr);
    if(canvas.height!==Math.round(height*dpr))canvas.height=Math.round(height*dpr);
    canvas.style.height=height+'px';
    const ctx=canvas.getContext('2d');
    ctx.setTransform(dpr,0,0,dpr,0,0);
    const ty=v=>log?Math.log10(v>0?v:b.ymin):v,lo=ty(b.ymin),hi=ty(b.ymax),x=s=>pad.left+(s-b.xmin)/(b.xmax-b.xmin)*w,y=v=>pad.top+(hi-ty(v))/(hi-lo)*h;
    app.geometry={...b,pad,w,h,width,height,log,lo,hi};app.chartPoints=[];ctx.clearRect(0,0,width,height);ctx.font='12px system-ui';ctx.fillStyle='#758493';ctx.lineWidth=1;
    const yvals=log?Array.from({length:Math.min(40,Math.ceil(hi)-Math.floor(lo)+1)},(_,i)=>10**(Math.floor(lo)+i)):Array.from({length:6},(_,i)=>b.ymin+(b.ymax-b.ymin)*i/5);app.chartYTicks=yvals.filter(v=>v>=b.ymin&&v<=b.ymax);
    for(const v of app.chartYTicks){const py=y(v);ctx.strokeStyle='#e9eef2';ctx.beginPath();ctx.moveTo(pad.left,py);ctx.lineTo(width-pad.right,py);ctx.stroke();ctx.textAlign='right';ctx.fillText(log?'1e'+Math.round(Math.log10(v)):v.toPrecision(2),pad.left-10,py+4);}
    const step=app.plot.xstep||(b.xmax-b.xmin)/Math.max(2,Math.min(7,Math.floor(w/65))),first=Math.ceil(b.xmin/step)*step;app.chartXTicks=[];ctx.textAlign='center';for(let v=first,i=0;v<=b.xmax+step*1e-6&&i<100;v+=step,i++){if(v<=b.xmax){app.chartXTicks.push(v);ctx.fillText(v.toFixed(2),x(v),height-pad.bottom+22);}}
    ctx.fillText(axisLabel(app.plot.xaxis)+' (dB)',pad.left+w/2,height-7);ctx.save();ctx.translate(17,pad.top+h/2);ctx.rotate(-Math.PI/2);ctx.fillText(app.metric==='ber'?'BER':'FER',0,0);ctx.restore();ctx.save();ctx.beginPath();ctx.rect(pad.left,pad.top,w,h);ctx.clip();
    for(const s of curves){if(app.plot.hidden.includes(s.id))continue;const ps=s.points.filter(pointCanPlot);ctx.strokeStyle=s.color;ctx.fillStyle=s.color;ctx.lineWidth=1.8;ctx.beginPath();ps.forEach((p,i)=>{const px=x(p.EbN0_dB),py=y(pointPlotY(p));i?ctx.lineTo(px,py):ctx.moveTo(px,py);});ctx.stroke();for(const p of ps){const px=x(p.EbN0_dB),py=y(pointPlotY(p));if(p.ci_known!==false){ctx.globalAlpha=.5;ctx.beginPath();ctx.moveTo(px,y(p.confidence_sequence[1]));ctx.lineTo(px,y(p.confidence_sequence[0]));ctx.stroke();ctx.globalAlpha=1;}ctx.beginPath();ctx.arc(px,py,3.5,0,2*Math.PI);ctx.fill();if(app.metric!=='ber'&&p.errors===0&&p.frames>0){ctx.beginPath();ctx.moveTo(px,py);ctx.lineTo(px,py+10);ctx.lineTo(px-3,py+6);ctx.stroke();}
        if(px>=pad.left&&px<=pad.left+w&&py>=pad.top&&py<=pad.top+h)app.chartPoints.push({x:px,y:py,curve:s,point:p});}}
    ctx.restore();
    const legend=$('chart-legend');
    const signature=JSON.stringify(curves.map(s=>[s.id,s.label,s.color]));
    if(legend.dataset.signature!==signature) {
        legend.dataset.signature=signature;
        legend.innerHTML=curves.map(s=>`<label class="legend-item"><input type="checkbox" data-curve="${esc(s.id)}"><span class="legend-dot" data-swatch="${esc(s.color)}"></span>${esc(s.label)}</label>`).join('');
        for(const dot of legend.querySelectorAll('[data-swatch]')) dot.style.background=dot.dataset.swatch;
    }
    for(const input of legend.querySelectorAll('input')) input.checked=!app.plot.hidden.includes(input.dataset.curve);
    updatePlotExportButtons(curves);
    refreshPlotPoint();
}
function pointCanPlot(p){return p.FER!=null&&(p.frames===null||p.frames>0)&&Number.isFinite(pointPlotY(p))&&(app.plot.yscale==='linear'||pointPlotY(p)>0);}
function pointPlotY(p){return p.errors===0&&p.frames>0?p.confidence_sequence[1]:p.FER;}
function nearestPlotPoints(points,x,y,radius=11){const hits=[],limit=radius*radius;for(const p of points){const distance=(p.x-x)**2+(p.y-y)**2;if(distance<=limit)hits.push({...p,distance});}return hits.sort((a,b)=>a.distance-b.distance);}
function hidePlotPoint(){if($('chart-point-info'))$('chart-point-info').hidden=true;}
function plotPointDetails(hit,compact=false){const s=hit.curve,p=hit.point,ci=p.ci_known!==false?p.confidence_sequence.map(sci).join(' ～ '):tr('未提供'),zero=p.errors===0&&p.frames>0;
    const fields=[[axisLabel(app.plot.xaxis),p.EbN0_dB+' dB'],['FER',sci(p.FER)],[tr('错误 / 帧数'),(p.errors===null?tr('未知'):fmt(p.errors))+' / '+(p.frames===null?tr('未知'):fmt(p.frames))],[tr('置信区间'),ci]];
    if(s.channel?.waveform&&p.sample_snr_db!=null&&app.plot.xaxis!=='sample')fields.push(['I/Q SNR',p.sample_snr_db.toFixed(4)+' dB']);
    if(p.EsN0_dB!=null&&(!s.channel?.waveform||app.plot.xaxis&&app.plot.xaxis!=='eb'))fields.push([app.plot.xaxis!=='eb'&&app.plot.xaxis?tr('原始 Eb/N₀'):tr('对应 Es/N₀ (BPSK)'),(app.plot.xaxis!=='eb'&&app.plot.xaxis?p.actual_EbN0_dB:p.EsN0_dB).toFixed(4)+' dB']);
    if(zero)fields.push([tr('绘制值'),sci(pointPlotY(p))+tr('（零错误点的置信上界）')]);
    if(p.independent_episodes!=null)fields.push([tr('置信统计'),p.independent_episodes+tr(' 个完整独立片段 / ')+p.confidence_frames+tr(' 帧')]);
    if(!compact&&s.sequence_name)fields.push([tr('序列'),s.sequence_name]);
    if(!compact&&s.N)fields.push([tr('码参数'),'N='+s.N+' · K='+(s.K??tr('未知'))+' · payload='+(s.payload??tr('未知'))]);
    if(!compact&&s.channel_label)fields.push([tr('信道'),s.channel_label]);if(!compact&&s.list_size)fields.push([tr('列表大小'),s.list_size]);if(!compact&&s.decoder)fields.push([tr('译码器'),s.decoder]);
    if(!compact&&p.seed)fields.push(['seed',p.seed]);if(!compact&&p.task_id)fields.push([tr('任务'),p.task_id]);if(!compact&&p.status)fields.push([tr('状态'),tr(names[p.status])||p.status]);
    return '<section><strong>'+esc(s.label)+'</strong><dl>'+fields.map(([k,v])=>'<dt>'+esc(k)+'</dt><dd>'+esc(v)+'</dd>').join('')+'</dl></section>';
}
function showPlotPoints(hits,clientX,clientY){const box=$('chart-point-info');if(!hits.length){hidePlotPoint();return;}const html=hits.slice(0,3).map((hit,i)=>plotPointDetails(hit,i>0)).join('')+(hits.length>3?'<p>'+bi('另有 '+(hits.length-3)+' 个重叠点，可隐藏部分曲线分别查看。','More overlapping points ('+(hits.length-3)+'). Hide curves to inspect them.')+'</p>':'');if(box.innerHTML!==html)box.innerHTML=html;box.hidden=false;
    const maxWidth=Math.max(180,Math.min(440,window.innerWidth-24));box.style.maxWidth=maxWidth+'px';
    let left=clientX+15,top=clientY+15;if(left+box.offsetWidth>window.innerWidth-12)left=clientX-box.offsetWidth-15;
    if(top+box.offsetHeight>window.innerHeight-12)top=window.innerHeight-box.offsetHeight-12;
    box.style.left=Math.max(12,left)+'px';box.style.top=Math.max(12,top)+'px';
}
function hoverPlotPoint(clientX,clientY){const canvas=$('fer-chart'),r=canvas.getBoundingClientRect(),g=app.geometry;if(!g||app.drag||!r.width||!r.height){hidePlotPoint();return;}
    const x=(clientX-r.left)*g.width/r.width,y=(clientY-r.top)*g.height/r.height;
    if(x<g.pad.left||x>g.pad.left+g.w||y<g.pad.top||y>g.pad.top+g.h){hidePlotPoint();return;}
    showPlotPoints(nearestPlotPoints(app.chartPoints||[],x,y),clientX,clientY);
}
function refreshPlotPoint(){if(app.hoverPointPosition&&!app.drag)hoverPlotPoint(...app.hoverPointPosition);else if(app.keyboardPoint!=null&&document.activeElement===$('fer-chart'))keyboardPlotPoint(0);else hidePlotPoint();}
function keyboardPlotPoint(step){const ps=app.chartPoints||[];if(!ps.length)return;app.keyboardPoint=Math.max(0,Math.min(ps.length-1,(app.keyboardPoint??-1)+step));const p=ps[app.keyboardPoint],r=$('fer-chart').getBoundingClientRect(),g=app.geometry;showPlotPoints(nearestPlotPoints(ps,p.x,p.y),r.left+p.x*r.width/g.width,r.top+p.y*r.height/g.height);}
function currentPlotSnapshot(){const data=series(),curves=data.filter(c=>!app.plot.hidden.includes(c.id)).map(c=>({...c,points:c.points.filter(pointCanPlot).map(p=>({snr:p.EbN0_dB,ebn0:p.actual_EbN0_dB,esn0:p.EsN0_dB,fer:p.FER,ci:p.confidence_sequence,frames:p.frames,errors:p.errors,ci_known:p.ci_known!==false,confidence_basis:p.confidence_basis,independent_episodes:p.independent_episodes,confidence_frames:p.confidence_frames,incomplete_episode_frames:p.incomplete_episode_frames,seed:p.seed||'',task_id:p.task_id||'',status:p.status||'',ber:p.BER??p.ber,bit_errors:p.bit_errors,bit_total:p.bit_total,ber_frames:p.ber_frames,ber_complete:p.ber_complete}))})).filter(c=>c.points.length);
    return {title:app.view==='plots'?($('plot-name').value.trim()||tr('FER 曲线比较')):(app.detail?.name||tr('FER 曲线')),axes:{...bounds(data),yscale:app.plot.yscale||'log',xaxis:app.plot.xaxis||'eb',xticks:app.chartXTicks||[],yticks:app.chartYTicks||[]},curves};
}
function updatePlotExportButtons(curves=series()) {
    const available=curves.some(c=>!app.plot.hidden.includes(c.id)&&c.points.some(pointCanPlot));
    const busy=app.metric==='ber'?app.berExportBusy:app.plotExportBusy;
    for(const id of ['chart-python','chart-matlab']) $(id).disabled=busy||!available;
    $('plot-png').disabled=!available;
}
async function downloadPlotCode(language){if(app.plotExportBusy)return;const snapshot=currentPlotSnapshot();if(!snapshot.curves.length){toast(tr('请先显示至少一条有数据的曲线。'));return;}const data_mode=$('chart-code-data').value;app.plotExportBusy=true;updatePlotExportButtons();try{const response=await fetch('/api/plots/export-code',{method:'POST',headers:{'Content-Type':'application/json','X-CSRF-Token':app.csrf},body:JSON.stringify({language,data_mode,snapshot})});if(!response.ok)throw Error((await response.json()).error||tr('代码导出失败'));downloadBlob(await response.blob(),responseFilename(response,'polar_plot.'+(data_mode==='csv'?'zip':language==='python'?'py':'m')));toast(data_mode==='csv'?tr('已生成代码与配套 CSV；完整解压后运行。'):tr('已生成包含数据的绘图代码。'));}catch(e){toast(e.message);}finally{app.plotExportBusy=false;updatePlotExportButtons();}}
function initPlotting(){const canvas=$('fer-chart');app.chartPoints=[];canvas.addEventListener('pointermove',e=>{app.hoverPointPosition=[e.clientX,e.clientY];if(app.hoverFrame)return;app.hoverFrame=requestAnimationFrame(()=>{app.hoverFrame=null;if(app.hoverPointPosition)hoverPlotPoint(...app.hoverPointPosition);});});canvas.addEventListener('pointerleave',()=>{app.hoverPointPosition=null;hidePlotPoint();});canvas.addEventListener('pointerdown',()=>{app.hoverPointPosition=null;app.keyboardPoint=null;hidePlotPoint();});canvas.addEventListener('keydown',e=>{if(e.key==='Escape'){app.keyboardPoint=null;app.hoverPointPosition=null;hidePlotPoint();return;}if(['ArrowRight','ArrowDown','ArrowLeft','ArrowUp'].includes(e.key)){e.preventDefault();app.hoverPointPosition=null;keyboardPlotPoint(['ArrowRight','ArrowDown'].includes(e.key)?1:-1);}});canvas.addEventListener('blur',()=>{app.keyboardPoint=null;hidePlotPoint();});$('chart-python').onclick=()=>downloadPlotCode('python');$('chart-matlab').onclick=()=>downloadPlotCode('matlab');}
