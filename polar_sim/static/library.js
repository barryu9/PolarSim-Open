'use strict';

// Normalized multi-word matching. Each word can match a different field.
function matchesWords(query,...values){
    if(!query)return true;
    const haystack=values.filter(v=>v!=null).join(' ').normalize('NFKC').toLowerCase();
    return query.normalize('NFKC').toLowerCase().trim().split(/\s+/).every(word=>haystack.includes(word));
}
function matchesSequence(s,q){
    return matchesWords(q,s.name,s.note,s.description,s.id,s.status,tr(names[s.status]),s.template?.name,s.comparison?['对比','comparison',axisTitle(s.comparison.axis),...s.comparison.variants.map(a=>a.label),...s.comparison.metrics].join(' '):'统计 statistics');
}

function smallForm(id,title,body,submit=bi('保存','Save')){
    const d=document.createElement('dialog');
    d.id=id;
    d.className='personal-form';
    d.setAttribute('aria-labelledby',id+'-heading');
    d.innerHTML=`<form><div class="dialog-heading"><h2 id="${id}-heading">${title}</h2><button type="button" data-close="${id}" aria-label="${bi('关闭','Close')}">×</button></div>
    <div class="dialog-body">${body}<div class="error" role="alert"></div></div>
    <div class="dialog-footer"><button type="button" data-close="${id}">${bi('取消','Cancel')}</button><button class="primary" type="submit">${submit}</button></div></form>`;
    d.onclose=()=>d.remove();
    document.body.append(d);
    d.showModal();
    return d;
}
function savePersonal(d,fn){
    const f=d.querySelector('form'),error=d.querySelector('.error'),button=f.querySelector('[type=submit]');
    f.onsubmit=async e=>{
        e.preventDefault();
        if(button.disabled)return;
        error.textContent='';button.disabled=true;
        try{await fn(f);d.close();}
        catch(err){error.textContent=err.message;}
        finally{button.disabled=false;}
    };
}
function noteEditor(kind,id,item){
    const original=kind==='codes'?item.metadata?.note:item.note;
    const d=smallForm('note-editor',bi('短备注','Short note'),`<p class="small muted">${esc(item.name||id)}</p>
        <label>${bi('最多 100 个字符','Up to 100 characters')}<input name="note" value="${esc(original||'')}" maxlength="100" autocomplete="off" autofocus></label>`);
    savePersonal(d,async f=>{
        const note=f.elements.note.value.trim();
        if(kind==='seeds'){
            await api('/api/seeds/'+id+'/preference',{note});await loadSeeds();return;
        }
        const value=await api('/api/'+kind+'/'+id+'/note',{note});
        if(kind==='codes')await reloadCodes();
        else {
            item.note=value.note;
            const row=monitor.rows.get(id);
            if(row)renderTaskData(row,item);
            await poll();
        }
    });
}
document.addEventListener('click',event=>{
    const btn=event.target.closest('[data-annotate]');
    if(!btn)return;
    const {annotate,kind}=btn.dataset;
    const item=kind==='codes'?app.codes.find(c=>c.code_hash===annotate):monitor.tasks.get(annotate);
    if(item)noteEditor(kind,annotate,item);
});
async function editNaming(){
    const setup=await api('/api/naming');
    const labels={sequence:bi('序列','Sequence'),code:bi('码','Code'),task:bi('任务','Task')};
    const d=smallForm('naming-dialog',bi('默认命名规则','Naming rules'),`
        <p class="small muted">${bi('只影响后续新建的条目。点击字段插入，也可输入固定文字。手填名称优先，留空恢复内置规则。','Applies to new items. Click a field to insert it, or type fixed text. Explicit names take priority. Clear to use built-in names.')}</p>`+
        Object.entries(labels).map(([k,label])=>`<section class="rule-group">
          <label>${label}<input name="${k}" value="${esc(setup.rules[k]||'')}" placeholder="${esc(setup.defaults[k])}" maxlength="140" spellcheck="false"></label>
          <div class="field-list">${setup.fields[k].map(field=>`<button type="button" data-field="${field}">{${field}}</button>`).join('')}</div>
          <output id="example-${k}" class="small muted"></output></section>`).join(''));
    const f=d.querySelector('form'),rules=()=>Object.fromEntries(Object.keys(labels).map(k=>[k,f.elements[k].value.trim()]));
    let serial=0,timer;
    async function preview(){
        const ticket=++serial;
        const error=d.querySelector('.error');
        try{
            const result=await api('/api/naming',{rules:rules()});
            if(ticket!==serial||!d.open)return;
            error.textContent='';
            for(const [k,name] of Object.entries(result.examples))$('example-'+k).textContent=bi('示例 · ','Example · ')+name;
        }catch(e){
            if(ticket!==serial)return;
            error.textContent=e.message;
            d.querySelectorAll('output').forEach(out=>out.textContent='');
        }
    }
    d.oninput=()=>{serial++;clearTimeout(timer);timer=setTimeout(preview,240);};
    d.onclick=e=>{
        const btn=e.target.closest('[data-field]');
        if(!btn)return;
        const input=btn.closest('section').querySelector('input');
        input.setRangeText('{'+btn.dataset.field+'}',input.selectionStart,input.selectionEnd,'end');
        input.focus();d.oninput();
    };
    savePersonal(d,async()=>{await api('/api/naming',{rules:rules(),save:true});toast(bi('已更新命名规则','Naming rules saved'));});
    d.addEventListener('close',()=>clearTimeout(timer));
    await preview();
}
document.addEventListener('polar-account',()=>{
    $('edit-profile').insertAdjacentHTML('beforebegin',`<button id="naming-rules">${bi('命名规则','Naming rules')}</button>`);
    $('naming-rules').onclick=()=>editNaming().catch(e=>toast(e.message));
});

