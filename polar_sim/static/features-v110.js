'use strict';
// Both charts reuse the verified renderer with isolated state and element lookup.
const metricStateKeys=['plot','geometry','chartPoints','chartXTicks','chartYTicks','drag','hoverPointPosition','hoverFrame','keyboardPoint'];
const chartElementIds=new Set(['chart-panel','fer-chart','plot-png','chart-controls','chart-legend','chart-error','chart-xaxis','chart-point-info','chart-zoom-in','chart-zoom-out','chart-reset','chart-enlarge','chart-python','chart-matlab','chart-code-data']);
const directElement=$;
app.metric='fer';
app.berState={plot:{hidden:[],yscale:'log',xaxis:'eb'},geometry:null,chartPoints:[]};
function withMetric(metric,fn){if(metric!=='ber')return fn();const old={metric:app.metric,$};for(const key of metricStateKeys){old[key]=app[key];app[key]=app.berState[key];}app.metric='ber';$=id=>directElement(chartElementIds.has(id)?'ber-'+id:id);try{return fn();}finally{for(const key of metricStateKeys){app.berState[key]=app[key];app[key]=old[key];}app.metric=old.metric;$=old.$;}}
const previousSeries=chartSeries;
chartSeries=function(){const curves=previousSeries();if(app.metric!=='ber')return curves;return curves.map(c=>({...c,points:c.points.filter(p=>p.BER!=null||p.ber!=null).map(p=>{const ber=p.BER??p.ber;return {...p,BER:ber,FER:ber,ber_complete:p.ber_complete??(p.ber_frames==null?null:p.ber_frames===p.frames),frames:p.ber_frames??p.frames,errors:p.bit_errors??null,confidence_sequence:[ber,ber],ci_known:false};})}));};
const oldPlotY=pointPlotY;
pointPlotY=function(p){return app.metric==='ber'&&app.plot.yscale!=='linear'&&p.FER===0?(app.plot.ymin||1e-16):app.metric==='ber'?p.FER:oldPlotY(p);};
const previousDetails=plotPointDetails;
plotPointDetails=function(hit,compact=false){if(app.metric!=='ber')return previousDetails(hit,compact);const p=hit.point;return '<section><strong>'+esc(hit.curve.label)+'</strong><dl>'+[[tr('横坐标'),axisLabel(app.plot.xaxis)+' '+p.EbN0_dB.toFixed(4)+' dB'],['BER',sci(p.BER)],[tr('位错误 / 统计比特'),(p.bit_errors==null?tr('未知'):fmt(p.bit_errors))+' / '+(p.bit_total==null?tr('未知'):fmt(p.bit_total))],[tr('BER 覆盖帧数'),((p.ber_frames??p.frames)==null?tr('未知'):fmt(p.ber_frames??p.frames))+(p.ber_complete===false?tr('（仅统计有 BER 的批次）'):'')],[tr('任务'),p.task_id||tr('导入点')],['seed',p.seed||tr('未知')],[tr('信道'),hit.curve.channel_label||channelDescription(hit.curve.channel)]].map(([k,v])=>'<dt>'+esc(k)+'</dt><dd>'+esc(v)+'</dd>').join('')+'</dl>'+(p.BER===0?bi('<p>对数轴的零 BER 点显示在正数下界，此位置不代表置信上界。</p>','<p>Zero BER appears at the positive log-axis limit. No upper bound is implied.</p>'):'')+'</section>';};
const originalDrawChart=drawChart,originalChartWorkspace=chartWorkspace;
drawChart=function(){if(app.view!=='plots'&&(app.view!=='sequence'||!monitor.charts))return;if(app.metric==='ber')return originalDrawChart();if(!directElement('chart-panel')?.hidden)originalDrawChart();if(directElement('ber-chart-panel')&&!directElement('ber-chart-panel').hidden)withMetric('ber',originalDrawChart);};
const originalSyncControls=syncPlotControls;
syncPlotControls=function(){originalSyncControls();if(app.metric!=='ber'&&directElement('ber-chart-controls'))withMetric('ber',originalSyncControls);};
function loadBerState(){const key=app.view==='plots'?'compare':app.selected;if(app.berScope===key)return;app.berScope=key;try{app.berState={plot:JSON.parse(localStorage.getItem(accountKey('polar-ber-'+key)))||{hidden:[],yscale:'log',xaxis:'eb'},chartPoints:[],geometry:null};}catch{app.berState={plot:{hidden:[],yscale:'log',xaxis:'eb'},chartPoints:[]};}withMetric('ber',originalSyncControls);}
function mountCharts(){const host=directElement(app.view==='plots'?'comparison-chart-host':'chart-host');if(!host)return;let grid=host.querySelector('.dual-chart-grid');if(!grid){grid=document.createElement('div');grid.className='dual-chart-grid';host.append(grid);}if(!directElement('chart-dialog').open){grid.append(directElement('chart-panel'),directElement('ber-chart-panel'));}let controls=host.querySelector('.dual-chart-options');if(!controls){controls=document.createElement('div');controls.className='dual-chart-options panel form-pad';controls.innerHTML='<label class="check"><input type="checkbox" data-metric-visible="fer" checked>显示 FER 图</label><label class="check"><input type="checkbox" data-metric-visible="ber" checked>显示 BER 图</label><label>FER 显示宽度（BER 使用剩余宽度）<input type="range" min="25" max="75" value="50" data-chart-width></label>';host.prepend(controls);controls.oninput=event=>{
        if(event?.target.matches('[data-metric-visible]')&&!controls.querySelector('[data-metric-visible]:checked')) {
            const other=[...controls.querySelectorAll('[data-metric-visible]')].find(e=>e!==event.target);
            other.checked=true;
        }
        for(const e of controls.querySelectorAll('[data-metric-visible]'))directElement(e.dataset.metricVisible==='fer'?'chart-panel':'ber-chart-panel').hidden=!e.checked;const both=[...controls.querySelectorAll('[data-metric-visible]')].every(e=>e.checked),width=Number(controls.querySelector('[data-chart-width]').value);grid.style.gridTemplateColumns=both?`minmax(0,${width}fr) minmax(0,${100-width}fr)`:'minmax(0,1fr)';
        if(event) drawChart();
    };}
    controls.oninput();
    loadBerState();
    updateChartLabels();
}
function updateChartLabels(){
    for(const controls of document.querySelectorAll('.dual-chart-options')){
        const labels=controls.querySelectorAll('label');
        labels[0].lastChild.textContent=tr('显示 FER 图');
        labels[1].lastChild.textContent=tr('显示 BER 图');
        labels[2].firstChild.textContent=tr('FER 显示宽度（BER 使用剩余宽度）');
    }
    directElement('chart-panel').querySelector('h2').textContent=app.view==='plots'?tr('跨序列 FER 曲线'):tr('本序列 FER 曲线');directElement('ber-chart-panel').querySelector('h2').textContent=app.view==='plots'?tr('跨序列 BER 曲线'):tr('本序列 BER 曲线');}
