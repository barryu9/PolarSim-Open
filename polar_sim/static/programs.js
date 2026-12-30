'use strict';

const library = {items:[],errors:[],kind:'channel',selected:null,revision:0};
function programKind(k) {
    return k==='waveform'?bi('波形收发','Waveforms'):k==='design'?bi('码设计','Code design'):k==='channel'?bi('信道','Channels'):bi('译码器','Decoders');
}
function programName(p) { return p.name+' · v'+p.version+(p.note?' · '+p.note:''); }
function programValue(p) { return p.builtin?p.id:p.id+'@'+p.version; }
function programFor(kind,key) { return library.items.find(p=>p.kind===kind&&programValue(p)===key); }
function programRef(p) {return {kind:p.kind,id:p.id,version:p.version,sha256:p.sha256};}
function programOptions(kind) {
    return library.items.filter(p=>p.kind===kind&&p.enabled).sort((a,b)=>Number(b.favorite)-Number(a.favorite));
}
function optionList(select,items,prefer) {
    const current=prefer||select.value;
    select.replaceChildren(...items.map(p=>new Option((p.favorite?'★ ':'')+programName(p),programValue(p))));
    if(items.some(p=>programValue(p)===current))select.value=current;
    select.disabled=items.length===0;
}
function showProgramDoc(p) {
    if(!p)return;
    $('program-title').textContent=programName(p);
    const desc=p.readme?.[uiLocale]||p.readme?.en||p.readme?.['zh-CN']||bi('未附说明文档。','No README supplied.');
    const rows=p.parameters.map(f=>`<div><strong>${esc(fieldTitle(f))}</strong><code>${esc(f.key)}</code>
        <small>${esc(fieldRange(f))} · ${bi('默认','Default')} ${esc(f.default)}</small>
        ${fieldHelp(f)?'<small>'+esc(fieldHelp(f))+'</small>':''}</div>`);
    $('program-doc').innerHTML=`<div class="program-kind">${esc(programKind(p.kind))} · ${esc(p.id)} · API ${p.api}</div>
        <div class="program-readme">${esc(desc)}</div>
        ${p.kind==='decoder'?'<p>L = 1'+(p.max_list_size>1?' – '+p.max_list_size:'')+'</p>':''}
        ${rows.length?'<div class="program-doc-rows">'+rows.join('')+'</div>':''}
        ${p.compatibility?'<p class="program-kind">'+bi('兼容性测试通过','Compatibility passed')+' · '+esc(p.compatibility.tested_at?.slice(0,10))+'<br>'+esc(p.compatibility.checks.join(' · '))+'</p>':''}
        ${outputDocumentation(p)}
        <details class="program-fingerprint"><summary>SHA-256</summary><code>${esc(p.sha256)}</code></details>`;
    $('program-guide').showModal();
    if(p.enabled&&p.kind!=='design'&&app.account?.can_run){
        const host=document.createElement('div');
        $('program-doc').append(host);drawRole(host,programRef(p));
    }
}
function renderPrograms() {
    const groups=['channel','decoder','design','waveform'];
    $('contract-link').href='/api/programs/contract?lang='+uiLocale;
    $('program-kinds').innerHTML=groups.map(k=>`<button type="button" data-kind="${k}" aria-pressed="${library.kind===k}">${programKind(k)} <span>${library.items.filter(p=>p.kind===k).length}</span></button>`).join('');
    const words=$('program-query').value.trim().toLowerCase().split(/\s+/);
    const items=library.items.filter(p=>p.kind===library.kind&&words.every(w=>
        [p.name,p.id,p.version,p.note,p.sha256,...(p.outputs||[]).flatMap(f=>[f.key,fieldTitle(f)]),...(p.families||[]),...p.parameters.flatMap(f=>[f.key,fieldTitle(f)])]
            .some(v=>String(v||'').toLowerCase().includes(w)))).sort((a,b)=>Number(b.favorite)-Number(a.favorite));
    $('program-errors').textContent=library.errors.map(e=>e.program+' · '+serverText(e.message)).join('\n');
    $('program-count').textContent=bi(`${items.length} 个版本 · 停用只限制新建，已建任务仍按原版本完成。`,
        `${items.length} versions · Disabling a version only affects new jobs. Existing tasks retain their version.`);
    $('program-grid').innerHTML=items.map(p=>{
        const desc=p.readme?.[uiLocale]||p.readme?.en||p.readme?.['zh-CN']||'';
        const features=['channel','waveform'].includes(p.kind)?p.parameters.map(f=>fieldTitle(f)):[...(p.families||[]),...(p.kind==='decoder'?['L ≤ '+p.max_list_size]:[])];
        const pref=p.favorite?bi('取消收藏','Remove favorite'):bi('收藏','Favorite');
        const policy=p.enabled?bi('停用','Disable'):bi('启用','Enable');
        return `<article class="panel program-card" data-key="${esc(p.key)}">
          <div class="program-card-top"><span class="program-kind">${p.builtin?bi('内置','Built-in'):bi('本地接入','Installed')} · v${esc(p.version)}</span>
            <span class="program-state" data-on="${p.enabled}">${p.changed?bi('指纹变化','Changed'):p.enabled?bi('可用','Available'):bi('已停用','Disabled')}</span></div>
          <h3>${esc(p.name)}</h3><div class="program-id">${esc(p.id)} · ${esc(p.sha256.slice(0,12))}</div>
          <p class="program-blurb">${esc(desc.split('\n')[0])}</p>
          <div class="program-features">${features.slice(0,5).map(x=>'<span>'+esc(x)+'</span>').join('')}${features.length>5?'<span>+'+(features.length-5)+'</span>':''}</div>
          <div class="program-note"><input aria-label="${bi('短备注','Short note')}" placeholder="${bi('添加短备注','Add a short note')}" maxlength="100" value="${esc(p.note)}">
            <button type="button" data-program-action="save" disabled>${bi('保存','Save')}</button></div>
          <div class="actions"><button type="button" data-program-action="docs">${bi('说明','README')}</button>
            <button type="button" data-program-action="favorite" aria-pressed="${p.favorite}" data-tip="${pref}" aria-label="${pref}">${p.favorite?'★':'☆'}</button>
            ${p.kind==='design'&&p.enabled?'<button type="button" data-program-action="design">'+bi('生成','Generate')+'</button>':''}
            ${(p.kind==='waveform'||p.interface==='iq-v1')&&p.enabled&&app.account?.can_run?'<button type="button" data-program-action="signal">'+bi('波形实验','Signal experiment')+'</button>':''}
            <button type="button" class="program-toggle" data-program-action="toggle" data-tip="${bi('仅限制此版本用于新建任务','Only affects new jobs using this version')}" ${p.changed?'disabled':''}>${policy}</button>
            ${!p.builtin&&app.account?.can_import?`<button type="button" data-program-action="update" data-tip="${bi('导入同一程序的新版本，保留当前版本','Install a newer version alongside this one')}">${bi('更新','Update')}</button>
            <button type="button" data-program-action="uninstall" data-tip="${bi('从共享程序库移除此版本，保留旧任务运行文件','Remove this version from the shared library and keep files for existing tasks')}">${bi('卸载','Uninstall')}</button>`:''}</div>
        </article>`;
    }).join('')||'<div class="panel empty">'+bi('没有匹配的程序。','No matching programs.')+'</div>';
}
async function loadPrograms() {
    const result=await api('/api/programs');
    library.items=result.items;library.errors=result.errors;
    optionList($('designer'),programOptions('design'),$('designer').value||'polar_design');
    const select=channelInput('channel_model');
    optionList(select,programOptions('channel').filter(p=>!p.interface),select.value||'awgn');
    renderPrograms();selectDesigner();
}
$('program-query').oninput=renderPrograms;
$('program-kinds').onclick=e=>{
    const b=e.target.closest('[data-kind]');if(!b)return;
    library.kind=b.dataset.kind;$('program-query').value='';renderPrograms();
};
$('program-scan').onclick=async()=>{
    try {await loadPrograms();toast(bi('已扫描已安装版本','Installed versions refreshed'));}
    catch(e){toast(e.message);}
};
$('program-grid').oninput=e=>{
    const card=e.target.closest('[data-key]');if(!card)return;
    const item=library.items.find(p=>p.key===card.dataset.key);
    card.querySelector('[data-program-action="save"]').disabled=item.note===e.target.value.trim();
};
$('program-grid').onclick=async e=>{
    const button=e.target.closest('[data-program-action]');if(!button)return;
    const card=button.closest('[data-key]'),p=library.items.find(v=>v.key===card.dataset.key);
    const action=button.dataset.programAction;
    if(!p)return;
    if(action==='update')return openProgramImport(p);
    if(action==='uninstall'){
        button.disabled=true;
        try{await confirmProgramRemoval(p);}catch(err){toast(err.message);}
        finally{button.disabled=false;}
        return;
    }
    if(action==='docs')return showProgramDoc(p);
    if(action==='signal')return openSignalSetup({config:{[p.kind]:{model:p.id,version:p.version}}});
    if(action==='design'){$('designer').value=programValue(p);selectDesigner();view('generator');return;}
    if(action==='toggle'&&p.enabled&&!confirm(bi('仅停用此版本的新建功能，已有任务仍按原配置运行。继续？','Disable this version for new work? Existing tasks will retain it.')))return;
    button.disabled=true;
    try {
        if(action==='toggle'){
            await api('/api/programs/availability',{...programRef(p),enabled:!p.enabled});
            await loadPrograms();
        }else{
            const data=await api('/api/programs/preference',{...programRef(p),note:card.querySelector('input').value.trim(),favorite:action==='favorite'?!p.favorite:p.favorite});
            Object.assign(p,data);renderPrograms();
            optionList($('designer'),programOptions('design'));
            optionList(channelInput('channel_model'),programOptions('channel').filter(p=>!p.interface));
        }
        toast(bi('已保存','Saved'));
    } catch(err){button.disabled=false;toast(err.message);}
};

