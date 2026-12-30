'use strict';

function sequenceKinds(editing){
    const box=$('sequence-kinds');
    box.hidden=editing;
    $('tpl-choose').hidden=editing;
    if($('choose-signal'))$('choose-signal').hidden=editing;
    if(editing)return;
    box.innerHTML=`<button type="button" aria-pressed="true" data-tip="${bi('在同一序列内添加批量仿真任务','Add batches of statistics jobs to one sequence')}">${bi('统计任务','Statistics')}</button>
        <button type="button" id="choose-comparison" data-tip="${bi('固定公共条件，比较两个或更多方案','Compare two or more variants under common conditions')}">${bi('对比任务','Comparison')}</button>`;
    let launch=$('choose-signal');
    if(!launch){
        box.insertAdjacentHTML('afterend','<button type="button" id="choose-signal"></button>');
        launch=$('choose-signal');
    }
    launch.textContent=bi('自由组合 · 编码、波形、信道、译码','Custom link · coding, waveform, channel, decoder');
    launch.onclick=()=>{
        const f=$('sequence-form').elements;
        $('sequence-dialog').close();
        openSignalSetup({name:f.name.value,note:f.note.value,description:f.description.value,priority:+f.priority.value});
    };
    $('choose-comparison').onclick=()=>{
        const f=$('sequence-form').elements;
        $('sequence-dialog').close();
        openComparison({name:f.name.value,note:f.note.value,description:f.description.value,priority:+f.priority.value});
    };
}

