'use strict';

// The browser explains constraints. The server remains the authority for
// ranking, normalization, field arithmetic, code identity and certificates.
const methodNames = {ira:'IRA-LDPC',pw:'PW',rm_pw:'RM-PW',ga:'GA',rm_ga:'RM-GA',bec:'BEC','5g':'5G NR'};
const methodTitle = key => Object.hasOwn(methodNames, key) ? methodNames[key] : bi('自定义','Custom');

function methodGuide(method) {
    return {
        pw: bi('按索引的二进制位加权，优先选择极化权重较大的位置。β 越大，高位的贡献越大。',
            'Rank indices by polarization weight. A larger β gives higher-order bits more weight.'),
        rm_pw: bi('先选二进制中 1 更多的位置，同权时按 PW 从大到小排序。',
            'Rank by Hamming weight, then by decreasing polarization weight.'),
        bec: bi('在二元擦除信道上递归计算擦除概率，优先选择概率小的位置。并列时按 PW 排序。',
            'Recursively compute erasure probabilities on a BEC. Prefer smaller values and break ties by PW.'),
        ga: bi('用净码率 payload / N 和设计信噪比计算 BI-AWGN 高斯近似，优先选择 LLR 均值较大的位置。',
            'Use payload / N and the design SNR for Gaussian approximation on BI-AWGN. Prefer higher mean LLRs.'),
        rm_ga: bi('先选二进制中 1 更多的位置，同权时按 GA 的 LLR 均值从大到小排序。GA 使用净码率。',
            'Rank by Hamming weight, then by decreasing GA mean LLR using the payload rate.'),
        '5g': bi('使用 5G NR 母码可靠性表的前 K 个最可靠位置。仅选信息位，不含交织、速率匹配或信道专用规则。',
            'Take the K most reliable positions from the 5G NR mother-code table. Interleaving, rate matching and channel-specific rules are excluded.')
    }[method] || '';
}

function parentDimension(n,d) {
    // Same binary cyclotomic cosets as ebch.parameters, with the parity check.
    const seen=new Set();
    for(let i=1;i<d-1;i++) {
        let j=i;
        while(!seen.has(j)) { seen.add(j); j=(j*2)%(n-1); }
    }
    return n-1-seen.size;
}

function crcPolynomialOK(width,input) {
    let value=input.trim().toLowerCase();
    if(!Number.isInteger(width)||width<1||width>32||value.length>512) return false;
    if(value.includes('x')&&!value.startsWith('0x')) value=value.replace(/ /g,'');
    let p=0n;
    if (/^(0x[0-9a-f]+|[0-9]+)$/.test(value)) p=BigInt(value);
    else {
        if(!value.includes('x')) return false;
        for(const term of value.split('+')) {
            if (!/^(1|x|x\^\d+)$/.test(term)) return false;
            const degree=term==='1'?0:term==='x'?1:Number(term.slice(2));
            if (degree>32) return false;
            p^=1n<<BigInt(degree);
        }
    }
    return (p&1n)===1n && (p>>BigInt(width))===1n;
}

function binaryTaps(value,n) {
    if(!/^1(?:\s*,\s*[01]|\s+[01])*$/.test(value.trim())) return null;
    const taps=value.trim().split(/[\s,]+/).map(Number);
    return taps.length<=n?taps:null;
}

function constraintError(text,n,profile) {
    const assigned=new Set(), info=new Set(profile);
    let line=0;
    for(const row of text.split(/\r?\n/)) {
        line++;
        if(!row.trim()) continue;
        const start=bi('第 '+line+' 行','Line '+line)+' · ';
        const match=row.match(/^\s*u\[(\d+)\]\s*=\s*(.+)$/);
        if(!match) return start+bi('示例 u[6] = u[1] ^ u[3]','Use u[6] = u[1] ^ u[3]');
        const j=Number(match[1]);
        if(j>=n||assigned.has(j)||info.has(j)) return start+bi('左侧须为未定义的冻结位，索引从 0 至 N − 1。','Use a previously unassigned frozen index from 0 to N − 1.');
        assigned.add(j);
        for(const term of match[2].split('^')) {
            if(term.trim()==='0') continue;
            const bit=term.trim().match(/^u\[(\d+)\]$/);
            if(!bit||Number(bit[1])>=j) return start+bi('只能用 ^ 组合更早的位，或填 0。','XOR earlier positions with ^ or enter 0.');
        }
    }
    return '';
}

