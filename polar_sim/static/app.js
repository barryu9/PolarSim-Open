'use strict';
function localDateTime(value){if(!value)return '';const d=new Date(value);if(!Number.isFinite(d.getTime()))return '';return new Date(d.getTime()-d.getTimezoneOffset()*60000).toISOString().slice(0,19);}
let $=id=>document.getElementById(id),esc=x=>String(x??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const fmt=x=>Number(x??0).toLocaleString(uiLocale),sci=x=>x===0?'0':Number(x).toExponential(3),speed=x=>x==null?tr('采样中'):Number(x).toLocaleString(uiLocale,{maximumFractionDigits:1}),duration=x=>x==null?tr('等待估计'):x<60?Math.ceil(x)+tr(' 秒'):x<3600?(x/60).toFixed(1)+tr(' 分钟'):x<86400?(x/3600).toFixed(1)+tr(' 小时'):(x/86400).toFixed(1)+tr(' 天'),bytes=x=>(x/1024**3).toFixed(1)+' GB';
const names={empty:'空序列',queued:'排队',running:'运行中',pausing:'正在暂停',paused:'已暂停',completed:'已完成',failed:'失败',initial_done:'等待序列扩展',converged:'已收敛',fixed_complete:'固定帧数完成',frame_cap_unconverged:'到上限 · 未收敛'},familyNames={polar:'Polar',pac:'PAC',polar_subcode:'Polar subcode',ldpc:'LDPC',binary_linear:'Binary linear'},palette=['#078375','#3869b8','#b361a6','#d48a40','#7c68bd','#4c96aa','#ce6675','#6b934d'];
const pill=s=>`<span class="pill ${esc(s)}">${esc(tr(names[s]||s))}</span>`;
const app={csrf:null,codes:[],sequences:[],system:null,selected:null,detail:null,view:'dashboard',polling:false,initialized:false,plot:{hidden:[],yscale:'log'},geometry:null,epoch:0,busy:new Set(),selectedTasks:new Set(),comparison:[],imported:[],curveSelection:new Set(),savedPlots:[]};
function toast(message){$('toast').textContent=message;$('toast').hidden=false;clearTimeout(app.toastTimer);app.toastTimer=setTimeout(()=>$('toast').hidden=true,4500);}
async function api(path,body) {
    const read=body===undefined;
    const response=await fetch(path,read?{method:'GET'}:{
        method:'POST',headers:{'Content-Type':'application/json','X-CSRF-Token':app.csrf||''},body:JSON.stringify(body)
    });
    let data;
    try {data=await response.json();}
    catch {throw Error(tr('服务器返回了无法解析的数据'));}
    if(!response.ok) {
        if(response.status===401) showLogin();
        const message=data.error||data.detail||'操作失败';
        const error=Error(serverText(message));
        error.serverMessage=message;
        throw error;
    }
    if(!read&&!/^\/api\/templates\/(?:check|from-sequence|[^/]+\/preview)$/.test(path)&&!['/api/codes/normalize','/api/codes/generate','/api/codes/from-matrix','/api/programs/visual','/api/programs/uninstall/preview','/api/comparisons/preview','/api/statistics/curves','/api/experiments/preview','/api/signals/trace'].includes(path)) app.epoch++;
    return data;
}
function setPageTitle(name) {
    const titles={dashboard:[tr('运行概览'),tr('查看仿真进度、吞吐量与计算资源。')],
        sequences:[tr('仿真序列'),tr('选择序列以管理任务、查看曲线或导出结果。')],
        sequence:[app.detail?.name||tr('仿真序列'),tr('独立曲线、任务、预算和导出。')],
        'sequence-logs':[app.logSequence?.name+tr(' · 日志'),tr('当前序列的分级运行记录，按需分页读取。')],
        codes:[tr('构造码库'),tr('搜索、筛选和管理已保存的码。')],
        templates:[tr('仿真模板'),bi('复用实验流程，每次只填写需要变化的参数。','Reuse a workflow and fill in just the inputs that change.')],
        programs:[tr('程序管理'),bi('管理码设计、波形收发、信道和译码器的版本与说明。','Manage code design, transceiver, channel and decoder programs.')],
        accounts:[tr('账号与权限'),bi('管理个人资料、用户组与调度权重。','Manage your profile, groups and scheduling weights.')],
        resources:[tr('计算资源'),tr('查看服务器负载，调整计算池和调度策略。')],
        generator:[tr('码生成器'),bi('选择设计程序，核对参数与码结构。','Choose a designer and inspect its parameters and code structure.')],
        editor:[tr('码编辑器'),tr('自由定义信息位、冻结表达式和 CRC。')],
        plots:[tr('绘图比较'),tr('跨序列选择曲线与坐标范围。')],
        backups:[tr('备份与恢复'),tr('管理序列备份、断点恢复、旧 chunks 和程序更新。')]};$('page-title').textContent=titles[name][0];$('page-description').textContent=titles[name][1];
    $('new-sequence').hidden=!['dashboard','sequences'].includes(name);
    $('page-description').hidden=name==='sequence';
    $('workspace-main').dataset.viewName=name;
}
function view(name,navigate=true){hidePlotPoint();app.hoverPointPosition=null;app.keyboardPoint=null;app.view=name;document.querySelectorAll('.view').forEach(e=>e.hidden=e.id!==name);document.querySelectorAll('[data-view]').forEach(e=>e.classList.toggle('active',e.dataset.view===(['sequence','sequence-logs'].includes(name)?'sequences':name)));setPageTitle(name);if(navigate){const path=name==='dashboard'?'/':name==='sequence'?'/sequences/'+app.selected:name==='sequence-logs'?'/sequences/'+app.selected+'/logs':'/'+name;if(location.pathname!==path)history.pushState({},'',path);}if(name==='plots'){chartWorkspace('compare');refreshComparison().catch(e=>toast(e.message));}else if(name==='sequence')chartWorkspace('sequence');if(name==='templates')loadTemplates().catch(e=>toast(e.message));if(name==='programs')renderPrograms();if(name==='accounts')loadAccounts().catch(e=>toast(e.message));if(name==='codes')renderCodes();if(name==='editor')renderEditorPreview();if(name==='resources')renderResources();if(name==='sequences')renderSequences();}
async function reloadCodes(){app.codes=await api('/api/codes');renderCodes();}
function renderCheckedTime() {
    if(app.checkedAt) $('checked').textContent=tr('更新于 ')+app.checkedAt.toLocaleTimeString(uiLocale);
}
async function poll(){if(!app.csrf||app.polling)return;app.polling=true;const epoch=app.epoch;try{const viewAtStart=app.view,selected=app.selected;
    const listNeeded=['dashboard','sequences','plots','backups','resources'].includes(viewAtStart);
    const [sequences,system,snap]=await Promise.all([
        listNeeded?api('/api/live/sequences'):Promise.resolve(null),api('/api/system'),
        viewAtStart==='sequence'&&selected&&app.detail?.id===selected?api('/api/live/sequences/'+selected+'?since='+(app.detail?.id===selected?(app.liveRevision??-1):-1)):Promise.resolve(null)
    ]);
    if(!app.csrf||epoch!==app.epoch||viewAtStart!==app.view||selected!==app.selected) {
        app.pollAgain=!!app.csrf;
        return;
    }
    if(sequences){app.sequences=sequences;sampleOverviewRate(sequences);}
    app.system=system;
    renderAccess(system);
    if(app.view==='dashboard')renderOverview();
    if(app.view==='sequences')renderSequences();
    if(app.view==='backups')renderBackups();
    if(app.view==='resources')updateHardware();
    renderRuntime();maybeRefreshLogs();
    if(snap)applyLiveSequence(snap);
    $('connection').textContent=tr('服务器已连接');$('connection-dot').classList.remove('off');app.checkedAt=new Date();renderCheckedTime();const issue=system.runtime.error||system.log_error;$('banner').hidden=!issue;if(issue)$('banner').textContent=system.runtime.error||(tr('日志写入失败：')+system.log_error);if(system.filesystem?.errors.length){$('banner').hidden=false;$('banner').textContent=tr('文件校验问题：')+system.filesystem.errors.map(e=>e.path+'：'+e.error).join('；');}}catch(error){$('connection').textContent=app.safeExit?tr('服务已安全退出'):tr('连接中断，重试中');$('connection-dot').classList.add('off');$('banner').textContent=error.message;$('banner').hidden=false;$('runtime-strip').textContent=app.safeExit?tr('服务已退出；使用 SafeStart.cmd 安全启动。'):tr('连接中断，正在重试；服务器上的任务不会因浏览器断开而停止。');} finally {
        app.polling=false;
        clearTimeout(app.timer);
        const wait=epoch!==app.epoch||app.pollAgain?0:document.hidden?15000:2000;
        app.pollAgain=false;
        if(app.csrf&&!app.safeExit) app.timer=setTimeout(poll,wait);
    }
}
function syncVisibleView() {
    if(!app.csrf||app.safeExit||document.hidden) return;
    if(app.polling) {app.pollAgain=true;return;}
    clearTimeout(app.timer);
    app.timer=setTimeout(poll,0);
}
document.addEventListener('visibilitychange',syncVisibleView);
window.addEventListener('online',syncVisibleView);
function renderOverview(){updateOverview();}
function renderCodes(){renderCodeCatalog();}
function updateHardware(){const s=app.system,h=s.hardware,r=s.runtime;$('hardware').innerHTML=[[tr('物理核心'),h.physical_cores??tr('未知')],[tr('逻辑核心'),h.logical_cpus],[tr('可用逻辑核心'),h.available_cpus],[tr('推荐并行数'),h.recommended_workers],[tr('CPU 占用'),s.cpu_percent.toFixed(0)+'%'],[tr('可用内存'),bytes(s.memory_available)+' / '+bytes(h.memory_total)],[tr('可用磁盘'),bytes(s.disk_free)],[tr('在途批次'),r.pending],[tr('数据目录'),s.data_directory]].map(([k,v])=>`<div class="hardware-row"><span>${esc(k)}</span><strong>${esc(v)}</strong></div>`).join('');$('resource-apply-hint').textContent=r.reconfiguring?tr('资源切换中，正在处理旧池的在途批次。'):tr('调整将在当前批次结束后生效。');}
function renderResources(){if(!app.system)return;const f=$('resources-form');for(const [k,v]of Object.entries(app.system.runtime.resources))if(f.elements[k])f.elements[k].value=v;f.elements.core_count.max=app.system.hardware.available_cpus;updateHardware();}
function series(){return chartSeries();}
function bounds(curves){return chartBounds(curves);}
function persistPlot() {
    const key=app.metric==='ber'?'polar-ber-'+(app.view==='plots'?'compare':app.selected):
        app.view==='plots'?'polar-comparison':'polar-plot-'+app.selected;
    try {localStorage.setItem(accountKey(key),JSON.stringify(app.plot));} catch {}
}
function syncPlotControls(){const f=$('chart-controls');for(const k of ['xmin','xmax','ymin','ymax','xstep'])f.elements[k].value=app.plot[k]??'';f.elements.yscale.value=app.plot.yscale||'log';f.elements.xaxis.value=app.plot.xaxis||'eb';}
function drawChart(){return renderScientificChart();}
function zoom(factor,fx=.5,fy=.5){if(!app.geometry)return;app.plot.zoomYLimits??={ymin:app.plot.ymin??0,ymax:app.plot.ymax??1};const g=app.geometry,cx=g.xmin+(g.xmax-g.xmin)*fx,dx=(g.xmax-g.xmin)*factor;Object.assign(app.plot,{xmin:cx-dx*fx,xmax:cx+dx*(1-fx),...boundedZoomY(g,factor,fy)});syncPlotControls();persistPlot();drawChart();}
function openBatch(identity,clone){prepareBatch(identity,clone);}
function batchCount(){updateBatchCount();}
function openDelete(kind,id,name){app.deleteTarget={kind,id,name};app.deleteIntent=null;$('delete-error').textContent='';$('delete-step2').hidden=true;$('delete-kind-label').hidden=kind!=='task';$('delete-description').textContent=bi(`删除「${name}」。下一步需要输入完整名称确认。`,`Delete “${name}”? You will need to type its full name to confirm.`);$('delete-next').textContent=tr('继续确认');$('delete-kind').value='task';$('delete-confirm-name').value='';$('delete-dialog').showModal();}
async function openExport(kind,id){app.exportTarget={kind,id};const f=$('export-form');f.reset();f.elements.scope.innerHTML=kind==='sequence'?'<option value="results">' + bi('本序列任务汇总与参数','Sequence results and parameters') + '</option><option value="all">' + bi('本序列全部任务及 chunks','All sequence tasks and chunks') + '</option>':'<option value="results">' + bi('任务结果与参数','Task results and parameters') + '</option><option value="all">' + bi('全部 chunks','All chunks') + '</option><option value="chunks">' + bi('指定范围 chunks','Chunk range') + '</option>';const missing=kind==='sequence'?app.detail?.tasks?.some(t=>t.chunks_deleted):monitor.tasks.get(id)?.chunks_deleted;
if(missing)f.elements.scope.innerHTML='<option value="results">'+bi('结果与参数（原始帧需先还原）','Results and parameters (restore frames first)')+'</option>';
f.elements.point.closest('label').hidden=true;f.elements.first.closest('.form-grid').hidden=kind==='sequence'||missing;$('export-dialog').showModal();contextFields();}
async function chunks(taskId,hash,si){app.chunkTask=taskId;app.chunkHash=hash;app.chunkSnr=si;app.chunkOffset=0;$('chunks-dialog').showModal();await loadChunks();}
async function loadChunks(){const t=app.detail.tasks.find(t=>t.id===app.chunkTask),data=await api(`/api/tasks/${app.chunkTask}/chunks?code_hash=${app.chunkHash}&snr_index=${app.chunkSnr}&offset=${app.chunkOffset}&limit=25`);$('chunks-title').textContent=t.name;$('chunks-meta').textContent=bi(`共 ${fmt(data.total)} 批 · 从 ${app.chunkOffset} 开始`,`${fmt(data.total)} chunks · Starting at ${app.chunkOffset}`)+(data.chunks_deleted?tr(' · 已删除 chunks'):'');$('chunks-table').innerHTML=data.items.map(c=>`<tr><td>${c.chunk}</td><td>${fmt(c.frames)}</td><td>${c.errors}</td><td>${c.seconds.toFixed(3)} s</td><td>${c.stage==='extended'?tr('扩展'):tr('首轮')}</td><td>${c.worker_pid}</td></tr>`).join('')||'<tr><td colspan="6" class="empty">' + bi('暂无批次','No chunks') + '</td></tr>';$('chunks-prev').disabled=app.chunkOffset===0;$('chunks-next').disabled=app.chunkOffset+25>=data.total;}
document.addEventListener('click',async event=>{const b=event.target.closest('button,[data-sequence]');if(!b||b.disabled)return;const d=b.dataset;if(d.sequence){if(event.ctrlKey||event.metaKey||event.shiftKey||event.altKey)return;event.preventDefault();}const control=d.seqPause||d.seqResume||d.pause||d.resume;const key=control?(d.seqPause||d.seqResume||app.selected):null;if(key&&app.busy.has(key))return;if(key){app.busy.add(key);applyBusyButtons();}try{if(d.close){$(d.close).close();return;}if(d.view)view(d.view);if(d.go)view(d.go);if(d.sequence)await selectSequence(d.sequence);if(d.add)openBatch(d.add);if(d.seqEdit)openSequence(app.sequences.find(s=>s.id===d.seqEdit));if(d.seqPause){await api('/api/sequences/'+d.seqPause+'/pause',{});}if(d.seqResume){await api('/api/sequences/'+d.seqResume+'/resume',{});}if(d.seqDelete){const s=app.sequences.find(s=>s.id===d.seqDelete);openDelete('sequence',s.id,s.name);}if(d.pause){await api('/api/tasks/'+d.pause+'/pause',{});}if(d.resume){await api('/api/tasks/'+d.resume+'/resume',{});}if(d.taskDelete){const t=app.detail.tasks.find(t=>t.id===d.taskDelete);openDelete('task',t.id,t.name);}if(d.budget)openBudget([d.budget]);if(d.taskExport)await openExport('task',d.taskExport);if(d.clone)openBatch(app.selected,app.detail.tasks.find(t=>t.id===d.clone));if(d.chunks)await chunks(...d.chunks.split(':'));if(d.copyCode)openCode(app.codes.find(c=>c.code_hash===d.copyCode),true);if(d.editCode)openCode(app.codes.find(c=>c.code_hash===d.editCode));if(d.codeExport)location.href='/api/codes/'+d.codeExport+'/export';if(d.codeDelete){const c=app.codes.find(c=>c.code_hash===d.codeDelete);openDelete('code',c.code_hash,c.name);}}catch(e){toast(e.message);}finally{if(key){try{await refresh();}finally{app.busy.delete(key);applyBusyButtons();}}}});
function openSequence(s){app.editSequence=s?.id||null;const f=$('sequence-form');f.reset();sequenceKinds(!!s);$('sequence-error').textContent='';$('sequence-dialog').querySelector('h2').textContent=s?tr('编辑仿真序列'):tr('创建仿真序列');$('sequence-dialog').querySelector('[type=submit]').textContent=s?tr('保存修改'):tr('创建序列');f.elements.add_tasks.closest('label').hidden=!!s;f.elements.name.required=!!s;if(s){f.elements.name.value=s.name;f.elements.note.value=s.note||'';f.elements.description.value=s.description;f.elements.priority.value=s.priority;f.elements.add_tasks.checked=false;}$('sequence-dialog').showModal();}$('new-sequence').onclick=()=>openSequence();$('sequence-form').onsubmit=async event=>{event.preventDefault();const f=event.target;try{const s=await api(app.editSequence?'/api/sequences/'+app.editSequence+'/update':'/api/sequences',{name:f.elements.name.value,auto_name:!app.editSequence&&!f.elements.name.value.trim(),note:f.elements.note.value.trim(),description:f.elements.description.value,priority:Number(f.elements.priority.value)});$('sequence-dialog').close();await poll();await selectSequence(s.id);if(f.elements.add_tasks.checked)openBatch(s.id);}catch(e){$('sequence-error').textContent=e.message;}};
$('batch-form').oninput=batchCount;
$('detail-add').onclick=()=>openBatch(app.selected);$('detail-pause').onclick=()=>sequenceAction('pause');$('detail-resume').onclick=()=>sequenceAction('resume');$('detail-csv').onclick=()=>location.href='/api/sequences/'+app.selected+'/csv';$('detail-export').onclick=()=>openExport('sequence',app.selected);$('detail-delete').onclick=()=>openDelete('sequence',app.selected,app.detail.name);
$('create-code').onclick=()=>openCode();$('import-code').onclick=()=>$('code-file').click();$('code-file').onchange=async()=>{try{for(const file of $('code-file').files){if(file.size>8*1024*1024)throw Error(tr('文件超过 8 MiB'));await api('/api/codes',{json:await file.text()});}await reloadCodes();toast(tr('已规范化并保存。'));}catch(e){toast(e.message);}finally{$('code-file').value='';}};$('code-form').onsubmit=event=>{event.preventDefault();return editAction('save');};
$('resources-form').onsubmit=async event=>{event.preventDefault();const f=event.target;try{await api('/api/resources',{mode:f.elements.mode.value,workers:Number(f.elements.workers.value),core_count:Number(f.elements.core_count.value),max_active_sequences:Number(f.elements.max_active_sequences.value)});toast(tr('资源配置已保存。'));await poll();}catch(e){toast(e.message);}};$('recommend-resources').onclick=()=>{const f=$('resources-form');f.elements.workers.value=app.system.hardware.recommended_workers;f.elements.core_count.value=app.system.hardware.available_cpus;f.elements.mode.value='process';};
$('generator-form').onsubmit=submitGenerator;
$('generator-form').elements.family.onchange=()=>{
    const f=$('generator-form').elements;
    if(f.family.value==='ebch') f.method.value='ga';
    contextFields();
    rememberForm('generator-form');
    showGenerator();
};
$('export-form').onsubmit=event=>{event.preventDefault();const f=event.target,q=new URLSearchParams({scope:f.elements.scope.value});if(app.exportTarget.kind==='task'){q.set('first',f.elements.first.value||'0');if(f.elements.last.value)q.set('last',f.elements.last.value);}const a=document.createElement('a');a.href=`/api/${app.exportTarget.kind==='sequence'?'sequences':'tasks'}/${app.exportTarget.id}/export?${q}`;a.click();$('export-dialog').close();toast(tr('正在生成导出包。'));};$('delete-next').onclick=async()=>{try{if(!app.deleteIntent){const kind=app.deleteTarget.kind==='task'?$('delete-kind').value:app.deleteTarget.kind;app.deleteIntent=await api('/api/delete-intents',{kind,id:app.deleteTarget.id});$('delete-step2').hidden=false;$('delete-kind-label').hidden=true;$('delete-exact-name').textContent=app.deleteIntent.confirm_name;$('delete-next').textContent=tr('确认永久删除');$('delete-confirm-name').focus();}else{await api('/api/delete-confirm',{token:app.deleteIntent.token,confirm_name:$('delete-confirm-name').value});if(app.deleteTarget.kind==='sequence'&&app.selected===app.deleteTarget.id){app.selected=null;app.detail=null;$('task-detail').hidden=true;view('sequences');}$('delete-dialog').close();await reloadCodes();await poll();toast(tr('已按确认范围删除。'));}}catch(e){$('delete-error').textContent=e.message;}};
$('chunks-prev').onclick=()=>{app.chunkOffset=Math.max(0,app.chunkOffset-25);loadChunks().catch(e=>toast(e.message));};$('chunks-next').onclick=()=>{app.chunkOffset+=25;loadChunks().catch(e=>toast(e.message));};$('chunks-export').onclick=()=>{$('chunks-dialog').close();openExport('task',app.chunkTask);};
$('chart-controls').onsubmit=event=>{event.preventDefault();const f=event.target,next={hidden:app.plot.hidden,yscale:f.elements.yscale.value,xaxis:f.elements.xaxis.value,ymax:1};for(const k of ['xmin','xmax','ymin','ymax','xstep'])if(f.elements[k].value.trim())next[k]=Number(f.elements[k].value);const old=app.plot;app.plot=next;const b=bounds();if(!(b.xmin<b.xmax&&b.ymin<b.ymax&&(next.yscale!=='log'||b.ymin>0)&&(!next.xstep||next.xstep>0))){app.plot=old;$('chart-error').textContent=tr('坐标范围无效；对数 Y 最小值须大于 0。');return;}const editedY=['ymin','ymax'].some(k=>(next[k]??(k==='ymax'?1:undefined))!==(old[k]??(k==='ymax'?1:undefined)));next.zoomYLimits=!editedY&&old.zoomYLimits?old.zoomYLimits:{ymin:next.ymin??0,ymax:next.ymax??1};$('chart-error').textContent='';persistPlot();drawChart();};$('chart-legend').onchange=event=>{const e=event.target;if(!e.dataset.curve)return;app.plot.hidden=app.plot.hidden.filter(id=>id!==e.dataset.curve);if(!e.checked)app.plot.hidden.push(e.dataset.curve);persistPlot();drawChart();};$('chart-zoom-in').onclick=()=>zoom(.5);$('chart-zoom-out').onclick=()=>zoom(2);$('chart-reset').onclick=()=>{app.plot={hidden:app.plot.hidden,yscale:app.plot.yscale||'log',xaxis:app.plot.xaxis||'eb'};syncPlotControls();persistPlot();drawChart();};$('chart-enlarge').onclick=()=>{if(!$('chart-dialog').open){$('large-chart-host').append($('chart-panel'));$('chart-dialog').showModal();}drawChart();};$('chart-dialog').onclose=()=>{$(app.view==='plots'?'comparison-chart-host':'chart-host').append($('chart-panel'));drawChart();};
$('fer-chart').addEventListener('wheel',event=>{event.preventDefault();const g=app.geometry,r=event.target.getBoundingClientRect();if(g)zoom(event.deltaY>0?1.2:1/1.2,Math.max(0,Math.min(1,((event.clientX-r.left)*g.width/r.width-g.pad.left)/g.w)),Math.max(0,Math.min(1,((event.clientY-r.top)*g.height/r.height-g.pad.top)/g.h)));},{passive:false});$('fer-chart').onpointerdown=event=>{app.plot.zoomYLimits??={ymin:app.plot.ymin??0,ymax:app.plot.ymax??1};const r=event.target.getBoundingClientRect();app.drag=[event.clientX-r.left,event.clientY-r.top];event.target.setPointerCapture(event.pointerId);};$('fer-chart').onpointerup=event=>{if(!app.drag||!app.geometry)return;const r=event.target.getBoundingClientRect(),g=app.geometry,[x0,y0]=app.drag,x1=event.clientX-r.left,y1=event.clientY-r.top;app.drag=null;if(Math.abs(x1-x0)<10||Math.abs(y1-y0)<10)return;const fx=x=>Math.max(0,Math.min(1,(x*(g.width||r.width)/r.width-g.pad.left)/g.w)),fy=y=>Math.max(0,Math.min(1,(y*(g.height||r.height)/r.height-g.pad.top)/g.h)),xa=g.xmin+(g.xmax-g.xmin)*Math.min(fx(x0),fx(x1)),xb=g.xmin+(g.xmax-g.xmin)*Math.max(fx(x0),fx(x1)),ya=g.hi-(g.hi-g.lo)*Math.max(fy(y0),fy(y1)),yb=g.hi-(g.hi-g.lo)*Math.min(fy(y0),fy(y1));if(xa===xb||ya===yb)return;Object.assign(app.plot,{xmin:xa,xmax:xb,ymin:g.log?10**ya:ya,ymax:g.log?10**yb:yb});syncPlotControls();persistPlot();drawChart();};$('fer-chart').onpointercancel=()=>{app.drag=null;};window.addEventListener('resize',()=>{
    if(app.resizeFrame) return;
    app.resizeFrame=requestAnimationFrame(()=>{app.resizeFrame=null;drawChart();});
});
function renderLogin() {
    document.title=tr('PolarSim · 仿真工作台');
    $('setup-token-label').hidden=!!app.initialized;
    $('auth-title').textContent=tr(app.initialized?'登录仿真工作台':'初始化仿真服务器');
    $('auth-description').textContent=app.initialized?
        (app.registrationMode?bi('注册后即可进入独立工作区。密码至少 10 个字符。','Use at least 10 characters for your password. You will get a private workspace.'):
        app.legacyLogin?bi('旧管理员可留空邮箱，登录后在账号页绑定。','Legacy administrators can leave email blank and add one after sign-in.'):
        bi('使用邮箱和密码登录。','Use your email and password to sign in.')):tr('输入初始化码，设置至少 10 字符的管理员密码。');
    $('auth-register').hidden=!app.registration||!app.initialized;
    $('auth-register').textContent=app.registrationMode?bi('返回登录','Back to sign in'):tr('注册账号');
    $('login-email').required=!app.initialized||!!app.registrationMode||!app.legacyLogin;
    $('auth-submit').textContent=tr(app.initialized?'登录':'设置密码并登录');
    if(app.registrationMode)$('auth-title').textContent=$('auth-submit').textContent=tr('注册账号');
    $('password').autocomplete=app.initialized&&!app.registrationMode?'current-password':'new-password';
    $('auth-error').textContent=serverText(app.loginError);
}
function showLogin() {
    app.csrf=null;
    app.epoch++;
    app.registrationMode=false;
    $('login-email').value='';
    clearTimeout(app.timer);
    for(const dialog of document.querySelectorAll('dialog[open]')) dialog.close();
    $('shell').hidden=true;
    $('auth-screen').hidden=false;
    $('password').value='';
    app.loginError='';
    $('auth-error').textContent='';
    $('toast').hidden=true;
    renderLogin();
}
async function enterWorkspace(status) {
    status=status||await api('/api/auth/status');
    if(!status.authenticated){showLogin();return;}
    if(app.account&&app.account.id!==status.user.id){location.replace('/');return;}
    app.account=status.user;
    for(const id of Object.keys(preferenceForms))restoreForm(id);
    renderAccess({user:app.account});
    $('auth-screen').hidden=true;
    $('shell').hidden=false;
    $('password').value='';
    $('setup-token').value='';
    app.loginError='';
    await Promise.all([reloadCodes(),loadPrograms()]);
    await poll();
    await restoreRoute();
}
$('logout').onclick=async()=>{
    try {
        await api('/api/auth/logout',{});
        showLogin();
        location.replace('/');
    } catch(e) { if(app.csrf) toast(e.message); }
};
$('auth-register').onclick=()=>{app.registrationMode=!app.registrationMode;app.loginError='';$('password').value='';renderLogin();};
$('auth-form').onsubmit=async event=>{
    event.preventDefault();
    app.loginError='';
    $('auth-error').textContent='';
    try {
        const credentials={email:$('login-email').value.trim(),password:$('password').value};
        if(app.registrationMode){
            await api('/api/auth/register',credentials);
            app.registrationMode=false;
        }
        if(!app.initialized) {
            await api('/api/auth/setup',{token:$('setup-token').value,...credentials});
            app.initialized=true;
            $('setup-token').value='';
            renderLogin();
        }
        const result=await api('/api/auth/login',credentials);
        app.csrf=result.csrf;
        await enterWorkspace();
    } catch(e) {
        if($('auth-screen').hidden) toast(e.message);
        else {
            app.loginError=e.serverMessage||e.message;
            $('auth-error').textContent=serverText(app.loginError);
        }
    }
};
document.addEventListener('DOMContentLoaded',async()=>{
    try {
        const status=await api('/api/auth/status');
        app.initialized=status.initialized;
        app.registration=status.registration;app.legacyLogin=status.legacy_login;
        app.csrf=status.csrf;
        renderLogin();
        if(!status.initialized) {
            const params=new URLSearchParams(location.hash.slice(1));
            if(params.get('setup')) {
                $('setup-token').value=params.get('setup');
                history.replaceState(null,'',location.pathname);
            }
        }
        if(status.authenticated) await enterWorkspace(status);
    } catch(e) {
        if($('auth-screen').hidden) toast(e.message);
        else {
            app.loginError=e.serverMessage||e.message;
            $('auth-error').textContent=serverText(app.loginError);
        }
    }
},{once:true});

async function selectedExport(ids,format){await exportSelection(ids,format);}
function downloadBlob(blob,name){const url=URL.createObjectURL(blob),a=document.createElement('a');a.href=url;a.download=name;a.click();setTimeout(()=>URL.revokeObjectURL(url),1000);}
$('selected-csv').onclick=()=>selectedExport([...app.selectedTasks],'csv').catch(e=>toast(e.message));$('selected-zip').onclick=()=>selectedExport([...app.selectedTasks],'zip').catch(e=>toast(e.message));
function nums(value) {
    const text=value.trim();
    if(!text) return [];
    if(!/^\d+(?:\s*,\s*\d+|\s+\d+)*$/.test(text)) return [NaN];
    return text.split(/[,\s]+/).map(Number);
}
function chartWorkspace(kind){$(kind==='compare'?'comparison-chart-host':'chart-host').append($('chart-panel'));$('chart-panel').querySelector('h2').textContent=kind==='compare'?tr('跨序列 FER 曲线'):tr('本序列 FER 曲线');if(app.chartKind!==kind){app.chartKind=kind;try{app.plot=JSON.parse(localStorage.getItem(accountKey(kind==='compare'?'polar-comparison':'polar-plot-'+app.selected)))||{hidden:[],yscale:'log'};}catch{app.plot={hidden:[],yscale:'log'};}syncPlotControls();}drawChart();}
async function refreshComparison(){await loadScopedComparison();}
function renderComparison(){renderScopedCurves();}
$('compare-curves').onchange=e=>{const id=e.target.dataset.compare;if(!id)return;e.target.checked?app.curveSelection.add(id):app.curveSelection.delete(id);drawChart();};$('plot-import').onclick=()=>$('plot-file').click();$('plot-file').onchange=async()=>{try{for(const f of $('plot-file').files){const curves=await api('/api/plots/import-csv',{csv:await f.text(),name:f.name});app.imported.push(...curves);curves.forEach(c=>app.curveSelection.add(c.id));}renderComparison();drawChart();}catch(e){toast(e.message);}finally{$('plot-file').value='';}};$('plot-save').onclick=async()=>{try{const plot={name:$('plot-name').value,sequence_ids:[...app.plotSequences],curve_ids:[...app.curveSelection],imported:app.imported,axes:app.plot,ber_axes:app.berState.plot};app.currentPlotId=(await api('/api/plots',{plot,id:app.currentPlotId||undefined})).id;toast(tr('绘图方案已保存到本地文件'));await refreshComparison();}catch(e){toast(e.message);}};$('plot-load').onclick=async()=>{try{const p=app.savedPlots.find(p=>p.id===$('plot-saved').value);if(!p){toast(tr('请选择方案'));return;}app.currentPlotId=p.id;app.plotSequences=new Set(p.sequence_ids||[]);app.curveSelection=new Set(p.curve_ids);app.imported=p.imported||[];app.plot=p.axes||{hidden:[],yscale:'log'};app.berState.plot=p.ber_axes||{hidden:[],yscale:'log',xaxis:'eb'};$('plot-name').value=p.name;syncPlotControls();renderPlotSequences();await refreshComparison();persistPlot();drawChart();}catch(e){toast(e.message);}};
$('plot-png').onclick=exportChartImage;
function expandedExpressions(c) {
    // Omitted positions freeze to zero. Listing them would bind a future
    // profile edit to the original set of frozen positions.
    return Object.entries(c.support||{}).filter(([,terms])=>terms.length)
        .map(([j,terms])=>'u['+j+'] = '+terms.map(i=>'u['+i+']').join(' ^ ')).join('\n');
}
function field(input,visible){input.closest('label').hidden=!visible;input.disabled=!visible;}
function contextFields(){const g=$('generator-form'),method=g.elements.method.value,family=g.elements.family.value;field(g.elements.design_snr_db,['ga','rm_ga'].includes(method));field(g.elements.beta,['pw','rm_pw'].includes(method));field(g.elements.erasure_probability,method==='bec');field(g.elements.pac_generator,family==='pac');field(g.elements.expressions,family==='polar_subcode');$('ebch-options').hidden=family!=='ebch';for(const k of ['ebch_distance','ebch_polynomial'])field(g.elements[k],family==='ebch');g.elements.ebch_distance.max=g.elements.N.value;g.elements.ebch_distance.min=2;for(const k of ['crc_width','crc_polynomial'])field(g.elements[k],g.elements.crc_enabled.checked);g.elements.N.min=method==='5g'?32:2;g.elements.N.max=method==='5g'?1024:16384;field($('edit-pac'),$('edit-family').value==='pac');field($('edit-expressions'),true);$('edit-expressions').readOnly=$('edit-family').value==='pac';field($('edit-systematic-positions'),$('edit-systematic').checked);for(const k of ['edit-crc-width','edit-crc-poly'])field($(k),$('edit-crc').checked);const b=$('batch-form');field(b.elements.extended_max_frames,b.elements.auto_extend.checked);const points=b.elements.snr_mode.value==='points';field(b.elements.snrs,points);for(const k of ['snr_start','snr_stop','snr_step'])field(b.elements[k],!points);$('snr-range-fields').hidden=points;const e=$('export-form');for(const k of ['first','last'])field(e.elements[k],app.exportTarget?.kind==='task'&&e.elements.scope.value==='chunks');if($('budget-dialog').open)budgetFields();}
function budgetFields(){const f=$('budget-form');field(f.elements.extended_max_frames,f.elements.auto_extend.checked||app.budgetTasks.some(t=>t.stage==='extended'));}
document.addEventListener('change',e=>{if(['edit-family','edit-crc','edit-systematic'].includes(e.target.id)||['generator-form','batch-form','export-form'].includes(e.target.form?.id))contextFields();});
async function refresh(){while(app.polling)await new Promise(r=>setTimeout(r,30));await poll();}
function applyBusyButtons(){updateControlAvailability();}
async function sequenceAction(action){const key=app.selected;if(app.busy.has(key))return;app.busy.add(key);applyBusyButtons();try{await api('/api/sequences/'+key+'/'+action,{});await refresh();}catch(e){toast(e.message);}finally{app.busy.delete(key);applyBusyButtons();}}
function renderRuntime(){const s=app.system,r=s.runtime,age=Math.max(0,Date.now()/1000-r.heartbeat_at),activity={computing:tr('正在编译码'),preparing:tr('调度 / 准备批次'),idle:tr('空闲'),verifying:tr('后台增量核验'),error:tr('调度异常')},last=r.last_commit_at?Math.max(0,Date.now()/1000-r.last_commit_at):null;$('runtime-strip').innerHTML=`<span class="runtime-light ${r.scheduler_alive&&age<8?'alive':'stale'}"></span><strong>${activity[r.activity]||r.activity}</strong><span>CPU ${s.cpu_percent.toFixed(1)}%</span><progress max="100" value="${s.cpu_percent}"></progress><span>${bi("内存","Memory")} ${s.memory_used_percent.toFixed(0)}%</span><span>${r.pending}${bi(" 个在途批次"," in flight")}</span><span>${bi("调度心跳","Heartbeat")} ${age.toFixed(0)}${bi(" 秒前"," s ago")}</span><span>${last===null?tr('尚无批次提交'):tr('最近提交 ')+duration(last)+tr('前')}${r.pending?tr(' · chunk 完成后更新帧数'):''}</span>`;}
async function restoreRoute(){const m=location.pathname.match(/^\/sequences\/(squence_[0-9]{17})(\/logs)?$/);if(m){if(m[2])await openSequenceLogs(m[1],false);else await selectSequence(m[1],false);}else{const name=location.pathname.slice(1)||'dashboard';view(['dashboard','sequences','codes','resources','editor','generator','plots','backups','programs','templates','accounts'].includes(name)?name:'dashboard',false);}}
window.addEventListener('popstate',()=>restoreRoute().catch(e=>toast(e.message)));
function openBudget(ids){const chosen=new Set(ids);app.budgetTasks=app.detail.tasks.filter(t=>chosen.has(t.id));if(!app.budgetTasks.length){toast(tr('请先选择任务'));return;}const f=$('budget-form'),t=app.budgetTasks[0];for(const k of ['min_frames','max_frames','extended_max_frames'])f.elements[k].value=t.budget[k];f.elements.auto_extend.checked=t.budget.auto_extend;const committed=Math.max(...app.budgetTasks.map(t=>t.total_frames));$('budget-target').textContent=app.budgetTasks.length+tr(' 个任务 · 其中最多已提交 ')+fmt(committed)+tr(' 帧；各任务原预算不同也可统一设置。');$('budget-error').textContent='';$('budget-dialog').showModal();budgetFields();}
$('detail-budget').onclick=()=>openBudget(app.detail.tasks.map(t=>t.id));$('selected-budget').onclick=()=>openBudget([...app.selectedTasks]);$('budget-form').elements.auto_extend.onchange=budgetFields;
$('budget-form').onsubmit=async e=>{e.preventDefault();const f=e.target,budget={min_frames:f.elements.min_frames.value,max_frames:f.elements.max_frames.value,extended_max_frames:f.elements.extended_max_frames.disabled?f.elements.max_frames.value:f.elements.extended_max_frames.value,auto_extend:f.elements.auto_extend.checked};try{await api('/api/sequences/'+app.selected+'/budget',{task_ids:app.budgetTasks.map(t=>t.id),expected_revisions:Object.fromEntries(app.budgetTasks.map(t=>[t.id,t.budget_revision])),budget});$('budget-dialog').close();await refresh();toast(tr('预算已更新，已提交样本保持。'));}catch(error){$('budget-error').textContent=error.message;}};
for(const id of ['auth-form','code-form','sequence-form','generator-form','resources-form','budget-form','export-form']){const form=$(id),handler=form.onsubmit;form.onsubmit=async e=>{if(form.dataset.busy){e.preventDefault();return;}form.dataset.busy='1';const buttons=[...form.querySelectorAll('[type=submit]')];buttons.forEach(b=>b.disabled=true);try{await handler(e);}finally{delete form.dataset.busy;buttons.forEach(b=>b.disabled=false);}};}
const deleteHandler=$('delete-next').onclick;$('delete-next').onclick=async()=>{const b=$('delete-next');if(b.disabled)return;b.disabled=true;try{await deleteHandler();}finally{b.disabled=false;}};
initWorkspace();initPlotting();installCodeEditor();installMonitor();
contextFields();

for(const [id,config] of [['ebch-example-small',{N:16,payload:6,ebch_distance:6,method:'bec',erasure_probability:.5}],['ebch-example-large',{N:1024,payload:512,ebch_distance:28,method:'ga',design_snr_db:2}]])$(id).onclick=()=>{const f=$('generator-form');f.elements.family.value='ebch';for(const [k,v] of Object.entries(config))f.elements[k].value=v;f.elements.ebch_polynomial.value='';f.elements.bit_reversal.checked=true;f.elements.systematic.checked=false;f.elements.crc_enabled.checked=false;f.elements.name.value='';contextFields();if(typeof rememberForm==='function')rememberForm('generator-form');toast(tr('已填入论文示例参数；点击生成并预览。'));};