chartWorkspace=function(kind){originalChartWorkspace(kind);mountCharts();drawChart();};
function installBerChart(){const source=directElement('chart-panel'),panel=source.cloneNode(true);panel.id='ber-chart-panel';panel.dataset.metric='ber';for(const e of panel.querySelectorAll('[id]'))e.id='ber-'+e.id;for(const e of panel.querySelectorAll('label[for]'))e.htmlFor='ber-'+e.htmlFor;panel.querySelector('h2').textContent=tr('BER 曲线');const canvas=panel.querySelector('canvas');canvas.setAttribute('aria-label','BER 曲线，滚轮缩放，拖选区域放大');source.parentElement.append(panel);directElement('ber-plot-png').onclick=()=>withMetric('ber',exportChartImage);
 for(const id of ['chart-controls','chart-legend']){const original=directElement(id);for(const prop of ['onsubmit','onchange'])if(original[prop])directElement('ber-'+id)[prop]=event=>withMetric('ber',()=>original[prop](event));}
 for(const id of ['chart-zoom-in','chart-zoom-out','chart-reset','chart-enlarge'])directElement('ber-'+id).onclick=()=>withMetric('ber',()=>directElement(id).onclick());
 for(const language of ['python','matlab'])directElement('ber-chart-'+language).onclick=()=>{const snapshot=withMetric('ber',currentPlotSnapshot);if(app.berExportBusy)return;app.berExportBusy=true;withMetric('ber',()=>{directElement('ber-chart-python').disabled=true;directElement('ber-chart-matlab').disabled=true;});downloadMetricCode(language,snapshot,'ber').catch(error=>toast(error.message)).finally(()=>{app.berExportBusy=false;withMetric('ber',updatePlotExportButtons);});};
 canvas.addEventListener('wheel',event=>withMetric('ber',()=>{event.preventDefault();const g=app.geometry,r=canvas.getBoundingClientRect();if(g)zoom(event.deltaY>0?1.2:1/1.2,Math.max(0,Math.min(1,((event.clientX-r.left)*g.width/r.width-g.pad.left)/g.w)),Math.max(0,Math.min(1,((event.clientY-r.top)*g.height/r.height-g.pad.top)/g.h)));}),{passive:false});
 canvas.onpointerdown=event=>withMetric('ber',()=>directElement('fer-chart').onpointerdown(event));canvas.onpointerup=event=>withMetric('ber',()=>directElement('fer-chart').onpointerup(event));canvas.onpointercancel=()=>withMetric('ber',()=>{app.drag=null;});canvas.onpointermove=event=>withMetric('ber',()=>{app.hoverPointPosition=[event.clientX,event.clientY];hoverPlotPoint(event.clientX,event.clientY);});canvas.onpointerleave=()=>withMetric('ber',()=>{app.hoverPointPosition=null;hidePlotPoint();});canvas.onblur=()=>withMetric('ber',()=>{app.keyboardPoint=null;hidePlotPoint();});
 canvas.onkeydown=event=>withMetric('ber',()=>{app.hoverPointPosition=null;if(event.key==='Escape'){app.keyboardPoint=null;hidePlotPoint();}else if(['ArrowRight','ArrowDown','ArrowLeft','ArrowUp'].includes(event.key)){event.preventDefault();keyboardPlotPoint(['ArrowRight','ArrowDown'].includes(event.key)?1:-1);}});
 directElement('ber-chart-xaxis').onchange=()=>withMetric('ber',()=>directElement('chart-xaxis').onchange());
 directElement('chart-dialog').onclose=()=>{mountCharts();drawChart();};
 panel.querySelector('.chart-hint').textContent='BER 按净信息位统计；未知历史数据不绘制。零 BER 在对数轴正数下界显示。各图独立设置坐标、图例和缩放边界。';
}
async function downloadMetricCode(language,snapshot,metric){if(!snapshot.curves.length){toast(tr('没有可导出的 ')+metric.toUpperCase()+tr(' 数据'));return;}snapshot.metric=metric;snapshot.title=snapshot.title.replace('FER',metric.toUpperCase());if(metric==='ber')for(const c of snapshot.curves)for(const p of c.points){p.ber=p.fer;p.bit_errors=p.bit_errors??p.errors;p.bit_total=p.bit_total??(Number.isInteger(c.payload)&&Number.isInteger(p.frames)?c.payload*p.frames:null);p.errors=null;p.ci_known=false;}
 const mode=directElement((metric==='ber'?'ber-':'')+'chart-code-data').value;const response=await fetch('/api/plots/export-code',{method:'POST',credentials:'same-origin',headers:{'Content-Type':'application/json','X-CSRF-Token':app.csrf},body:JSON.stringify({language,data_mode:mode,snapshot})});if(!response.ok){const error=await response.json();toast(error.error||tr('导出失败'));return;}downloadBlob(await response.blob(),'polarsim_'+metric+'_'+language+'.'+(mode==='csv'?'zip':language==='python'?'py':'m'));}