// The seed is always an exact decimal string, including at the browser boundary.
const seedView={mode:'batch',entries:new Map(),query:0};
function openSeedLibrary(mode='batch'){
    const d=$('seed-dialog');
    seedView.mode=mode;
    app.seedOffset=0;
    $('seed-search').value='';
    $('seed-search').placeholder=bi('种子、备注、序列、码、L=8…','Seed, note, sequence, code, L=8…');
    $('seed-preferences').innerHTML=`
        <label class="check"><input type="checkbox" id="seed-stars">${bi('只看收藏','Starred only')}</label>
        <label>${bi('排序','Sort by')}<select id="seed-order"><option value="recent">${bi('最近使用','Recent')}</option>
           <option value="frequent">${bi('使用次数','Most used')}</option><option value="seed">${bi('种子大小','Seed value')}</option></select></label>`;
    $('seed-preferences').onchange=()=>{app.seedOffset=0;loadSeeds();};
    seedView.query++;
    $('seed-list').replaceChildren();d.showModal();loadSeeds();
}

async function loadSeeds(){
    const token=++app.seedRequest;
    try{
        const args=new URLSearchParams({q:$('seed-search').value,offset:app.seedOffset,limit:20,
            starred:$('seed-stars')?.checked||false,order:$('seed-order')?.value||'recent'});
        const data=await api('/api/seeds?'+args);
        if(token!==app.seedRequest)return;
        if(!data.items.length&&app.seedOffset){app.seedOffset=0;return loadSeeds();}
        seedView.entries=new Map(data.items.map(s=>[s.seed,s]));
        $('seed-list').innerHTML=data.items.map(s=>`<article class="seed-entry" data-key="${esc(s.seed)}">
          <div class="seed-row">
            <button class="seed-choice" data-seed="${esc(s.seed)}" data-tip="${bi('使用这个种子，不自动配对','Use this seed without pairing')}">
              <strong>${esc(s.seed)}</strong>${s.note?`<span>${esc(s.note)}</span>`:''}
              <small>${esc(s.sequence_name)} · ${fmt(s.uses)}${bi(' 次使用',' uses')} · ${esc(new Date(s.last_used*1000).toLocaleDateString(uiLocale))}</small>
            </button>
            <div class="actions"><button data-star aria-pressed="${!!s.starred}" aria-label="${bi('收藏','Star')}" data-tip="${s.starred?bi('取消收藏','Unstar'):bi('收藏','Star')}">${s.starred?'★':'☆'}</button>
              <button data-edit>${bi('备注','Note')}</button>
              <button data-seed-history ${s.current_tasks?'':'disabled'}>${bi('任务','Tasks')} · ${s.current_tasks}</button>
            </div>
          </div><div class="seed-jobs" hidden></div>
        </article>`).join('')||`<p class="empty">${bi('没有符合条件的已用种子。','No matching seeds.')}</p>`;
        $('seed-page').textContent=bi(`${data.total} 个种子 · 第 ${1+app.seedOffset/20} 页`,`${data.total} seeds · Page ${1+app.seedOffset/20}`);
        $('seed-prev').disabled=!app.seedOffset;
        $('seed-next').disabled=app.seedOffset+20>=data.total;
    }catch(e){if(token===app.seedRequest)$('seed-list').textContent=e.message;}
}
async function seedHistory(host,seed,page=0){
    const args=new URLSearchParams({seed,offset:page*8,limit:8});
    const data=await api('/api/pairing/tasks?'+args);
    host.hidden=false;
    host.innerHTML=data.items.map((t,i)=>`<button data-use-job="${i}" class="stream-job">
        <strong>${esc(t.sequence)} · ${esc(t.name)}</strong>
        <small>${esc([t.note,`N${t.N} · K${t.K} · ${bi('净信息位','Payload')} ${t.payload} · ${t.snr} dB · L=${t.list_size}`,bi('流索引 ','Stream ')+t.rng_snr_index,
        fmt(t.frames)+bi(' 帧',' frames'),t.archived?bi('已归档','Archived'):''].filter(Boolean).join(' · '))}</small>
        <span>${seedView.mode==='batch'?bi('用作基线','Use as baseline'):bi('设为 A','Set as A')}</span></button>`).join('')+
        (data.total>8?`<div class="actions"><button data-page="${page-1}" ${page?'':'disabled'}>${bi('上页','Previous')}</button>
            <span>${page+1} / ${Math.ceil(data.total/8)}</span><button data-page="${page+1}" ${(page+1)*8>=data.total?'disabled':''}>${bi('下页','Next')}</button></div>`:'');
    host.onclick=e=>{
        const b=e.target.closest('button');
        if(!b)return;
        e.stopPropagation();
        if('page' in b.dataset){seedHistory(host,seed,+b.dataset.page).catch(e=>toast(e.message));return;}
        const task=data.items[+b.dataset.useJob];
        if(!task)return;
        $('seed-dialog').close();
        if(seedView.mode==='batch')inheritBaseline(task);
        else {$('pair-a').value=task.id;$('pair-b').value='';refreshCandidates();}
    };
}