function axisTitle(axis){
    return {waveform:bi('波形收发','Waveform'),decoder:bi('译码器与 L','Decoder & L'),channel:bi('信道','Channel'),design:bi('码设计','Code design'),
            pipeline:bi('组合方案','Full pipeline')}[axis];
}
function comparisonSummary(plan){
    return [bi('对比任务','Comparison'),axisTitle(plan.axis),plan.variants.length+bi(' 个方案',' variants'),
        plan.fairness==='paired'?bi('同流配对','Paired streams'):bi('同种子','Same seed'),
        plan.isolated?bi('单独轮换','Isolated rotation'):'',fmt(plan.max_frames)+bi(' 帧/点',' frames/point')].filter(Boolean).join(' · ');
}
function codeOption(c){
    return `${c.name} · N${c.N} / K${c.K} · ${c.metadata?.note||c.code_hash.slice(0,8)}`;
}
function workflowCode(host,selected,filter=()=>true){
    const items=app.codes.filter(filter);
    const control=host.querySelector('[data-code-id]');
    control.replaceChildren(...items.map(c=>new Option(codeOption(c),c.code_hash)));
    if(items.some(c=>c.code_hash===selected))control.value=selected;
    if(!items.length)control.append(new Option(bi('未找到匹配的码，请先生成或导入','No matching code. Generate or import one first.'),''));
    control.disabled=!items.length;
    control.dataset.tip=control.selectedOptions[0]?.text||'';
}
function workflowProgram(host,kind,initial={},families=[]){
    const ref=host.querySelector(`[data-program="${kind}"]`);
    if(!ref)return;
    const select=ref.querySelector('select');
    const direct=kind==='channel'&&!!ref.closest('[data-llr-input]');
    const entries=programOptions(kind).filter(p=>direct?p.id==='llr-input':
        !p.bypass&&(kind!=='channel'||(p.interface==='iq-v1')===!!ref.closest('[data-iq-roles]'))&&
        (kind!=='decoder'||families.every(f=>p.families.includes(f))));
    ref.classList.toggle('llr-params',direct);
    if(direct)ref.querySelector('.wf-pick').hidden=true;
    const id=kind==='decoder'?initial.decoder:initial[kind]?.model;
    const version=kind==='decoder'?initial.decoder_version:initial[kind]?.version;
    const entry=entries.find(p=>p.id===id&&(!version||p.version===version));
    optionList(select,entries,entry?programValue(entry):select.value||(kind==='decoder'?'scl_fast':kind==='waveform'?'ofdm':ref.closest('[data-iq-roles]')?'iq_awgn':'awgn'));
    const params=ref.querySelector('.wf-parameters');
    const l=ref.querySelector('[data-list]');
    function paint(first=false){
        const p=programFor(kind,select.value);
        const values=first&&entry?(kind==='decoder'?initial.decoder_parameters:initial[kind]?.parameters||initial[kind]):{};
        select.dataset.tip=p?programName(p):bi('未找到兼容程序','No compatible program');
        if(l){
            l.max=p?.max_list_size||1;l.readOnly=Number(l.max)===1;
            l.value=Math.min(Number(l.max),first&&initial.list_size||Number(l.value)||1);
            l.dataset.tip=bi('列表大小范围 ','List size range ')+`1 – ${l.max}`;
        }
        programFields(params,p,values,true);
        ref.querySelector('small.wf-issue').textContent=p?'':bi('没有已启用的兼容程序','No compatible program is enabled');
        const visible=()=>{
            const controls=paramValues(params,false);
            for(const f of p?.parameters||[]){
                const input=[...params.querySelectorAll('[data-parameter]')].find(x=>x.dataset.parameter===f.key);
                const hide=!!f.when&&!Object.entries(f.when).every(([k,v])=>controls[k]===v);
                if(input){
                    input.disabled=hide;
                    input.closest('label').hidden=hide;
                    if(f.step)input.step=f.step;
                }
            }
        };
        params.onchange=visible;visible();
    }
    select.onchange=()=>paint(false);paint(true);
    if(direct)select.disabled=true;
}
function workflowRoles(host,kinds,initial={},families=[]){
    host.innerHTML=kinds.map(kind=>kind==='design'?`<label class="wf-code">${bi('码库','Code library')}<select data-code-id required></select></label>`:
        `<div data-program="${kind}"><div class="wf-pick"><label>${originName(kind)}<select required></select></label>${kind==='decoder'?'<label>L<input data-list type="number" required min="1" value="1"></label>':''}</div>
        <small class="wf-issue error"></small><div class="wf-parameters"></div></div>`).join('');
    if(kinds.includes('design'))workflowCode(host,initial.code_id);
    const pick=host.querySelector('[data-code-id]');
    const refresh=(first=false)=>{
        const c=app.codes.find(c=>c.code_hash===pick?.value);
        if(pick)pick.dataset.tip=pick.selectedOptions[0]?.text||'';
        workflowProgram(host,'decoder',first?initial:{},c?[c.family]:families);
    };
    if(pick)pick.onchange=()=>refresh(false);
    workflowProgram(host,'waveform',initial);
    workflowProgram(host,'channel',initial);
    refresh(true);
}
function readRoles(host,validate=true){
    const data={},code=host.querySelector('[data-code-id]');
    if(code&&!(code.dataset.later&&!code.value)){
        if(!code.value)throw Error(bi('码库为空，请先生成或导入码。','Generate or import a code first.'));
        data.code_id=code.value;
    }
    for(const ref of host.querySelectorAll('[data-program]')){
        const kind=ref.dataset.program;
        const program=programFor(kind,ref.querySelector('select').value);
        if(!program?.enabled)throw Error(bi('请选择已启用的兼容程序。','Select an enabled, compatible program.'));
        const params=paramValues(ref.querySelector('.wf-parameters'),validate);
        for(const el of ref.querySelectorAll('[data-parameter]:disabled'))delete params[el.dataset.parameter];
        if(kind==='decoder')Object.assign(data,{decoder:program.id,decoder_version:program.version,
            decoder_parameters:params,list_size:Number(ref.querySelector('[data-list]').value)});
        else data[kind]={model:program.id,version:program.version,...(program.builtin&&kind==='channel'&&!program.interface?params:{parameters:params})};
    }
    return data;
}

