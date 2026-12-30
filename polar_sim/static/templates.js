'use strict';

// A template holds only an experiment recipe. Launching always rechecks the
// current account, program pins, code hashes and the expanded task grid.
const templateState={items:[],request:0,loaded:false};
const templateText=t=>bi(t.name,t.name_en||t.name);
const templateNote=t=>bi(t.note,t.note_en||t.note)||'';
const templateType=t=>t.task_type==='comparison'?bi('对比','Comparison'):bi('统计','Statistics');
const templatePath=t=>'/api/templates/'+encodeURIComponent(t.id);
const recipeBase=r=>r.common||r.config||{};
const recipeHasWave=r=>!!(recipeBase(r).waveform||r.variants?.some(a=>a.waveform));
const recipeUsesCode=r=>!('source_bits' in recipeBase(r))&&!r.variants?.some(a=>'source_bits' in a);
const templateLabels=()=>({
    code_ids:bi('选择码','Codes'),list_sizes:bi('列表大小 L','List sizes L'),source_bits:bi('源比特数','Source bits'),
    snrs:'Eb/N₀',seed:bi('种子','Seed'),budget:bi('帧数与停止条件','Budget & stopping'),batch:bi('批量和提交块','Batch & chunk'),
    timing:bi('计时设置','Timing'),metrics:bi('关注统计量','Metric selection'),
    waveform_parameters:bi('波形参数','Waveform settings'),decoder_parameters:bi('译码器参数','Decoder settings'),
    channel_parameters:bi('信道参数','Channel settings')
});
function templateJSON(item){
    const {schema_version,recipe,editable,pins}=item;
    return {schema_version,name:templateText(item),note:templateNote(item),recipe,editable,pins};
}
function templateMatch(t,q){
    return matchesWords(q,t.name,t.name_en,t.id,t.note,t.note_en,templateType(t),t.programs.join(' '),t.metrics.join(' '),t.axis);
}
async function loadTemplates(){
    const id=++templateState.request;
    const {items,errors}=await api('/api/templates');
    if(templateState.request!==id)return;
    templateState.items=items;
    templateState.errors=errors;
    templateState.loaded=true;
    if(app.view==='templates')renderTemplates();
}
function templateFlow(recipe){
    const c=recipeBase(recipe),arms=recipe.variants||[],wave=recipeHasWave(recipe);
    const names=key=>[...new Set((arms.length?arms:[{}]).map(a=>{
        const x=a[key]||c[key],id=key==='decoder'?x:x?.model;
        return id==='hard_bits'?'':library.items.find(p=>p.kind===key&&p.id===id)?.name||id;
    }).filter(Boolean))].join(' / ');
    const chain=[recipeUsesCode(recipe)?bi('码库','Codes'):bi('源比特','Raw bits')];
    if(wave)chain.push(names('waveform'));
    chain.push(recipe.channels?recipe.channels.map(x=>x.model).join(' / '):names('channel')||(wave?'I/Q AWGN':'AWGN'));
    if(names('decoder')||(recipeUsesCode(recipe)&&c.decoder!=='hard_bits'))chain.push(names('decoder')||'SCL');
    chain.push(templateType(recipe));
    return `<div class="tpl-flow">${chain.filter(Boolean).map(x=>`<span>${esc(x)}</span>`).join('<i aria-hidden="true">→</i>')}</div>`;
}
function renderTemplates(){
    const q=$('tpl-query').value,src=$('tpl-scope').value,type=$('tpl-type').value;
    const filtered=templateState.items.filter(t=>t.archived===(src==='archive')&&
        (src!=='mine'||!t.builtin)&&(src!=='builtin'||t.builtin)&&(!type||type===t.task_type)&&templateMatch(t,q));
    const cards=filtered.sort((a,b)=>Number(a.builtin)-Number(b.builtin)||(b.updated||0)-(a.updated||0));
    const bad=templateState.errors||[];
    $('tpl-status').textContent=fmt(cards.length)+bi(' 个模板 · 模板只保存设置，复制和修改不影响已创建的任务。',(cards.length===1?' template':' templates')+' · Editing a recipe leaves existing jobs unchanged.')+
        (bad.length?bi(' 无法读取 ',' Unreadable ')+bad.join(', '):'');
    $('tpl-list').innerHTML=cards.map(t=>`<article class="tpl-card panel" data-tpl="${esc(t.id)}">
        <header><span>${t.builtin?bi('内置模板','Built-in'):tr('我的模板')} · r${t.revision}</span><small class="${t.task_type}">${templateType(t)}${t.axis?' · '+esc(axisTitle(t.axis)):''}</small></header>
        <h3>${esc(templateText(t))}</h3><p>${esc(templateNote(t))}</p>
        <div class="tpl-badges">${t.programs.filter(k=>k!=='hard_bits').map(k=>`<span>${esc(library.items.find(p=>p.id===k)?.name||k)}</span>`).join('')}</div>
        <div class="tpl-keys">${esc(t.editable.map(k=>templateLabels()[k]).join(' · ')||bi('全部固定','Fixed inputs'))}</div>
        <footer>${t.archived?`<button data-tpl-act="restore">${bi('恢复','Restore')}</button>`:`
            <button data-tpl-act="use" class="primary">${app.account?.can_run?bi('使用模板','Use template'):bi('预览','Preview')}</button>
            <button data-tpl-act="${t.builtin?'copy':'edit'}">${t.builtin?bi('复制并编辑','Customize'):bi('编辑','Edit')}</button>`}
            <button data-tpl-act="details" aria-label="${bi('查看设置、版本和导出','View setup, revisions and export')}" data-tip="${bi('查看设置、版本和导出','View setup, revisions and export')}">${bi('详情','Details')}</button>
        </footer></article>`).join('')||`<p class="panel empty">${bi('没有匹配的模板。试试其他关键词或新建模板。','No matching templates. Try another search or create one.')}</p>`;
}
function templateReset(){
    templateState.request++;templateState.items=[];templateState.loaded=false;
    $('tpl-query').value='';$('tpl-scope').value='';$('tpl-type').value='';
    $('tpl-list').replaceChildren();$('tpl-status').textContent='';
}
document.addEventListener('polar-account',templateReset);
document.addEventListener('polar-language',()=>{if(app.view==='templates')renderTemplates();});
$('tpl-query').oninput=renderTemplates;
$('tpl-scope').onchange=renderTemplates;
$('tpl-type').onchange=renderTemplates;
$('tpl-choose').onclick=async()=>{
    const b=$('tpl-choose');
    b.disabled=true;
    try{
        await loadTemplates();
        const form=$('sequence-form').elements,values={name:form.name.value,priority:+form.priority.value,note:form.note.value,description:form.description.value};
        const d=smallForm('tpl-picker',tr('从模板创建'),`<input type="search" autofocus placeholder="${tr('搜索模板')}" aria-label="${tr('搜索模板')}"><div class="tpl-options"></div>`,tr('仿真模板'));
        d.querySelector('form').onsubmit=e=>{e.preventDefault();d.close();$('sequence-dialog').close();view('templates');};
        const list=d.querySelector('.tpl-options'),query=d.querySelector('[type=search]');
        function paint(){
            const results=templateState.items.filter(t=>!t.archived&&templateMatch(t,query.value)).sort((a,b)=>Number(a.builtin)-Number(b.builtin));
            list.innerHTML=results.map(t=>`<button type="button" data-tpl="${esc(t.id)}">
                <strong>${esc(templateText(t))}</strong><small>${templateType(t)} · ${esc(templateNote(t)||t.programs.join(' / '))}</small>
            </button>`).join('')||`<p class="empty">${bi('未找到匹配项','No matches')}</p>`;
        }
        query.oninput=paint;paint();
        list.onclick=async e=>{
            const option=e.target.closest('[data-tpl]');
            if(!option)return;
            option.disabled=true;
            try{
                const item=await api('/api/templates/'+option.dataset.tpl);
                if(!d.open)return;
                d.close();$('sequence-dialog').close();
                useTemplate(item,values);
            }catch(err){d.querySelector('.error').textContent=err.message;}
            finally{option.disabled=false;}
        };
    }catch(e){$('sequence-error').textContent=e.message;}
    finally{b.disabled=false;}
};
function templateDetails(item){
    const d=smallForm('tpl-info',bi('流程与版本','Workflow & revisions'),`
        <label>${bi('查看历史版本','View revision')}<select name="revision"></select></label>
        <section id="tpl-version"></section>
        <div class="actions"><button type="button" data-export>${icon('download')} JSON</button>
        <button type="button" data-copy>${bi('另存副本','Save a copy')}</button>
        ${item.builtin||item.archived?'':`<button type="button" data-revert hidden>${bi('以此版本编辑','Edit from here')}</button>
        <button type="button" data-archive>${bi('归档模板','Archive template')}</button>`}</div>`,tr('从模板创建'));
    const form=d.querySelector('form'),select=form.elements.revision,err=d.querySelector('.error'),use=form.querySelector('[type=submit]');
    use.hidden=item.archived;
    select.replaceChildren(...item.history.slice().reverse().map(t=>new Option('r'+t.revision+' · '+(item.builtin?templateText(item):t.name)+(t.updated?' · '+new Date(1000*t.updated).toLocaleString(uiLocale):''),t.revision)));
    select.disabled=item.builtin;
    function paint(){
        $('tpl-version').innerHTML=`<h3>${esc(templateText(item))}</h3><p>${esc(templateNote(item))}</p>
            ${templateFlow(item.recipe)}<p>${bi('每次可改','Editable inputs')} · ${esc(item.editable.map(k=>templateLabels()[k]).join(' / ')||'—')}</p>
            <p>${esc(item.pins.map(p=>p.id+'@'+p.version).join(' · '))}</p>
            <details><summary>${bi('查看完整设置','Full recipe')}</summary><pre>${esc(JSON.stringify(item.recipe,null,2))}</pre></details>`;
        if(form.querySelector('[data-revert]'))form.querySelector('[data-revert]').hidden=item.revision===item.latest;
    }
    paint();
    select.onchange=async()=>{
        const rev=+select.value;
        try{
            const value=await api(templatePath(item)+'?revision='+rev);
            if(d.open&&+select.value===rev){item=value;paint();}
        }catch(e){err.textContent=e.message;select.value=item.revision;}
    };
    form.querySelector('[data-export]').onclick=()=>downloadBlob(new Blob([JSON.stringify(templateJSON(item),null,2)],{type:'application/json'}),item.id+'-r'+item.revision+'.json');
    form.querySelector('[data-copy]').onclick=()=>{d.close();templateEditor(item,true);};
    if(form.querySelector('[data-revert]')){
        form.querySelector('[data-revert]').onclick=()=>{d.close();templateEditor(item,false);};
        form.querySelector('[data-archive]').onclick=async()=>{
            try{
                await api(templatePath(item)+'/availability',{revision:item.latest,archived:true});
                d.close();await loadTemplates();toast(bi('已归档，可在「已归档」中恢复。','Archived. Restore from the Archived filter.'));
            }catch(e){err.textContent=e.message;}
        };
    }
    form.onsubmit=e=>{e.preventDefault();if(!item.archived){d.close();useTemplate(item);}};
}
$('tpl-list').onclick=async e=>{
    const b=e.target.closest('[data-tpl-act]');if(!b)return;
    b.disabled=true;
    try{
        const item=await api('/api/templates/'+b.closest('[data-tpl]').dataset.tpl);
        switch(b.dataset.tplAct){
            case 'restore':
                await api(templatePath(item)+'/availability',{revision:item.revision,archived:false});
                $('tpl-scope').value='mine';await loadTemplates();break;
            case 'details':templateDetails(item);break;
            case 'use':useTemplate(item);break;
            case 'copy':case 'edit':templateEditor(item,item.builtin);break;
        }
    }catch(err){toast(err.message);}
    finally{b.disabled=false;}
};
$('tpl-import').onclick=()=>$('tpl-file').click();
$('tpl-file').onchange=async e=>{
    const file=e.target.files[0];e.target.value='';if(!file)return;
    try{
        if(file.size>256*1024)throw Error(bi('文件过大，请选择模板 JSON。','Choose a smaller template JSON file.'));
        const raw=JSON.parse((await file.text()).replace(/^\uFEFF/,''));
        const {definition}=await api('/api/templates/check',raw);
        templateEditor(definition,true);
    }catch(err){toast(err.message);}
};
async function deriveTemplate(task){
    try{
        const draft=await api('/api/templates/from-sequence',{sequence_id:app.selected,task_id:task});
        templateEditor(draft,true);
    }catch(e){toast(e.message);}
}
$('detail-template').onclick=()=>deriveTemplate();
document.addEventListener('click',e=>{const button=e.target.closest('[data-task-template]');if(button)deriveTemplate(button.dataset.taskTemplate);});
$('tpl-new').onclick=()=>templateEditor();