function applySeed(seed){
    const f=$('batch-form');
    f.elements.seed.value=String(seed);
    f.elements.baseline_task.value='';
    updateBaseline();
    f.elements.seed.dispatchEvent(new Event('input',{bubbles:true}));
}
function inheritBaseline(t){
    const f=$('batch-form');
    applySeed(t.seed);
    f.elements.baseline_task.value=t.id;updateBaseline();
    $('baseline-info').textContent=`${t.sequence} · ${t.name} · ${bi('流索引','Stream')} ${t.rng_snr_index} · ${bi('提交块','Chunk')} ${t.chunk_size} · ${bi('批量','Batch')} ${t.batch_size}`;
    $('baseline-info').hidden=false;
}
$('seed-list').onclick=async event=>{
    const btn=event.target.closest('button'),row=btn?.closest('.seed-entry');
    if(!row)return;
    const seed=row.dataset.key,item=seedView.entries.get(seed);
    try{
        if(btn.hasAttribute('data-seed')){
            if(seedView.mode==='pair'){await seedHistory(row.lastElementChild,seed);return;}
            if(typeof seedView.mode==='function')seedView.mode(seed);else applySeed(seed);
            $('seed-dialog').close();
        }else if(btn.hasAttribute('data-star')){
            btn.disabled=true;
            await api('/api/seeds/'+seed+'/preference',{starred:!item.starred});
            await loadSeeds();
        }else if(btn.hasAttribute('data-edit'))noteEditor('seeds',seed,item);
        else if(btn.hasAttribute('data-seed-history')){
            const host=row.lastElementChild;
            if(host.hidden)await seedHistory(host,seed);else host.hidden=true;
        }
    }catch(e){toast(e.message);}
    finally{btn.disabled=false;}
};
$('seed-history').onclick=()=>openSeedLibrary();
$('seed-prev').onclick=()=>{app.seedOffset=Math.max(0,app.seedOffset-20);loadSeeds();};
$('seed-next').onclick=()=>{app.seedOffset+=20;loadSeeds();};

const batchStream=$('batch-form').elements;
batchStream.baseline_task.closest('label').insertAdjacentHTML('afterend',
    '<div class="baseline-line"><small id="baseline-info" hidden></small><button id="baseline-copy" type="button" hidden></button></div>');