function snrValues(text){
    const parts=text.trim().split(/[,，\s]+/);
    if(!text.trim()||parts.some(p=>!p||!Number.isFinite(+p)||Number(p)<-20||Number(p)>40)||parts.length>200)
        throw Error(bi('请输入 1～200 个 −20 至 40 dB 的点，逗号或空格分隔。','Enter 1–200 points from −20 to 40 dB, separated by commas or spaces.'));
    if(new Set(parts.map(Number)).size!==parts.length)throw Error(bi('信噪比点不能重复','SNR points must be unique'));
    return parts.map(Number);
}
function samplingFields(opts={}){
    return `<label>Eb/N₀ (dB)<input name="snrs" required maxlength="3000" data-tip="${bi('−20 至 40 dB，逗号或空格分隔','−20 to 40 dB, separated by commas or spaces')}" value="${esc((opts.snrs||[1,2,3]).join(', '))}"></label>
        <label>${bi('每点帧数','Frames per point')}<input name="max_frames" type="number" required min="1" max="1000000000000" value="${esc(opts.max_frames??10000)}"></label>
        <label>${bi('随机种子','Seed')}<input name="seed" required inputmode="numeric" maxlength="19" pattern="[0-9]+" value="${esc(opts.seed??'2026100587000000')}"></label>
        <label>${bi('提交块帧数','Frames per chunk')}<input type="number" min="1" max="1000000" name="chunk_size" required value="${esc(opts.chunk_size??1000)}"></label>
        <label>${bi('批量帧数','Batch size')}<input name="batch_size" required type="number" min="1" max="1000000" value="${esc(opts.batch_size??1000)}"></label>`;
}
function timingFields(opts={},isolated=false){
    return `<label class="check"><input type="checkbox" name="timing" ${opts.timing?'checked':''}>${bi('测量译码与信道耗时','Measure decoder & channel time')}</label>
        ${isolated?`<label class="check" data-tip="${bi('每次单独调度一个提交块并轮换顺序。其他任务可在两次测量间运行。','Schedule one isolated chunk at a time and rotate the first variant. Other jobs can run between measurements.')}"><input type="checkbox" name="isolated" ${opts.isolated??!!opts.timing?'checked':''}>${bi('独占单个 worker 轮换','Rotate on a dedicated worker')}</label>`:''}
        <div class="wf-timing" ${opts.timing?'':'hidden'}>
            <label>${bi('译码预热次数','Decoder warm-ups')}<input name="warmup" type="number" min="0" max="10" required value="${esc(opts.timing?.warmup??1)}"></label>
            <label>${bi('译码测量次数','Timed decoder runs')}<input name="repeats" type="number" min="1" max="20" required value="${esc(opts.timing?.repeats??3)}"></label></div>`;
}
function readSampling(fields){
    const sampling={snrs:snrValues(fields.snrs.value),seed:fields.seed.value.trim()};
    for(const k of ['max_frames','chunk_size','batch_size'])sampling[k]=Number(fields[k].value);
    if(fields.timing.checked)sampling.timing={warmup:+fields.warmup.value,repeats:+fields.repeats.value};
    return sampling;
}
function makeMetricPicker(host,fields,selected){
    const keys=new Set(selected);
    const sign=JSON.stringify([fields,uiLocale]);
    if(host.dataset.signature!==sign){
        host.dataset.signature=sign;
        host.innerHTML=fields.map(f=>`<label class="check" data-tip="${esc(f.key+' · '+f.reduce+' '+f.unit)}">
            <input type="checkbox" value="${esc(f.key)}">${esc(metricLabel(f))}${f.unit?' ('+esc(f.unit)+')':''}</label>`).join('');
    }
    for(const el of host.querySelectorAll('input'))el.checked=keys.has(el.value);
}
function selectedMetrics(host){
    return [...host.querySelectorAll('input:checked')].map(e=>e.value);
}