function designLimits({n,payload,crc,width,poly,method,family,d,polynomial,beta,snr,erasure,taps,expressions,profile}) {
    const errors={};
    const validN=Number.isInteger(n)&&n>=2&&n<=16384&&!(n&(n-1));
    if(!validN) errors.N=bi('N 须为 2 至 16384 之间的 2 的幂。','N must be a power of two from 2 to 16384.');
    if(method==='5g'&&![32,64,128,256,512,1024].includes(n))
        errors.N=bi('5G 只支持 N = 32、64、128、256、512、1024。','5G supports N = 32, 64, 128, 256, 512 or 1024.');
    if(!Number.isInteger(payload)||payload<1||payload>n)
        errors.payload=bi('净信息位须为 1 至 N 的整数。','Payload must be an integer from 1 to N.');
    if(crc) {
        if(!Number.isInteger(width)||width<1||width>32) errors.crc_width=bi('CRC 位数须为 1 至 32 的整数。','Enter a CRC width from 1 to 32.');
        else if(!crcPolynomialOK(width,poly)) errors.crc_polynomial=bi('多项式次数须等于 CRC 位数，常数项为 1。','The polynomial degree must match the CRC width and its constant term must be 1.');
    }
    const k=payload+(crc?width:0);
    let limit=validN?n:null;
    if(family==='ebch'&&validN) {
        if(!Number.isInteger(d)||d%2||d<2||d>n) errors.ebch_distance=bi('设计距离须为 2 至 N 的偶数。','Use an even design distance from 2 to N.');
        else limit=parentDimension(n,d);
        const raw=polynomial.trim(),m=Number(raw);
        if(raw&&(!/^(0x[\da-f]+|\d+)$/i.test(raw)||m<n||m>=2*n||!(m&1)))
            errors.ebch_polynomial=bi('请输入与 N 对应的本原多项式，或留空自动选择。','Use a matching primitive polynomial or leave it blank for automatic selection.');
    }
    if(limit!=null&&k>limit&&!errors.crc_width) {
        errors.payload=family==='ebch'&&!errors.ebch_distance
            ?bi(`K = ${k} 超出母码维数 ${limit}。请降低距离、净信息位数或 CRC 位数。`,`K = ${k} exceeds the parent dimension ${limit}. Reduce the distance, payload or CRC width.`)
            :bi('K = payload + CRC 位数，不能超过 N。','K = payload + CRC width must not exceed N.');
    }
    if(['pw','rm_pw'].includes(method)&&!(beta>=1&&beta<=4)) errors.beta=bi('β 范围为 1 至 4。','Use β from 1 to 4.');
    if(['ga','rm_ga'].includes(method)&&!(snr>=-20&&snr<=40)) errors.design_snr_db=bi('设计信噪比范围为 −20 至 40 dB。','Use a design SNR from −20 to 40 dB.');
    if(method==='bec'&&!(erasure>0&&erasure<1)) errors.erasure_probability=bi('擦除概率须严格大于 0 且小于 1。','Erasure probability must be strictly between 0 and 1.');
    if(family==='pac'&&!binaryTaps(taps,n)) errors.pac_generator=bi('请输入以 1 开头的 0、1 序列，逗号或空格分隔，长度不超过 N。','Start with 1 and use up to N binary taps separated by commas or spaces.');
    if(profile&&(!profile.length||profile.length!==k||new Set(profile).size!==k||profile.some(i=>!Number.isInteger(i)||i<0||i>=n)))
        errors.profile=bi(`需 ${k} 个互不重复的索引，范围为 0 至 ${n-1}。`,`Enter ${k} unique indices from 0 to ${n-1}.`);
    if(family==='polar_subcode') {
        const message=constraintError(expressions,n,profile);
        if(message) errors.expressions=message;
    }
    return {errors,k,limit};
}

function generatorInput() {
    const f=$('generator-form').elements;
    return {n:f.N.valueAsNumber,payload:f.payload.valueAsNumber,crc:f.crc_enabled.checked,
        width:f.crc_width.valueAsNumber,poly:f.crc_polynomial.value,method:f.method.value,
        family:f.family.value,d:f.ebch_distance.valueAsNumber,polynomial:f.ebch_polynomial.value,
        beta:f.beta.valueAsNumber,snr:f.design_snr_db.valueAsNumber,erasure:f.erasure_probability.valueAsNumber,
        taps:f.pac_generator.value,expressions:f.expressions.value};
}

function generatorRequest() {
    const f=$('generator-form').elements,body={};
    for(const key of ['family','method','N','payload','beta','erasure_probability','design_snr_db',
                      'ebch_distance','ebch_polynomial','name','description','expressions'])
        if(!f[key].disabled) body[key]=f[key].type==='number'?f[key].valueAsNumber:f[key].value;
    if(body.ebch_polynomial) body.ebch_polynomial=body.ebch_polynomial.trim();
    if(body.name) body.name=body.name.trim();
    if(body.family==='pac') body.pac_generator=binaryTaps(f.pac_generator.value,Number(body.N));
    body.systematic=f.systematic.checked;
    body.bit_reversal=f.bit_reversal.checked;
    if(f.crc_enabled.checked) body.crc={width:f.crc_width.valueAsNumber,polynomial:f.crc_polynomial.value.trim()};
    return body;
}

function showFieldErrors(fields,errors) {
    for(const [name,input] of Object.entries(fields)) {
        if(!input?.closest) continue;
        const label=input.closest('label'), message=errors[name];
        if(!label) continue;
        const old=label.querySelector('.field-error');
        if(message) {
            const note=old||document.createElement('small');
            note.className='field-error';
            note.id='invalid-'+(input.id||input.name);
            note.textContent=message;
            if(!old) label.append(note);
            input.setAttribute('aria-invalid','true');
            input.setAttribute('aria-errormessage',note.id);
        } else if(old) {
            old.remove();
            input.removeAttribute('aria-invalid');
            input.removeAttribute('aria-errormessage');
        }
    }
}

function dimensionHTML(n,k,payload,crc) {
    const valid=v=>Number.isInteger(v)&&v>=0;
    const number=v=>valid(v)?fmt(v):'—';
    const rate=valid(n)&&valid(payload)&&payload>0&&payload<=n?
        String(Number((payload/n).toPrecision(4))):'—';
    return '<dl class="code-dimensions">'+[
        [bi('码长 N','Length N'),number(n)],['K',number(k)],[bi('净信息位','Payload'),number(payload)],
        ['CRC',crc===0?'—':number(crc)],[bi('净码率','Rate'),rate]
    ].map(([title,value])=>`<div><dt>${title}</dt><dd${value===rate&&title===bi('净码率','Rate')&&rate!=='—'?' data-tip="'+payload+' / '+n+' = '+payload/n+'"':''}>${value}</dd></div>`).join('')+'</dl>';
}