function updateBaseline(){
    const id=batchStream.baseline_task.value.trim();
    $('baseline-info').hidden=true;
    $('baseline-copy').hidden=!id;
    $('baseline-copy').textContent=bi('套用基线的信噪比、信道与批量','Apply SNR, channel and batching');
    $('baseline-copy').dataset.tip=bi('保留选码和译码器，使用基线的单点采样条件。','Keep code and decoder choices. Use the baseline’s sampling settings.');
}
batchStream.baseline_task.addEventListener('input',updateBaseline);
batchStream.seed.addEventListener('input',()=>{
    if(!batchStream.baseline_task.value)return;
    batchStream.baseline_task.value='';updateBaseline();
});
$('batch-form').addEventListener('reset',()=>queueMicrotask(updateBaseline));
$('baseline-copy').onclick=async()=>{
    const id=batchStream.baseline_task.value.trim();
    try{
        const item=await api('/api/tasks/'+encodeURIComponent(id));
        if(batchStream.baseline_task.value.trim()!==id)return;
        const c=item.config;
        batchStream.seed.value=c.seed;
        batchStream.snr_mode.value='points';batchStream.snrs.value=c.snrs[0];
        for(const key of ['batch_size','chunk_size'])if(batchStream[key])batchStream[key].value=c[key];
        channelInput('channel_mode').value='single';
        fillChannel(c.channel);contextFields();batchCount();
        $('baseline-info').textContent=`${item.name} · ${bi('流索引','Stream')} ${c.rng_snr_index??0} · N${c.N} · ${bi('净信息位','Payload')} ${c.payload}`;
        $('baseline-info').hidden=false;
    }catch(e){$('batch-error').textContent=e.message;}
};

$('pair-compare').insertAdjacentHTML('beforebegin','<button type="button" id="seed-from-pair">从种子库选 A</button> <button type="button" id="pair-find">查找同流任务</button><div id="pair-suggestions" hidden></div>');
$('seed-from-pair').onclick=()=>openSeedLibrary('pair');
$('pair-find').onclick=()=>refreshCandidates();
$('pair-a').oninput=()=>{seedView.query++;$('pair-suggestions').hidden=true;$('pair-result').textContent='';};
$('pair-b').oninput=()=>{$('pair-result').textContent='';};
async function refreshCandidates(page=0){
    const host=$('pair-suggestions'),id=$('pair-a').value.trim(),ticket=++seedView.query;
    host.hidden=false;
    host.textContent=id?bi('正在核对采样条件…','Checking stream settings…'):bi('请先选择任务 A。','Select task A first.');
    if(!id)return;
    try{
        const data=await api('/api/pairing/tasks?'+new URLSearchParams({baseline:id,compatible:true,offset:8*page,limit:8}));
        if(ticket!==seedView.query)return;
        host.innerHTML=`<p class="small muted">${data.total?
            bi('采样条件匹配。比较时将再次检查逐帧边界。归档数据需先恢复或重建。','Matching stream settings. Comparison checks the frame boundaries. Restore archived frames first.'):
            bi('没有其他同流任务。新建任务时可沿用此基线，并套用它的采样条件。','No matching stream. Select this baseline and apply its sampling settings when creating a task.')}</p>`+
            data.items.map(t=>`<button class="stream-job" data-candidate="${esc(t.id)}" ${t.archived?'disabled':''}>
               <strong>${esc(t.sequence+' · '+t.name)}</strong><small>${esc([t.note,t.decoder,fmt(t.frames)+bi(' 帧',' frames')].filter(Boolean).join(' · '))}</small>
               <span>${t.archived?bi('待恢复','Archived'):bi('设为 B','Set as B')}</span></button>`).join('')+
            (data.total>8?`<div class="actions"><button data-p="${page-1}" ${page?'':'disabled'}>${bi('上页','Previous')}</button><span>${page+1} / ${Math.ceil(data.total/8)}</span>
            <button data-p="${page+1}" ${(page+1)*8>=data.total?'disabled':''}>${bi('下页','Next')}</button></div>`:'');
        host.onclick=e=>{
            const b=e.target.closest('button');
            if(!b)return;
            if(b.dataset.p!=null){refreshCandidates(+b.dataset.p);return;}
            $('pair-b').value=b.dataset.candidate;$('pair-result').textContent='';host.hidden=true;$('pair-compare').focus();
        };
    }catch(e){if(ticket===seedView.query)host.textContent=e.message;}
}


// Short local histories are keyed by task and never enter scientific snapshots.
const liveRates=new Map();
function observeRates(task){
    const p=task.points[0];
    if(!p.frames)return;
    if(!liveRates.has(task.id)&&liveRates.size>=600)liveRates.delete(liveRates.keys().next().value);
    let history=liveRates.get(task.id)||[];
    const last=history.at(-1);
    if(last?.n===p.frames)return;
    if(last?.n>p.frames)history=[];
    history.push({n:p.frames,FER:p.FER,BER:p.ber_complete?p.BER:null});
    if(history.length>60)history.shift();
    liveRates.set(task.id,history);
}

