'use strict';

// This view uses the same catalog, batch publication, queue and result plots as the fast LLR path.
function signalPlot(primary,secondary,scatter=false,shared=0){
    const series=primary.slice(0,scatter?900:320),reference=(secondary||[]).slice(0,900);
    const max=shared||Math.max(.01,...series.concat(reference).flat().map(Math.abs))*1.08;
    const line=`<path d="M12 109H448${scatter?'M230 10V208':''}" stroke="#cfd7e4" fill="none"/>`;
    const data=(a,color,component)=>{
        if(scatter){
            const mark=component?`r="3.5" stroke="${color}" stroke-width="1.2" fill="none"`:`r="1.9" fill="${color}" opacity=".55"`;
            const points=component?[...new Map(a.map(p=>[p.join(','),p])).values()]:a;
            return points.map(p=>`<circle cx="${230+p[0]*98/max}" cy="${109-p[1]*98/max}" ${mark}/>`).join('');
        }
        if(a.length===1)return `<circle cx="230" cy="${109-a[0][component]*93/max}" r="3" fill="${color}"/>`;
        const points=a.map((p,i)=>[12+i*436/(a.length-1),109-p[component]*93/max]);
        return `<polyline stroke="${color}" stroke-width="1.3" fill="none" points="${points.map(p=>p.join(',')).join(' ')}"/>`;
    };
    return `<svg viewBox="0 0 460 218" role="img" aria-label="${scatter?bi('接收与发送星座','Received and sent constellations'):bi('时域 I/Q 采样','I/Q samples')}">
        ${line}${data(series,'#295dca',0)}${data(scatter?reference:series,'#cc642a',1)}
        <g fill="#65758c" font-size="12"><text x="10" y="16">±${metricAbbr(max)}</text>
        ${scatter?'<text x="439" y="101">I</text><text x="240" y="16">Q</text>':''}</g></svg>`;
}
function sampleVariantField(){
    return `<label class="sample-variant" hidden>${bi('预览方案','Preview variant')}
        <select data-sample-variant data-tip="${bi('仅切换预览，不改变对比基准。','Change the preview without changing the baseline.')}"></select></label>`;
}
function sampleVariants(select,plan){
    select.closest('label').hidden=!plan;
    const picked=select.dataset.choice;
    select.replaceChildren();
    if(!plan){delete select.dataset.choice;return;}
    plan.variants.forEach((arm,i)=>{
        const tag=i===plan.baseline?bi(' · 基准',' · Baseline'):'';
        select.add(new Option(arm.label+tag,i));
    });
    const saved=plan.variants.findIndex(a=>a.label===picked);
    select.selectedIndex=saved<0?plan.baseline:saved;
    if(saved<0)delete select.dataset.choice;
    select.onchange=()=>{select.dataset.choice=plan.variants[select.selectedIndex].label;};
}
async function signalTrace(request){
    const d=smallForm('signal-trace',bi('波形与星座预览','Waveform & constellation'),`<p class="small muted">${bi('预览第一个仿真点的首批数据，采样不会写入任务。','First batch at the first simulation point. Preview does not commit frames.')}</p>
        <div id="iq-report">${bi('正在计算…','Processing…')}</div>`,bi('下载采样 NPZ','Download samples (NPZ)'));
    d.classList.add('workflow-dialog');
    const submit=d.querySelector('button[type=submit]');
    submit.disabled=true;
    try{
        const x=await api('/api/signals/trace',request);
        if(!d.open)return;
        const a=x.samples,n=Math.min(a.tx.length,320),m=Math.min(a.estimated?.length||0,900);
        const peak=Math.max(.01,...a.tx.slice(0,n).concat(a.rx.slice(0,n)).flat().map(Math.abs))*1.08;
        const modulation=({1:'BPSK',2:'QPSK',4:'16-QAM',6:'64-QAM',8:'256-QAM'})[x.geometry.bits_per_symbol];
        $('iq-report').innerHTML=`<div class="iq-report-head">${esc(x.waveform.toUpperCase())} · ${x.channel==='iq_loopback'?bi('无噪声回环','Noiseless loopback'):esc(x.channel)+' · '+x.ebn0_db+' dB'}
            <small>${modulation?modulation+' · ':''}${fmt(x.frames)} ${bi('帧','frames')} · ${fmt(x.geometry.samples)} ${bi('采样/帧','samples/frame')} · N₀ = ${formatMetric(x.noise_variance)} · ${bi('译码前错比特 ','Bit errors before decoding ')}${fmt(x.bit_errors)}</small></div>
            <div class="iq-figures">
            <div><h3>${bi('发送波形','Transmitted waveform')}</h3>${signalPlot(a.tx,null,false,peak)}</div>
            <div><h3>${bi('接收波形','Received waveform')}</h3>${signalPlot(a.rx,null,false,peak)}</div>
            <p class="small muted">${bi('首帧显示 '+n+' 个复采样 · 收发同刻度 · 蓝色 I，橙色 Q','Frame 1 · '+n+' samples shown · Same scale · Blue I, orange Q')}</p>
            ${a.estimated?`<div><h3>${bi('均衡和逆变换后的星座','Constellation after equalization and analysis')}</h3>${signalPlot(a.estimated,a.reference,true)}</div>
            <p class="small muted">${bi('显示 '+m+' 个符号 · 蓝点为估计值，橙圈为实际发送符号。',m+' symbols shown · Blue dots are estimates. Orange rings mark transmitted symbols.')}</p>`:''}
            </div>`;
        submit.disabled=false;
    }catch(e){if(d.open)$('iq-report').textContent=e.message;}
    bindSampleDownload(d,submit,request,'trace','polarsim-iq.npz');
}
function bindSampleDownload(d,submit,request,route,name){
    d.querySelector('form').onsubmit=async e=>{
        e.preventDefault();
        if(submit.disabled)return;
        submit.disabled=true;
        try{
            const response=await fetch('/api/signals/'+route+'.npz',{method:'POST',headers:{'X-CSRF-Token':app.csrf,'Content-Type':'application/json'},body:JSON.stringify(request)});
            if(!response.ok)throw Error(serverText((await response.json()).error));
            downloadBlob(await response.blob(),name);
        }catch(err){d.querySelector('.error').textContent=err.message;}
        finally{submit.disabled=false;}
    };
}
async function bitTrace(request){
    const d=smallForm('bit-trace',bi('消息、发送比特与软信息','Source, transmitted bits & LLR'),
        `<div class="bit-report" role="status">${bi('正在生成首批…','Generating the first batch…')}</div>`,
        bi('下载首批 NPZ','Download first batch (NPZ)'));
    d.classList.add('workflow-dialog');
    const submit=d.querySelector('button[type=submit]'),host=d.querySelector('.bit-report');
    submit.disabled=true;
    try{
        const x=await api('/api/signals/bits',request);
        if(!d.open)return;
        const wrong=new Set(x.wrong),n=x.bits.length;
        const blocks=(a,marks)=>a.map((bit,i)=>`<span title="${esc('#'+i)}" class="${marks&&wrong.has(i)?'wrong':bit?'one':''}">${bit}</span>`).join('');
        const status=x.all_zero?bi('全零参考字 · 已跳过编码','All-zero reference · encoding skipped'):
            x.encoded?bi('已编码','Encoded'):bi('未编码','Uncoded');
        const range=Math.max(1e-15,...x.llr.map(Math.abs));
        host.innerHTML=`<div class="iq-report-head">${esc(status)} · ${esc(x.channel)}
            <small>${x.frames} ${bi('帧 · 译码前错比特','frames · pre-decoder errors')} ${fmt(x.bit_errors)} / ${fmt(x.bit_total)}</small></div>
            <p class="small muted">${bi('显示第一个实验点的首帧，最多 256 位。标红处为硬判决错误。位置从 0 起，导出保留所选帧的全部位。','Frame 1 at the first point, up to 256 bits. Red indicates a hard-decision error. Indices start at 0. The export includes every bit of the preview frames.')}</p>
            <h3>${bi('消息','Message')} · ${x.payload} bit · ${bi('重量','Weight')} ${x.source_weight[0]}</h3>
            <div class="bit-grid">${blocks(x.source,false)}</div>
            <h3>${bi('发送比特','Transmitted bits')} · ${x.N} bit · ${bi('重量','Weight')} ${x.codeword_weight[0]}</h3>
            <div class="bit-grid">${blocks(x.bits,true)}</div>
            <h3>${bi('接收硬判决','Received hard decisions')} · ${bi('LLR 为负时判为 1','Negative LLR selects 1')}</h3>
            <div class="bit-grid">${blocks(x.llr.map(y=>Number(y<0)),true)}</div>
            <h3>${bi('平移前的 LLR','LLR before centering')} · ±${formatMetric(range)}</h3>
            <svg class="bit-llr" viewBox="0 0 1024 124" preserveAspectRatio="none" role="img" aria-label="${bi('正负 LLR 与硬判决错误','Signed LLR and decision errors')}">
              <path d="M0 62H1024" stroke="#899ab5"/>
              ${x.llr.map((v,i)=>{
                  const size=1024/n,y=60*(v/range),tip=esc('#'+i+' · LLR '+formatMetric(v));
                  return `<rect x="${size*i+.5}" y="${62-Math.max(y,0)}" width="${size-1}" height="${Math.max(.5,Math.abs(y))}"
                    fill="${wrong.has(i)?'#bd371f':v<0?'#2757ad':'#7999be'}" class="${wrong.has(i)?'wrong':''}" data-tip="${tip}"><title>${tip}</title></rect>`;
              }).join('')}
            </svg>
            <div class="wf-title small muted"><span>0</span><span>${n-1}</span></div>
            <p class="small muted">${bi('任务 FER / BER 参考','Task FER / BER reference')} · ${x.bit_reference==='payload'?bi('净信息位','Payload bits'):bi('发送比特','Transmitted bits')}</p>`;
        submit.disabled=false;
    }catch(e){if(d.open)host.textContent=e.message;}
    bindSampleDownload(d,submit,request,'bits','polarsim-bits.npz');
}
document.addEventListener('click',e=>{
    const iq=e.target.closest('[data-iq]'),bits=e.target.closest('[data-bits]');
    if(iq)signalTrace({task_id:iq.dataset.iq,frames:8});
    if(bits)bitTrace({task_id:bits.dataset.bits,frames:8});
});