// Fixed-size SVG paths rather than thousands of elements per card. Each bin
// contains a proportional share of information and dynamic frozen positions.
function profileBar(c,large=false) {
    const bins=Math.min(c.N,large?256:128), size=c.N/bins;
    const info=new Uint16Array(bins),dynamic=new Uint16Array(bins);
    for(const index of c.profile) info[Math.floor(index/size)]++;
    const frozen=Object.keys(c.support||{});
    for(const index of frozen) dynamic[Math.floor(Number(index)/size)]++;
    const band=(values,base)=>Array.from(values,(v,i)=>{
        if(!v) return '';
        const h=100*v/size,y=100-h-(base?100*base[i]/size:0);
        return `M${i} ${y}h1v${h}h-1Z`;
    }).join('');
    const key=`<span class="bit-info">${bi('信息位','Info')} ${fmt(c.K)}</span><span class="bit-dynamic">${bi('动态冻结','Dynamic')} ${fmt(frozen.length)}</span><span class="bit-zero">${bi('零冻结','Zero')} ${fmt(c.N-c.K-frozen.length)}</span>`;
    const title=bi('按输入索引从 0 到 N − 1 排列，每格含 ','Input indices 0 to N − 1. Positions per bin ')+size;
    const graphic=`<svg viewBox="0 0 ${bins} 100" preserveAspectRatio="none" aria-hidden="true">
        <path class="bits-info" d="${band(info)}"/><path class="bits-dynamic" d="${band(dynamic,info)}"/></svg>`;
    if(!large) return `<div class="bit-profile" data-tip="${esc(title)}" tabindex="0" aria-label="${esc(title)}">
        ${graphic}<div class="bit-key">${key}</div></div>`;
    const hint=bi('指向、轻触或用 ← → 查看输入位','Point, tap or use ← → to inspect a position');
    return `<div class="bit-profile">
        <div class="bit-track" tabindex="0" role="slider" aria-valuemin="0" aria-valuemax="${c.N-1}" aria-valuenow="0"
            aria-label="${esc(hint)}" aria-description="${esc(title)}">${graphic}</div>
        <div class="bit-key">${key}</div><p class="bit-readout">${hint}</p></div>`;
}

function bitDescription(code,index) {
    const prefix='u['+index+']';
    const terms=code.support?.[index];
    if(terms?.length) {
        const text=terms.slice(0,5).map(i=>'u['+i+']').join(' ⊕ ');
        const rest=terms.length-5;
        return prefix+' = '+text+(rest>0?bi(' … 另有 '+rest+' 项',' … '+rest+' more'):'');
    }
    const pos=code.profile.indexOf(index);
    return pos<0?prefix+' = 0 · '+bi('零冻结','Frozen'):
        prefix+' · '+bi('信息位 ','Information position ')+fmt(pos+1)+' / '+fmt(code.profile.length);
}

function installBitInspector() {
    for(const id of ['generator-result','editor-preview']) {
        const host=$(id);
        const current=()=>id==='generator-result'?app.generated:app.editorCode;
        function inspect(track,code,index) {
            index=Math.min(code.N-1,Math.max(0,index));
            if(track.dataset.index===String(index)) return;
            track.dataset.index=index;
            const label=bitDescription(code,index);
            track.setAttribute('aria-valuenow',String(index));
            track.setAttribute('aria-valuetext',label);
            track.style.setProperty('--marker',(index+.5)*100/code.N+'%');
            track.parentElement.querySelector('.bit-readout').textContent=label;
        }
        function point(event) {
            const track=event.target.closest('.bit-track'),code=current();
            if(!track||!code) return;
            const r=track.getBoundingClientRect();
            inspect(track,code,Math.floor(code.N*(event.clientX-r.left)/r.width));
        }
        host.addEventListener('pointermove',point);
        host.addEventListener('pointerdown',point);
        host.addEventListener('focusin',event=>{
            const track=event.target.closest('.bit-track'),code=current();
            if(track&&code) inspect(track,code,Number(track.dataset.index||0));
        });
        host.addEventListener('keydown',event=>{
            const track=event.target.closest('.bit-track'),code=current();
            if(!track||!code) return;
            const position=Number(track.dataset.index||0),step=Math.max(1,code.N/16);
            const moves={ArrowLeft:-1,ArrowDown:-1,ArrowRight:1,ArrowUp:1,
                Home:-position,End:code.N-1-position,PageDown:-step,PageUp:step};
            if(!Object.hasOwn(moves,event.key))return;
            event.preventDefault();
            inspect(track,code,position+moves[event.key]);
        });
    }
}