function fieldTitle(f){return bi(f.label||f.key,f.label_en||f.key);}
function fieldHelp(f){return bi(f.help||'',f.help_en||'');}
function fieldRange(f){
    if(f.type==='text')return bi('单行文本，最多 ','Text, up to ')+(f.max_length||256);
    if(f.type.endsWith('_array'))return bi('逗号分隔，最多 ','Comma separated, up to ')+(f.max_length||256)+' · '+fieldRange({...f,type:f.type.slice(0,-6)});
    if(f.type==='boolean')return bi('开 / 关','On / off');
    if(f.type==='enum')return f.choices.join(' / ');
    return (f.type==='integer'?bi('整数 ','Integer '):'')+f.min+' – '+f.max;
}
function programFields(host,p,values={},force=false){
    const key=p?.key||'';
    if(!force&&host.dataset.key===key)return;
    host.dataset.key=key;
    host.innerHTML=(p?.parameters||[]).map(f=>{
        const val=values[f.key]??f.default;
        const name=esc(f.key),title=esc(fieldTitle(f)),tip=esc([fieldHelp(f),fieldRange(f)].filter(Boolean).join(' · '));
        const common=`data-parameter="${name}" data-tip="${tip}"`;
        if(f.type==='boolean')return `<label class="program-check"><input type="checkbox" ${common} ${val?'checked':''}>${title}</label>`;
        if(f.type==='text'||f.type.endsWith('_array')){
            const opts=f.type==='text'?`maxlength="${f.max_length||256}"`:
                `required data-array="${f.type}" data-min="${f.min}" data-max="${f.max}" data-size="${f.max_length||256}"`;
            return `<label>${title}<input type="text" ${common} ${opts} value="${esc(String(val))}"><small>${esc(fieldRange(f))}</small></label>`;
        }
        const option=x=>p.id==='llr-input'&&f.key==='source'?({
            random:bi('随机消息','Random messages'),zeros:bi('全 0 消息','All-zero messages'),ones:bi('全 1 消息','All-one messages'),
            zero_word:bi('全零码字 · 跳过编码','Zero word · skip encoding')})[x]:x;
        const input=f.type==='enum'?`<select ${common}>${f.choices.map(x=>`<option value="${esc(x)}" ${x===val?'selected':''}>${esc(option(x))}</option>`).join('')}</select>`:
            `<input type="number" required ${common} value="${esc(val)}" min="${f.min}" max="${f.max}" step="${f.type==='integer'?1:'any'}">`;
        return `<label>${title}${input}<small>${esc(fieldRange(f))}</small></label>`;
    }).join('');
    host.hidden=!host.children.length;
}
function paramValues(host,check=true) {
    const values={};
    for(const field of host.querySelectorAll('[data-parameter]')) {
        if(field.dataset.array){
            const parts=field.value.trim().split(/[,，\s]+/),list=parts.map(Number);
            const ok=field.value.trim()&&list.length<=Number(field.dataset.size)&&list.every((v,i)=>parts[i]&&Number.isFinite(v)&&
                (field.dataset.array!=='integer_array'||Number.isSafeInteger(v))&&v>=Number(field.dataset.min)&&v<=Number(field.dataset.max));
            if(!ok&&check){field.focus();throw Error(field.dataset.parameter+bi(' 向量长度或数值无效',' has invalid length or values'));}
            values[field.dataset.parameter]=list;
            continue;
        }
        if(check&&!field.reportValidity())throw Error(bi('请检查程序参数','Check the program parameters'));
        values[field.dataset.parameter]=field.type==='checkbox'?field.checked:field.type==='number'?field.valueAsNumber:field.value;
    }
    return values;
}
function decoderFields(clone=null) {
    if(!library.items.length)return;
    const select=$('decoder-choice'),entry=$('batch-form').elements.list_sizes;
    const codes=app.codes.filter(c=>app.batchCodes?.has(c.code_hash));
    const fits=programOptions('decoder').filter(p=>codes.every(c=>p.families.includes(c.family)));
    const selected=clone?fits.find(p=>p.id===clone.decoder&&(!clone.decoder_version||p.version===clone.decoder_version)):null;
    const desired=selected?programValue(selected):select.value||'scl_fast';
    const signature=fits.map(p=>p.key).join('|');
    if(select.dataset.options!==signature||clone||select.options.length!==fits.length){
        optionList(select,fits,desired);
        select.dataset.options=signature;
    }
    const p=programFor('decoder',select.value);
    const hint=$('decoder-compatibility');
    hint.classList.toggle('error',!p);
    hint.textContent=p?bi('支持 ','Supports ')+p.families.join(' / ')+(p.max_list_size===1?bi(' · 不使用列表，L 固定为 1',' · No list, L is fixed at 1'):' · L = 1 – '+p.max_list_size)
        :bi('没有同时支持所选码族的译码器，请拆分创建或启用相应版本。','No enabled decoder supports all selected families. Split this batch or enable a compatible version.');
    $('decoder-guide').disabled=!p;
    if(p?.max_list_size===1){
        if(!entry.readOnly&&entry.value!=='1')entry.dataset.previous=entry.value;
        entry.value='1';entry.readOnly=true;
    }else if(entry.readOnly){
        entry.readOnly=false;
        if(!clone)entry.value=entry.dataset.previous||'32';
    }
    programFields($('decoder-params'),p,clone?.decoder_parameters,!!clone);
}
function applyDecoder(body) {
    const p=programFor('decoder',$('decoder-choice').value);
    if(!p||!p.enabled)throw Error(bi('请选择兼容的译码器','Select a compatible decoder'));
    if(body.list_sizes.some(v=>!Number.isInteger(Number(v))||Number(v)<1||Number(v)>p.max_list_size))
        throw Error(bi('列表大小范围为 ','List size range ')+`1 – ${p.max_list_size}`);
    Object.assign(body.config,{decoder:p.id,decoder_version:p.version,decoder_parameters:paramValues($('decoder-params'))});
    return body;
}
function decoderSummary(config){
    if(config.decoder==='hard_bits')return bi('硬判决 · 跳过纠错译码','Hard decisions · FEC bypassed');
    const version=config.programs?.decoder?.version||config.decoder_version;
    const values=Object.entries(config.decoder_parameters||{}).map(([k,v])=>k+'='+v);
    return [config.decoder+(version?' v'+version:''),...values].join(' · ');
}
function decoderSuffix(t) {
    if((t.config?.decoder||t.decoder)==='hard_bits')return bi(' · 发送比特',' · Sent bits');
    if(!t.decoder_id||t.decoder_id==='scl_fast')return '';
    return ' · '+(t.decoder_label||t.decoder||t.config?.decoder)+' · '+t.decoder_id.slice(0,8);
}
$('decoder-guide').onclick=()=>showProgramDoc(programFor('decoder',$('decoder-choice').value));
$('decoder-choice').onchange=()=>{clearTaskCustomization();decoderFields();batchCount();};
for(const id of ['decoder-params','channel-params'])$(id).oninput=()=>clearTaskCustomization();