function tplSpec(recipe,kind){
    const c=recipeBase(recipe),ref=c[kind];
    const id=kind==='decoder'?c.decoder:ref?.model,version=kind==='decoder'?c.decoder_version:ref?.version;
    return library.items.find(p=>p.kind===kind&&p.id===id&&(!version||p.version===version));
}
function tplCompatible(recipe){
    const c=recipeBase(recipe);
    const refs=(recipe.variants||[{}]).map(v=>({...c,...v})).filter(t=>t.decoder!=='hard_bits')
        .map(x=>tplSpec({config:{decoder:'scl_fast',...x}},'decoder'));
    return app.codes.filter(code=>refs.every(p=>p?.families?.includes(code.family||'polar')));
}
function tplCodePicker(root,items,selected,multiple,optional){
    const selectedKeys=new Set(selected.filter(Boolean));
    const q=root.querySelector('[type=search]'),list=root.querySelector('.tpl-code-list'),status=root.querySelector('output');
    const old=[...selectedKeys].filter(key=>!items.some(c=>c.code_hash===key));
    function count(){
        status.textContent=(selectedKeys.size?bi('已选 ','Selected ')+selectedKeys.size:optional?
            bi('使用时再选码','Choose at launch'):bi('请选择码','Choose a code'))+
            (old.some(k=>selectedKeys.has(k))?bi(' · 已失效，请重选',' · Missing selection, reselect a code'):'');
    }
    function paint(){
        const results=items.filter(c=>matchesWords(q.value,c.name,c.family,c.code_hash,c.metadata?.note,'N'+c.N,'K'+c.K,'N='+c.N,'K='+c.K));
        list.innerHTML=results.map(c=>`<label data-tip="${esc(codeOption(c))}"><input name="tpl_codes" type="${multiple?'checkbox':'radio'}" value="${esc(c.code_hash)}" ${selectedKeys.has(c.code_hash)?'checked':''}>
        <span><strong>${esc(c.name)}</strong><small>${esc(c.family)} · N${c.N} K${c.K} · ${esc(c.metadata?.note||c.code_hash.slice(0,12))}</small></span></label>`).join('')||
            `<small class="muted">${items.length?bi('没有匹配项','No matches'):bi('码库中没有兼容码，请先在码生成器创建。','No compatible code. Create one in the generator.')}</small>`;
        count();
    }
    list.onchange=e=>{
        const code=e.target.value;
        if(!multiple)selectedKeys.clear();
        for(const missing of old)selectedKeys.delete(missing);
        if(e.target.checked)selectedKeys.add(code);else selectedKeys.delete(code);
        count();
    };
    q.oninput=paint;
    root.querySelector('[data-clear]').onclick=()=>{
        selectedKeys.clear();paint();root.dispatchEvent(new Event('change',{bubbles:true}));
    };
    paint();
    return ()=>[...selectedKeys];
}
function tplCodesMarkup(){
    return `<section class="tpl-codes wf-block"><div class="wf-title"><h3>${tr('构造码库')}</h3><output></output>
        <button type="button" data-clear>${bi('清空选择','Clear selection')}</button></div>
        <input type="search" placeholder="${bi('按名称、N、K、指纹或备注筛选','Filter by name, N, K, hash or note')}" aria-label="${bi('查找码','Find codes')}">
        <div class="tpl-code-list"></div></section>`;
}
function tplNumbers(value){
    const parts=value.trim().split(/[,，\s]+/);
    const list=parts.map(Number);
    if(!value.trim()||list.some(x=>!Number.isInteger(x)||x<1||x>1024)||new Set(list).size!==list.length)
        throw Error(bi('L 需要 1～1024 的不重复整数。','Use distinct integers between 1 and 1024 for L.'));
    return list;
}
function tplInput(key,title,value,limits=''){
    return `<label>${title}<input required name="${key}" ${limits} value="${esc(value)}"></label>`;
}
function tplInt(key,title,value,min=1,max=1e12){
    return tplInput(key,title,value,`type="number" min="${min}" max="${max}"`);
}
function tplSampling(r,keys){
    const c=recipeBase(r),has=k=>keys.includes(k),stop=c.adaptive!==false,compare=!!r.common;
    const num=(key,title,fallback,max=1e12)=>tplInt(key,title,c[key]??fallback,1,max);
    return `<div class="wf-line tpl-main">
        ${has('source_bits')?num('source_bits',bi('源比特 / 帧','Source bits / frame'),128,16384):''}
        ${has('list_sizes')?tplInput('list_sizes',bi('列表大小 L · 可多选','List sizes L'),(r.list_sizes||[1]).join(', '),'placeholder="1, 4, 8"'):''}
        ${has('snrs')?tplInput('snrs',bi('Eb/N₀ (dB) · 逗号分隔','Eb/N₀ (dB) · comma-separated'),(c.snrs||[1.5,2,2.5]).join(', ')):''}
        ${has('budget')?num('max_frames',bi('每点帧数上限','Max frames / point'),compare?10000:2e7):''}
        ${has('seed')?`<div class="tpl-seed">${tplInput('seed',bi('随机种子','Seed'),c.seed??'724','inputmode="numeric" pattern="[0-9]{1,19}"')}
            <button type="button" data-seed-open data-tip="${bi('从历史或收藏中选择种子，不会自动匹配采样配置。','Reuse a recent or starred seed. Stream settings are not copied.')}">${bi('种子库','Seeds')}</button></div>`:''}
        ${has('budget')&&!compare?`<label>${bi('停止条件','Stopping rule')}<select name="stopping">
            <option value="fixed" ${stop?'':'selected'}>${bi('固定帧数','Fixed frames')}</option>
            <option value="relative" ${stop&&c.stop_rule!=='fer_upper'?'selected':''}>${bi('FER 相对半宽','Relative FER half-width')}</option>
            <option value="fer_upper" ${stop&&c.stop_rule==='fer_upper'?'selected':''}>${bi('FER 置信上界','FER upper bound')}</option></select></label>`:''}
        </div>
        ${has('budget')&&!compare?`<div class="wf-line tpl-stopping">
            ${num('min_frames',bi('最小帧数','Minimum frames'),1000)}
            ${tplInput('alpha','α',c.alpha??.05,'type="number" min="0.00000001" max=".99999999" step="any"')}
            ${tplInput('relative_halfwidth',bi('相对半宽','Relative half-width'),c.relative_halfwidth??.2,'type="number" step="any" min=".00001" max=".99999"')}
            ${tplInput('fer_target',bi('目标 FER','FER target'),c.fer_target??.001,'type="number" step="any" min="0" max="1"')}
            <label class="check"><input type="checkbox" name="auto_extend" ${c.auto_extend?'checked':''}>${bi('未达精度时扩展','Extend if needed')}</label>
            ${num('extended_max_frames',bi('扩展上限','Extended cap'),5e7)}</div>`:''}
        ${has('batch')||has('timing')?`<details class="tpl-advanced"><summary>${bi('批处理与计时','Batching & timing')}</summary><div class="wf-line">
            ${has('batch')?num('chunk_size',bi('提交块帧数','Chunk frames'),1000,1000000)+num('batch_size',bi('批量帧数','Batch frames'),100,1000000):''}
            ${has('timing')?tplInt('warmup',bi('译码预热次数','Decoder warm-ups'),c.timing?.warmup??1,0,10)+tplInt('repeats',bi('译码测量次数','Timed decoder runs'),c.timing?.repeats??3,1,20):''}
        </div></details>`:''}`;
}
function tplBindSampling(form){
    const f=form.elements;
    if(f.source_bits)f.source_bits.min=2;
    const btn=form.querySelector('[data-seed-open]');
    if(btn)btn.onclick=()=>openSeedLibrary(seed=>{
        f.seed.value=seed;f.seed.dispatchEvent(new Event('input',{bubbles:true}));
    });
    function reconcile(){
        if(!f.stopping)return;
        const fixed=f.stopping.value==='fixed';
        form.querySelector('.tpl-stopping').hidden=fixed;
        for(const input of form.querySelectorAll('.tpl-stopping input')){
            const hidden=fixed||input.name==='fer_target'&&f.stopping.value!=='fer_upper'||
                input.name==='relative_halfwidth'&&f.stopping.value!=='relative'||
                input.name==='extended_max_frames'&&!f.auto_extend.checked;
            input.disabled=hidden;
            input.closest('label').hidden=hidden;
        }
    }
    if(f.stopping){f.stopping.onchange=reconcile;f.auto_extend.onchange=reconcile;}
    reconcile();
    return ()=>{
        const values={};
        if(f.list_sizes)values.list_sizes=tplNumbers(f.list_sizes.value);
        if(f.source_bits)values.source_bits=+f.source_bits.value;
        if(f.snrs)values.snrs=snrValues(f.snrs.value);
        if(f.seed)values.seed=f.seed.value.trim();
        if(f.chunk_size)values.batch={chunk_size:+f.chunk_size.value,batch_size:+f.batch_size.value};
        if(f.warmup)values.timing={warmup:+f.warmup.value,repeats:+f.repeats.value};
        if(f.max_frames){
            const budget=values.budget={max_frames:+f.max_frames.value};
            if(f.stopping){
                budget.adaptive=f.stopping.value!=='fixed';
                if(budget.adaptive){
                    budget.stop_rule=f.stopping.value;budget.alpha=+f.alpha.value;
                    budget.min_frames=+f.min_frames.value;budget.auto_extend=f.auto_extend.checked;
                    budget.extended_max_frames=budget.auto_extend?+f.extended_max_frames.value:budget.max_frames;
                    if(f.stopping.value==='fer_upper')budget.fer_target=+f.fer_target.value;
                    else budget.relative_halfwidth=+f.relative_halfwidth.value;
                }
            }
        }
        return values;
    };
}
function templateSamples(){
    return `<div class="tpl-samples" data-template-preview>
        <span class="small muted" data-sample-layout></span>
        <div class="sample-actions">${sampleVariantField()}
        <button type="button" data-tpl-bits disabled data-tip="${bi('查看第一个点的首批比特与 LLR。预览不创建任务。','Inspect bits and LLR from the first point without creating a job.')}">${bi('比特预览','Inspect bits')}</button>
        <button type="button" data-tpl-iq hidden disabled data-tip="${bi('查看收发波形、星座，或下载采样 NPZ。','View I/Q and the constellation or download NPZ samples.')}">${bi('预览波形','Preview I/Q')}</button>
        </div></div>`;
}
function bindTemplateSamples(host,preview){
    if(!host)return ()=>{};
    const arm=host.querySelector('[data-sample-variant]'),layout=host.querySelector('[data-sample-layout]');
    const bits=host.querySelector('[data-tpl-bits]'),iq=host.querySelector('[data-tpl-iq]');
    let current=null;
    function paint(){
        const x=current.comparison?.variants[+arm.value]||current.examples[0].config;
        const g=x.geometry||x.channel?.geometry;
        iq.hidden=!g;
        layout.textContent=(g?[fmt(g.samples)+bi(' 采样/帧',' samples/frame'),
            g.pad_bits!=null?fmt(g.pad_bits)+bi(' 填充位',' filler bits'):'']:
            ['N = '+fmt(x.N),bi('净信息位 ','Payload ')+fmt(x.payload)]).filter(Boolean).join(' · ');
    }
    function inspect(show){
        if(!current)return;
        const request={...current.sample_request,frames:8};
        if(current.comparison)request.variant=+arm.value;
        preview(show,request);
    }
    arm.addEventListener('change',()=>{if(current)paint();});
    bits.onclick=()=>inspect(bitTrace);
    iq.onclick=()=>inspect(signalTrace);
    return data=>{
        current=data?.sample_request?data:null;
        bits.disabled=iq.disabled=arm.disabled=!current;
        if(!current){layout.textContent='—';return;}
        sampleVariants(arm,data.comparison);
        paint();
    };
}
function tplValidate(d,read,check,apply,finish){
    const form=d.querySelector('form'),footer=d.querySelector('.dialog-footer'),error=form.querySelector('.dialog-body>.error');
    const submit=footer.querySelector('[type=submit]');
    footer.prepend(error);
    footer.insertAdjacentHTML('afterbegin','<div role="status" class="tpl-count"></div>');
    const label=footer.querySelector('.tpl-count');
    let serial=0,timeout,ready,busy=false;
    const samples=bindTemplateSamples(d.querySelector('[data-template-preview]'),(show,request)=>{
        if(!ready||busy)return;
        try{
            if(JSON.stringify(read())!==ready.signature){schedule();return;}
            show(request);
        }catch(err){error.textContent=err.message;}
    });
    async function update(seq){
        try{
            const body=read(),checked=await check(body);
            if(!d.open||seq!==serial)return;
            const result=checked.preview||checked;
            const count=fmt(result.tasks_count)+bi(' 个任务',result.tasks_count===1?' job':' jobs');
            const cap=fmt(result.max_frames||result.total_frames)+bi(' 帧',' frames');
            label.textContent=(checked.open_code?bi('示例码预检 · ','Example code · '):'')+count+' · '+bi('最多 ','Up to ')+cap;
            if(apply(checked)===false){schedule();return;}
            if(result.invalid_metrics?.length)throw Error(bi('不可用统计量 ','Unavailable metrics ')+result.invalid_metrics.join(', '));
            samples(checked);
            ready={signature:JSON.stringify(body),checked};
            submit.disabled=false;
        }catch(e){if(seq===serial&&d.open){label.textContent='';error.textContent=e.message;}}
    }
    function schedule(){
        if(busy)return;
        // Blurring a validated text field also fires change before the click.
        // Do not disable the submit button underneath a pending pointer-up.
        if(ready)try{if(ready.signature===JSON.stringify(read()))return;}catch{}
        clearTimeout(timeout);ready=null;samples(null);error.textContent='';submit.disabled=true;
        label.textContent=bi('正在核对…','Checking…');
        const seq=++serial;timeout=setTimeout(()=>update(seq),190);
    }
    function change(e){if(e.target.type!=='search')schedule();}
    form.addEventListener('input',change);
    form.addEventListener('change',change);
    d.addEventListener('close',()=>{serial++;clearTimeout(timeout);});
    form.addEventListener('invalid',e=>{if(e.target.closest('details'))e.target.closest('details').open=true;},true);
    form.onsubmit=async e=>{
        e.preventDefault();if(busy||!ready)return;
        try{
            const body=read();
            if(JSON.stringify(body)!==ready.signature){schedule();return;}
            busy=true;submit.disabled=true;
            await finish(body,ready.checked);
            d.close();
        }catch(err){error.textContent=err.message;}
        finally{busy=false;submit.disabled=false;}
    };
    schedule();
    return schedule;
}
function useTemplate(item,defaults={}){
    const r=item.recipe,c=recipeBase(r),keys=item.editable,has=k=>keys.includes(k),can=!!app.account?.can_run;
    const selected=r.code_ids||(c.code_id?[c.code_id]:[]);
    const d=smallForm('tpl-run',esc(templateText(item)),`
        <p class="small muted">r${item.revision} · ${esc(templateNote(item))}</p>
        ${templateFlow(r)}
        ${has('code_ids')?tplCodesMarkup():''}
        <section class="wf-block">
            ${tplSampling(r,keys)}
            <div class="tpl-params wf-roles" ${recipeHasWave(r)?'data-iq-roles':''}></div>
        </section>
        ${can?templateSamples():''}
        <details class="tpl-advance"><summary>${bi('流程与输出统计量','Workflow & metrics')}</summary>
        <div class="tpl-fixed"></div><div class="wf-metrics"></div></details>
        <div class="wf-line"><label>${tr('序列名称')}<input name="name" maxlength="160" placeholder="${bi('自动命名','Automatic')}" value="${esc(defaults.name||r.name)}"></label>
            <label>${tr('短备注')}<input name="note" maxlength="100" value="${esc(defaults.note||r.note)}"></label>
            ${tplInt('priority',tr('优先级'),defaults.priority||r.priority||0,0,100)}
            <label class="check"><input type="checkbox" name="start" ${r.start===false?'':'checked'}>${bi('创建后运行','Run after creation')}</label></div>
        ${can?'':`<p>${bi('当前用户可以预览和保存模板，运行任务需要计算权限。','You can preview and save templates. Launching jobs requires compute access.')}</p>`}`,
        can?tr('创建序列'):bi('关闭','Close'));
    d.classList.add('workflow-dialog');
    const form=d.querySelector('form'),f=form.elements,picker=d.querySelector('.wf-metrics');
    const codes=has('code_ids')?tplCodePicker(d.querySelector('.tpl-codes'),tplCompatible(r),selected,!r.common,false):null;
    for(const el of form.querySelectorAll('.tpl-codes [type=search]'))el.onkeydown=e=>{if(e.key==='Enter')e.preventDefault();};
    const kinds=['decoder','channel','waveform'].filter(k=>has(k+'_parameters'));
    const params=d.querySelector('.tpl-params');
    params.hidden=!kinds.length;
    params.toggleAttribute('data-llr-input',c.channel?.model==='llr-input');
    workflowRoles(params,kinds,c);
    for(const block of params.querySelectorAll('[data-program]')){
        const kind=block.dataset.program;
        block.querySelector('select').disabled=true;
        if(block.querySelector('[data-list]'))block.querySelector('[data-list]').closest('label').hidden=true;
    }
    let metrics=r.metrics||['FER','BER'];
    picker.onchange=()=>{metrics=selectedMetrics(picker);};
    const sampling=tplBindSampling(form);
    function read(){
        const values=sampling();
        if(codes){
            values.code_ids=codes();
            if(!values.code_ids.length)throw Error(bi('请先选择码。','Select a code first.'));
        }
        if(has('metrics'))values.metrics=metrics;
        if(kinds.length){
            const inputs=readRoles(params,false);
            for(const kind of kinds){
                if(!tplSpec(r,kind)?.enabled)throw Error(bi('模板程序不可用，请检查版本。','Check the required program version.'));
                const {model,version,...data}=inputs[kind]||{};
                values[kind+'_parameters']=kind==='decoder'?inputs.decoder_parameters:data.parameters||data;
            }
        }
        return {revision:item.revision,values,name:f.name.value.trim(),note:f.note.value.trim(),priority:+f.priority.value,
                description:defaults.description||r.description||'',start:f.start.checked};
    }
    const url=templatePath(item);
    tplValidate(d,read,body=>api(url+'/preview',body),data=>{
        const keys=data.metrics;
        const fields=has('metrics')?data.fields:data.fields.filter(m=>keys.includes(m.key));
        makeMetricPicker(picker,fields,keys);
        if(!has('metrics'))for(const cb of picker.querySelectorAll('input'))cb.disabled=true;
        d.querySelector('.tpl-fixed').textContent=data.comparison?
            comparisonSummary(data.comparison)+' · '+data.comparison.variants.map(a=>a.label).join(' / '):
            data.examples.map(e=>[e.code_name,e.config.decoder==='hard_bits'?'':'L='+e.config.list_size,
                ['llr-input','iq_loopback'].includes(e.config.channel?.model)?bi('无噪声','No noise'):e.config.snrs[0]+' dB'].filter(Boolean).join(' · ')).join(' / ');
    },async(body,checked)=>{
        if(!can)return;
        const seq=await api(url+'/create',{...body,plan_hash:checked.plan_hash});
        d.close();await poll();await selectSequence(seq.id);
    });
}

