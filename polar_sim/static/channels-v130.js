'use strict';
function channelInput(name){return $('batch-form').querySelector(`[name="${name}"]`);}
const dopplerFields=['symbol_rate_hz','max_doppler_hz','los_doppler_hz','episode_frames','sinusoids'];
const channelFields=['channel_mode','channel_model','channel_modulation','channel_fading','channel_K_dB','channel_m','channel_block_symbols','channel_profiles',...dopplerFields.map(k=>'channel_'+k)];
preferenceForms['batch-form'].push(...channelFields);
let editingChannel=null;

function readChannel(){
    const f=$('batch-form'),model=channelInput('channel_model').value;
    const p=programFor('channel',model);
    if(!p?.enabled)throw Error(bi('请选择可用信道','Select an enabled channel'));
    if(!p.builtin)return {model:p.id,version:p.version,parameters:paramValues($('channel-params'))};
    const modulation=channelInput('channel_modulation').value;
    if(model==='awgn')return modulation==='bpsk'?{model}:{model,modulation};
    const c={model,fading:channelInput('channel_fading').value,modulation};
    for(const [field,key,needed]of [['channel_K_dB','K_dB',['rician','shadowed_rician'].includes(model)],['channel_m','m',['nakagami','shadowed_rician'].includes(model)],['channel_block_symbols','block_symbols',c.fading==='block']]){
        if(needed){const input=channelInput(field);if(!input.reportValidity())throw Error(tr('请检查信道参数'));c[key]=Number(input.value);}
    }
    if(c.fading==='doppler')for(const key of dopplerFields){
        if(key==='los_doppler_hz'&&!['rician','shadowed_rician'].includes(model))continue;
        const input=channelInput('channel_'+key);if(!input.reportValidity())throw Error(tr('请检查多普勒参数'));c[key]=Number(input.value);
    }
    return c;
}
function fillChannel(c){
    const f=$('batch-form');c=c||{model:'awgn'};
    const spec=library.items.find(p=>p.kind==='channel'&&p.id===c.model&&(!c.version||p.version===c.version));
    channelInput('channel_model').value=spec?programValue(spec):c.model;
    programFields($('channel-params'),spec&&!spec.builtin?spec:null,c.parameters,true);
    channelInput('channel_modulation').value=c.modulation||'bpsk';
    channelInput('channel_fading').value=c.fading||'frame';
    channelInput('channel_K_dB').value=c.K_dB??10;
    channelInput('channel_m').value=c.m??1;
    channelInput('channel_block_symbols').value=c.block_symbols??128;
    for(const [key,value]of Object.entries({symbol_rate_hz:1000000,max_doppler_hz:1000,los_doppler_hz:0,episode_frames:16,sinusoids:32}))channelInput('channel_'+key).value=c[key]??value;
    channelFieldsVisible();
}
function savedChannelProfiles(){
    try{const c=JSON.parse(channelInput('channel_profiles').value||'[]');if(Array.isArray(c)&&c.length<=32&&c.every(v=>v&&typeof v==='object'&&!Array.isArray(v)))return c;}catch{}
    return [];
}
function writeChannelProfiles(items){
    channelInput('channel_profiles').value=JSON.stringify(items);
    renderChannelProfiles();clearTaskCustomization();rememberForm('batch-form');batchCount();
}
function renderChannelProfiles(){
    const items=savedChannelProfiles();
    $('channel-profiles-list').innerHTML=items.map((c,i)=>`<div class="channel-profile-row"><span>${esc(channelDescription(c))}</span><div class="actions"><button type="button" data-channel-edit="${i}">${tr("编辑")}</button><button type="button" data-channel-remove="${i}">${tr("移除")}</button></div></div>`).join('')||'<p class="muted small">'+bi('先设置上面的信道参数，再点击“加入集合”。','Configure a channel, then choose Add to collection.')+'</p>';
    $('channel-add').textContent=editingChannel==null?tr('加入集合'):tr('保存此项修改');
    $('channel-edit-cancel').hidden=editingChannel==null;
}
function channelFieldsVisible(){
    const f=$('batch-form'),model=channelInput('channel_model').value;
    const spec=typeof programFor==='function'?programFor('channel',model):null;
    const external=!!spec&&!spec.builtin,fading=!external&&model!=='awgn';
    if(typeof programFields==='function')programFields($('channel-params'),external?spec:null);
    field(channelInput('channel_modulation'),!external);
    $('builtin-channel-fields').hidden=external;
    field(channelInput('channel_fading'),fading);
    field(channelInput('channel_K_dB'),['rician','shadowed_rician'].includes(model));
    field(channelInput('channel_m'),['nakagami','shadowed_rician'].includes(model));
    channelInput('channel_m').min=model==='nakagami'?.5:.01;
    field(channelInput('channel_block_symbols'),fading&&channelInput('channel_fading').value==='block');
    const ns=[...app.batchCodes||[]].map(id=>app.codes.find(c=>c.code_hash===id)?.N).filter(Boolean);
    channelInput('channel_block_symbols').max=(ns.length?Math.min(...ns):16384)/(channelInput('channel_modulation').value==='qpsk'?2:1);
    const temporal=fading&&channelInput('channel_fading').value==='doppler';
    for(const key of dopplerFields)field(channelInput('channel_'+key),temporal&&(key!=='los_doppler_hz'||['rician','shadowed_rician'].includes(model)));
    const fs=Number(channelInput('channel_symbol_rate_hz').value);
    channelInput('channel_max_doppler_hz').max=fs/4;
    channelInput('channel_los_doppler_hz').min=-fs/4;channelInput('channel_los_doppler_hz').max=fs/4;
    const many=channelInput('channel_mode').value==='multiple';
    $('channel-collection').hidden=!many;
    $('channel-add').disabled=!many;
    if(external){
        $('channel-assumptions').textContent=(spec.readme?.[uiLocale]||spec.name).slice(0,380);
        return;
    }
    const modulation=channelInput('channel_modulation').value.toUpperCase();
    $('channel-assumptions').textContent=modulation+tr(' · 完美 CSI / 理想频偏补偿 · 平均 Eb/N₀ · 平均信道功率为 1。')+(temporal?tr('片段内跨帧连续，片段间独立；置信区间和自适应停止按完整独立片段计算。')+(model==='nakagami'?tr('Nakagami 包络采用高斯 copula；其复信道相关性不等同 Jakes。'):tr('散射采用有限高斯正弦叠加近似 Jakes 相关；Shadowed Rician 的 LOS 阴影在片段内保持不变。')):tr('帧间独立；K/m 默认值仅为自定义统计参数。'))+(modulation==='QPSK'?tr('Gray QPSK 每符号两比特；衰落块长度以调制符号计。'):model==='awgn'?tr('保留原有 AWGN 随机流。'):'');
}
const channelPreviousContext=contextFields;
contextFields=function(){channelPreviousContext();channelFieldsVisible();};
const channelPreviousPrepare=prepareBatch;
prepareBatch=function(identity,clone){
    editingChannel=null;channelPreviousPrepare(identity,clone);
    const f=$('batch-form');
    if(clone){channelInput('channel_mode').value='single';channelInput('channel_profiles').value='[]';fillChannel(clone.config.channel);}
    decoderFields(clone?.config);renderChannelProfiles();channelFieldsVisible();batchCount();
};
const channelPreviousBase=baseBatchRequest;
baseBatchRequest=function(){
    const body=channelPreviousBase(),f=$('batch-form');
    if(channelInput('channel_mode').value==='multiple'){
        if(editingChannel!=null)throw Error(tr('请先保存信道集合中正在编辑的配置'));
        body.channels=savedChannelProfiles();
        if(!body.channels.length)throw Error(tr('请向信道集合加入至少一个配置'));
    }else body.config.channel=readChannel();
    return applyDecoder(body);
};
groupBatchPlan=function(plan){
    const groups=new Map();
    for(const p of plan.tasks){
        const c=p.config,key=p.code.code_hash+':'+c.list_size+channelCurveSuffix(c.channel);
        if(!groups.has(key))groups.set(key,{code:p.code,L:c.list_size,channel:c.channel,channel_label:channelDescription(c.channel),tasks:[],rules:new Map()});
        const g=groups.get(key);g.tasks.push(p);
        const rule=JSON.stringify([c.adaptive,c.min_frames,c.max_frames,c.auto_extend,c.extended_max_frames]);
        if(!g.rules.has(rule))g.rules.set(rule,{config:c,snrs:[]});g.rules.get(rule).snrs.push(c.snrs[0]);
    }
    return [...groups.values()];
};
function updateBatchCount(){
    const f=$('batch-form'),n=app.batchCodes?.size||0,L=f.elements.list_sizes.value.split(',').filter(s=>s.trim()).length;
    const s=f.elements.snr_mode.value==='points'?f.elements.snrs.value.split(',').filter(s=>s.trim()).length:Math.max(0,Math.floor((Number(f.elements.snr_stop.value)-Number(f.elements.snr_start.value))/Number(f.elements.snr_step.value)+1+1e-8));
    const ch=channelInput('channel_mode').value==='multiple'?savedChannelProfiles().length:1;
    const valid=Number.isFinite(s)&&s>0&&s<=200;
    $('batch-count').textContent=valid?bi(`${n} 个码 × ${s} 个 SNR × ${L} 个列表大小 × ${ch} 个信道配置 = ${n*s*L*ch} 个任务`,
        `${n} codes × ${s} SNRs × ${L} list sizes × ${ch} channels = ${n*s*L*ch} tasks`):
        bi('请设置有效的 SNR 点，最多 200 个。','Enter a valid SNR range of up to 200 points.');
    channelFieldsVisible();
};
$('channel-add').onclick=()=>{
    try{
        const c=readChannel(),items=savedChannelProfiles(),signature=JSON.stringify(c);
        if(items.some((v,i)=>i!==editingChannel&&JSON.stringify(v)===signature))throw Error(tr('集合中已有相同信道配置'));
        if(editingChannel==null){if(items.length>=32)throw Error(tr('最多 32 个信道配置'));items.push(c);}else items[editingChannel]=c;
        editingChannel=null;writeChannelProfiles(items);$('batch-error').textContent='';
    }catch(e){$('batch-error').textContent=e.message;}
};
$('channel-edit-cancel').onclick=()=>{editingChannel=null;renderChannelProfiles();};
$('channel-clear').onclick=()=>{editingChannel=null;writeChannelProfiles([]);};
$('channel-profiles-list').onclick=e=>{
    const b=e.target.closest('button');if(!b)return;const items=savedChannelProfiles();
    if(b.dataset.channelEdit!=null){editingChannel=Number(b.dataset.channelEdit);fillChannel(items[editingChannel]);renderChannelProfiles();}
    if(b.dataset.channelRemove!=null){items.splice(Number(b.dataset.channelRemove),1);editingChannel=null;writeChannelProfiles(items);}
};
$('batch-form').addEventListener('change',e=>{if(channelFields.includes(e.target.name)){clearTaskCustomization();channelFieldsVisible();batchCount();}});
restoreForm('batch-form');renderChannelProfiles();channelFieldsVisible();
