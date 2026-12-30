'use strict';

const frameActions={
    compressed:()=>bi('压缩原始帧','Compress frames'),
    statistics:()=>bi('仅保留统计','Keep statistics only'),
    restore:()=>bi('还原原始帧','Restore frames'),
    cleanup:()=>bi('完成原件清理','Finish cleanup')
};
function archiveSize(bytes){
    return bytes<1024?bytes+' B':bytes<1048576?(bytes/1024).toFixed(1)+' KiB':(bytes/1048576).toFixed(2)+' MiB';
}
function frameLabel(t){
    if(t.archive?.pending_removal)return bi('已归档 · 原件待清理','Archived · cleanup pending');
    if(t.archive?.mode==='statistics')return bi('仅统计 · 可重建','Statistics · rebuild available');
    if(t.archive)return bi('压缩归档','Compressed archive');
    return t.chunks_deleted?bi('旧版已删除','Legacy deletion'):bi('在线','Online');
}
function frameButton(t){
    if(!['completed','failed','paused'].includes(t.status)||!t.points[0].next_chunk||
       (t.chunks_deleted&&!t.archive))return '';
    return `<button data-archive="${esc(t.id)}" data-tip="${bi('管理原始帧、归档和重建','Archive, export or rebuild frame records')}">${
        t.archive?bi('管理归档','Manage archive'):bi('归档','Archive')}</button>`;
}