directElement('matrix-file').onchange=async()=>{
    const file=directElement('matrix-file').files[0];
    if(file) directElement('matrix-text').value=await file.text();
};
directElement('matrix-apply').onclick=async()=>{
    const button=directElement('matrix-apply');
    if(button.disabled||app.editorBusy)return;
    const revision=app.editorRevision;
    button.disabled=true;
    try{
        const code=await api('/api/codes/from-matrix',{matrix:$('matrix-text').value,
            name:$('code-name').value||bi('矩阵构造码','Matrix code'),systematic:$('edit-systematic').checked,
            bit_reversal:$('edit-bit-reversal').checked});
        if(revision!==app.editorRevision)return;
        fillEditor(code);
        app.unsavedDraft=true;
        editorNote(()=>bi('矩阵已转换为等价因果构造，请检查系统位后保存。','Matrix converted to causal constraints. Check systematic positions before saving.'));
    }catch(error){editorNote(error.serverMessage||error.message,true);}finally{button.disabled=false;}
};

function installUpdatePanel(){const panel=document.createElement('div');panel.className='panel';panel.innerHTML='<div class="panel-heading"><h2>版本与更新</h2><span class="pill info">—</span></div><div class="form-pad"><p id="version-status">正在读取版本</p><label>完整便携 ZIP 更新包<input id="update-file" type="file" accept=".zip"></label><button id="update-check">上传并检查版本</button><button id="update-apply" class="primary" disabled>安全退出并更新</button><p id="update-status" role="status" class="muted small">仅接受较新的完整版本；更新会保留 data 和连接设置。</p></div>';directElement('backups').append(panel);directElement('update-check').onclick=async()=>{const file=directElement('update-file').files[0],button=directElement('update-check');if(!file){toast(tr('请选择完整 ZIP 更新包'));return;}button.disabled=true;directElement('update-status').textContent=tr('上传并核验版本、文件路径和 SHA-256…');try{const response=await fetch('/api/updates/upload',{method:'POST',headers:{'Content-Type':'application/zip','X-CSRF-Token':app.csrf},body:file});const value=await response.json();if(!response.ok)throw Error(value.error||tr('检查失败'));app.updateToken=value.token;directElement('update-status').textContent=tr('版本 ')+value.current_version+' → '+value.version+'；'+value.files+tr(' 个文件校验通过。确认后将等待在途批次保存再更新。');directElement('update-apply').disabled=false;}catch(error){directElement('update-status').textContent=error.message;directElement('update-apply').disabled=true;}finally{button.disabled=false;}};directElement('update-apply').onclick=async()=>{const button=directElement('update-apply');button.disabled=true;try{await api('/api/updates/apply',{token:app.updateToken});app.safeExit=true;directElement('update-status').textContent=tr('更新已启动，将保存当前批次并重启服务；完成后刷新页面。');}catch(error){directElement('update-status').textContent=error.message;button.disabled=false;}};}
installBerChart();installUpdatePanel();contextFields();function displayVersion(){
    if(app.version)directElement('version-status').textContent=tr('当前版本 ')+app.version+tr(' · 数据格式兼容 v1');
}
document.addEventListener('polar-language',displayVersion);
api('/api/health').then(value=>{app.version=value.version;displayVersion();directElement('version-status').closest('.panel').querySelector('.pill').textContent='v'+value.version;}).catch(()=>{});
directElement('chart-panel').dataset.metric='fer';