function linearFamily(code) {
    return ['ldpc','binary_linear'].includes(code?.family)||code?.family?.startsWith('x_');
}
function nonpolarInfo(code){
    const design=code.metadata?.design;
    const modified=!!code.metadata?.design_hash&&code.metadata.design_hash!==code.code_hash;
    const parts=[];
    if(design?.id)parts.push((design.id==='ldpc_ira'?'IRA-LDPC':String(design.id))+' v'+design.version);
    if(modified)parts.push(bi('构造已修改','Edited construction'));
    if(code.checks)parts.push(`H · ${code.checks.length} × ${code.N}`,'rank '+code.rank,
        bi('密度 ','Density ')+(100*code.edges/(code.checks.length*code.N)).toFixed(2)+'%');
    else parts.push(code.family,bi('自定义码定义','Custom definition'));
    return {method:design?.id==='ldpc_ira'&&!modified?'ira':'custom',modified,parts,caption:parts.join(' · ')};
}
function matrixGraphic(c,full=false){
    if(!c.checks)return `<div class="matrix-alt">${esc(c.family)} · ${c.N} × ${c.K}</div>`;
    const width=Math.min(c.N,full?220:104),height=Math.min(c.checks.length,full?124:45);
    const grid=new Uint8Array(width*height);
    for(let r=0;r<c.checks.length;r++){
        const offset=Math.floor(r*height/c.checks.length)*width;
        for(const j of c.checks[r])grid[offset+Math.floor(j*width/c.N)]=1;
    }
    let path='';
    for(let i=0;i<grid.length;i++)if(grid[i])path+=`M${i%width} ${Math.floor(i/width)}h1`;
    const caption=bi('校验矩阵 H · 每个亮格表示区域内至少有一条边','Parity-check matrix H · Colored cells contain at least one edge');
    return `<div class="matrix-map ${full?'large':''}" data-tip="${caption}">
        <svg viewBox="0 -0.5 ${width} ${height}" preserveAspectRatio="none" role="img" aria-label="${caption}"><path d="${path}" stroke="currentColor" fill="none"/></svg>
        </div>`;
}
function nonpolarDetails(c){
    const pairs=[['code_hash',c.code_hash],['SHA-256',c.metadata?.design?.sha256],...Object.entries(c.metadata?.design_parameters||{})];
    return `<details class="code-identifiers"><summary>${bi('规则与标识','Rules & identifiers')}</summary><dl>${pairs.filter(([,v])=>v!=null).map(([k,v])=>'<dt>'+esc(k)+'</dt><dd>'+esc(v)+'</dd>').join('')}</dl></details>`;
}
function showNonpolar(host,c){
    const info=constructionInfo(c);
    host.innerHTML=`<div class="matrix-preview"><h3>${esc(c.name)}</h3><p class="muted small">${esc(info.caption)}</p>
        ${dimensionHTML(c.N,c.K,c.payload,0)}
        ${linearFamily(c)?matrixGraphic(c,true):profileBar(c)}
        ${c.checks?`<label class="check-index">${bi('查看校验行（从 0 开始）','Inspect row (zero-based)')}<input type="number" value="0" min="0" max="${c.checks.length-1}" step="1"></label><div class="check-equation"></div>`:''}
        ${c.checks?'<p class="small muted">'+bi('每行参与校验的位按模二相加应为 0。缩略图按区域汇总，点击或更改行号查看实际连接。','Each row sums to zero modulo two. The thumbnail is aggregated. Select a row to inspect its exact edges.')+'</p>':''}
        ${nonpolarDetails(c)}</div>`;
    renderProgramVisual(host,c);
    if(!c.checks)return;
    const input=host.querySelector('input'),label=host.querySelector('.check-equation');
    input.oninput=()=>{
        const row=c.checks[input.valueAsNumber];
        label.textContent=row?row.map(i=>'x['+i+']').join(' ⊕ ')+' = 0':bi('请输入范围内的整数','Enter a valid row number');
    };
    host.querySelector('.matrix-map').onclick=e=>{
        const box=e.currentTarget.getBoundingClientRect();
        input.value=Math.max(0,Math.min(c.checks.length-1,Math.floor((e.clientY-box.top)/box.height*c.checks.length)));
        input.oninput();
    };
    input.oninput();
}
function clearAddon(){
    library.revision++;
    library.preview=null;
    $('addon-state').textContent='';
    $('addon-actions').hidden=true;
    $('addon-error').textContent='';
    $('addon-preview').innerHTML='<p class="muted empty">'+bi('生成后可核对码率、矩阵和实际校验连接。','Generate a preview to inspect the rate, matrix and parity checks.')+'</p>';
}
function selectDesigner(){
    const p=programFor('design',$('designer').value);
    const polar=p?.id==='polar_design';
    $('polar-design').hidden=!polar;
    $('addon-design').hidden=!p||polar;
    $('designer-guide').disabled=!p;
    $('designer-hint').textContent=!p?bi('没有启用的码设计程序','No code designer is enabled'):p.families.join(' · ');
    if(library.selected===p?.key)return;
    library.selected=p?.key;clearAddon();
    if(!p||polar)return;
    $('addon-name').value='';
    $('addon-version').textContent='v'+p.version;
    $('addon-guide').textContent=p.readme?.[uiLocale]?.slice(0,480)||'';
    programFields($('designer-params'),p);
}
$('designer').onchange=selectDesigner;
$('designer-guide').onclick=()=>showProgramDoc(programFor('design',$('designer').value));
$('addon-form').oninput=clearAddon;
$('addon-form').onsubmit=async e=>{
    e.preventDefault();clearAddon();
    const rev=library.revision,p=programFor('design',$('designer').value);
    $('addon-run').disabled=true;
    try {
        const value=await api('/api/codes/generate',{design:p.id,design_version:p.version,
            parameters:paramValues($('designer-params')),name:$('addon-name').value.trim()});
        if(rev!==library.revision)return;
        library.preview=value;
        showNonpolar($('addon-preview'),value);
        const exists=app.codes.some(x=>x.code_hash===value.code_hash);
        $('addon-save').disabled=exists;
        $('addon-actions').hidden=false;
        $('addon-state').textContent=exists?bi('码库已有此码','Already in library'):bi('已校验','Validated');
    } catch(err){if(rev===library.revision)$('addon-error').textContent=err.message;}
    finally{$('addon-run').disabled=false;}
};
$('addon-save').onclick=async()=>{
    const c=library.preview;
    if(!c)return;
    $('addon-save').disabled=true;
    try{
        await api('/api/codes/save',{code:c});await reloadCodes();
        if(library.preview===c)$('addon-state').textContent=bi('已保存到码库','Saved to library');
        toast(bi('已保存','Saved')+' · '+c.name);
    }catch(e){if(library.preview===c){$('addon-error').textContent=e.message;$('addon-save').disabled=false;}}
};
$('addon-edit').onclick=()=>openCode(library.preview,false,true);
$('addon-download').onclick=()=>downloadCode(library.preview);
function editNonpolar(c,copy,generated){
    const value=structuredClone(c);
    library.originalId=copy||generated?null:c.code_hash;
    if(copy)delete value.created_at;
    $('linear-name').value=copy?c.name.slice(0,150)+bi(' 副本',' copy'):c.name;
    delete value.name;
    for(const k of ['profile_hash','support_hash','code_hash','edges','rank','rate','profile','support'])
        delete value[k];
    if(value.checks)delete value.systematic_positions;
    $('linear-json').value=JSON.stringify(value,null,2);
    $('linear-error').textContent='';
    showNonpolar($('linear-preview'),c);
    $('linear-save').disabled=false;
    $('linear-editor').showModal();
}
function changedLinear(){
    $('linear-preview').textContent=bi('内容有改动，请重新校验。','The definition changed. Validate it again.');
    $('linear-save').disabled=true;
}
$('linear-json').oninput=changedLinear;
$('linear-name').oninput=changedLinear;
async function checkLinear(save){
    const raw=$('linear-json').value,name=$('linear-name').value.trim();
    const current=()=>raw===$('linear-json').value&&name===$('linear-name').value.trim()&&$('linear-editor').open;
    if(!name)return $('linear-name').reportValidity();
    $('linear-error').textContent='';
    $('linear-save').disabled=$('linear-check').disabled=true;
    try {
        const c=await api('/api/codes/normalize',{json:raw,name});
        if(!current())return;
        if(!linearFamily(c))throw Error(bi('请在极化码编辑器中修改此码族。','Use the polar editor for this family.'));
        showNonpolar($('linear-preview'),c);
        if(save){
            await api('/api/codes/save',{code:c,original_id:library.originalId});
            if(current())$('linear-editor').close();
            await reloadCodes();toast(bi('已保存到码库','Saved to library'));
        }
        if(current())$('linear-save').disabled=false;
    }catch(e){if(current())$('linear-error').textContent=e.message;}
    finally{$('linear-check').disabled=false;}
}
$('linear-check').onclick=()=>checkLinear(false);
$('linear-save').onclick=()=>checkLinear(true);
document.addEventListener('polar-language',()=>{
    renderPrograms();
    const p=programFor('design',$('designer').value);
    if(p&&p.id!=='polar_design'){
        programFields($('designer-params'),p,paramValues($('designer-params'),false),true);
        $('addon-guide').textContent=p.readme?.[uiLocale]?.slice(0,480)||'';
        if(library.preview){
            showNonpolar($('addon-preview'),library.preview);
            $('addon-state').textContent=app.codes.some(c=>c.code_hash===library.preview.code_hash)?
                bi('已保存到码库','Saved to library'):bi('已校验','Validated');
        }else clearAddon();
    }
});