function constructionInfo(code) {
    if(typeof linearFamily==='function'&&linearFamily(code))return nonpolarInfo(code);
    const c=code.metadata?.construction||{};
    const proof=c.distance_certificate;
    const bound=!!code.code_hash&&proof?.valid_for_code_hash===code.code_hash&&
        Number.isInteger(proof.distance_lower_bound)&&proof.distance_lower_bound>=2&&proof.distance_lower_bound<=code.N;
    const modified=(c.valid_for_code_hash&&c.valid_for_code_hash!==code.code_hash)||(proof&&!bound);
    const method=!modified&&typeof c.method==='string'&&Object.hasOwn(methodNames,c.method)?c.method:'';
    const parts=[];
    if(modified) parts.push(bi('构造已修改，原规则仅供追溯','Edited code. Original construction is historical.'));
    else {
        if(c.template==='ebch_polar_subcode') {
            parts.push('eBCH');
            if(bound) parts.push('d ≥ '+proof.distance_lower_bound);
            if(c.parent_dimension!=null) parts.push(bi('母码维数 ','Parent dimension ')+c.parent_dimension);
        }
        if(method) parts.push(methodTitle(method));
        else parts.push(bi('未记录选位方法','Ranking method unavailable'));
        if(c.beta!=null) parts.push('β = '+(Number.isFinite(c.beta)?Number(c.beta.toPrecision(6)):c.beta));
        if(c.design_EbN0_dB!=null) parts.push('Eb/N₀ = '+c.design_EbN0_dB+' dB');
        if(c.erasure_probability!=null) parts.push('ε = '+c.erasure_probability);
    }
    if(code.systematic) parts.push(bi('系统码','Systematic'));
    if(code.bit_reversal) parts.push('Bit-reversal');
    return {method,parts,modified,caption:parts.join(' · '),bound};
}

function constructionDetails(c) {
    if(linearFamily(c)) return nonpolarDetails(c);
    const {method,modified}=constructionInfo(c),m=c.metadata?.construction||{};
    const rows=[
        [bi('冻结规则','Freezing'),c.pac_generator?'g = '+c.pac_generator.join(', '):
            c.family==='polar'?bi('全零冻结','Zero frozen'):bi('因果动态冻结','Causal dynamic freezing')],
        [bi('输出','Output'),[c.systematic?bi('系统码','Systematic'):bi('非系统码','Non-systematic'),c.bit_reversal?'Bit-reversal':bi('自然序','Natural order')].join(' · ')],
        ...(c.crc?[['CRC',c.crc.polynomial]]:[]),
        ...(!modified&&m.beta!=null?[['β',m.beta]]:[]),
        ...(!modified&&m.primitive_polynomial?[[bi('本原多项式','Primitive polynomial'),m.primitive_polynomial]]:[]),
        ['code_hash',c.code_hash],['profile',c.profile_hash],['support',c.support_hash]
    ];
    return `<details class="code-identifiers"><summary>${bi('规则与标识','Rules & identifiers')}</summary>
        ${method?'<p>'+esc(methodGuide(method))+'</p>':''}
        <dl>${rows.map(([k,v])=>'<dt>'+esc(k)+'</dt><dd>'+esc(v)+'</dd>').join('')}</dl></details>`;
}

function codeCard(c) {
    const id=esc(c.code_hash),rule=constructionInfo(c);
    const created=c.created_at?new Date(c.created_at).toLocaleDateString(uiLocale):'';
    return `<article class="code-card" data-family="${esc(c.family)}">
        <div class="code-card-heading"><span class="code-family">${esc(familyNames[c.family]||c.family)}</span>
          <span class="code-created" data-tip="${esc(bi('创建时间','Created')+' · '+new Date(c.created_at).toLocaleString(uiLocale))}">${created}</span></div>
        <h3><button class="code-name" data-edit-code="${id}" data-tip="${esc(bi('编辑','Edit')+' · '+c.name)}">${esc(c.name)}</button></h3>
        <p class="code-rule">${esc(rule.caption)}</p>
        ${c.metadata?.note?`<p class="catalog-note" data-tip="${esc(c.metadata.note)}">${esc(c.metadata.note)}</p>`:''}
        ${c.description?`<details class="code-notes"><summary>${esc(c.description.slice(0,120))}</summary><p>${esc(c.description)}</p></details>`:''}
        ${dimensionHTML(c.N,c.K,c.payload,c.crc?.width??0)}
        ${linearFamily(c)?matrixGraphic(c):profileBar(c)}
        <div class="card-footer">${constructionDetails(c)}
          <div class="actions">
            <button type="button" class="text-btn note-action" data-kind="codes" data-annotate="${id}" data-tip="${bi('编辑短备注','Edit short note')}">${bi('备注','Note')}</button>
            ${iconButton('copy',bi('复制为草稿','Copy as draft'),'data-copy-code',c.code_hash)}
            ${iconButton('download',bi('下载 JSON','Download JSON'),'data-code-export',c.code_hash)}
            ${iconButton('trash',bi('从码库删除','Delete from library'),'data-code-delete',c.code_hash,'danger-outline')}
          </div>
        </div>
    </article>`;
}

function renderCodeCatalog(reset=true) {
    if(app.catalogSource!==app.codes) {
        populateCodeFilters('code',app.codes);
        const method=$('code-method'),selected=method.value;
        const choices=new Set(app.codes.map(c=>constructionInfo(c).method||'custom'));
        method.replaceChildren(new Option(bi('全部','All'),''));
        for(const key of choices) method.add(new Option(methodTitle(key),key));
        if(choices.has(selected)) method.value=selected;
        app.catalogSource=app.codes;
    }
    const method=$('code-method').value;
    const codes=app.codes.filter(c=>codeMatches(c,'code')&&(!method||(constructionInfo(c).method||'custom')===method));
    $('filter-toggle').classList.toggle('has-filters',[...$('code-filters').querySelectorAll('select')].some(e=>e.value));
    $('code-count').textContent=fmt(codes.length)+(codes.length===app.codes.length?'':' / '+fmt(app.codes.length));
    const limit=24,pages=Math.ceil(codes.length/limit);
    app.catalogPage=reset?0:Math.max(0,Math.min(app.catalogPage||0,pages-1));
    const offset=app.catalogPage*limit;
    $('code-pages').hidden=pages<2;
    $('code-page').textContent=(app.catalogPage+1)+' / '+pages;
    $('code-prev').disabled=!offset;
    $('code-next').disabled=app.catalogPage+1>=pages;
    $('codes-grid').innerHTML=codes.slice(offset,offset+limit).map(codeCard).join('')||
        '<div class="panel empty">'+(app.codes.length?bi('没有符合筛选条件的码。','No codes match your filters.'):
        bi('码库为空。可以生成新码、手动定义或导入 JSON。','Your library is empty. Generate a code, define one manually or import JSON.'))+'</div>';
}

