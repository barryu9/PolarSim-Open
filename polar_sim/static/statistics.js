'use strict';

function metricLabel(field){
    return bi(field.label,field.label_en)||field.key;
}
function formatMetric(value){
    if(value==null)return '—';
    if(typeof value==='boolean')return value?bi('是','Yes'):bi('否','No');
    if(!Number.isFinite(value))return '—';
    if(value===0)return '0';
    if(Number.isSafeInteger(value))return fmt(value);
    return Math.abs(value)<.001||Math.abs(value)>1e6?value.toExponential(4):String(Number(value.toPrecision(6)));
}
function outputDocumentation(p){
    const fields=(p.outputs||[]).map(f=>`<div><strong>${esc(metricLabel(f))}</strong><code>${esc(p.kind+'.'+f.key)}</code>
        <small>${esc([f.type||'number',f.reduce||(p.kind==='design'?'value':'mean'),f.unit,fieldHelp(f)].filter(Boolean).join(' · '))}</small></div>`);
    const perf=p.compatibility?.performance;
    let html=fields.length?`<h3>${bi('自定义输出','Custom outputs')}</h3><div class="program-doc-rows">${fields.join('')}</div>`:'';
    if(perf)html+=`<div class="gate-result"><strong>${bi('批处理验收','Batch benchmark')} · ${esc(perf.reference)}</strong>
        <small>N=${perf.N} · ${bi('批量 ','Batch ')}${perf.batch_size} · ${bi('实测 ','Measured ')}${fmt(Math.round(perf.measured_per_second))} ${esc(perf.unit)}</small>
        <small>${bi('参考 ','Reference ')}${fmt(Math.round(perf.reference_per_second))} · ${bi('最低 ','Minimum ')}${fmt(Math.ceil(perf.required_per_second))} · ${(perf.relative*100).toFixed(1)}%</small></div>`;
    else if(p.compatibility)html+=`<p class="small muted">${bi('历史版本未记录速度。','Historical version without a throughput record.')}</p>`;
    return html;
}

async function drawRole(host,body){
    host.textContent=bi('正在准备预览…','Preparing preview…');
    try{
        const value=await api('/api/programs/preview',body);
        if(!host.isConnected)return;
        host.replaceChildren();
        if(value.visualization)await renderDiagram(host,{N:value.N},value.visualization);
        else host.textContent=bi('该版本没有附加可视化。','This version does not include a diagram.');
    }catch(e){host.textContent=e.message;}
}

function syncStatistics(){
    const timing=$('measure-time').checked;
    $('time-options').hidden=!timing;
    for(const input of $('time-options').querySelectorAll('input'))input.disabled=!timing;
    const fields=new Set(['FER','BER']);
    const decoder=programFor('decoder',$('decoder-choice').value);
    if(decoder?.id==='scl_fast')fields.add(bi('SCL 详细诊断','SCL diagnostics'));
    for(const p of [decoder,programFor('channel',channelInput('channel_model').value)]){
        if(p)for(const item of p.outputs||[])fields.add(metricLabel(item));
    }
    for(const c of app.codes||[]){
        if(!app.batchCodes.has(c.code_hash))continue;
        for(const f of Object.values(c.metadata?.design_outputs?.fields||{}))fields.add(metricLabel(f));
    }
    if(timing)fields.add(bi('耗时与吞吐量','Time & throughput'));
    htmlIfChanged($('batch-fields'),Array.from(fields,v=>`<span>${esc(v)}</span>`).join(''));
}

const beforeStats=prepareBatch;
prepareBatch=function(identity,clone){
    beforeStats(identity,clone);
    const timing=clone?.config?.timing;
    $('measure-time').checked=!!timing;
    $('measure-warmup').value=timing?.warmup??1;
    $('measure-repeats').value=timing?.repeats??1;
    $('batch-statistics').open=!!timing;
    syncStatistics();
};
const requestWithoutTiming=baseBatchRequest;
baseBatchRequest=function(){
    const body=requestWithoutTiming();
    if($('measure-time').checked)body.config.timing={warmup:$('measure-warmup').valueAsNumber,repeats:$('measure-repeats').valueAsNumber};
    return body;
};
$('batch-statistics').addEventListener('toggle',syncStatistics);
$('batch-form').addEventListener('change',()=>queueMicrotask(syncStatistics));
document.addEventListener('polar-language',()=>{if($('batch-dialog').open)syncStatistics();});