(function installArchives(){
    const dialog=document.createElement('dialog');
    dialog.id='frame-dialog';
    dialog.setAttribute('aria-labelledby','frame-title');
    document.body.append(dialog);
    let task,watch,nonce=0;
    const labels={
        queued:()=>bi('排队中','Queued'),prepare:()=>bi('检查原件','Checking files'),
        replay:()=>bi('按原种子重算与逐批比对','Replaying and comparing original batches'),
        extract:()=>bi('解压中','Extracting'),compress:()=>bi('压缩中','Compressing'),
        verify:()=>bi('校验归档','Verifying archive'),commit:()=>bi('安全提交中','Committing'),
        done:()=>bi('已完成','Completed')
    };
    function shell(t,body,footer){
        return `<div class="dialog-heading"><h2 id="frame-title">${bi('原始帧与归档','Frames & archives')}</h2>
            <button class="icon-btn" type="button" data-close="frame-dialog" aria-label="${bi('关闭','Close')}">×</button></div>
            <div class="dialog-body"><strong>${esc(t.name)}</strong><div class="archive-meta">${fmt(t.total_frames)}
            ${bi('帧','frames')} · ${fmt(t.points[0].next_chunk)} ${bi('批次','chunks')} · ${frameLabel(t)}</div>
            ${body}<div id="archive-error" role="alert" class="error"></div></div>
            <div class="dialog-footer"><button data-close="frame-dialog">${bi('关闭','Close')}</button>${footer}</div>`;
    }
    function report(e){
        if(dialog.open)$('archive-error').textContent=e.message;else toast(e.message);
    }
    async function follow(job,id){
        if(!dialog.open||id!==nonce)return;
        if(['completed','failed','cancelled'].includes(job.status)){
            await refresh();
            if(!dialog.open||id!==nonce)return;
            const updated=await api('/api/tasks/'+task.id);
            if(!dialog.open||id!==nonce)return;
            render(updated,job);
            return;
        }
        if(!$('frame-live')){
            dialog.innerHTML=shell(task,`<div id="frame-live" role="status"></div><progress id="archive-progress"></progress>
                <small>${bi('可关闭本窗口，归档会在后台继续。','You can close this dialog while the job runs.')}</small>`,
                `<button id="archive-cancel">${bi('停止','Stop')}</button>`);
            $('archive-cancel').onclick=async()=>{
                try{await api('/api/archives/jobs/'+job.id+'/cancel',{});}catch(e){report(e);}
            };
        }
        $('archive-cancel').disabled=job.phase==='commit';
        $('frame-live').textContent=(labels[job.phase]||labels.queued)()+' · '+fmt(job.done)+' / '+fmt(job.total);
        $('archive-progress').max=Math.max(job.total,1);
        $('archive-progress').value=job.done;
        watch=setTimeout(async()=>{
            try{await follow(await api('/api/archives/jobs/'+job.id),id);}
            catch(e){report(e);}
        },600);
    }
    function render(t,finished){
        task=t;
        const info=t.archive;
        let action=info?.pending_removal?'cleanup':info?'restore':'compressed';
        const whenDone=finished?`<p class="${finished.status==='completed'?'archive-ok':'error'}" role="status">${
            esc(finished.error||bi('操作完成，累计统计已保留。','Completed. Cumulative statistics are unchanged.'))}</p>`:'';
        const content=info?`<div class="archive-card">${bi('原件','Original')} ${archiveSize(info.original_bytes)} → ${archiveSize(info.stored_bytes)}
                <small>${new Date(info.created*1000).toLocaleString(uiLocale)}</small>
                <small>SHA-256 · ${esc(info.sha256)}</small>
                ${info.mode==='compressed'?`<a class="button" download href="/api/tasks/${esc(t.id)}/archive/download">${bi('导出压缩原始帧 ZIP','Export compressed frames ZIP')}</a>`:''}</div>
                <p>${info.mode==='compressed'?bi('解压并核验原始批次后可使用逐帧分析和续跑。','Restore the verified chunks to resume or inspect frame records.'):
                bi('使用采样快照、原程序版本和种子重算，逐批核对哈希。任何不一致都会中止，保留统计。','Replay with the pinned snapshot, program versions and seed. Each batch must match its original hash. Any mismatch stops the rebuild without changing statistics.')}</p>`:
            `<fieldset class="archive-options"><legend>${bi('选择归档方式','Archive mode')}</legend>
                <label><input type="radio" name="archive-mode" value="compressed" checked><span>${frameActions.compressed()}
                <small>${bi('推荐。可独立下载无损 ZIP，无需重新仿真即可还原。','Recommended. Download a lossless ZIP or restore without simulating again.')}</small></span></label>
                <label><input type="radio" name="archive-mode" value="statistics"><span>${frameActions.statistics()}
                <small>${bi('先完整重算核对，再删除原件。重建需要原运行环境。','Verify a full replay first, then delete the originals. Rebuilding needs the original runtime.')}</small></span></label>
            </fieldset>
            <p class="muted small">${bi('两种方式均保留累计和逐批统计。归档后如需逐帧分析或继续计算，请先还原。','Both modes keep totals and batch statistics. Restore before resuming or inspecting individual frames.')}</p>`;
        dialog.innerHTML=shell(t,whenDone+content+`<div id="archive-warning" hidden>
            <strong>${bi('永久删除原始帧，不可撤销。','Permanently deleting original frame data cannot be undone.')}</strong>
            <label>${bi('请输入上方完整任务名','Enter the exact task name shown above')}<input id="archive-name" autocomplete="off"></label>
            <label class="check"><input id="archive-ack" type="checkbox">${bi('我已了解删除不可逆','I understand that deletion is irreversible')}</label></div>`,
            `<button class="primary" id="archive-submit"></button>`);
        const submit=$('archive-submit'),warning=$('archive-warning');
        function check(){
            action=dialog.querySelector('input[name="archive-mode"]:checked')?.value||action;
            const danger=['statistics','cleanup'].includes(action);
            warning.hidden=!danger;
            submit.disabled=danger&&(!$('archive-ack').checked||$('archive-name').value!==t.name);
            submit.className=danger?'danger':'primary';
            submit.textContent=action==='restore'&&info.mode==='statistics'?bi('重建原始帧','Rebuild frames'):
                action==='statistics'?bi('验证并永久删除','Verify & delete permanently'):frameActions[action]();
        }
        dialog.oninput=check;
        check();
        submit.onclick=async()=>{
            const id=nonce;
            const body={action,confirm_name:$('archive-name').value,confirm_delete:$('archive-ack').checked};
            dialog.querySelectorAll('input').forEach(x=>x.disabled=true);
            submit.disabled=true;
            try{
                const url='/api/tasks/'+t.id+'/archive';
                const intent=await api(url+'/preview',{action});
                if(!dialog.open||id!==nonce)return;
                const job=await api(url,{...body,token:intent.token});
                await follow(job,id);
            }catch(e){
                if(id!==nonce)return;
                report(e);dialog.querySelectorAll('input').forEach(x=>x.disabled=false);check();
            }
        };
    }
    async function openArchive(t){
        const id=++nonce;
        clearTimeout(watch);
        const jobs=await api('/api/archives/jobs');
        if(id!==nonce)return;
        const current=jobs.find(j=>j.task_id===t.id&&['queued','running'].includes(j.status));
        render(t);
        dialog.showModal();
        if(current)await follow(current,id);
    }
    dialog.onclose=()=>{nonce++;clearTimeout(watch);};
    document.addEventListener('click',event=>{
        const btn=event.target.closest('[data-archive]');
        if(btn)openArchive(monitor.tasks.get(btn.dataset.archive)).catch(e=>toast(e.message));
    });
})();


