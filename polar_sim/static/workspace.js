'use strict';
// Catalog filters, scoped comparisons, seed history and bounded log views.
const logLevels={info:'信息',warning:'警告',error:'错误'},logCategories={task:'任务调度',progress:'仿真进度',configuration:'参数配置',storage:'存储 / 核验',lifecycle:'序列 / 服务'};
function populateCodeFilters(prefix,codes){
const families=$(prefix+'-family');
if(families){
    const old=families.value;
    for(const e of families.querySelectorAll('option[data-addon]'))e.remove();
    for(const key of new Set(codes.map(c=>c.family).filter(Boolean))){
        if(![...families.options].some(o=>o.value===key)){
            const option=new Option(familyNames[key]||key,key);
            option.dataset.addon='1';families.add(option);
        }
    }
    if([...families.options].some(o=>o.value===old))families.value=old;
}
for(const k of ['N','K','payload']){const e=$(prefix+'-'+k),value=e.value,choices=[...new Set(codes.map(c=>c[k]).filter(v=>v!=null))].sort((a,b)=>a-b);e.innerHTML='<option value="">'+tr('全部')+'</option>'+choices.map(v=>`<option value="${v}">${v}</option>`).join('');if(choices.some(v=>String(v)===value))e.value=value;}}
function codeMatches(c,prefix){const q=$(prefix+'-search').value.trim().toLowerCase();if(!matchesWords(q,c.name,c.code_name,c.label,c.description,c.note,c.metadata?.note,c.code_hash,c.profile_hash,c.support_hash,
    c.family,c.channel_label,c.decoder_label,c.sequence_name,c.list_size!=null?'L='+c.list_size:'',c.N?'N'+c.N:'',c.K?'K'+c.K:'',c.crc?'CRC'+c.crc.width:'',
    prefix!=='curve'?constructionInfo(c).caption:'',c.sequence_note,(c.points||[]).map(p=>[p.seed,p.note].join(' ')).join(' ')))return false;for(const k of ['N','K','payload','family']){const v=$(prefix+'-'+k).value;if(v&&String(c[k])!==v)return false;}const crc=$(prefix+'-crc').value;return !crc||(crc==='yes')===!!c.crc;}