function originName(k){
    return {waveform:bi('波形收发','Waveform'),manager:bi('管理器','Manager'),design:bi('码设计','Design'),decoder:bi('译码器','Decoder'),channel:bi('信道','Channel')}[k]||k;
}
function renderStatistics(data){
    const q=$('stats-search').value,group=$('stats-origin').value;
    const point=data.points[0];
    const rows=data.fields.filter(f=>(!group||f.source===group)&&matchesWords(q,f.key,f.label,f.label_en,f.unit,originName(f.source)));
    $('stats-count').textContent=fmt(point.frames)+bi(' 已提交帧',' committed frames')+' · '+fmt(rows.length)+bi(' 项',' metrics');
    const html=rows.map(f=>{
        const m=point.metrics[f.key];
        const coverage=m.frames==null?bi('设计值','Design'):m.value==null?bi('无可用数据','Unavailable'):
            m.complete?fmt(m.frames):fmt(m.frames)+' / '+fmt(point.frames);
        return `<div class="stat-row"><div>${esc(metricLabel(f))}<small>${esc(originName(f.source))} · ${esc(f.key)}</small></div>
            <div><strong data-tip="${esc(String(m.value??'—'))}">${formatMetric(m.value)}</strong> ${esc(f.unit)}<small class="${m.complete?'':'part'}">
            ${esc(f.reduce)} · ${esc(coverage)}</small></div></div>`;
    }).join('');
    htmlIfChanged($('stat-table'),html||`<p class="empty">${bi('没有匹配项','No results')}</p>`);
}
function statisticsDialog(id){
    const dialog=document.createElement('dialog');
    dialog.id='stats-dialog';dialog.setAttribute('aria-labelledby','stats-title');
    dialog.innerHTML=`<div class="dialog-heading"><h2 id="stats-title">${bi('输出统计','Statistics')}</h2>
        <button type="button" data-close="stats-dialog" aria-label="${bi('关闭','Close')}">×</button></div>
        <div class="dialog-body">
          <strong id="stats-label"></strong><div class="stats-summary"><span class="small muted" id="stats-count"></span>
            <a href="/api/tasks/${esc(id)}/statistics.csv" download>${bi('统计 CSV','Metrics CSV')}</a></div>
          <div class="stats-filter"><label>${bi('搜索指标','Find metric')}<input type="search" id="stats-search" placeholder="FER, SCL, µs…"></label>
          <label>${bi('来源','Origin')}<select id="stats-origin"><option value="">${bi('全部','All')}</option>
            ${['manager','design','channel','decoder','waveform'].map(k=>`<option value="${k}">${originName(k)}</option>`).join('')}</select></label></div>
          <details class="role-views"><summary>${bi('程序可视化','Program diagrams')}</summary>
            <div class="actions">${['design','channel','waveform','decoder'].map(k=>`<button data-role-view="${k}">${originName(k)}</button>`).join('')}</div>
            <div id="stat-diagram"></div></details>
          <p class="small muted">${bi('数值下方标出聚合方式与覆盖帧数。横线表示未测量或分母为零。','Each value lists reduction and covered frames. A dash means unavailable or zero denominator.')}</p>
          <div id="stat-table" aria-live="off"></div>
          <div id="stats-error" role="alert" class="error"></div></div>`;
    document.body.append(dialog);
    dialog.showModal();
    let data,busy=false;
    const update=async()=>{
        if(!dialog.open||busy||document.hidden)return;
        busy=true;
        try{
            data=await api('/api/tasks/'+encodeURIComponent(id)+'/statistics');
            if(!dialog.open)return;
            for(const b of dialog.querySelectorAll('[data-role-view]'))b.hidden=!data.programs.includes(b.dataset.roleView);
            $('stats-label').textContent=data.name+(data.bit_reference==='transmitted_bits'?bi(' · 按发送比特统计',' · Transmitted-bit reference'):'');
            renderStatistics(data);$('stats-error').textContent='';
        }catch(e){if(dialog.open)$('stats-error').textContent=e.message;}
        finally{busy=false;}
    };
    $('stats-search').oninput=$('stats-origin').onchange=()=>{if(data)renderStatistics(data);};
    dialog.onclick=e=>{
        const key=e.target.closest('[data-role-view]')?.dataset.roleView;
        if(!key)return;
        const host=document.createElement('div');
        $('stat-diagram').replaceChildren(host);
        drawRole(host,{kind:key,task_id:id});
    };
    update();
    const timer=setInterval(update,2200);
    dialog.onclose=()=>{clearInterval(timer);dialog.remove();};
}
document.addEventListener('click',e=>{
    const id=e.target.closest('[data-statistics]')?.dataset.statistics;
    if(id)statisticsDialog(id);
});