function showRateHistory(t){
    observeRates(t);
    const history=liveRates.get(t.id)||[];
    let box=$('rate-history');
    if(!box){
        box=document.createElement('div');
        box.id='rate-history';$('task-stats').before(box);
    }
    box.hidden=history.length<2;
    if(box.hidden)return;
    const lines=['FER','BER'].map(field=>{
        const a=history.filter(r=>Number.isFinite(r[field]));
        if(a.length<2)return '';
        const first=a[0],last=a.at(-1),low=Math.min(...a.map(r=>r[field])),high=Math.max(...a.map(r=>r[field]));
        const points=a.map(r=>((r.n-first.n)*184/(last.n-first.n)+3).toFixed(1)+','+(low===high?18:33-30*(r[field]-low)/(high-low)).toFixed(1)).join(' ');
        return `<div class="rate-history-item"><strong>${field} · ${sci(last[field])}</strong>
            <svg viewBox="0 0 190 36" role="img" aria-label="${field} ${sci(first[field])} → ${sci(last[field])}">
               <polyline points="${points}" fill="none" stroke="currentColor" stroke-width="1.7"/></svg>
            <small>${bi('范围','Range')} ${sci(low)} – ${sci(high)}</small></div>`;
    }).join('');
    htmlIfChanged(box,lines+`<small>${bi('最近可见的累计估计 · 各自纵轴 · 已提交帧 ','Recent cumulative estimates · Independent Y scales · Committed frames ')}${fmt(history[0].n)} – ${fmt(history.at(-1).n)}</small>`);
}

const scopedPlot={pending:false,at:0};
$('compare-curves').insertAdjacentHTML('beforebegin',
    '<div id="curve-tools" class="actions"><button id="curve-add-shown">选择筛选结果</button><button id="curve-drop-shown">取消选择筛选结果</button><label class="check"><input type="checkbox" id="curve-watch"> 跟踪运行中的曲线</label><span class="small muted" id="curve-count"></span></div>');
function curveCount(){
    const all=[...app.comparison,...app.imported];
    const selected=all.filter(c=>app.curveSelection.has(c.id));
    const visible=$('compare-curves').querySelectorAll('input[data-compare]:checked').length;
    $('curve-count').textContent=bi('已选 ','Selected ')+fmt(selected.length)+' / '+fmt(all.length)+
        (selected.length>visible?bi(' · 筛选外 ',' · Outside filter ')+(selected.length-visible):'')+
        (scopedPlot.at&&$('curve-watch').checked?' · '+new Date(scopedPlot.at).toLocaleTimeString(uiLocale):'');
}
function toggleCurrentCurves(enabled){
    for(const e of $('compare-curves').querySelectorAll('input[data-compare]')){
        e.checked=enabled;
        enabled?app.curveSelection.add(e.dataset.compare):app.curveSelection.delete(e.dataset.compare);
    }
    curveCount();drawChart();
}
$('curve-add-shown').onclick=()=>toggleCurrentCurves(true);
$('curve-drop-shown').onclick=()=>toggleCurrentCurves(false);
$('compare-curves').addEventListener('change',()=>queueMicrotask(curveCount));
async function watchCurves(){
    if(document.hidden||app.view!=='plots'||!app.csrf||!$('curve-watch').checked||!app.comparison.length||scopedPlot.pending)return;
    const active=s=>['running','queued','pausing','initial_done'].includes(s);
    if(!app.comparison.some(c=>c.points.some(p=>active(p.task_status)))&&
        !app.sequences.some(s=>app.plotSequences.has(s.id)&&active(s.status)))return;
    const token=app.plotRequest;
    scopedPlot.pending=true;
    try{
        const data=await api('/api/plot-curves?'+new URLSearchParams({sequences:[...app.plotSequences].join(',')}));
        if(app.view!=='plots'||token!==app.plotRequest||!$('curve-watch').checked)return;
        const changed=data.length!==app.comparison.length||data.some((c,i)=>app.comparison[i].id!==c.id||c.points.length!==app.comparison[i].points.length);
        app.comparison=data;scopedPlot.at=Date.now();
        if(changed){populateCodeFilters('curve',data);renderScopedCurves();}
        curveCount();drawChart();
    }catch(e){
        $('curve-watch').checked=false;$('plot-curve-hint').textContent=e.message;
    }finally{scopedPlot.pending=false;}
}
$('curve-watch').onchange=()=>{if($('curve-watch').checked)watchCurves();curveCount();};
setInterval(watchCurves,3500);