function reviewRestore(plan){
    return new Promise(resolve=>{
        const dialog=document.createElement('dialog');
        dialog.id='restore-review';
        dialog.setAttribute('aria-labelledby','restore-title');
        const detail=Number.isInteger(plan.sequences)&&Number.isInteger(plan.tasks)&&Number.isInteger(plan.archived)?
            fmt(plan.sequences)+bi(' 个序列 · ',' sequences · ')+fmt(plan.tasks)+bi(' 个任务 · ',' tasks · ')+
            fmt(plan.archived)+bi(' 个已归档',' archived'):'';
        dialog.innerHTML=`<form method="dialog"><div class="dialog-heading"><h2 id="restore-title">${bi('核对备份','Review backup')}</h2></div>
            <div class="dialog-body"><strong>${esc(detail)}</strong>
            <p>${fmt(plan.files)} ${bi('个文件','files')} · ZIP ${archiveSize(plan.archive_bytes)} → ${archiveSize(plan.bytes)}</p>
            <p>${bi('磁盘可用 ','Disk available ')}${archiveSize(plan.available)}</p>
            <div class="archive-card"><small>SHA-256 · ${esc(plan.sha256)}</small></div>
            <p>${bi('下一步将逐项校验。通过后新建序列，保留原有序列和备份，未完成的任务恢复为暂停。','Each record will be verified before new sequences are created. Existing data and backups are preserved. Unfinished tasks will be paused.')}</p></div>
            <div class="dialog-footer"><button value="cancel" autofocus>${bi('取消','Cancel')}</button>
            <button value="confirm" class="primary">${bi('校验并恢复','Verify and restore')}</button></div></form>`;
        document.body.append(dialog);
        dialog.onclose=()=>{dialog.remove();resolve(dialog.returnValue==='confirm');};
        dialog.showModal();
    });
}

(function storageSettings(){
    const form=$('resources-form');
    const reset=document.createElement('button');
    reset.type='button';
    reset.id='load-applied-resources';
    $('recommend-resources').after(reset);
    reset.onclick=()=>{
        for(const [key,value] of Object.entries(app.system.runtime.resources)){
            if(form.elements[key])form.elements[key].value=value;
        }
        updateHardware();
    };
    function localize(){
        reset.textContent=bi('恢复当前值','Use applied values');
        reset.dataset.tip=bi('撤销尚未提交的资源调整','Discard unapplied resource edits');
        $('recommend-resources').dataset.tip=bi('填入建议进程数与核心数，点击应用后生效','Fill the recommended worker and CPU counts. Apply to save.');
        $('restore-upload').textContent=bi('上传并预览','Upload & review');
    }
    document.addEventListener('polar-language',localize);
    localize();
    const area=document.createElement('div');
    area.id='storage-status';
    area.className='form-pad';
    $('hardware').after(area);
    const previous=updateHardware;
    updateHardware=function(){
        previous();
        const s=app.system;
        const index=s?.filesystem?.progress_index;
        if(!index)return;
        const r=s.runtime.resources;
        form.elements.workers.max=Math.min(256,2*s.hardware.available_cpus);
        const warnings=[];
        const fields=form.elements;
        if(+fields.workers.value>+fields.core_count.value)
            warnings.push(bi('并行数高于核心数，可能增加切换开销。','More workers than CPUs can increase switching overhead.'));
        if(+fields.disk_reserve_mib.value*1048576>=s.disk_free)
            warnings.push(bi('预留超过当前可用空间，将暂停派发。','This reserve would block new work.'));
        const changed=Object.entries(r).some(([key,v])=>fields[key]&&fields[key].value!==String(v));
        reset.disabled=!changed;
        const status=`<strong>${bi('已应用','Applied')} · ${r.workers} ${bi('并行','workers')} / ${r.core_count} CPU · ${r.disk_reserve_mib} MiB ${bi('预留','reserved')}</strong>
            <div class="archive-meta">${bi('统计索引','Progress index')} · ${esc(index.engine)} · ${archiveSize(index.bytes)}
            · ${fmt(index.pending)} ${bi('个活跃快照','active snapshots')}</div>
            ${changed?`<p class="archive-meta">${bi('表单中有尚未应用的值。','There are unapplied values in this form.')}</p>`:''}
            ${warnings.map(x=>`<p class="archive-meta">${x}</p>`).join('')}
            ${index.error?`<p class="error">${bi('索引已降级至文件写入，请完整校验。','Using file fallback. Run full verification.')} ${esc(index.error)}</p>`:''}`;
        htmlIfChanged(area,status);
    };
    form.addEventListener('input',()=>updateHardware());
    $('recommend-resources').addEventListener('click',()=>updateHardware());
})();
