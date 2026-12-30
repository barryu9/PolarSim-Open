'use strict';

(()=>{
    const form=$('batch-form');
    const host=form.elements.relative_halfwidth.closest('label');
    host.insertAdjacentHTML('beforebegin','<label>自适应停止准则<select name="stop_rule"><option value="relative">估计 FER 相对精度</option><option value="fer_upper">验证 FER 置信上界低于目标</option></select></label><label>目标 FER<input name="fer_target" type="number" step="any" min="1e-16" max="0.999999999" value="0.00001"></label>');
    form.elements.seed.closest('label').insertAdjacentHTML('afterend','<label>沿用基线任务的随机样本<input name="baseline_task" list="baseline-options" autocomplete="off" placeholder="可选，按任务或序列名称搜索"></label><datalist id="baseline-options"></datalist>');
    preferenceForms['batch-form'].push('stop_rule','fer_target');
    restoreForm('batch-form');
    let catalogTicket=0,searchTimer;
    async function catalog(q=''){
        const token=++catalogTicket;
        const {items:tasks}=await api('/api/pairing/tasks?'+new URLSearchParams({limit:200,q}));
        if(token!==catalogTicket)return;
        $('baseline-options').innerHTML=tasks.map(t=>'<option value="'+esc(t.id)+'">'+esc(t.sequence+' · '+t.name+' · '+t.seed)+'</option>').join('');
        return tasks;
    }
    const sync=()=>{
        const adaptive=form.elements.adaptive.checked;
        field(form.elements.stop_rule,adaptive);
        field(form.elements.fer_target,adaptive&&form.elements.stop_rule.value==='fer_upper');
        field(form.elements.relative_halfwidth,adaptive&&form.elements.stop_rule.value==='relative');
    };
    form.elements.baseline_task.addEventListener('focus',()=>catalog().catch(e=>toast(e.message)));
    const prevPrepare=prepareBatch;
    prepareBatch=function(id,clone){
        prevPrepare(id,clone);
        if(clone){
            form.elements.stop_rule.value=clone.config.stop_rule||'relative';
            form.elements.fer_target.value=clone.config.fer_target??0.00001;
        }
        sync();
    };
    const prevContext=contextFields;
    contextFields=function(){prevContext();sync();};
    form.addEventListener('change',sync);
    const prevBase=baseBatchRequest;
    baseBatchRequest=function(){
        const body=prevBase();
        body.note=$('batch-note').value.trim();
        if(form.elements.adaptive.checked&&form.elements.stop_rule.value==='fer_upper'){
            body.config.stop_rule='fer_upper';
            body.config.fer_target=form.elements.fer_target.value;
        }
        const base=form.elements.baseline_task.value.trim();
        if(base)body.baseline_task_id=base;
        return body;
    };
    const prevReview=reviewRows;
    reviewRows=function(plan){
        prevReview(plan);
        const c=plan.tasks[0].config;
        if(c.stop_rule==='fer_upper'){
            const dd=$('review-summary').querySelectorAll('dd')[1];
            dd.textContent=tr('置信水平 ')+((1-c.alpha)*100).toFixed(2)+bi('% · FER 上界 < ','% · FER upper bound < ')+c.fer_target;
        }
        if(app.reviewRequest?.baseline_task_id){
            const note=document.createElement('p');
            note.textContent=tr('基线 ')+app.reviewRequest.baseline_task_id+tr(' · 实际 seed ')+c.seed+tr(' · 随机流索引 ')+c.rng_snr_index;
            $('review-summary').append(note);
        }
    };
    const panel=document.createElement('details');
    panel.className='panel';
    panel.innerHTML='<summary>逐帧配对比较</summary><div class="form-pad"><p>选择两个任务，比较共同样本内两种译码结果。时变信道只统计完整独立片段。</p><div class="form-grid"><label>任务 A<input id="pair-a" list="baseline-options"></label><label>任务 B<input id="pair-b" list="baseline-options"></label></div><button id="pair-compare">核对并比较</button><p id="pair-result" role="status"></p></div>';
    $('plots').append(panel);
    for(const box of [form.elements.baseline_task,$('pair-a'),$('pair-b')]){
        box.maxLength=200;
        box.addEventListener('input',()=>{
            clearTimeout(searchTimer);catalogTicket++;
            searchTimer=setTimeout(()=>catalog(box.value).catch(e=>toast(e.message)),240);
        });
    }
    panel.addEventListener('toggle',()=>{if(panel.open)catalog().catch(e=>toast(e.message));});
    $('pair-compare').onclick=async()=>{
        const button=$('pair-compare'),out=$('pair-result');
        button.disabled=true;out.textContent=tr('正在核对采样条件并读取已提交的错误位图…');
        try{
            const q=new URLSearchParams({a:$('pair-a').value.trim(),b:$('pair-b').value.trim()});
            const r=await api('/api/pairing/compare?'+q);
            out.textContent=r.compatible?tr('共同样本 ')+fmt(r.frames)+tr(' 帧 · 仅 A 错 ')+fmt(r.only_a)+tr(' · 仅 B 错 ')+fmt(r.only_b)+tr(' · 同错 ')+fmt(r.both)+tr(' · 同对 ')+fmt(r.neither)+(r.boundary_mismatch?tr('。旧采样器从此处的 chunk 边界起随机流不再对齐。'):''):tr('不能逐帧配对，存在差异的条件：')+r.differences.join('、');
        }catch(e){out.textContent=e.message;}finally{button.disabled=false;}
    };
    sync();
})();