function showGenerator() {
    const g=$('generator-form'),f=g.elements,raw=generatorInput();
    const {errors,k,limit}=designLimits(raw);
    const hints={
        N:raw.method==='5g'?'2ⁿ · 32 – 1024':'2ⁿ · 2 – 16384',
        payload:'1 – '+(limit!=null?Math.max(0,limit-(raw.crc?raw.width||0:0)):'N'),
        design_snr_db:'−20 – 40 dB',beta:'1 ≤ β ≤ 4',erasure_probability:'0 < ε < 1',
        crc_width:'1 – 32',crc_polynomial:'0x107 / x⁸ + x² + x + 1',
        pac_generator:'g₀ = 1',ebch_distance:'2 – '+(raw.n||'N')
    };
    if(limit!=null&&raw.crc&&raw.width>=limit) hints.payload=bi('无可用位','No bits available');
    for(const [key,value] of Object.entries(hints)) {
        const input=f[key];
        let note=input.closest('label').querySelector('.field-hint');
        if(!note) {
            note=document.createElement('small');
            note.className='field-hint';
            input.before(note);
        }
        if(note.textContent!==value) note.textContent=value;
    }
    const request=JSON.stringify(generatorRequest());
    if(request!==app.lastDesignRequest) {
        app.lastDesignRequest=request;
        app.generatorError='';
    }
    if(request!==app.generatedSignature) {
        app.generated=null;
        app.generatorSaveError='';
        $('generator-json').value='';
        $('result-json').open=false;
        $('generator-feedback').textContent='';
        $('generator-error').textContent='';
    }
    const code=app.generated,invalid=Object.keys(errors).length>0;
    const state=$('design-state');
    state.className='pill '+(code?'converged':invalid||app.generatorError?'failed':'info');
    state.textContent=code?bi('已验证','Validated'):invalid?bi('检查参数','Check inputs'):bi('待生成','Ready');
    if(app.generatorError) {
        $('generator-error').textContent=serverText(app.generatorError);
        state.textContent=bi('生成失败','Failed');
    }
    f.payload.max=limit!=null?Math.max(1,limit-(raw.crc?raw.width||0:0)):16384;
    f.N.setAttribute('list',raw.method==='5g'?'nr-lengths':'code-lengths');
    showFieldErrors(Object.fromEntries(Array.from(g.elements).map(el=>[el.name,el])),errors);
    $('method-guide').innerHTML='<strong>'+methodTitle(raw.method)+'</strong> '+esc(methodGuide(raw.method));
    const width=raw.crc?raw.width:0;
    $('generator-summary').innerHTML=dimensionHTML(raw.n,k,raw.payload,width)+
        `<p>K = payload + CRC = ${Number.isFinite(k)?fmt(k):'—'} · R = payload / N</p>`+
        (raw.family==='ebch'&&limit!=null&&!errors.ebch_distance?
        `<p>${bi('母码维数上限','Parent dimension')} <b>${fmt(limit)}</b> · ${bi('设计距离下界','Designed bound')} d ≥ ${raw.d}</p>`:'');
    const guide={
        polar:bi('信息位以外的输入位全部冻结为 0。','All other input positions are frozen to zero.'),
        pac:bi('以 g₀ = 1 开始卷积预编码，按因果关系展开冻结位。','Apply convolutional precoding with g₀ = 1 and expand causal constraints.'),
        polar_subcode:bi('每个冻结位只能引用更早的位。生成时会核对左侧是否为冻结位。','Only earlier indices are allowed. Generation checks each target against the selected profile.'),
        ebch:bi('只在母码的自由位中选择 K 位。距离下界随最终码的哈希核验。','Select K free positions in the parent. The distance bound is tied to the resulting code hash.')
    };
    const preview=$('generator-result');
    preview.innerHTML=code?
        `<h3>${esc(code.name)}</h3><p class="code-rule">${esc(constructionInfo(code).caption)}</p>
          ${profileBar(code,true)}${constructionDetails(code)}`:
        `<ol class="rule-list"><li>${esc(guide[raw.family])}</li>
          <li>${esc((raw.method==='5g'?'5G NR':methodTitle(raw.method))+' · '+bi('按可靠性规则确定信息位。','Select the information positions.'))}</li>
          <li>${esc([f.systematic.checked?bi('系统码','Systematic'):bi('非系统码','Non-systematic'),
          f.bit_reversal.checked?'Bit-reversal':bi('自然序','Natural order'),raw.crc?'CRC-'+(width||'…'):bi('无 CRC','No CRC')].join(' · '))}</li></ol>
          <p class="result-hint">${esc(Object.values(errors)[0]||bi('生成后可查看实际位分布、构造标识与 JSON。','Generate to inspect the bit map, identifiers and JSON.'))}</p>`;
    $('result-json').hidden=$('generator-actions').hidden=!code;
    for(const b of $('generator-actions').querySelectorAll('button')) b.disabled=!code;
    const duplicate=code&&app.codes.find(c=>c.code_hash===code.code_hash);
    $('generator-store').disabled=!code||!!duplicate||!!app.savingGenerated;
    $('generator-feedback').textContent=duplicate?bi('码库已有相同构造','Already in library')+' · '+duplicate.name:
        code&&app.generatorSaveError?serverText(app.generatorSaveError):'';
    return errors;
}