function renderBatchCodes(rebuild=true) {
    const codes=app.codes.filter(c=>codeMatches(c,'batch-code'));
    if(rebuild) $('sequence-codes').innerHTML=codes.map(c=>
        `<label class="code-option"><input type="checkbox" name="code_ids" value="${esc(c.code_hash)}" ${app.batchCodes.has(c.code_hash)?'checked':''}>
        <span>${esc(c.name)}${c.metadata?.note?' · '+esc(c.metadata.note):''}<small>N=${c.N} · K=${c.K} · payload=${c.payload} · ${esc(familyNames[c.family]||c.family)} · ${esc(constructionInfo(c).caption)}${c.crc?' · CRC'+c.crc.width:''}</small></span></label>`
    ).join('')||'<div class="empty">'+bi('没有符合筛选条件的码。','No matching codes.')+'</div>';
    const visible=new Set(codes.map(c=>c.code_hash));
    const hidden=[...app.batchCodes].filter(id=>!visible.has(id)).length;
    const count=app.batchCodes.size;
    $('batch-code-count').textContent=bi(`显示 ${codes.length} / ${app.codes.length} 个码 · 已选 ${count} 个`,
        `Showing ${codes.length} / ${app.codes.length} codes · ${count} selected`)+
        (hidden?bi(`（筛选结果之外 ${hidden} 个）`,` (${hidden} outside filters)`):'');
    if(typeof decoderFields==='function')decoderFields();
    batchCount();
}
function prepareBatch(identity,clone){app.batchSequence=identity;const f=$('batch-form');f.reset();app.batchCodes=new Set(clone?clone.codes.filter(c=>app.codes.some(v=>v.code_hash===c.code_hash)).map(c=>c.code_hash):[]);$('batch-target').textContent=tr('序列：')+(app.sequences.find(s=>s.id===identity)?.name||identity);$('batch-error').textContent='';for(const e of $('batch-code-filters').querySelectorAll('input,select'))e.value='';populateCodeFilters('batch-code',app.codes);delete $('decoder-choice').dataset.options;$('decoder-choice').innerHTML=Object.entries(app.system?.decoders||{}).map(([id,d])=>`<option value="${id}">${esc(uiLocale==="en"&&id==="scl_fast"?"Fast SCL":d.name)}</option>`).join('');f.elements.seed.value=(BigInt(Date.now())*1000000n).toString();if(clone){for(const [k,v]of Object.entries(clone.config)){const e=f.elements[k];if(e&&k!=='snrs'){if(e.type==='checkbox')e.checked=v;else e.value=v;}}f.elements.list_sizes.value=clone.config.list_size;f.elements.snr_mode.value='points';f.elements.snrs.value=clone.points.map(p=>p.EbN0_dB).join(', ');}renderBatchCodes();contextFields();$('batch-dialog').showModal();}
async function generateSeed(mode){const f=$('batch-form'),buttons=[$('seed-random'),$('seed-time')];if(app.seedBusy)return;app.seedBusy=true;buttons.forEach(b=>b.disabled=true);try{const r=await api('/api/seeds/generate',{mode});applySeed(r.seed);}catch(e){$('batch-error').textContent=e.message;}finally{app.seedBusy=false;buttons.forEach(b=>b.disabled=false);}}
function renderPlotSequences(){const q=$('plot-sequence-search').value.trim().toLowerCase(),seqs=app.sequences.filter(s=>matchesSequence(s,q));$('plot-sequences').innerHTML=seqs.map(s=>`<label class="code-option"><input type="checkbox" data-plot-sequence="${s.id}" ${app.plotSequences.has(s.id)?'checked':''}><span>${esc(s.name)}<small>${s.tasks_count}${bi(' 个任务',' tasks')} · ${esc(tr(names[s.status]))} · ${s.id.slice(-17)}</small></span></label>`).join('')||'<p class="empty">' + bi('没有符合搜索条件的序列。','No matching sequences.') + '</p>';$('plot-sequence-count').textContent=bi(`已选 ${app.plotSequences.size} 个序列 · 搜索结果 ${seqs.length} 个`,`${app.plotSequences.size} selected · ${seqs.length} matches`);}
function plotSelectionChanged(){app.plotRequest++;$('plot-sequence-load').disabled=false;app.comparison=[];renderPlotSequences();renderScopedCurves();drawChart();$('plot-curve-hint').textContent=tr('序列选择已改变，请点击“加载所选序列曲线”。');}
async function loadScopedComparison(){const token=++app.plotRequest,ids=[...app.plotSequences];$('plot-sequence-load').disabled=true;try{const [curves,plots]=await Promise.all([api('/api/plot-curves?'+new URLSearchParams({sequences:ids.join(',')})),api('/api/plots')]);if(token!==app.plotRequest)return;app.comparison=curves;app.savedPlots=plots;populateCodeFilters('curve',curves);renderPlotSequences();renderScopedCurves();$('plot-curve-hint').textContent=plotHint(ids.length,curves.length);$('plot-saved').innerHTML='<option value="">' + bi('加载已保存方案','Choose a saved plot') + '</option>'+plots.map(p=>`<option value="${p.id}">${esc(p.name)}</option>`).join('');if(app.currentPlotId)$('plot-saved').value=app.currentPlotId;drawChart();}finally{if(token===app.plotRequest)$('plot-sequence-load').disabled=false;}}
function plotHint(n,count) {
    return bi(`已加载 ${n} 个序列，共 ${count} 条曲线。导入的 CSV 曲线单独保留。`,
        `Loaded ${count} curves from ${n} sequences. Imported CSV curves are kept separately.`);
}
function renderScopedCurves(){const curves=[...app.comparison,...app.imported].filter(c=>codeMatches(c,'curve'));$('compare-curves').innerHTML=curves.map(c=>`<label class="code-option"><input type="checkbox" data-compare="${esc(c.id)}" ${app.curveSelection.has(c.id)?'checked':''}><span>${esc(curveLabel(c))}<small>${c.points.length}${bi(' 个点',' points')}${c.N?' · N='+c.N+' · payload='+c.payload:''} · ${c.sequence_id?esc(c.sequence_name):tr('外部 CSV')}</small></span></label>`).join('')||'<p class="empty">' + bi('选择序列并加载后，再选择要比较的曲线。','Load sequences and select curves to compare.') + '</p>';curveCount();}
function logState(scope){return app.logStates[scope]||(app.logStates[scope]={cursor:null,history:[],next:null,loaded:0,request:0,busy:false});}
function renderLog(scope) {
    const prefix=scope+'-log',state=logState(scope),data=state.data;
    if(!data) {
        $(prefix+'-page').textContent='';
        if(state.busy) $(prefix+'-items').textContent=tr('正在读取日志…');
        return;
    }
    $(prefix+'-items').innerHTML=data.items.map(e=>`<div class="log-entry log-${esc(e.level)}"><time>${esc(new Date(e.at*1000).toLocaleString(uiLocale))}</time><span class="log-badge">${tr(logLevels[e.level])||esc(e.level)}</span><span class="log-category">${tr(logCategories[e.category])||esc(e.category)}</span><div><strong>${e.sequence_id?`<a href="/sequences/${esc(e.sequence_id)}" data-sequence="${esc(e.sequence_id)}">${esc(e.sequence_name||e.sequence_id)}</a>`:tr('系统')}</strong>${e.task_name?'<small>'+esc(e.task_name)+'</small>':''}<p>${esc(e.message)}</p>${e.sampling?`<small>L=${esc(e.sampling.list_size)} · SNR=${esc(e.sampling.snrs.join(', '))} · seed=${esc(e.sampling.seed)}</small>`:''}</div></div>`).join('')||'<p class="empty">' + bi('本页没有符合条件的日志。','No matching events on this page. ') + ''+(data.has_more?tr('可继续下一页查找更早记录。'):'')+'</p>';
    $(prefix+'-page').textContent=tr('第 ')+state.page+tr(' 页');
}
async function loadLog(scope,reset=false) {
    const prefix=scope+'-log',state=logState(scope);
    if(reset) {
        state.cursor=state.next=state.data=null;
        state.history=[];
    }
    const token=++state.request;
    state.busy=true;
    for(const action of ['older','newer','refresh']) $(prefix+'-'+action).disabled=true;
    if(reset) renderLog(scope);
    const sid=scope==='sequence'?app.selected:null;
    const current=()=>state===logState(scope)&&token===state.request&&(!sid||sid===app.selected);
    const q=new URLSearchParams({limit:25,level:$(prefix+'-level').value,
        category:$(prefix+'-category').value,q:$(prefix+'-search').value});
    if(state.cursor!==null) q.set('cursor',state.cursor);
    try {
        const data=await api((sid?'/api/sequences/'+sid+'/events':'/api/events')+'?'+q);
        if(!current())return;
        state.next=data.next_cursor;
        state.loaded=Date.now();
        state.data=data;
        state.page=state.history.length+1;
        renderLog(scope);
    } catch(e) {
        if(current()) {
            state.data=null;
            $(prefix+'-items').textContent=e.message;
            $(prefix+'-page').textContent='';
        }
    } finally {
        if(current()) {
            state.busy=false;
            $(prefix+'-refresh').disabled=false;
            $(prefix+'-newer').disabled=!state.history.length;
            $(prefix+'-older').disabled=state.next==null;
        }
    }
}
function maybeRefreshLogs(){const scope=app.view==='dashboard'?'global':app.view==='sequence-logs'?'sequence':null;if(!scope||document.hidden)return;const state=logState(scope);if(!state.busy&&state.cursor===null&&Date.now()-state.loaded>=10000)loadLog(scope).catch(e=>toast(e.message));}
async function openSequenceLogs(id,navigate=true){app.selected=id;const seq=app.sequences.find(s=>s.id===id);app.logSequence=seq||{name:id};$('logs-sequence-name').textContent=app.logSequence.name;clearTimeout(app.logStates.sequence?.timer);app.logStates.sequence={cursor:null,history:[],next:null,loaded:0,request:0,busy:false};view('sequence-logs',navigate);await loadLog('sequence',true);}
function responseFilename(response,fallback){const value=response.headers.get('Content-Disposition')||'',extended=value.match(/filename\*=UTF-8''([^;]+)/i),plain=value.match(/filename="([^"]+)"/i);try{return extended?decodeURIComponent(extended[1]):plain?plain[1]:fallback;}catch{return fallback;}}
async function exportSelection(ids,format){if(!ids.length)throw Error(tr('请先选择分组或任务'));const response=await fetch('/api/sequences/'+app.selected+'/export-selected',{method:'POST',headers:{'Content-Type':'application/json','X-CSRF-Token':app.csrf},body:JSON.stringify({task_ids:ids,format})});if(!response.ok)throw Error((await response.json()).error);downloadBlob(await response.blob(),responseFilename(response,'selected.'+format));}
function initWorkspace(){Object.assign(app,{batchCodes:new Set(),plotSequences:new Set(),plotRequest:0,seedOffset:0,seedRequest:0,logStates:{}});for(const [prefix,render]of [['code',renderCodes],['batch-code',renderBatchCodes],['curve',renderComparison]]){const filter=$(prefix+'-filters');
    // A text search fires change on blur. Replacing the row then would swallow the click.
    filter.addEventListener('input',event=>{if(event.target.matches('input'))render();});
    filter.addEventListener('change',event=>{if(event.target.matches('select'))render();});
}$('sequence-codes').onchange=e=>{const id=e.target.value;if(e.target.name!=='code_ids')return;e.target.checked?app.batchCodes.add(id):app.batchCodes.delete(id);renderBatchCodes(false);};$('select-all-codes').onclick=()=>{app.codes.filter(c=>codeMatches(c,'batch-code')).forEach(c=>app.batchCodes.add(c.code_hash));renderBatchCodes();};$('clear-selected-codes').onclick=()=>{app.batchCodes.clear();renderBatchCodes();};$('seed-random').onclick=()=>generateSeed('random');$('seed-time').onclick=()=>generateSeed('time');$('seed-search').oninput=()=>{clearTimeout(app.seedTimer);app.seedTimer=setTimeout(()=>{app.seedOffset=0;loadSeeds();},250);};$('plot-sequence-search').oninput=renderPlotSequences;$('plot-sequences').onchange=e=>{const id=e.target.dataset.plotSequence;if(!id)return;e.target.checked?app.plotSequences.add(id):app.plotSequences.delete(id);plotSelectionChanged();};$('plot-sequence-all').onclick=()=>{const q=$('plot-sequence-search').value.trim().toLowerCase();app.sequences.filter(s=>matchesSequence(s,q)).forEach(s=>app.plotSequences.add(s.id));plotSelectionChanged();};$('plot-sequence-clear').onclick=()=>{app.plotSequences.clear();plotSelectionChanged();};$('plot-sequence-load').onclick=()=>refreshComparison().catch(e=>toast(e.message));$('detail-logs').onclick=()=>openSequenceLogs(app.selected);$('logs-back').onclick=()=>selectSequence(app.selected);for(const scope of ['global','sequence']){const prefix=scope==='global'?'global-log':'sequence-log';for(const k of ['level','category'])$(prefix+'-'+k).onchange=()=>loadLog(scope,true);$(prefix+'-search').oninput=()=>{clearTimeout(logState(scope).timer);logState(scope).timer=setTimeout(()=>loadLog(scope,true),300);};$(prefix+'-refresh').onclick=()=>loadLog(scope);$(prefix+'-latest').onclick=()=>loadLog(scope,true);$(prefix+'-older').onclick=()=>{const state=logState(scope);if(state.busy||state.next===null)return;state.history.push(state.cursor);state.cursor=state.next;loadLog(scope);};$(prefix+'-newer').onclick=()=>{const state=logState(scope);if(state.busy||!state.history.length)return;state.cursor=state.history.pop();loadLog(scope);};}}