function allowTemplateCodeSlot(host,base){
    const pick=host.querySelector('[data-code-id]');
    if(!pick)return;
    if(pick.disabled)pick.replaceChildren();
    pick.prepend(new Option(bi('使用模板时选码','Choose code at launch'),''));
    pick.required=false;
    pick.disabled=false;
    pick.dataset.later='yes';
    if(!base.code_id)pick.value='';
    pick.dataset.tip=pick.selectedOptions[0]?.text||'';
}
async function templateDraftPreview(recipe){
    const result=await api('/api/templates/check',{name:'Preview',recipe});
    return {...result.preview,open_code:result.open_code};
}
function templateEditor(item=null,copy=false){
    const editing=item?.id&&!copy&&!item.builtin;
    const initial=item?.recipe||{task_type:'statistics',config:{decoder:'scl_fast',channel:{model:'awgn'},snrs:[1.5,2,2.5],seed:'724',
        chunk_size:1000,batch_size:100,max_frames:10000,adaptive:false},list_sizes:[4],code_ids:[],metrics:['FER','BER']};
    const d=smallForm('tpl-editor',editing?bi('编辑模板','Edit template'):tr('新建模板'),`
        <div class="wf-line"><label>${bi('模板名称','Template name')}<input name="title" maxlength="100" required value="${esc(item?templateText(item):'')}" placeholder="${bi('例如 极化码 AWGN 扫描','e.g. Polar AWGN sweep')}"></label>
            <label>${tr('短备注')}<input name="note" maxlength="100" value="${esc(item?templateNote(item):'')}"></label></div>
        <div class="tpl-stage"><h3>1 · ${bi('搭建流程','Build the workflow')}</h3>
            <div class="mode-choice">${['statistics','comparison'].map(k=>`<button type="button" data-flow-type="${k}">${templateType({task_type:k})}</button>`).join('')}</div>
        </div>
        <section id="tpl-chain" class="wf-block">
            ${linkSwitches()}
            <div class="small muted" id="tpl-route"></div>
            <div class="wf-roles" id="tpl-parts"></div>
            <div class="tpl-channels"></div>
            <button type="button" data-channel-add>${bi('＋ 添加信道条件','+ Add channel')}</button>
            <details id="tpl-choose-codes"><summary>${bi('预选码（可留空，使用时再选）','Preselect codes or leave the choice open')}</summary>${tplCodesMarkup()}</details>
        </section>
        <section id="tpl-values" class="wf-block"></section>
        <section id="tpl-compare-block" class="wf-block" hidden>
            <div id="tpl-compare-summary"></div>
            <div class="actions"><button type="button" data-edit-arms>${bi('配置方案与公共条件','Configure variants and shared settings')}</button>
            <button type="button" data-switch-path></button></div>
        </section>
        <details id="tpl-metrics" class="wf-block"><summary>2 · ${bi('统计量和输出','Metrics & outputs')} <small class="muted"></small></summary>
            <input type="search" placeholder="${bi('查找统计量','Search metrics')}" aria-label="${bi('查找统计量','Search metrics')}">
            <div class="wf-metrics"></div></details>
        <section class="wf-block" id="tpl-variable"><h3>3 · ${bi('使用时允许修改','Let the user change')}</h3>
            <p class="small muted">${bi('勾选后，每次启动都可填写。未勾选的项保留当前设置。','Checked fields appear at launch. Unchecked fields keep their values.')}</p>
            <div class="tpl-checks"></div></section>
        <details class="tpl-advanced"><summary>${bi('默认启动方式','Launch defaults')}</summary>
            <div class="wf-line">${tplInt('priority',tr('优先级'),initial.priority??0,0,100)}
            <label class="check"><input type="checkbox" name="start" ${initial.start===false?'':'checked'}>${bi('创建后运行','Run after creation')}</label></div></details>`,
        editing?bi('保存新版本','Save revision'):bi('保存模板','Save template'));
    d.classList.add('workflow-dialog');
    const form=d.querySelector('form'),f=form.elements,chain=$('tpl-chain'),parts=$('tpl-parts'),values=$('tpl-values'),
          compare=$('tpl-compare-block'),metricBox=$('tpl-metrics'),picker=metricBox.querySelector('.wf-metrics'),
          variable=$('tpl-variable').querySelector('.tpl-checks'),channels=chain.querySelector('.tpl-channels');
    let r=structuredClone(initial),isCompare=!!r.variants,metrics=r.metrics||['FER','BER'];
    let choices=new Set(item?.editable||['code_ids','list_sizes','snrs','budget','seed','source_bits']);
    let codesRead=()=>[],samplingRead,schedule,options=[],statsDraft=null,compareDraft=isCompare?r:null;
    const titles=templateLabels();
    function syncChoices(keys,open){
        options=keys;
        if(open)choices.add('code_ids');
        const children=keys.map(k=>`<label><input type="checkbox" data-field="${k}" ${choices.has(k)?'checked':''} ${k==='code_ids'&&open?'disabled':''}> <span>${esc(titles[k])}</span></label>`);
        if(variable.dataset.key!==JSON.stringify(children)){
            variable.dataset.key=JSON.stringify(children);
            variable.innerHTML=children.join('');
        }
    }
    variable.onchange=e=>{
        const k=e.target.dataset.field;
        if(k)e.target.checked?choices.add(k):choices.delete(k);
    };
    let lastState,lastSnrs;
    const channelDrafts={};
    const linkKey=state=>!state.propagate?'input':state.wave?'iq':'llr';
    function addChannel(ch={}){
        const group=document.createElement('div');
        group.className='tpl-channel';
        group.innerHTML=`<div class="wf-roles"></div><button type="button" data-drop>${bi('移除','Remove')}</button>`;
        group.toggleAttribute('data-llr-input',ch?.model==='llr-input');
        channels.append(group);
        workflowRoles(group.firstElementChild,['channel'],{channel:ch});
        group.lastElementChild.onclick=()=>{group.remove();channelControls();schedule();};
        channelControls();
    }
    function channelControls(){
        for(const b of channels.querySelectorAll('[data-drop]'))b.hidden=channels.children.length<=1;
        chain.querySelector('[data-channel-add]').disabled=channels.children.length>=32;
    }
    chain.querySelector('[data-channel-add]').onclick=()=>{addChannel();schedule();};
    function statsBlocks(previous,kind){
        const old=recipeBase(previous);
        if(!kind){
            f.coding.checked=recipeUsesCode(previous);
            f.wave.checked=recipeHasWave(previous);
            f.decode.checked=f.coding.checked?old.decoder!=='hard_bits':!!old.decoder&&old.decoder!=='hard_bits';
            f.propagation.checked=!['llr-input','iq_loopback'].includes(old.channel?.model);
        }
        const state=linkState(f);
        const {code,wave:iq,propagate,decode:fec}=state;
        const message=()=>$('tpl-route').textContent=linkMessage(state,!iq&&!propagate&&channels.querySelector('[data-parameter=source]')?.value==='zero_word');
        chain.toggleAttribute('data-iq-roles',iq);
        workflowRoles(parts,[...(iq?['waveform']:[]),...(fec?['decoder']:[])],old,code?[]:['x_uncoded']);
        const count=parts.querySelector('[data-list]');
        if(count)count.closest('label').hidden=true;
        parts.hidden=!parts.children.length;
        channels.replaceChildren();
        const switched=kind&&lastState&&linkKey(lastState)!==linkKey(state);
        const draft=switched?channelDrafts[linkKey(state)]:previous.channels||[old.channel];
        const fallback=propagate?(iq?'iq_awgn':'awgn'):'llr-input';
        if(propagate||!iq)for(const ch of draft?.length?draft:[null])addChannel(ch||{model:fallback});
        chain.querySelector('[data-channel-add]').hidden=!propagate;
        channels.hidden=!channels.children.length;
        channels.onchange=message;
        message();
        const choicesHost=$('tpl-choose-codes');
        choicesHost.hidden=!code;
        const updateCodes=ids=>{
            const roles=readRoles(parts,false);
            const cfg={...roles,decoder:fec?roles.decoder:'hard_bits'};
            codesRead=tplCodePicker(choicesHost.querySelector('.tpl-codes'),tplCompatible({config:cfg}),ids,true,true);
        };
        if(code)updateCodes(previous.code_ids||[]);
        else codesRead=()=>[];
        parts.onchange=e=>{
            if(e.target.matches('[data-program="decoder"] .wf-pick select')){
                if(code)updateCodes([]);
                const p=programFor('decoder',e.target.value);
                if(p?.max_list_size===1&&f.list_sizes)f.list_sizes.value='1';
            }
        };
        const keys=[...(propagate?['snrs']:[]),'budget','seed','batch',...(fec?['list_sizes']:[]),...(code?[]:['source_bits'])];
        if(propagate&&!old.snrs&&lastSnrs)previous.config.snrs=lastSnrs;
        lastState=state;
        values.innerHTML=`<h3>${bi('默认采样条件','Default sampling')}</h3>${tplSampling(previous,keys)}
            <div class="wf-line">${timingFields(old)}</div>`;
        samplingRead=tplBindSampling(form);
        f.timing.parentElement.lastChild.textContent=bi(' 测量各环节耗时',' Measure stage times');
        f.timing.onchange=()=>{
            const group=values.querySelector('.wf-timing');group.hidden=!fec||!f.timing.checked;
            for(const field of group.querySelectorAll('input'))field.disabled=group.hidden;
        };
        f.timing.onchange();
    }
    function statsRecipe(){
        const settings=samplingRead();
        const config={...readRoles(parts,false),...settings.budget,...settings.batch,snrs:settings.snrs||[0],seed:settings.seed};
        delete config.list_size;
        if(!f.coding.checked)config.source_bits=settings.source_bits;
        if(!f.decode.checked)config.decoder='hard_bits';
        if(f.timing.checked)config.timing=f.decode.checked?{warmup:+f.warmup.value,repeats:+f.repeats.value}:{warmup:0,repeats:1};
        const result={task_type:'statistics',config,code_ids:f.coding.checked?codesRead():[],list_sizes:settings.list_sizes||[1]};
        const selected=[...channels.children].map(g=>readRoles(g,false).channel);
        if(!lastState.propagate&&lastState.wave)config.channel={model:'iq_loopback'};
        else if(selected.length===1)config.channel=selected[0];else result.channels=selected;
        return result;
    }
    function compareView(){
        const info=$('tpl-compare-summary');
        info.innerHTML=templateFlow(r)+`<div class="tpl-badges">${r.variants.map((a,i)=>`<span>${i===(r.baseline||0)?'★ ':''}${esc(a.label||String.fromCharCode(65+i))}</span>`).join('')}</div>
           <p class="small muted">${esc(axisTitle(r.axis))} · ${r.fairness==='paired'?bi('相同随机样本','Paired streams'):bi('仅同种子','Same seed only')} · ${esc((r.common.snrs||[]).join(', '))} dB · ${fmt(r.common.max_frames)} ${bi('帧/点','frames / point')}</p>`;
        compare.querySelector('[data-switch-path]').textContent=recipeHasWave(r)?bi('改用直接 LLR 对比','Use direct LLR comparison'):bi('改用波形对比','Use signal comparison');
    }
    function configureComparison(signal,reset){
        const base=reset?{task_type:'comparison',axis:signal?'waveform':'decoder',common:signal?{source_bits:128}:{}}
            :structuredClone({...r,metrics});
        const custom=signal||!recipeUsesCode(base)||['llr-input','iq_loopback'].includes(base.common?.channel?.model)||base.common?.decoder==='hard_bits';
        const open=custom?openSignalSetup:openComparison;
        open(base,async body=>{
            r={...body,task_type:body.variants?'comparison':'statistics'};
            metrics=r.metrics||['FER','BER'];
            f.priority.value=body.priority||0;f.start.checked=body.start!==false;
            isCompare=!!body.variants;
            if(isCompare)compareDraft=r;else statsDraft=r;
            display();schedule();
        });
    }
    compare.querySelector('[data-edit-arms]').onclick=()=>configureComparison(recipeHasWave(r),false);
    compare.querySelector('[data-switch-path]').onclick=()=>configureComparison(!recipeHasWave(r),true);
    function display(){
        for(const b of form.querySelectorAll('[data-flow-type]'))b.setAttribute('aria-pressed',String((b.dataset.flowType==='comparison')===isCompare));
        chain.hidden=values.hidden=isCompare;compare.hidden=!isCompare;
        if(isCompare){
            for(const input of chain.querySelectorAll('input,select'))input.disabled=true;
            values.replaceChildren();compareView();
        }else statsBlocks(r);
        options=[];
    }
    for(const b of form.querySelectorAll('[data-flow-type]'))b.onclick=async()=>{
        const target=b.dataset.flowType==='comparison';
        if(target===isCompare)return;
        if(isCompare)compareDraft={...r,metrics};
        else try{statsDraft={...statsRecipe(),metrics};}catch{}
        if(target&&!compareDraft){
            const wave=recipeHasWave(statsDraft||r);
            const item=await api('/api/templates/'+(wave?'waveforms':'decoder-time'));
            if(!d.open)return;
            compareDraft=item.recipe;
        }
        isCompare=target;
        r=isCompare?compareDraft:statsDraft||{task_type:'statistics',config:{adaptive:false,decoder:'scl_fast',max_frames:10000},list_sizes:[4]};
        metrics=r.metrics||['FER','BER'];
        if(!target)for(const k of ['coding','wave','propagation','decode'])f[k].disabled=false;
        display();schedule();
    };
    for(const input of [f.coding,f.wave,f.propagation,f.decode])input.onchange=()=>{
        const key=input.name;
        const old=structuredClone(r);
        try{
            const cfg=readRoles(parts,false);
            const sampling=samplingRead();
            const prev={task_type:'statistics',config:{...cfg,...sampling.batch,...sampling.budget,snrs:sampling.snrs,seed:sampling.seed},
                code_ids:codesRead(),list_sizes:sampling.list_sizes||[1],channels:[...channels.children].map(g=>readRoles(g,false).channel)};
            if(sampling.snrs)lastSnrs=sampling.snrs;
            if(lastState&&prev.channels.length)channelDrafts[linkKey(lastState)]=prev.channels;
            if(sampling.source_bits)prev.config.source_bits=sampling.source_bits;
            if(f.timing.checked)prev.config.timing={warmup:+f.warmup.value,repeats:+f.repeats.value};
            Object.assign(old,prev);
        }catch{}
        statsBlocks(old,key);
        options=[];
    };
    picker.onchange=()=>{metrics=selectedMetrics(picker);};
    const filter=metricBox.querySelector('[type=search]');
    filter.oninput=()=>{for(const label of picker.children)label.hidden=!matchesWords(filter.value,label.textContent,label.dataset.tip);};
    display();
    form.addEventListener('change',e=>{if(e.target.closest('[data-program]'))options=[];});
    function read(){
        const recipe=isCompare?structuredClone(r):statsRecipe();
        recipe.metrics=metrics;recipe.priority=+f.priority.value;recipe.start=f.start.checked;
        for(const key of ['name','note','description','auto_name'])if(initial[key]!==undefined&&recipe[key]===undefined)recipe[key]=initial[key];
        const draft={schema_version:1,name:f.title.value.trim()||bi('未命名模板','Untitled template'),note:f.note.value.trim(),recipe};
        if(options.length)draft.editable=options.filter(k=>choices.has(k));
        return draft;
    }
    schedule=tplValidate(d,read,body=>api('/api/templates/check',body),checked=>{
        const before=JSON.stringify(read());
        syncChoices(checked.options,checked.open_code);
        if(checked.preview.invalid_metrics.length){
            metrics=metrics.filter(k=>!checked.preview.invalid_metrics.includes(k));
            if(!metrics.length)metrics=['FER'];
        }
        makeMetricPicker(picker,checked.preview.fields,metrics);filter.oninput();
        metricBox.querySelector('summary small').textContent=' · '+metrics.length;
        if(JSON.stringify(read())!==before)return false;
    },async(body,checked)=>{
        if(!f.title.value.trim())throw Error(bi('请填写模板名称。','Name the template.'));
        const update=editing?{id:item.id,revision:item.latest||item.revision}:{};
        const saved=await api('/api/templates',{...checked.definition,...update});
        $('tpl-query').value='';$('tpl-scope').value='mine';$('tpl-type').value='';
        if(app.view==='templates')await loadTemplates();
        toast(bi('已保存模板 ','Template saved ')+saved.name+' · r'+saved.revision);
    });
    return d;
}