async function submitGenerator(event) {
    event.preventDefault();
    const errors=showGenerator(),form=$('generator-form');
    if(Object.keys(errors).length) {
        form.querySelector('[aria-invalid="true"]')?.focus();
        return;
    }
    const body=generatorRequest(),signature=JSON.stringify(body);
    const current=()=>signature===JSON.stringify(generatorRequest());
    if(app.generated&&app.generatedSignature===signature) {
        if(matchMedia('(max-width: 960px)').matches)$('generator-summary').scrollIntoView({block:'start'});
        return;
    }
    app.generatorError='';
    $('generator-error').textContent='';
    $('design-state').textContent=bi('构造中…','Generating…');
    try {
        const code=await api('/api/codes/generate',body);
        if(!current()) return;
        code.metadata.construction.valid_for_code_hash=code.code_hash;
        app.generated=code;
        app.generatedSignature=signature;
        $('generator-json').value=JSON.stringify(code,null,2);
        showGenerator();
        if(app.view==='generator'&&matchMedia('(max-width: 960px)').matches) $('generator-summary').scrollIntoView({block:'start'});
    } catch(e) {
        if(!current()) return;
        app.generated=null;
        app.generatorError=e.serverMessage||e.message;
        showGenerator();
    }
}

function installDesign() {
    installBitInspector();
    const g=$('generator-form');
    $('filter-toggle').onclick=()=>{
        const open=$('code-filters').classList.toggle('show-filters');
        $('filter-toggle').setAttribute('aria-expanded',String(open));
    };
    for(const name of ['erasure_probability','design_snr_db','crc_width','crc_polynomial','pac_generator']) g.elements[name].required=true;
    g.elements.erasure_probability.min=0;
    g.elements.erasure_probability.max=1;
    g.elements.beta.min=1;
    g.elements.beta.max=4;
    g.addEventListener('input',event=>{
        if(!event.target.name) return;
        if(['family','method','N','crc_enabled'].includes(event.target.name)) contextFields();
        showGenerator();
    });
    $('generator-store').onclick=async()=>{
        const code=app.generated;
        if(!code||app.savingGenerated) return;
        app.savingGenerated=true;
        $('generator-store').disabled=true;
        try {
            await api('/api/codes/save',{code});
            await reloadCodes();
            toast(bi('已保存到码库','Saved to library')+' · '+code.name);
        } catch(e) { if(code===app.generated) app.generatorSaveError=e.serverMessage||e.message; }
        finally {
            app.savingGenerated=false;
            if(app.generated===code) showGenerator();
        }
    };
    $('generator-save').onclick=()=>{if(app.generated) openCode(app.generated,false,true);};
    $('generator-download').onclick=()=>{
        if(!app.generated) return;
        downloadCode(app.generated);
    };
    for(const [id,step] of [['code-prev',-1],['code-next',1]]) $(id).onclick=()=>{
        app.catalogPage+=step;
        renderCodeCatalog(false);
        $('code-filters').scrollIntoView({block:'start'});
    };
    for(const id of ['ebch-example-small','ebch-example-large']) $(id).addEventListener('click',showGenerator);
    g.insertBefore(g.querySelector('.preference-controls'),g.querySelector('.generate-actions'));
    showGenerator();
    renderEditorPreview();
}

// Editor and JSON are two explicit representations of one draft. Keep the
// last library key independent from the draft's pending scientific identity.
function blankCode() {
    return {schema_version:1,name:bi('新码','New code'),description:'',family:'polar',
        N:16,K:8,payload:8,profile:[7,9,10,11,12,13,14,15],support:{},crc:null};
}

function openCode(code,copy=false,generated=false,fromDraft=false) {
    if(linearFamily(code))return editNonpolar(code,copy,generated);
    if(app.editorBusy) return;
    if(!fromDraft&&app.unsavedDraft&&!confirm(bi('替换尚未保存的码草稿？','Replace the unsaved code draft?'))) return;
    app.originalCode=copy||generated?null:code?.code_hash||null;
    const value=code?structuredClone(code):blankCode();
    if(copy) {
        value.name=value.name.slice(0,150)+bi(' 副本',' copy');
        delete value.created_at;
    }
    fillEditor(value);
    app.unsavedDraft=!!(copy||generated);
    editorNote(()=>copy?bi('副本是新草稿，请更改实际构造后再保存。','This is a draft. Change the construction before saving a copy.'):
        generated?bi('已作为新草稿载入，保存不会替换已有条目。','Loaded as a new draft. Saving will not replace a library entry.'):'');
    view('editor');
    window.scrollTo(0,0);
}

function fillEditor(c,mode=null) {
    app.editorRevision=(app.editorRevision||0)+1;
    clearTimeout(app.pacTimer);
    $('code-name').value=c.name||'';
    $('code-description').value=c.description||'';
    $('edit-created').value=localDateTime(c.created_at);
    $('edit-systematic').checked=!!c.systematic;
    $('edit-bit-reversal').checked=!!c.bit_reversal;
    $('edit-systematic-positions').value=(c.systematic_positions||[]).join(', ');
    $('edit-family').value=mode||(c.pac_generator?'pac':'polar_subcode');
    app.pacMode=$('edit-family').value==='pac';
    app.pacPending=false;
    $('edit-N').value=c.N;
    $('edit-payload').value=c.payload;
    $('edit-profile').value=c.profile.join(', ');
    $('edit-expressions').value=expandedExpressions(c);
    $('edit-pac').value=(c.pac_generator||[1,0,1,1,0,1,1]).join(',');
    $('edit-crc').checked=!!c.crc;
    $('edit-crc-width').value=c.crc?.width||8;
    $('edit-crc-poly').value=c.crc?.polynomial||'x^8+x^2+x+1';
    $('code-json').value=JSON.stringify(c,null,2);
    app.editorCode=c;
    app.editorDirty=app.jsonDirty=false;
    contextFields();
    if($('edit-crc-advice')&&app.csrf&&c.crc) crcAdvice('edit');
    renderEditorPreview();
}

