'use strict';

(() => {
    const root = '/api/compactions/jobs';
    const labels = {
        queued:'排队中', organizing:'正在整理和校验', awaiting_confirmation:'校验通过 · 等待决定',
        deleting:'正在复核并删除原文件', completed:'整理完成', kept:'已保留原文件',
        failed:'操作失败', interrupted:'操作已中断', cancelled:'已取消', noop:'没有需要整理的散文件'
    };
    const panel = document.createElement('section');
    panel.id = 'chunk-maintenance';
    panel.className = 'panel';
    panel.innerHTML = '<div class="panel-heading"><h2>旧 chunks 整理记录</h2></div>' +
        '<div class="form-pad">' +
        '<p id="compact-message" role="status"></p><div id="compact-history"></div></div>';
    const backups = $('backups');
    backups.querySelector('.backup-grid').after(panel);
    const selectionActions = document.createElement('div');
    selectionActions.className = 'actions';
    selectionActions.innerHTML = '<button id="compact-selected">整理选中序列</button><span id="compact-selection" class="muted small"></span>';
    $('backup-sequences').after(selectionActions);
    const dialog = document.createElement('dialog');
    dialog.id = 'compact-confirm';
    dialog.setAttribute('aria-labelledby','compact-confirm-title');
    dialog.innerHTML = '<div class="dialog-heading"><h2 id="compact-confirm-title">删除已校验的原散文件？</h2></div>' +
        '<div class="dialog-body"><ul id="compact-confirm-scope"></ul><p id="compact-confirm-size"></p>' +
        '<p>服务端将再次核对原文件与分段副本。确认后会删除所列序列中本次已核对的原 JSON / NPZ；后续续跑使用分段记录。</p>' +
        '<p id="compact-confirm-error" class="error" role="alert"></p></div>' +
        '<div class="dialog-footer"><button id="compact-confirm-back" autofocus>返回</button>' +
        '<button id="compact-confirm-delete" class="danger-outline">确认删除原散文件</button></div>';
    document.body.append(dialog);

    const selection = () => [...app.backupSelection];
    const pending = new Set();
    let submitting = false, loading = false, again = false, timer = 0, decision = null;
    let rows = new Map();

    function size(bytes) {
        if (!Number.isFinite(bytes)) return '—';
        if (bytes < 1024) return fmt(bytes)+' B';
        const exp = Math.min(4, Math.floor(Math.log(bytes)/Math.log(1024)));
        return (bytes/1024**exp).toLocaleString(uiLocale,{maximumFractionDigits:2})+' '+['B','KiB','MiB','GiB','TiB'][exp];
    }
    function syncSelection() {
        const n = selection().length;
        $('compact-selection').textContent = tr('已选 ')+n+tr(' 个序列');
        $('compact-selected').disabled = submitting || n===0;
        $('compact-sequence').disabled = submitting;
    }
    function element(tag, text, className) {
        const el = document.createElement(tag);
        el.textContent = text;
        if(className) el.className = className;
        return el;
    }
    function scopedNames(row) {
        return row.sequence_ids.map((id,i) => row.names?.[i] || app.sequences.find(s=>s.id===id)?.name || id);
    }
    function button(text, id, action) {
        const b = element('button',text);
        b.dataset.compactAction=action;
        b.dataset.job=id;
        b.disabled=pending.has(id);
        if(action==='review') b.className='danger-outline';
        return b;
    }
    function render() {
        const host=$('compact-history');
        const focused=host.contains(document.activeElement)?document.activeElement.dataset:{};
        const frag=document.createDocumentFragment();
        for(const row of rows.values()){
            const section=document.createElement('article');
            section.className='compact-job';
            const title=element('strong',scopedNames(row).join('、')+' · '+(tr(labels[row.status])||row.status));
            section.append(title);
            const info=[new Date(row.created*1000).toLocaleString(uiLocale)];
            if(row.finished_tasks||row.task_count)info.push(tr('任务 ')+fmt(row.finished_tasks)+' / '+fmt(row.task_count));
            if(row.total_chunks||row.checked_chunks)info.push(tr('核对 ')+fmt(row.checked_chunks)+' / '+fmt(row.total_chunks)+' chunks');
            if(row.segments)info.push(fmt(row.segments)+tr(' 个分段'));
            if(row.frames)info.push(fmt(row.frames)+tr(' 帧'));
            if(row.source_files)info.push(tr('原散文件 ')+fmt(row.source_files)+tr(' 个（')+size(row.source_bytes)+'）');
            if(row.deleted_files)info.push(tr('已删除 ')+fmt(row.deleted_files)+tr(' 个（')+size(row.deleted_bytes)+'）');
            section.append(element('p',info.join(' · '),'muted small'));
            if(row.message||row.error)section.append(element('p',row.error||row.message,row.error?'error':'muted small'));
            if(row.status==='awaiting_confirmation'&&row.confirmation_token){
                const actions=element('div','','actions');
                actions.append(button(tr('保留原文件'),row.id,'keep'),button(tr('查看并确认删除…'),row.id,'review'));
                section.append(actions);
            }else if(row.status==='queued'||row.status==='organizing'){
                section.append(button(tr('取消整理'),row.id,'cancel'));
            }
            frag.append(section);
        }
        if(!rows.size) frag.append(element('p',tr('勾选序列后可整理旧 JSON / NPZ。校验通过后，可在这里选择保留或删除原散文件。'),'muted small'));
        host.replaceChildren(frag);
        if(focused?.job){
            const previous=[...host.querySelectorAll('button')].find(b=>b.dataset.job===focused.job&&b.dataset.compactAction===focused.compactAction);
            previous?.focus({preventScroll:true});
        }
    }
    async function refreshJobs() {
        clearTimeout(timer);
        if(app.view!=='backups'||!app.csrf)return;
        if(loading){again=true;return;}
        loading=true;
        try{
            const list=await api(root);
            rows=new Map(list.map(r=>[r.id,r]));
            if(app.view==='backups')render();
        }catch(e){$('compact-message').textContent=e.message;}
        finally{
            loading=false;
            if(app.view==='backups'){
                const active=[...rows.values()].some(r=>['queued','organizing','deleting'].includes(r.status));
                timer=setTimeout(refreshJobs,again?0:active?1600:7000);
            }
            again=false;
        }
    }
    async function submit(ids) {
        if(submitting||!ids.length)return;
        submitting=true;syncSelection();
        try{
            await api(root,{sequence_ids:ids});
            $('compact-message').textContent=tr('已提交后台整理，可以离开此页。');
            await refreshJobs();
        }catch(e){$('compact-message').textContent=e.message;}
        finally{submitting=false;syncSelection();}
    }
    function review(row){
        decision={id:row.id,token:row.confirmation_token,ids:[...row.sequence_ids]};
        $('compact-confirm-scope').replaceChildren(...scopedNames(row).map((n,i)=>element('li',n+' · '+row.sequence_ids[i])));
        $('compact-confirm-size').textContent=tr('已核对 ')+fmt(row.source_files)+tr(' 个原散文件，合计 ')+size(row.source_bytes)+'。';
        $('compact-confirm-error').textContent='';
        $('compact-confirm-delete').disabled=false;
        dialog.showModal();
    }
    $('compact-confirm-back').onclick=()=>dialog.close();
    dialog.addEventListener('close',()=>{decision=null;});
    $('compact-confirm-delete').onclick=async()=>{
        const d=decision;
        if(!d||pending.has(d.id))return;
        pending.add(d.id);$('compact-confirm-delete').disabled=true;
        try{
            await api(root+'/'+d.id+'/delete-originals',{sequence_ids:d.ids,confirmation_token:d.token});
            dialog.close();
            $('compact-message').textContent=tr('已确认，正在后台复核并清理。');
        }catch(e){$('compact-confirm-error').textContent=e.message;}
        finally{pending.delete(d.id);$('compact-confirm-delete').disabled=false;await refreshJobs();}
    };
    $('compact-history').onclick=async e=>{
        const b=e.target.closest('button[data-job]');
        if(!b||pending.has(b.dataset.job))return;
        const row=rows.get(b.dataset.job),action=b.dataset.compactAction;
        if(!row)return;
        if(action==='review'){review(row);return;}
        pending.add(row.id);b.disabled=true;
        try{await api(root+'/'+row.id+'/'+(action==='keep'?'keep-originals':'cancel'),{});}
        catch(err){$('compact-message').textContent=err.message;}
        finally{pending.delete(row.id);await refreshJobs();}
    };
    $('compact-selected').onclick=()=>{panel.scrollIntoView({block:'start'});submit(selection());};
    $('compact-sequence').onclick=()=>{
        if(!app.selected||submitting)return;
        const id=app.selected;
        view('backups');
        panel.scrollIntoView({block:'start'});
        submit([id]);
    };
    $('backup-sequences').addEventListener('change',syncSelection);
    window.addEventListener('pagehide',()=>clearTimeout(timer));
    const oldView=view;
    view=function(name,navigate=true){
        oldView(name,navigate);
        if(name==='backups'){syncSelection();refreshJobs();}
        else clearTimeout(timer);
    };
    document.addEventListener('polar-language',()=>{syncSelection();render();});
    syncSelection();
})();