async function confirmProgramRemoval(p){
    const ref=programRef(p);
    const preview=await api('/api/programs/uninstall/preview',ref);
    const dialog=smallForm('program-remove',bi('卸载此版本','Uninstall this version'),`
      <div class="program-target"><strong>${esc(p.name)} · v${esc(p.version)}</strong>
      <code>${esc(preview.program)}</code><code>SHA-256 · ${esc(p.sha256)}</code></div>
      <p>${bi('所有用户将无法再用这个版本创建任务。引用它的模板需更换版本，或重新导入原版。','All users will lose this version for new jobs. Templates that depend on it will require a replacement or an exact reinstall.')}</p>
      <p class="muted small">${bi('已有任务仍可执行、续跑和重建。系统将保留对应程序文件，其他版本不受影响。','The runtime stays on disk for existing jobs, resume and replay. Other versions are unaffected.')}</p>
      <label class="check"><input type="checkbox" required>${bi('确认从共享程序库卸载','Confirm removal from the shared library')}</label>`,bi('卸载','Uninstall'));
    dialog.querySelector('[type=submit]').className='danger';
    savePersonal(dialog,async()=>{
        await api('/api/programs/uninstall',{...ref,token:preview.token,confirm:preview.program});
        await loadPrograms();
        toast(bi('已卸载，已有任务仍可运行','Uninstalled. Existing tasks can still run.'));
    });
}
function openProgramImport(previous=null){
    library.updating=previous;
    $('program-zip').value='';$('program-status').textContent='';
    const d=$('program-import-dialog');
    d.querySelector('h2').textContent=previous?bi('更新程序','Update program'):bi('导入程序','Import program');
    const target=$('program-target');
    target.hidden=!previous;
    target.textContent=previous?previous.key+' · '+bi('请选择同类型、同 ID 且版本更高的包。通过测试后，新旧版本将并存，已有任务不变。','Choose the same type and ID with a higher version. Once tested, both versions remain available. Existing tasks keep their version.'):'';
    d.showModal();
}
$('program-import').onclick=()=>openProgramImport();
$('program-submit').onclick=async()=>{
    const file=$('program-zip').files[0],status=$('program-status');
    if(!file||file.size>3*1024**2){
        status.textContent=bi('请选择不超过 3 MiB 的程序 ZIP。','Select a program ZIP no larger than 3 MiB.');
        return;
    }
    const note=bi('预检通过，尚未启用。请在服务器核对下列 ZIP 的来源和代码，然后运行安装目录的 ImportProgram.cmd，选择该文件。通过测试后点击“重新扫描”。',
        'Package checked and staged. Review the ZIP and its source on the server. Open ImportProgram.cmd in the installation folder, select this file and run the tests. Use Rescan after it passes.');
    $('program-submit').disabled=true;
    try{
        const previous=library.updating;
        const query=previous?'?'+new URLSearchParams({previous_key:previous.key,previous_sha256:previous.sha256}):'';
        const r=await fetch('/api/programs/import'+query,{method:'POST',headers:{'X-CSRF-Token':app.csrf,'Content-Type':'application/zip'},body:file});
        const result=await r.json();
        if(!r.ok)throw Error(serverText(result.error||result.detail||'Import failed'));
        const label=result.operation==='reinstall'?bi('恢复原版','Reinstall'):previous?bi('更新','Update'):bi('导入','Import');
        status.textContent=[label+' · '+result.program,note,bi('数据目录内的路径','Path in data folder'),result.file,'SHA-256',result.archive_sha256].join('\n');
    }catch(e){status.textContent=e.message;}
    finally{$('program-submit').disabled=false;}
};