function linkSwitches(){
    const list=[
        ['coding',bi('信道编码','Coding'),bi('选择码和码率。普通 LLR 信道直接使用全零参考字。','Select the code and rate. Ordinary LLR channels use the all-zero reference.')],
        ['wave',bi('波形收发','Transceiver'),bi('启用复基带收发，支持 QPSK、QAM、OFDM、OTFS 和 AFDM。','Enable complex baseband including QPSK, QAM, OFDM, OTFS and AFDM.')],
        ['propagation',bi('物理信道','Channel'),bi('关闭后，波形无噪声直通。无波形时可直接指定 LLR 和翻转位置。','Disable for noiseless waveform loopback or controlled LLR input without a waveform.')],
        ['decode',bi('纠错译码','Decoder'),bi('关闭时按发送比特统计。未编码时只允许兼容 x_uncoded 的程序。','When off, compare transmitted bits. Uncoded input requires an x_uncoded compatible decoder.')]];
    return `<div class="tpl-switch">${list.map(([key,label,tip])=>`<label data-tip="${esc(tip)}"><input type="checkbox" name="${key}"><span>${label}</span></label>`).join('')}</div>`;
}
function linkState(f,axis=''){
    const rawOK=programOptions('decoder').some(p=>!p.bypass&&p.families.includes('x_uncoded'));
    for(const [key,dimension] of [['wave','waveform'],['coding','design'],['propagation','channel'],['decode','decoder']]){
        f[key].disabled=axis===dimension;
        if(f[key].disabled)f[key].checked=true;
    }
    if(!rawOK&&!f.coding.checked){
        if(axis==='decoder'){
            f.coding.checked=true;
            f.coding.disabled=true;
        }else{
            f.decode.checked=false;
            f.decode.disabled=true;
        }
    }
    return {code:f.coding.checked,wave:f.wave.checked,propagate:f.propagation.checked,decode:f.decode.checked};
}
function linkMessage({code,wave,propagate,decode},zero=false){
    const ref=decode?bi('按净信息位统计 FER / BER。','FER / BER use payload bits.'):bi('按发送比特统计 FER / BER，不含波形填充。','FER / BER use transmitted bits without filler.');
    const route=wave?(propagate?bi('Eb 含填充与前缀。','Eb includes prefix and filler.'):bi('波形无噪声直通。','Noiseless waveform loopback.')):
        propagate?bi('快速 LLR 信道使用全零参考字，跳过实际编码。','Direct LLR channels use the all-zero word and skip encoding.'):
        zero?bi('全零参考字跳过编码。可指定每帧翻转的 LLR 位置。','Zero-word input skips encoding. Choose the LLR signs to flip per frame.'):
        code?bi('直接检查编码结果，或翻转指定位置的 LLR。','Inspect encoded bits or flip selected LLR signs.'):
             bi('直接发送源比特，可翻转指定位置的 LLR。','Source bits with optional LLR sign flips.');
    return route+' '+ref;
}