function openComparison(base={},onSave=null){
    const settings=base.common||{};
    const d=smallForm('compare-setup',onSave?bi('设置对比流程','Comparison setup'):bi('新建对比任务','New comparison'),`
        <div class="wf-line"><label>${bi('对比变量','Compare')}<select name="axis">
            ${['decoder','channel','design','pipeline'].map(k=>`<option value="${k}">${axisTitle(k)}</option>`).join('')}</select></label>
        <label>${bi('序列名称','Sequence name')}<input name="name" maxlength="160" value="${esc(base.name)}" placeholder="${bi('自动命名','Automatic')}"></label>
        <label>${bi('样本条件','Sampling policy')}<select name="fairness"><option value="paired">${bi('相同随机样本','Identical streams')}</option><option value="seed">${bi('仅同种子','Same seed only')}</option></select></label></div>
        <section class="wf-block"><h3>${bi('保持一致','Held constant')}</h3>
        <div id="compare-common" class="wf-roles"></div>
        <div class="wf-line">${samplingFields(settings)}</div>
        <div class="wf-line">${timingFields({...settings,isolated:base.isolated},true)}</div>
        <p id="fairness-hint" class="small muted"></p></section>
        <section><div class="wf-title"><h3>${bi('方案与基准','Variants & baseline')}</h3><button id="add-arm" type="button">${bi('＋ 添加方案','+ Add variant')}</button></div>
        <div id="compare-arms"></div></section>
        <section class="wf-block"><div class="wf-title"><h3>${bi('公共输出','Shared outputs')}</h3><span id="picked-metrics" class="muted small"></span></div>
        <details id="all-metrics"><summary>${bi('选择关注的统计量','Choose metrics to highlight')}</summary>
            <input type="search" id="compare-metric-query" placeholder="${bi('搜索指标','Find a metric')}">
            <div id="compare-metrics" class="wf-metrics"></div></details></section>
        <div class="wf-line">
        <label>${bi('短备注','Short note')}<input name="note" maxlength="100" value="${esc(base.note)}"></label>
        <label>${bi('优先级','Priority')}<input type="number" required name="priority" min="0" max="100" value="${esc(base.priority??0)}"></label>
        <label class="check"><input type="checkbox" name="start" ${base.start===false?'':'checked'}>${bi('创建后运行','Run after creation')}</label></div>`,
        onSave?bi('使用此流程','Use this setup'):bi('创建对比','Create comparison'));
    d.classList.add('workflow-dialog');
    const form=d.querySelector('form'),f=form.elements,footer=d.querySelector('.dialog-footer'),button=footer.querySelector('[type=submit]');
    const errors=d.querySelector('.dialog-body > .error'),common=$('compare-common'),arms=$('compare-arms'),picker=$('compare-metrics');
    footer.prepend(errors);
    footer.insertAdjacentHTML('afterbegin','<div id="compare-count" role="status"></div>');
    let version=0,timer,ready=null,submitting=false;
    let metrics=base.metrics||(settings.timing?['decoder.time_us','FER','BER']:['FER','BER']);
    function addArm(initial={}){
        const i=arms.children.length,axis=f.axis.value,card=document.createElement('div');
        card.className='wf-arm';
        card.innerHTML=`<div class="wf-title"><label class="check"><input type="radio" name="baseline" ${i===0?'checked':''}>${bi('基准','Baseline')}</label>
            <input data-label aria-label="${bi('方案名称','Variant name')}" maxlength="60" value="${esc(initial.label||String.fromCharCode(65+i))}" required>
            <button type="button" data-tip="${bi('移除此方案','Remove variant')}" aria-label="${bi('移除方案','Remove variant')}">×</button></div><div class="wf-roles"></div>`;
        arms.append(card);
        const code=app.codes.find(c=>c.code_hash===common.querySelector('[data-code-id]')?.value);
        const selected={list_size:axis==='decoder'?2**Math.min(10,i*2):1,
            code_id:app.codes[i]?.code_hash,channel:{model:['awgn','rayleigh','rician','nakagami'][i]||'awgn'},...initial};
        workflowRoles(card.lastElementChild,axis==='pipeline'?['design','channel','decoder']:[axis],selected,code?[code.family]:[]);
        card.querySelector('button').onclick=()=>{
            if(arms.children.length<=2)return;
            card.remove();
            if(!arms.querySelector('[name=baseline]:checked'))arms.querySelector('input').checked=true;
            updateArms();schedule();
        };
        updateArms();
    }
    function updateArms(){
        $('add-arm').disabled=arms.children.length>=16;
        for(const b of arms.querySelectorAll('button'))b.hidden=arms.children.length<=2;
    }
    function setAxis(first=false){
        const k=f.axis.value;
        f.fairness.value=first&&base.fairness||(['decoder','design'].includes(k)?'paired':'seed');
        workflowRoles(common,['design','channel','decoder'].filter(x=>x!==k&&k!=='pipeline'),settings);
        common.hidden=!common.children.length;
        if(onSave)allowTemplateCodeSlot(common,settings);
        if(k==='decoder'){
            const pick=common.querySelector('[data-code-id]');
            pick.addEventListener('change',()=>{
                const c=app.codes.find(c=>c.code_hash===pick.value);
                for(const arm of arms.children)workflowProgram(arm,'decoder',{},c?[c.family]:[]);
            });
        }
        arms.replaceChildren();
        for(const initial of (first&&base.variants||[{},{}]))addArm(initial);
        if(first&&base.baseline)arms.children[base.baseline].querySelector('[name=baseline]').checked=true;
    }
    function body(validate=false){
        const variants=[...arms.children].map(el=>({label:el.querySelector('[data-label]').value.trim(),...readRoles(el,validate)}));
        return {axis:f.axis.value,name:f.name.value.trim(),priority:+f.priority.value,start:f.start.checked,note:f.note.value.trim(),
            description:base.description||'',common:{...readRoles(common,validate),...readSampling(f)},
            fairness:f.fairness.value,isolated:f.isolated.checked,variants,metrics,
            baseline:[...arms.children].findIndex(el=>el.querySelector('[name=baseline]').checked)};
    }
    function hint(){
        $('fairness-hint').textContent=(f.fairness.value==='seed'?
            bi('同种子允许比较不同信道或码率，不能保证逐帧噪声相同。','Equal seeds allow different channels or rates. Individual noise samples may differ.'):
            bi('逐帧配对要求码长、净信息位和信道配置相同。','Paired frames require equal block length, payload and channel settings.'))+
            (f.timing.checked&&!f.isolated.checked?bi(' 共享运行会使计时受其他任务影响。',' Other jobs can affect shared timing.'):'');
    }
    async function preview(v){
        try{
            const cfg=body();
            const data=onSave?await templateDraftPreview({...cfg,task_type:'comparison'}):await api('/api/comparisons/preview',cfg);
            if(!d.open||v!==version)return;
            if(data.invalid_metrics.length){
                metrics=metrics.filter(k=>!data.invalid_metrics.includes(k));
                if(!metrics.length)metrics=['FER'];
                makeMetricPicker(picker,data.fields,metrics);
                schedule();return;
            }
            makeMetricPicker(picker,data.fields,metrics);
            $('compare-metric-query').oninput();
            $('picked-metrics').textContent=metrics.join(' · ');
            $('compare-count').textContent=fmt(data.tasks_count)+bi(' 个任务 · ',' jobs · ')+fmt(data.total_frames)+bi(' 帧',' frames');
            ready={config:JSON.stringify(cfg),plan_hash:data.comparison.plan_hash};
            button.disabled=false;
        }catch(e){
            if(d.open&&v===version){
                errors.textContent=e.message;$('compare-count').textContent='';
            }
        }
    }
    function schedule(){
        if(submitting)return;
        if(ready)try{if(ready.config===JSON.stringify(body()))return;}catch{}
        hint();ready=null;errors.textContent='';button.disabled=true;clearTimeout(timer);
        $('compare-count').textContent=bi('正在核对条件…','Checking conditions…');
        const v=++version;
        timer=setTimeout(()=>preview(v),220);
    }
    f.axis.value=base.axis||'decoder';
    f.axis.onchange=()=>setAxis();
    f.timing.onchange=()=>{
        d.querySelector('.wf-timing').hidden=!f.timing.checked;
        f.isolated.checked=f.timing.checked;
        if(f.timing.checked&&!metrics.includes('decoder.time_us'))metrics=['decoder.time_us',...metrics];
    };
    $('compare-metric-query').oninput=()=>{
        for(const el of picker.querySelectorAll('label'))el.hidden=!matchesWords($('compare-metric-query').value,el.textContent,el.dataset.tip);
    };
    $('add-arm').onclick=()=>{addArm();schedule();};
    picker.onchange=()=>{metrics=selectedMetrics(picker);};
    form.addEventListener('input',e=>{if(e.target.id!=='compare-metric-query')schedule();});
    form.addEventListener('change',e=>{if(e.target.id!=='compare-metric-query')schedule();});
    d.addEventListener('close',()=>{clearTimeout(timer);version++;});
    form.onsubmit=async e=>{
        e.preventDefault();
        if(!ready||submitting)return;
        try{
            const data=body(true);
            if(JSON.stringify(data)!==ready.config){schedule();return;}
            submitting=true;button.disabled=true;
            if(onSave){
                await onSave(data);
                d.close();return;
            }
            const result=await api('/api/comparisons',{...data,plan_hash:ready.plan_hash});
            d.close();await poll();await selectSequence(result.id);
        }catch(err){errors.textContent=err.message;}
        finally{submitting=false;button.disabled=false;}
    };
    setAxis(true);
    schedule();
    return d;
}