function editorNote(message,error=false) {
    app.editorNote=message;
    $('code-error').classList.toggle('error',error);
    renderEditorNote();
}

function renderEditorNote() {
    const message=app.editorNote;
    $('code-error').textContent=typeof message==='function'?message():serverText(message);
}

function editorValidation() {
    const family=$('edit-family').value,n=$('edit-N').valueAsNumber,profile=nums($('edit-profile').value);
    const result=designLimits({n,payload:$('edit-payload').valueAsNumber,profile,family,
        crc:$('edit-crc').checked,width:$('edit-crc-width').valueAsNumber,poly:$('edit-crc-poly').value,
        taps:$('edit-pac').value,expressions:$('edit-expressions').value});
    const positions=nums($('edit-systematic-positions').value);
    if($('edit-systematic').checked&&positions.length&&
        (positions.length!==result.k||new Set(positions).size!==result.k||positions.some(i=>!Number.isInteger(i)||i<0||i>=n)))
        result.errors.positions=bi('请输入 K 个互不重复的输出位索引，或留空自动选择。','Enter K distinct output positions or leave this blank.');
    if($('edit-created').validity.badInput) result.errors.date=bi('请填写完整的日期和时间。','Enter a complete date and time.');
    if(!$('code-name').value.trim()) result.errors.name=bi('请输入码名称。','Enter a code name.');
    return result;
}

function renderEditorPreview() {
    const c=app.editorCode;
    if(!c) return;
    $('editor-title').textContent=app.originalCode?bi('编辑码','Edit code'):bi('新码草稿','Code draft');
    $('editor-mode').textContent=app.originalCode?
        bi('库内标识 ','Library ID ')+app.originalCode.slice(0,16):
        bi('相同科学构造不能重复保存','Identical codes cannot be saved twice');
    const pac=$('edit-family').value==='pac';
    $('pac-detection').textContent=pac?
        bi('PAC 模式会自动展开表达式。切换到因果表达式即可手动编辑。','PAC constraints expand automatically. Switch to expressions to edit them.'):
        bi('每行定义一个冻结位，未列出的冻结位取 0。','Define one frozen position per line. Omitted positions default to zero.');
    const {errors,k}=editorValidation();
    const fields={N:$('edit-N'),payload:$('edit-payload'),profile:$('edit-profile'),expressions:$('edit-expressions'),
        pac_generator:$('edit-pac'),positions:$('edit-systematic-positions'),name:$('code-name'),date:$('edit-created'),
        crc_width:$('edit-crc-width'),crc_polynomial:$('edit-crc-poly')};
    showFieldErrors(fields,app.jsonDirty&&!app.editorDirty?{}:errors);
    const dirty=app.editorDirty||app.jsonDirty;
    const hint=app.jsonDirty&&app.editorDirty?bi('两处都有修改，请先选择同步方向。','Both representations changed. Choose a sync direction first.'):
        app.jsonDirty?bi('JSON 已修改，请解析或直接验证保存。','JSON changed. Parse or validate and save.'):
        Object.values(errors)[0]||bi('字段已修改，请同步 JSON 或验证保存。','Fields changed. Sync JSON or validate and save.');
    $('editor-preview').innerHTML=dirty?
        `<p class="draft-state">${esc(hint)}</p>`+(!app.jsonDirty?dimensionHTML(fields.N.valueAsNumber,k,fields.payload.valueAsNumber,$('edit-crc').checked?fields.crc_width.valueAsNumber:0):''):
        `<div class="editor-rule"><strong>${esc(familyNames[c.family]||c.family)}</strong>
        <span>${esc(constructionInfo(c).caption)}</span></div>${dimensionHTML(c.N,c.profile.length,c.payload,c.crc?.width??0)}
        ${profileBar(c,true)}`;
    if(!dirty&&typeof renderProgramVisual==='function')renderProgramVisual($('editor-preview'),c);
    return errors;
}

function editorDraft() {
    const c={schema_version:1,name:$('code-name').value,description:$('code-description').value,
        family:$('edit-family').value,N:Number($('edit-N').value),payload:Number($('edit-payload').value),
        systematic:$('edit-systematic').checked,bit_reversal:$('edit-bit-reversal').checked,
        profile:nums($('edit-profile').value),crc:null,metadata:structuredClone(app.editorCode?.metadata||{})};
    const date=$('edit-created').value;
    if(date) c.created_at=date===localDateTime(app.editorCode.created_at)?app.editorCode.created_at:new Date(date).toISOString();
    if(c.systematic&&$('edit-systematic-positions').value.trim())
        c.systematic_positions=nums($('edit-systematic-positions').value);
    if(c.family==='pac') c.pac_generator=binaryTaps($('edit-pac').value,c.N);
    else c.expressions=$('edit-expressions').value;
    if($('edit-crc').checked) c.crc={width:Number($('edit-crc-width').value),polynomial:$('edit-crc-poly').value.trim()};
    return c;
}