async function renderProgramVisual(host,code){
    const output=code?.metadata?.visualization;
    if(!output||code.metadata.design_hash!==code.code_hash)return;
    return renderDiagram(host,code,output);
}

async function renderDiagram(host,code,output){
    const panel=document.createElement('section');
    panel.className='custom-diagram';
    const title=document.createElement('strong');
    title.textContent=bi(output.label,output.label_en)||bi('程序预览','Program preview');
    panel.append(title);host.append(panel);
    try{
        if(output.type==='html'){
            const html=uiLocale==='en'&&output.html_en||output.html;
            const result=await api('/api/programs/visual',{html});
            if(!panel.isConnected)return;
            const frame=document.createElement('iframe');
            frame.setAttribute('sandbox','');frame.referrerPolicy='no-referrer';
            frame.title=title.textContent;frame.src=result.src;panel.append(frame);
            return;
        }
        if(!['matrix','groups'].includes(output.type)||!Array.isArray(output.rows)||output.rows.length>1024)
            throw Error('Invalid diagram');
        const rows=output.rows.map(r=>{
            if(!Array.isArray(r.indices)||r.indices.length>code.N||r.indices.some(i=>!Number.isInteger(i)||i<0||i>=code.N))throw Error('Invalid diagram');
            return r.indices;
        });
        if(output.type==='matrix'){
            const map=document.createElement('div');
            map.innerHTML=matrixGraphic({checks:rows,N:code.N},true);
            panel.append(map);
        }else{
            for(let i=0;i<Math.min(rows.length,32);i++){
                const def=output.rows[i],line=document.createElement('div');
                const label=document.createElement('small');
                label.textContent=(bi(def.label,def.label_en)||String(i+1))+' · '+rows[i].length;
                const bar=document.createElement('div');bar.className='diagram-row';
                const width=Math.min(256,code.N),seen=new Set(rows[i].map(pos=>Math.floor(pos*width/code.N)));
                for(let j=0;j<width;j++) {
                    const cell=document.createElement('i');if(seen.has(j))cell.className='set';
                    bar.append(cell);
                }
                line.append(label,bar);panel.append(line);
            }
        }
    }catch(e){panel.textContent=bi('预览不可用','Preview unavailable')+' · '+e.message;}
}