function openSignalSetup(initial={},onSave=null){
    const base=initial.config||initial.common||{};
    const comparison=initial.task_type==='comparison'||!!initial.variants;
    const coded=!!(initial.code_ids?.length||base.code_id||initial.variants?.some(v=>v.code_id)||
        (onSave&&!('source_bits' in base)&&(base.decoder||initial.variants)));
    const d=smallForm('signal-setup',bi('自由组合实验','Custom link experiment'),`
        <div class="wf-line">
            <label>${bi('实验类型','Experiment')}<select name="axis">
            <option value="">${bi('统计任务','Statistics')}</option>
            ${['waveform','channel','decoder','design','pipeline'].map(k=>`<option value="${k}">${bi('对比 · ','Compare · ')+axisTitle(k)}</option>`).join('')}</select></label>
            <label>${bi('序列名称','Sequence name')}<input name="name" maxlength="160" placeholder="${bi('自动命名','Automatic')}" value="${esc(initial.name)}"></label>
            <label>${bi('源比特数 / 帧','Source bits / frame')}<input name="source_bits" type="number" min="2" max="16384" required value="${esc(base.source_bits??128)}"></label></div>
        ${linkSwitches()}
        <div id="signal-flow" class="iq-flow"></div>
        <section class="wf-block"><h3>${bi('公共条件','Shared settings')}</h3>
            <div class="wf-roles" data-iq-roles id="signal-common"></div>
            <div class="wf-line">${samplingFields({...base,chunk_size:base.chunk_size||1024,batch_size:base.batch_size||128})}</div>
            <div class="wf-line">${timingFields({...base,isolated:initial.isolated},true)}</div>
            <div class="wf-line"><label>${bi('样本条件','Sampling policy')}<select name="fairness">
            <option value="seed">${bi('仅同种子','Same seed only')}</option><option value="paired">${bi('同源比特与噪声流','Same source and noise streams')}</option></select></label>
            <label class="check"><input type="checkbox" name="adaptive">${bi('使用精度停止','Stop on precision')}</label>
            <label>${bi('最小帧数','Minimum frames')}<input name="min_frames" type="number" min="1" required value="${esc(base.min_frames??1000)}"></label>
            <label>${bi('相对半宽','Relative half-width')}<input name="relative_halfwidth" type="number" step="any" min=".000001" max=".999999" required value="${esc(base.relative_halfwidth??.2)}"></label></div>
        </section>
        <section id="signal-variants" hidden><div class="wf-title"><h3>${bi('方案与基准','Variants & baseline')}</h3>
            <button type="button" id="signal-add">${bi('＋ 添加方案','+ Add variant')}</button></div><div id="signal-arms"></div></section>
        <section class="wf-block">
            <div class="wf-title"><h3>${bi('输入与帧结构','Input & frame layout')}</h3>
              <div class="sample-actions">${sampleVariantField()}<button type="button" id="signal-bits" data-tip="${bi('检查首批消息、发送比特与软信息。','Inspect the first batch of source bits, transmitted bits and LLR.')}">${bi('比特预览','Inspect bits')}</button>
              <button type="button" id="signal-preview" data-tip="${bi('预览首批 I/Q 与星座，采样不会写入任务。','Preview I/Q and constellation without committing frames.')}">${bi('预览波形','Preview I/Q')}</button></div></div>
            <div id="signal-cost" class="small"></div>
            <small class="muted" id="signal-reference"></small>
            <details><summary>${bi('关注的统计量','Highlighted metrics')}</summary><div id="signal-metrics" class="wf-metrics"></div></details>
        </section>
        <div class="wf-line"><label>${bi('短备注','Short note')}<input name="note" value="${esc(initial.note)}" maxlength="100"></label>
        <label>${bi('优先级','Priority')}<input name="priority" required type="number" min="0" max="100" value="${esc(initial.priority??0)}"></label>
        <label class="check"><input type="checkbox" name="start" ${initial.start===false?'':'checked'}>${bi('创建后运行','Run after creation')}</label></div>`,
        onSave?bi('使用此流程','Use this setup'):bi('创建实验','Create experiment'));
    d.classList.add('workflow-dialog');
    const form=d.querySelector('form'),f=form.elements,footer=d.querySelector('.dialog-footer'),button=footer.querySelector('[type=submit]');
    const errors=d.querySelector('.dialog-body > .error'),common=$('signal-common'),arms=$('signal-arms'),picker=$('signal-metrics');
    footer.prepend(errors);
    footer.insertAdjacentHTML('afterbegin','<div id="signal-count" role="status"></div>');
    const inspect=$('signal-preview'),bits=$('signal-bits');
    const sampleArm=d.querySelector('[data-sample-variant]');
    let version=0,timer,ready=null,submitting=false,roles=[],variable=[];
    let metrics=initial.metrics||['FER','BER','waveform.papr_db','waveform.evm_pct'];
    f.axis.value=comparison?initial.axis||'waveform':'';
    f.coding.checked=coded;
    f.decode.checked=coded?base.decoder!=='hard_bits':!!base.decoder&&base.decoder!=='hard_bits';
    f.wave.checked=!!(base.waveform||initial.variants?.some(a=>a.waveform)||initial.axis==='waveform'||
        (!onSave&&!base.channel&&!base.decoder)||base.channel?.model?.startsWith('iq_')||
        (onSave&&initial.axis==='waveform'));
    f.propagation.checked=!['llr-input','iq_loopback'].includes(base.channel?.model);
    const remembered={},armMemory=[];
    let state,oldAxis,previousSnrs=f.snrs.value;
    function remember(values,entry,prev){
        Object.assign(entry,values);
        if(values.channel)entry[prev.wave?'iq':prev.propagate?'llr':'input']=values.channel;
        if(values.decoder)entry[prev.code?'fec':'raw']=Object.fromEntries(Object.entries(values).filter(([k])=>k.startsWith('decoder')||k==='list_size'));
    }
    function recall(entry,defaults){
        const out={...defaults,...entry,...entry[state.code?'fec':'raw']};
        out.channel=entry[state.wave?'iq':state.propagate?'llr':'input']||defaults.channel;
        if(!state.propagate&&!state.wave&&out.channel?.model!=='llr-input')out.channel={model:'llr-input'};
        return out;
    }
    f.adaptive.checked=base.adaptive===true;
    f.fairness.value=initial.fairness||'seed';

    function visibility(){
        const stat=!f.axis.value,{wave,code,decode,propagate}=state,raw=!code;
        const zero=!wave&&(propagate||common.querySelector('[data-parameter=source]')?.value==='zero_word');
        const show=(key,visible)=>{
            const input=f[key];input.closest('label').hidden=!visible;
            if(input.type!=='checkbox')input.disabled=!visible;
        };
        const noNoise=!propagate;
        if(noNoise&&!f.snrs.disabled){previousSnrs=f.snrs.value;f.snrs.value=base.snrs?.length===1?String(base.snrs[0]):'0';}
        else if(!noNoise&&f.snrs.disabled)f.snrs.value=previousSnrs;
        show('snrs',!noNoise);
        inspect.hidden=!wave;
        show('source_bits',raw);show('fairness',!stat);show('adaptive',stat);
        show('min_frames',stat&&f.adaptive.checked);show('relative_halfwidth',stat&&f.adaptive.checked);
        show('isolated',!stat);show('warmup',decode&&f.timing.checked);show('repeats',decode&&f.timing.checked);
        d.querySelector('.wf-timing').hidden=!decode||!f.timing.checked;
        f.timing.parentElement.lastChild.textContent=bi(' 测量各环节耗时',' Measure stage times');
        $('signal-variants').hidden=stat;
        const stages=[zero?bi('全零参考','Zero word'):bi('源比特','Source')];
        if(code&&!zero)stages.push(bi('编码','Encode'));
        if(wave)stages.push(bi('波形发送','Transmit'));
        if(propagate)stages.push(wave?bi('I/Q 信道','I/Q channel'):bi('LLR 信道','LLR channel'));
        else stages.push(wave?bi('直通','Loopback'):bi('指定 LLR','Controlled LLR'));
        if(wave)stages.push(bi('波形接收','Receive'));
        stages.push(decode?bi('译码','Decode'):bi('硬判决','Hard decision'),bi('统计','Metrics'));
        $('signal-flow').innerHTML=stages.map(x=>`<span>${x}</span>`).join('<i>→</i>');
        $('signal-reference').textContent=linkMessage(state,zero);
    }
    function appendArm(item={}){
        const i=arms.children.length,card=document.createElement('div');
        card.className='wf-arm';
        card.innerHTML=`<div class="wf-title"><label class="check"><input type="radio" name="ref" ${i===0?'checked':''}>${bi('基准','Baseline')}</label>
            <input data-label required aria-label="${bi('方案名称','Variant name')}" maxlength="60" value="${esc(item.label||String.fromCharCode(65+i))}">
            <button type="button" aria-label="${bi('移除','Remove')}">×</button></div><div data-iq-roles class="wf-roles"></div>`;
        arms.append(card);
        const wave=['ofdm','otfs','afdm','single_carrier'][i%4];
        card.lastElementChild.toggleAttribute('data-iq-roles',state.wave);
        const chan=state.wave?['iq_awgn','iq_flat','iq_echo','iq_loopback'][i%4]:['awgn','rayleigh','rician','nakagami'][i%4];
        const code=app.codes.find(c=>c.code_hash===common.querySelector('[data-code-id]')?.value);
        workflowRoles(card.lastElementChild,variable,{waveform:{model:wave},channel:{model:chan},
            list_size:f.axis.value==='decoder'?Math.min(1024,4**i):1,code_id:app.codes[i]?.code_hash,...item},!state.code?['x_uncoded']:code?[code.family]:[]);
        card.querySelector('button').onclick=()=>{
            if(arms.children.length<=2)return;
            card.remove();update();
            if(!arms.querySelector('[name=ref]:checked'))arms.querySelector('[name=ref]').checked=true;
            schedule();
        };
        function update(){
            for(const b of arms.querySelectorAll('button'))b.hidden=arms.children.length<=2;
            $('signal-add').disabled=arms.children.length>=16;
        }
        update();
    }
    function rebuild(first=false){
        const axis=f.axis.value;
        let saved=[],baseline=first?initial.baseline:0;
        if(!first){
            try{remember(readRoles(common,false),remembered,state);}catch{}
            if(axis&&axis===oldAxis){
                saved=[...arms.children].map((el,i)=>{
                    if(el.querySelector('[name=ref]').checked)baseline=i;
                    const memo=armMemory[i]||={};
                    try{remember(readRoles(el,false),memo,state);}catch{}
                    memo.label=el.querySelector('[data-label]').value;
                    return memo;
                });
            }else armMemory.length=0;
        }
        oldAxis=axis;
        state=linkState(f,axis);
        const {code,wave,propagate,decode}=state;
        roles=[...(code?['design']:[]),...(wave?['waveform']:[]),...(propagate||!wave?['channel']:[]),...(decode?['decoder']:[])];
        variable=axis==='pipeline'?roles.filter(k=>k!=='channel'||propagate):axis?[axis]:[];
        common.toggleAttribute('data-iq-roles',wave);
        common.toggleAttribute('data-llr-input',!propagate&&!wave);
        const shared=recall(remembered,{...base,code_id:base.code_id||initial.code_ids?.[0],list_size:base.list_size||initial.list_sizes?.[0]||1});
        workflowRoles(common,roles.filter(k=>!variable.includes(k)),shared,code?[]:['x_uncoded']);
        common.hidden=!common.children.length;
        if(onSave)allowTemplateCodeSlot(common,shared);
        if(axis==='decoder'&&code){
            common.querySelector('[data-code-id]').addEventListener('change',e=>{
                const c=app.codes.find(c=>c.code_hash===e.target.value);
                for(const el of arms.children)workflowProgram(el,'decoder',{},c?[c.family]:[]);
            });
        }
        arms.replaceChildren();
        if(axis){
            const items=first&&initial.variants|| (saved.length?saved.map((entry,i)=>recall(entry,{
                channel:{model:wave?['iq_awgn','iq_flat'][i%2]:['awgn','rayleigh'][i%2]}})):[{},{}]);
            for(const item of items)appendArm(item);
            if(baseline)arms.children[baseline].querySelector('[name=ref]').checked=true;
        }
        visibility();
    }

    function asStat(common){
        const {code_id,list_size,...config}=common;
        return {config,code_ids:code_id?[code_id]:[],list_sizes:[list_size||1]};
    }
    function read(validate=false){
        const axis=f.axis.value,{decode,code,propagate,wave}=state;
        const data={name:f.name.value.trim(),priority:+f.priority.value,note:f.note.value.trim(),description:initial.description||'',metrics,start:f.start.checked};
        const cfg={...readSampling(f),...readRoles(common,validate)};
        if(!decode){
            cfg.decoder='hard_bits';
            if(f.timing.checked)cfg.timing={warmup:0,repeats:1};
        }
        if(!code)cfg.source_bits=+f.source_bits.value;
        if(wave&&!propagate)cfg.channel={model:'iq_loopback'};
        if(axis){
            const variants=[...arms.children].map(el=>({label:el.querySelector('[data-label]').value.trim(),...readRoles(el,validate)}));
            const baseline=[...arms.children].findIndex(el=>el.querySelector('[name=ref]').checked);
            return {...data,task_type:'comparison',common:cfg,axis,variants,baseline,fairness:f.fairness.value,isolated:f.isolated.checked};
        }
        Object.assign(cfg,{adaptive:f.adaptive.checked,auto_extend:false,extended_max_frames:cfg.max_frames});
        if(cfg.adaptive)Object.assign(cfg,{min_frames:+f.min_frames.value,relative_halfwidth:+f.relative_halfwidth.value});
        return {...data,task_type:'statistics',...asStat(cfg)};
    }
    async function preview(v){
        try{
            const body=read(),data=onSave?await templateDraftPreview(body):await api('/api/experiments/preview',body);
            if(!d.open||v!==version)return;
            if(data.invalid_metrics.length){
                metrics=metrics.filter(k=>!data.invalid_metrics.includes(k));
                if(!metrics.length)metrics=['FER'];
                makeMetricPicker(picker,data.fields,metrics);schedule();return;
            }
            makeMetricPicker(picker,data.fields,metrics);
            sampleVariants(sampleArm,data.comparison);
            const layouts=data.comparison?data.comparison.variants.map(x=>[x.label,x.geometry,x]):[['',data.examples[0].config.channel?.geometry,data.examples[0].config]];
            $('signal-cost').textContent=layouts.map(([label,g,x])=>!g?[label,'N = '+x.N,bi('净信息位 ','Payload ')+x.payload].filter(Boolean).join(' · '):[label,fmt(g.samples)+bi(' 采样',' samples'),
                g.pad_bits!=null?fmt(g.pad_bits)+bi(' 填充位',' filler bits'):'',g.prefix!=null?bi('前缀 ','Prefix ')+g.prefix:'',
                'E = '+formatMetric(g.energy)].filter(Boolean).join(' · ')).join('\n');
            $('signal-count').textContent=fmt(data.tasks_count)+bi(' 个任务 · ',data.tasks_count===1?' job · ':' jobs · ')+fmt(data.total_frames)+bi(' 帧',' frames');
            ready={raw:JSON.stringify(body),plan_hash:data.comparison?.plan_hash||data.plan_hash};
            button.disabled=false;sampleArm.disabled=bits.disabled=inspect.disabled=!app.account?.can_run||!!data.open_code;
        }catch(err){if(d.open&&v===version){errors.textContent=err.message;$('signal-count').textContent='';}}
    }
    function schedule(){
        if(submitting)return;
        if(ready)try{if(ready.raw===JSON.stringify(read()))return;}catch{}
        ready=null;errors.textContent='';button.disabled=true;bits.disabled=inspect.disabled=true;clearTimeout(timer);
        sampleArm.disabled=true;
        $('signal-cost').textContent='—';
        $('signal-count').textContent=bi('正在核对…','Validating…');
        const v=++version;
        timer=setTimeout(()=>preview(v),200);
    }
    for(const key of ['axis','coding','wave','propagation','decode'])f[key].onchange=()=>rebuild();
    common.addEventListener('change',e=>{if(e.target.matches('[data-parameter=source]'))visibility();});
    f.timing.onchange=()=>{
        f.isolated.checked=f.timing.checked;visibility();
        const key=state.wave?'waveform.time_us':state.decode?'decoder.time_us':'channel.time_us';
        if(f.timing.checked&&!metrics.includes(key))metrics=[key,...metrics];
    };
    f.adaptive.onchange=visibility;
    $('signal-add').onclick=()=>{appendArm();schedule();};
    picker.onchange=()=>{metrics=selectedMetrics(picker);};
    function inspectSamples(show){
        if(!ready||submitting)return;
        try{
            const experiment=read(true);
            if(JSON.stringify(experiment)!==ready.raw){schedule();return;}
            if(!onSave)experiment.plan_hash=ready.plan_hash;
            const request={experiment,frames:8};
            if(experiment.common)request.variant=+sampleArm.value;
            show(request);
        }catch(err){errors.textContent=err.message;}
    }
    inspect.onclick=()=>inspectSamples(signalTrace);
    bits.onclick=()=>inspectSamples(bitTrace);
    form.addEventListener('input',schedule);form.addEventListener('change',schedule);
    d.addEventListener('close',()=>{clearTimeout(timer);version++;});
    form.onsubmit=async e=>{
        e.preventDefault();
        if(!ready||submitting)return;
        try{
            const body=read(true);
            if(JSON.stringify(body)!==ready.raw){schedule();return;}
            submitting=true;button.disabled=true;
            if(onSave){await onSave(body);d.close();return;}
            const seq=await api('/api/experiments',{...body,plan_hash:ready.plan_hash});
            d.close();await poll();await selectSequence(seq.id);
        }catch(e){errors.textContent=e.message;}
        finally{submitting=false;button.disabled=false;}
    };
    rebuild(true);schedule();
    return d;
}