async function normalizedEditor(source) {
    if(!source&&app.jsonDirty&&app.editorDirty)
        throw Error(bi('字段和 JSON 均已修改。请先选择“结构化字段 → JSON”或“解析 JSON”。',
            'Both the fields and JSON changed. Sync the fields to JSON or parse the JSON first.'));
    const fields=source?source==='fields':app.editorDirty;
    if(fields) {
        const errors=renderEditorPreview();
        if(Object.keys(errors).length) {
            const first=$('code-form').querySelector('[aria-invalid="true"]');
            if(first?.closest('details')) first.closest('details').open=true;
            first?.focus();
            throw Error(Object.values(errors)[0]);
        }
    }
    const revision=app.editorRevision,previous=app.editorCode;
    const normalized=await api('/api/codes/normalize',fields?{code:editorDraft()}:{json:$('code-json').value});
    if(revision!==app.editorRevision) throw Error(bi('草稿已变更，请再次验证。','The draft changed. Validate it again.'));
    // Avoid showing a historic selection method or distance bound as current.
    const c=normalized.metadata?.construction;
    if(c&&typeof c==='object'&&!Array.isArray(c)&&!c.valid_for_code_hash&&previous?.code_hash&&
        JSON.stringify(c)===JSON.stringify(previous.metadata?.construction)&&previous.code_hash!==normalized.code_hash)
        c.valid_for_code_hash=previous.code_hash;
    return normalized;
}

async function editAction(action) {
    if(app.editorBusy) return;
    app.editorBusy=true;
    try {
        const code=await normalizedEditor(['json','fields'].includes(action)?action:null);
        if(action==='download') return downloadCode(code);
        if(action==='copy') {
            app.editorBusy=false;
            return openCode(code,true,false,true);
        }
        if(action==='save') {
            const revision=app.editorRevision;
            const result=await api('/api/codes/save',{code,original_id:app.originalCode});
            app.originalCode=result.code_hash;
            if(revision===app.editorRevision) {
                fillEditor(result);
                app.unsavedDraft=false;
                editorNote(()=>bi('已验证并保存。','Validated and saved.'));
            } else editorNote(()=>bi('前一版已保存，后续修改仍在草稿中。','Saved the earlier version. New edits remain in the draft.'));
            await reloadCodes();
            toast(bi('已保存','Saved')+' · '+result.code_hash.slice(0,12));
        } else {
            const family=action==='fields'?$('edit-family').value:null;
            fillEditor(code,family);
            editorNote(()=>bi('字段与 JSON 已同步。','Fields and JSON are in sync.'));
        }
    } catch(e) {
        editorNote(e.serverMessage||e.message,true);
        toast(e.message);
    } finally { app.editorBusy=false; }
}

function downloadCode(code) {
    downloadBlob(new Blob([JSON.stringify(code,null,2)+'\n'],{type:'application/json'}),'polar-code-'+code.code_hash.slice(0,16)+'.json');
}

function installCodeEditor() {
    const form=$('code-form');
    form.noValidate=true;
    form.addEventListener('input',event=>{
        if(['matrix-file','matrix-text','edit-crc-advice'].includes(event.target.id)) return;
        app.unsavedDraft=true;
        const revision=++app.editorRevision;
        if(event.target.id==='code-json') app.jsonDirty=true;
        else app.editorDirty=true;
        editorNote('');
        clearTimeout(app.pacTimer);
        const mode=$('edit-family'),wasPAC=app.pacMode;
        app.pacMode=mode.value==='pac';
        const expandNow=wasPAC&&!app.pacMode&&app.pacPending;
        if(expandNow) {
            // Keep PAC as the source until the server has expanded the latest
            // edits. Switching within the debounce interval must not lose taps.
            mode.value='pac';
            app.pacMode=true;
        }
        const errors=renderEditorPreview();
        if(!app.pacMode) return;
        if(['edit-family','edit-N','edit-profile','edit-pac'].includes(event.target.id)) app.pacPending=true;
        if(app.jsonDirty||Object.keys(errors).length) {
            if(expandNow) {
                mode.value='polar_subcode';
                app.pacMode=false;
                app.pacPending=false;
                renderEditorPreview();
                editorNote(()=>bi('当前 PAC 参数无效，保留上次有效的冻结表达式。','PAC inputs need validation. The last valid expressions were kept.'),true);
            }
            return;
        }
        if(!app.pacPending) return;
        $('pac-detection').textContent=bi('正在展开 PAC 约束…','Expanding PAC constraints…');
        app.pacTimer=setTimeout(async()=>{
            try {
                const code=await api('/api/codes/normalize',{code:editorDraft()});
                if(revision!==app.editorRevision||mode.value!=='pac') return;
                app.pacPending=false;
                $('edit-expressions').value=expandedExpressions(code);
                if(expandNow) {
                    mode.value='polar_subcode';
                    app.pacMode=false;
                    contextFields();
                    renderEditorPreview();
                } else $('pac-detection').textContent=bi('已同步动态冻结表达式','Dynamic constraints updated')+' · '+fmt(Object.keys(code.support).length);
            } catch(e) { if(revision===app.editorRevision) $('pac-detection').textContent=e.message; }
        },expandNow?0:260);
    });
    $('editor-new').onclick=()=>openCode();
    $('editor-back').onclick=()=>view('codes');
    for(const [id,action] of [['apply','fields'],['parse','json'],['copy','copy'],['download','download']])
        $('editor-'+id).onclick=()=>editAction(action);
    fillEditor(blankCode());
}
