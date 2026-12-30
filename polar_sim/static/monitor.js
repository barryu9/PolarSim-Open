'use strict';

// Keep interactive elements stable across live snapshots. Rows are rebuilt
// only when membership, grouping, filtering or the UI language changes.
const monitor={
    rows:new Map(),groups:new Map(),tasks:new Map(),visible:[],matches:new Set(),sequence:null,
    charts:false,folded:new Map(),page:0,pageSize:60
};

function textIfChanged(node,value) {
    const text=String(value);
    if(node.textContent!==text) node.textContent=text;
}
function htmlIfChanged(node,html) {
    if(node.renderedContent===html) return;
    node.innerHTML=html;
    node.renderedContent=html;
}
function ratioBar(v,total,label,cls='sequence-progress') {
    return `<progress class="${cls}" value="${v}" max="${Math.max(1,total)}" aria-label="${esc(label)}"></progress>`;
}

function runControl(item,isSequence) {
    const pause=['running','queued','initial_done'].includes(item.status);
    const resume=['paused','failed'].includes(item.status)&&!item.chunks_deleted;
    if(!pause&&!resume) return '';
    const name=(isSequence?'data-seq-':'data-')+(pause?'pause':'resume');
    const action=pause?bi('暂停','Pause'):bi('续跑','Resume');
    const label=action+(isSequence?bi('序列',' sequence'):bi('任务',' task'));
    const note=pause?bi('等待在途批次提交后暂停。','Pause after in-flight chunks commit.'):
        bi('从已提交的最后一批继续。','Continue from the last committed chunk.');
    return `<button class="run-control ${resume?'resume':'pause'}" ${name}="${esc(item.id)}"
        data-tip="${esc(label+' · '+note)}" aria-label="${esc(label)}">
        ${icon(pause?'pause':'play')}<span>${action}</span></button>`;
}

function sequenceRow(s) {
    const row=document.createElement('tr'),id=esc(s.id);
    row.dataset.sequenceRow=s.id;
    row.innerHTML=`<td class="sequence-identity"><a class="sequence-link" href="/sequences/${id}" data-sequence="${id}"></a><small></small></td>
      <td data-label="${bi('状态','Status')}" class="sequence-status"></td>
      <td data-label="${bi('已完成','Completed')}" class="sequence-done"></td>
      <td data-label="${bi('已提交帧数','Frames')}" class="sequence-frames"></td>
      <td data-label="${bi('速度','Speed')}" class="sequence-rate"></td>
      <td class="sequence-list-actions"><div class="actions"></div></td>`;
    return row;
}

function renderSequences() {
    const query=$('sequence-search').value.trim().toLowerCase(),status=$('sequence-filter').value;
    const rows=app.sequences.filter(s=>(!status||s.status===status)&&
        matchesSequence(s,query));
    textIfChanged($('task-count'),fmt(rows.length)+((query||status)?' / '+fmt(app.sequences.length):'')+bi(' 个序列',' sequences'));
    const host=$('tasks-table');
    const existing=new Map([...host.rows].map(row=>[row.dataset.sequenceRow,row]));
    if(!rows.length) {
        host.innerHTML='<tr><td colspan="6" class="empty">'+(app.sequences.length?
            bi('没有符合条件的序列。','No matching sequences.'):bi('尚无序列。点击“新建序列”开始。','Create a sequence to get started.'))+'</td></tr>';
        return;
    }
    let next=host.firstElementChild;
    for(const s of rows) {
        const row=existing.get(s.id)||sequenceRow(s);
        existing.delete(s.id);
        if(row!==next)host.insertBefore(row,next);
        next=row.nextElementSibling;
        const [identity,state,done,frames,rate,actions]=row.cells;
        const link=identity.firstElementChild,desc=identity.lastElementChild;
        textIfChanged(link,s.name);
        link.dataset.tip=s.name;
        const tip=[s.comparison?bi('对比','Comparison'):'',s.template?templateText(s.template)+' r'+s.template.revision:'',s.note||s.description].filter(Boolean).join(' · ')||s.id;
        textIfChanged(desc,tip);
        desc.dataset.tip=tip;
        htmlIfChanged(state,pill(s.status));
        htmlIfChanged(done,`<span class="sequence-fraction">${fmt(s.completed_tasks)} <span>/ ${fmt(s.tasks_count)}</span></span>`+
            ratioBar(s.completed_tasks,s.tasks_count,bi('已完成任务','Completed tasks')));
        textIfChanged(frames,fmt(s.total_frames));
        const fps=s.metrics?.current_frames_per_second;
        textIfChanged(rate,fps==null?bi('采样中','Sampling'):speed(fps)+bi(' 帧/s',' fps'));
        row.classList.toggle('is-running',s.status==='running');
        htmlIfChanged(actions.firstElementChild,runControl(s,true)+
            (s.comparison?'':iconButton('plus',bi('添加任务','Add tasks'),'data-add',s.id))+
            iconButton('edit',bi('编辑序列','Edit sequence'),'data-seq-edit',s.id)+
            (['empty','paused','failed','completed'].includes(s.status)?
                iconButton('trash',bi('删除序列','Delete sequence'),'data-seq-delete',s.id,'danger-outline'):''));
    }
    for(const row of existing.values()) row.remove();
    updateControlAvailability();
}

function updateControlAvailability() {
    const s=app.detail,key=app.selected,busy=app.busy.has(key);
    for(const btn of $('tasks-table').querySelectorAll('[data-seq-pause],[data-seq-resume]'))
        btn.disabled=app.busy.has(btn.dataset.seqPause||btn.dataset.seqResume);
    $('detail-pause').hidden=!s||!['running','queued','initial_done'].includes(s.status);
    $('detail-resume').hidden=!s||!['paused','failed'].includes(s.status);
    $('detail-pause').disabled=$('detail-resume').disabled=busy;
    for(const id of ['detail-add','detail-budget','selected-budget','detail-statistics'])$(id).hidden=!!s?.comparison;
    $('detail-compare').hidden=!s?.comparison;
    $('detail-template').hidden=!s?.tasks?.length;
    $('detail-compare').textContent=bi('查看对比','Compare results');
    $('detail-statistics').textContent=bi('统计量曲线','Metric plots');
    $('detail-budget').disabled=busy||!s?.tasks.length;
    $('selected-budget').disabled=busy;
    if(monitor.busy!==busy) {
        for(const button of $('points-table').querySelectorAll('[data-pause],[data-resume]')) button.disabled=busy;
        monitor.busy=busy;
    }
}

function matchesTask(t) {
    const query=monitor.query,filter=monitor.filter;
    if(filter==='active'?!['queued','running','pausing'].includes(t.status):filter&&filter!==t.status) return false;
    if(!query) return true;
    const c=t.codes[0],p=t.points[0];
    return matchesWords(query,t.id,t.name,t.note,c.name,c.code_hash,c.note,c.metadata?.note,c.family,'N'+c.N,'K'+c.K,t.decoder_label,t.decoder_id,t.config.decoder,JSON.stringify(t.config.decoder_parameters||{}),t.channel_label,channelDescription(t.config.channel),
        'L='+t.config.list_size,String(p.EbN0_dB),String(t.config.seed),p.EbN0_dB+'dB',t.status,tr(names[t.status]),t.archive?.mode);
}

function scheduleDescription(t) {
    if(t.archive) return frameLabel(t);
    if(t.chunks_deleted) return bi('已删除批次，无法续跑','Chunks deleted. Cannot resume.');
    if(t.status==='failed') return t.error||bi('需要处理','Needs attention');
    if(t.status==='completed') {
        const p=t.points[0];
        if(t.config.adaptive===false) return bi('固定帧数完成','Fixed budget reached');
        return p.precision_met?bi('已收敛','Converged'):bi('到上限 · 未收敛','Limit reached');
    }
    if(t.status==='paused') return bi('保留断点','Checkpoint saved');
    const p=t.schedule_progress||app.system?.runtime?.task_progress?.[t.id];
    const label={rotating:bi('等待轮转','Awaiting turn'),computing:bi('正在计算','Computing'),
        scheduled:bi('预约未到','Scheduled'),verifying:bi('等待核验','Verifying'),
        disk_wait:bi('等待磁盘空间','Waiting for disk space')}[p?.state];
    if(p?.inflight_frames) return bi('在途 ','In flight ')+fmt(p.inflight_frames)+bi(' 帧',' frames');
    return label||(t.status==='pausing'?bi('等待提交','Awaiting commit'):'');
}

function renderTaskData(row,t,initial=false) {
    const p=t.points[0],cap=t.cap||t.config.max_frames;
    const [,progress,error,status,actions]=row.cells;
    const previous=Number(progress.dataset.frames);
    if(!initial&&previous!==p.frames) {
        progress.classList.remove('counter-changed');
        requestAnimationFrame(()=>progress.classList.add('counter-changed'));
    }
    progress.dataset.frames=p.frames;
    const percent=Math.min(100,p.frames/Math.max(1,cap)*100);
    const fraction=percent>0&&percent<0.1?'<0.1':percent>=99.95&&p.frames<cap?'>99.9':percent.toFixed(1);
    htmlIfChanged(progress,`<div class="budget-fraction"><span>${fmt(p.frames)} <small>/ ${fmt(cap)}</small></span>
        <small>${esc(fraction)}%</small></div>`+ratioBar(p.frames,cap,bi('本阶段帧数预算用量','Current frame budget used'),'frame-progress')+
        `<small>${bi('错帧 ','Errors ')}${fmt(p.errors)} · ${t.config.adaptive===false?bi('固定','Fixed'):bi('自适应','Adaptive')}</small>`);
    const fer=p.frames?sci(p.FER):'—',ber=p.BER==null?'—':sci(p.BER);
    const partial=p.BER!=null&&p.ber_complete===false;
    const interval=p.frames?bi('置信区间 ','Confidence interval ')+p.confidence_sequence.map(sci).join(' – '):bi('等待首批提交','Waiting for first commit');
    const bits=p.BER==null?bi('缺少 BER 统计，保留为未知。','BER unavailable for these frames.'):
        fmt(p.bit_errors)+' / '+fmt(p.bit_total)+bi(' 净信息位',' payload bits')+(partial?bi(' · 仅部分批次',' · Partial coverage'):'');
    htmlIfChanged(error,`<span class="rate-pair" data-tip="${esc(interval)}"><span>FER</span>${fer}</span><span class="rate-pair" data-tip="${esc(bits)}"><span>BER</span>${ber}${partial?' *':''}</span>`);
    const brief=row.querySelector('.task-note');
    brief.hidden=!t.note;
    if(t.note){textIfChanged(brief,t.note);brief.dataset.tip=t.note;}
    observeRates(t);
    const detail=scheduleDescription(t);
    htmlIfChanged(status,pill(t.status)+(detail?`<small class="dispatch-note" data-tip="${esc(detail)}">${esc(detail)}</small>`:''));
    row.dataset.state=t.status;
    const container=actions.firstElementChild;
    htmlIfChanged(container.firstElementChild,runControl(t,false));
    if(container.firstElementChild.firstElementChild) container.firstElementChild.firstElementChild.disabled=app.busy.has(app.selected);
    const button=container.lastElementChild;
    button.dataset.tip=bi('任务详情、SCL 诊断、预算及导出','Details, SCL diagnostics, budget and export');
}

function snrText(value) {
    const fixed=value.toFixed(2);
    return Number(fixed)===value?fixed:String(value);
}
function taskRow(t) {
    const id=esc(t.id),p=t.points[0];
    const row=document.createElement('tr');
    row.dataset.task=t.id;
    row.innerHTML=`<td class="task-snr"><label class="check"><input type="checkbox" data-select-task="${id}">
        <strong>${noiseBypass(t.config.channel)?bi('无噪声','No noise'):snrText(p.EbN0_dB)+' dB'}</strong></label><small>${t.config.decoder==='hard_bits'?bi('硬判决','Hard bits'):'L = '+t.config.list_size}</small><span class="task-note" hidden></span></td>
        <td class="task-progress" data-counter="${id}"></td><td class="task-rates"></td><td class="task-status"></td>
        <td class="task-controls"><div class="actions"><span></span>
        ${iconButton('more',bi('任务详情与操作','Task details and actions'),'data-task-options',t.id)}</div></td>`;
    row.querySelector('input').checked=app.selectedTasks.has(t.id);
    renderTaskData(row,t,true);
    monitor.rows.set(t.id,row);
    return row;
}

function makeGroup(key,label,subline,jobs,kind) {
    const group=document.createElement('details');
    group.className=kind==='code'?'code-group panel':'list-group';
    group.dataset.group=key;
    group.open=!monitor.folded.get(key);
    const summary=document.createElement('summary');
    const ids=jobs.map(t=>t.id);
    summary.innerHTML=`${icon('chevron')}<span class="group-label">${esc(label)}${subline?'<small>'+esc(subline)+'</small>':''}</span>
        <span class="group-summary"></span>
        <span class="group-actions"><input type="checkbox" data-select-group="${esc(key)}" aria-label="${bi('选择此组','Select group')}" data-tip="${bi('选择此组','Select group')}">
        <button type="button" data-group-csv="${esc(key)}" data-tip="${bi('导出此组 CSV','Export group CSV')}">CSV</button></span>`;
    group.append(summary);
    monitor.groups.set(key,{group,ids,summary:summary.querySelector('.group-summary'),checkbox:summary.querySelector('input')});
    return group;
}

function renderGroupedJobs(resetPage=true) {
    const host=$('points-table');
    monitor.query=$('task-search').value.trim().toLowerCase();
    monitor.filter=$('task-filter').value;
    const jobs=app.detail.tasks.filter(matchesTask);
    // Filtering and exports operate on all matches. Bound the number of
    // mounted DOM rows independently of the size of a simulation sweep.
    monitor.visible=jobs.map(t=>t.id);
    monitor.matches=new Set(monitor.visible);
    const pages=Math.ceil(jobs.length/monitor.pageSize);
    monitor.page=resetPage?0:Math.max(0,Math.min(monitor.page,pages-1));
    const start=monitor.page*monitor.pageSize,end=Math.min(jobs.length,start+monitor.pageSize);
    let offset=0;
    $('task-pages').hidden=pages<=1;
    $('task-prev').disabled=monitor.page===0;
    $('task-next').disabled=monitor.page+1>=pages;
    textIfChanged($('task-page'),(monitor.page+1)+' / '+Math.max(1,pages));
    $('select-all-tasks').dataset.tip=bi('勾选所有匹配项，包含其他页。','Select all matches across pages.');
    monitor.rows.clear();
    monitor.groups.clear();
    const codes=new Map();
    for(const t of jobs) {
        const c=t.codes[0],hash=c.code_hash;
        if(!codes.has(hash)) codes.set(hash,{code:c,jobs:[],lists:new Map()});
        const code=codes.get(hash);
        code.jobs.push(t);
        const key=hash+':'+t.config.list_size+':'+(t.channel_id||'awgn')+(!t.decoder_id||t.decoder_id==='scl_fast'?'':':'+t.decoder_id);
        if(!code.lists.has(key)) code.lists.set(key,[]);
        code.lists.get(key).push(t);
    }
    const fragment=document.createDocumentFragment();
    for(const [key,g] of codes) {
        if(offset>=end) break;
        if(offset+g.jobs.length<=start) {offset+=g.jobs.length;continue;}
        const c=g.code;
        const code=makeGroup(key,c.name,`${familyNames[c.family]||c.family} · N = ${c.N} · K = ${c.K} · payload = ${c.payload}`,g.jobs,'code');
        const body=document.createElement('div');
        body.className='group-content';
        const entries=[...g.lists].sort((a,b)=>a[1][0].config.list_size-b[1][0].config.list_size||a[0].localeCompare(b[0]));
        for(const [listKey,tasks] of entries) {
            const from=offset;
            offset+=tasks.length;
            if(offset<=start||from>=end) continue;
            const first=tasks[0];
            const title=`${first.config.decoder==='hard_bits'?bi('发送比特','Sent bits'):'L = '+first.config.list_size+decoderSuffix(first)} · ${channelDescription(first.config.channel)}`;
            const list=entries.length===1?null:makeGroup(listKey,title,'',tasks,'list');
            if(!list) {
                const channel=document.createElement('span');
                channel.className='group-channel';
                channel.textContent=title;
                code.querySelector('.group-label').append(channel);
            }
            const wrapper=document.createElement('div');
            wrapper.className='table-wrap';
            wrapper.innerHTML=`<table class="job-table"><thead><tr>
                <th>${noiseBypass(first.config.channel)?bi('输入','Input'):'Eb/N₀'}</th><th data-tip="${bi('已提交帧数与当前阶段上限，自适应任务可能提前收敛。','Committed frames and current stage limit. Adaptive tasks may converge early.')}">${bi('帧数 / 预算','Frames / budget')}</th>
                <th>FER / BER</th><th>${bi('执行状态','Status')}</th><th>${bi('操作','Actions')}</th></tr></thead><tbody></tbody></table>`;
            const tbody=wrapper.querySelector('tbody');
            tasks.sort((a,b)=>a.points[0].EbN0_dB-b.points[0].EbN0_dB);
            for(const t of tasks.slice(Math.max(0,start-from),end-from)) tbody.append(taskRow(t));
            if(list) {list.append(wrapper);body.append(list);}
            else body.append(wrapper);
        }
        code.append(body);
        fragment.append(code);
    }
    host.replaceChildren(fragment);
    if(!jobs.length) host.innerHTML='<div class="panel empty">'+(app.detail.tasks.length?
        bi('没有符合条件的任务。','No matching tasks.'):bi('还没有任务。选择“添加任务”开始配置。','Choose Add tasks to configure this sequence.'))+'</div>';
    const range=pages>1?fmt(start+1)+'–'+fmt(end)+' / '+fmt(jobs.length):
        fmt(jobs.length)+' / '+fmt(app.detail.tasks.length);
    $('task-result-count').textContent=range+bi(' 个任务',' tasks');
    if(pages>1) {
        for(const {group,checkbox,ids} of monitor.groups.values()) {
            const scope=bi('全部匹配页，共 ','All matching pages, ')+fmt(ids.length)+bi(' 个任务',' tasks');
            checkbox.dataset.tip=bi('选择整组 · ','Select group · ')+scope;
            group.querySelector('button[data-group-csv]').dataset.tip=bi('导出整组 · ','Export group · ')+scope;
        }
    }
    updateGroupCounts();
    updateSelection();
    updateFoldButton();
}

function updateGroupCounts() {
    for(const {ids,summary} of monitor.groups.values()) {
        let done=0,running=0;
        for(const id of ids) {
            const status=monitor.tasks.get(id).status;
            if(status==='completed') done++;
            if(status==='running') running++;
        }
        textIfChanged(summary,(running?running+bi(' 运行中 · ',' running · '):'')+
            done+' / '+ids.length+bi(' 完成',' done'));
    }
}
function updateSelection() {
    const selected=app.selectedTasks;
    function check(box,ids) {
        const count=ids.reduce((n,id)=>n+Number(selected.has(id)),0);
        box.checked=count>0&&count===ids.length;
        box.indeterminate=count>0&&count<ids.length;
        box.disabled=ids.length===0;
        return count;
    }
    const visible=check($('select-all-tasks'),monitor.visible);
    const hidden=selected.size-visible;
    for(const {checkbox,ids} of monitor.groups.values()) check(checkbox,ids);
    let onPage=0;
    for(const [id,row] of monitor.rows) {
        const active=selected.has(id);
        if(active) onPage++;
        row.querySelector('input').checked=active;
    }
    const otherPages=visible-onPage;
    $('selected-count').textContent=bi('已选 ','Selected ')+selected.size+
        (otherPages?' · '+otherPages+bi(' 个在其他页',' on other pages'):'')+
        (hidden?' · '+hidden+bi(' 个不在当前结果中',' outside filters'):'');
    $('selection-actions').hidden=!selected.size;
}
function updateFoldButton() {
    const expanded=[...monitor.groups.values()].some(({group})=>group.classList.contains('code-group')&&group.open);
    $('toggle-groups').disabled=!monitor.groups.size;
    $('toggle-groups').dataset.fold=expanded?'yes':'no';
    const page=!$('task-pages').hidden;
    textIfChanged($('toggle-groups'),expanded?
        (page?bi('折叠本页','Collapse page'):bi('折叠全部','Collapse all')):
        (page?bi('展开本页','Expand page'):bi('展开全部','Expand all')));
}

function renderTaskOptions(id) {
    const t=monitor.tasks.get(id),dialog=$('task-options');
    if(!t) {dialog.close();return;}
    dialog.dataset.taskId=id;
    const p=t.points[0],c=t.config,progress=t.schedule_progress;
    const fields=[
        [bi('任务','Task'),t.name+' · '+t.id],[bi('状态','Status'),[tr(names[t.status]),scheduleDescription(t)].filter(Boolean).join(' · ')],
        [bi('信道','Channel'),channelDescription(c.channel)],
        [bi('译码与种子','Decoder & seed'),decoderSummary(c)+' · '+c.seed],
        [bi('错帧 / 已提交','Errors / frames'),fmt(p.errors)+' / '+fmt(p.frames)],
        ['FER / BER',(p.frames?sci(p.FER):'—')+' / '+(p.BER==null?bi('未知','Unknown'):sci(p.BER)+(p.ber_complete===false?bi('（部分批次）',' (partial)'):''))],
        [c.decoder==='hard_bits'?bi('误比特 / 发送比特','Errors / transmitted bits'):bi('误比特 / 有效比特','Bit errors / payload bits'),p.BER==null?'—':fmt(p.bit_errors)+' / '+fmt(p.bit_total)],
        [bi('FER 置信区间','FER confidence interval'),p.confidence_sequence.map(sci).join(' – ')+' · '+((p.confidence_level??(1-c.alpha))*100).toFixed(2)+'%'],
        [bi('相对半宽','Relative half-width'),p.relative_halfwidth==null?'—':(p.relative_halfwidth*100).toFixed(2)+'%'],
        [bi('帧数规则','Stopping rule'),stoppingRule(c)],
        [bi('判停目标','Target'),c.adaptive===false?bi('固定帧数','Fixed frames'):c.stop_rule==='fer_upper'?'FER < '+c.fer_target:bi('相对半宽 ≤ ','Relative half-width ≤ ')+(c.relative_halfwidth*100).toFixed(2)+'%'],
        ['SCL',p.scl_frames==null?bi('暂无诊断','No diagnostics'):
            bi('剪枝 ','Pruned ')+fmt(p.scl_pruned)+bi(' · 终选 ',' · Competition ')+fmt(p.scl_competition)+(p.scl_complete?'':bi('（部分批次）',' (partial)'))],
        [bi('上次派发','Last dispatch'),progress?.last_dispatch_at?new Date(progress.last_dispatch_at*1000).toLocaleString(uiLocale):'—']
    ];
    if(c.decoder!=='scl_fast')fields.splice(fields.findIndex(x=>x[0]==='SCL'),1);
    if(t.note)fields.splice(1,0,[bi('短备注','Note'),t.note]);
    if(t.archive)fields.push([bi('归档容量','Archive size'),archiveSize(t.archive.original_bytes)+' → '+archiveSize(t.archive.stored_bytes)]);
    if(t.scheduled)fields.push([bi('预约时间','Scheduled'),new Date(t.scheduled*1000).toLocaleString(uiLocale)]);
    if(p.independent_episodes!=null) fields.push([bi('独立片段','Independent episodes'),
        fmt(p.independent_episodes)+bi(' · 置信区间帧数 ',' · CI frames ')+fmt(p.confidence_frames)+bi(' · 尾部帧数 ',' · Tail frames ')+fmt(p.incomplete_episode_frames)]);
    htmlIfChanged($('task-stats'),`<h3>${esc(t.codes[0].name)} · ${noiseBypass(c.channel)?bi('无噪声','No noise'):p.EbN0_dB+' dB'}${c.decoder==='hard_bits'?'':' · L = '+c.list_size}</h3><dl>`+
        fields.map(([k,v])=>`<dt>${esc(k)}</dt><dd>${esc(v)}</dd>`).join('')+'</dl>');
    showRateHistory(t);
    const buttons=$('task-actions');
    const variant=[t.id,t.status,t.chunks_deleted,t.archive?.mode,t.archive?.pending_removal,uiLocale].join(':');
    if(buttons.dataset.variant!==variant) {
        const key=esc(t.id);
        buttons.innerHTML=`<button class="primary" data-statistics="${key}">${bi('输出统计','Statistics')}</button>
          ${c.decoder==='scl_fast'?`<button data-scl-diagnostics="${key}">${bi('SCL 诊断','SCL diagnostics')}</button>`:''}
          <button data-chunks="${key}:${esc(p.code_hash)}:${p.snr_index}" ${t.chunks_deleted?'disabled':''}></button>
          ${t.chunks_deleted||t.task_type==='comparison'?'':`<button data-budget="${key}">${bi('调整预算','Edit budget')}</button>`}
          <button data-task-template="${key}">${bi('存为模板','Save as template')}</button>
          <button data-bits="${key}" data-tip="${bi('按任务快照重放首批，查看消息、发送位与软信息','Replay input, transmitted bits and LLR from the first batch')}">${bi('比特预览','Bit preview')}</button>
          ${c.channel?.waveform?`<button data-iq="${key}">${bi('波形预览','I/Q preview')}</button>`:''}
          ${frameButton(t)}
          <button data-task-export="${key}">${bi('导出','Export')}</button>
          <button data-kind="tasks" data-annotate="${key}">${bi('编辑备注','Edit note')}</button>
          ${t.task_type==='comparison'||c.channel?.waveform||c.channel?.model==='llr-input'||t.codes[0].family==='x_uncoded'?'':`<button data-clone="${key}">${bi('复制参数','Copy parameters')}</button>`}`+
          (t.task_type!=='comparison'&&['paused','failed','completed','initial_done'].includes(t.status)?
            `<button data-task-delete="${key}" class="danger-outline">${bi('删除','Delete')}</button>`:'');
        buttons.dataset.variant=variant;
    }
    textIfChanged(buttons.querySelector('[data-chunks]'),fmt(p.next_chunk)+bi(' 个批次',' chunks'));
}

function renderDetail(updateRows=true,updatePlot=true,changed=[]) {
    const s=app.detail;
    if(!s||app.view!=='sequence') return;
    $('task-detail').hidden=false;
    textIfChanged($('page-title'),s.name);
    document.title=s.name+' · PolarSim';
    const m=s.metrics;
    const longNote=s.description?.length>100||s.description?.includes('\n');
    const notes=$('detail-notes');
    notes.hidden=!longNote;
    if(longNote) {
        textIfChanged(notes.firstElementChild,bi('序列描述','Description')+' · '+s.description.slice(0,100));
        textIfChanged(notes.lastElementChild,s.description);
    }
    textIfChanged($('detail-meta'),[s.template?templateText(s.template)+' r'+s.template.revision:'',s.comparison?comparisonSummary(s.comparison):'',s.note,longNote?'':s.description,s.stage==='extended'?bi('扩展阶段','Extension'):bi('首轮','Initial stage'),
        bi('优先级 ','Priority ')+s.priority].filter(Boolean).join(' · '));
    textIfChanged($('seq-speed'),speed(m.current_frames_per_second));
    textIfChanged($('seq-average'),speed(m.average_frames_per_second));
    textIfChanged($('seq-eta'),m.eta_status==='paused_or_failed'?bi('暂停 / 待处理','On hold'):duration(m.budget_eta_seconds));
    textIfChanged($('seq-time'),duration(m.active_seconds));
    textIfChanged($('jobs-count'),fmt(s.tasks.length));
    const blockers=s.extension_blockers||[];
    const note=s.status==='pausing'?bi('等待在途批次结束','Waiting for in-flight chunks'):blockers.length?
        bi('首轮扩展等待 ','Extension waiting for ')+blockers.length+bi(' 个任务',' tasks')+' · '+
        [...blockers].sort((a,b)=>Number(['paused','failed'].includes(b.status))-Number(['paused','failed'].includes(a.status)))
        .slice(0,3).map(b=>b.name+' ('+tr(names[b.status]||b.status)+')').join(', '):'';
    htmlIfChanged($('detail-state'),pill(s.status)+(note?'<small>'+esc(note)+'</small>':''));
    $('detail-delete').hidden=!['empty','paused','failed','completed'].includes(s.status);
    if(updateRows) {
        monitor.tasks=new Map(s.tasks.map(t=>[t.id,t]));
        for(const id of app.selectedTasks) if(!monitor.tasks.has(id)) app.selectedTasks.delete(id);
    }
    if(updateRows||changed.length) {
        let inflight=0,live=0;
        for(const task of s.tasks) {
            inflight+=task.schedule_progress?.inflight_frames||0;
            if(task.status==='running')live++;
        }
        const totals=[[bi('运行中','Running'),fmt(live)],[bi('已完成','Completed'),fmt(s.completed_tasks)+' / '+fmt(s.tasks.length)],
            [bi('已提交帧数','Committed frames'),fmt(s.total_frames)],[bi('在途帧数','In flight'),fmt(inflight)]];
        htmlIfChanged($('task-totals'),totals.map(([k,v])=>`<span>${k} <b>${v}</b></span>`).join(''));
        if(updateRows||changed.some(t=>matchesTask(t)!==monitor.matches.has(t.id))) renderGroupedJobs(false);
        else {
            for(const t of changed) {
                const row=monitor.rows.get(t.id);
                if(row) renderTaskData(row,t);
            }
            updateGroupCounts();
        }
        if($('task-options').open) renderTaskOptions($('task-options').dataset.taskId);
        document.dispatchEvent(new CustomEvent('polar-rows'));
    }
    if(updatePlot&&monitor.charts)drawChart();
    updateControlAvailability();
}

function applyLiveSequence(snap) {
    if(!app.detail||snap.sequence.id!==app.selected||app.view!=='sequence') return;
    let structural=snap.full,plots=snap.full;
    if(snap.full) monitor.tasks.clear();
    for(const id of snap.removed) if(monitor.tasks.delete(id)) structural=true;
    for(const t of snap.tasks) {
        const prev=monitor.tasks.get(t.id);
        if(!prev||prev.priority!==t.priority||prev.channel_id!==t.channel_id) structural=true;
        if(!prev||prev.total_frames!==t.total_frames||prev.total_errors!==t.total_errors||prev.budget_revision!==t.budget_revision) plots=true;
        monitor.tasks.set(t.id,t);
    }
    const tasks=structural||snap.tasks.length?[...monitor.tasks.values()]:app.detail.tasks;
    app.detail={...snap.sequence,tasks};
    app.liveRevision=snap.revision;
    renderDetail(structural,structural||plots,snap.tasks);
}

function showSequenceTab(charts,focus=false) {
    monitor.charts=charts;
    for(const [id,visible] of [['tasks-tab',!charts],['charts-tab',charts]]) {
        const tab=$(id);
        tab.setAttribute('aria-selected',String(visible));
        tab.tabIndex=visible?0:-1;
        $(tab.getAttribute('aria-controls')).hidden=!visible;
        if(visible&&focus)tab.focus();
    }
    if(charts&&app.detail&&app.view==='sequence') drawChart();
}

async function selectSequence(id,navigate=true) {
    const request=app.selectionRequest=(app.selectionRequest||0)+1;
    if(monitor.sequence!==id) {
        app.selectedTasks.clear();
        monitor.folded.clear();
        monitor.sequence=id;
        monitor.page=0;
        $('detail-notes').open=false;
        $('task-search').value='';
        $('task-filter').value='';
        showSequenceTab(false);
    }
    app.selected=id;
    app.detail=null;
    $('task-detail').hidden=true;
    try {app.plot=JSON.parse(localStorage.getItem(accountKey('polar-plot-'+id)))||{hidden:[],yscale:'log'};}
    catch{app.plot={hidden:[],yscale:'log'};}
    view('sequence',navigate);
    const status=$('sequence-load-state'),retry=$('retry-sequence'),message=$('sequence-load-message');
    status.hidden=retry.hidden=true;
    const current=()=>request===app.selectionRequest&&app.selected===id&&app.view==='sequence'&&app.csrf;
    const timer=setTimeout(()=>{
        if(!current()) return;
        message.textContent=bi('正在加载序列及任务…','Loading sequence and tasks…');
        status.hidden=false;
    },160);
    let snap;
    try {
        snap=await api('/api/live/sequences/'+id);
    } catch(e) {
        if(current()) {
            message.textContent=e.message;
            status.hidden=retry.hidden=false;
        }
        return;
    } finally {clearTimeout(timer);}
    if(!current()) return;
    status.hidden=true;
    app.detail={...snap.sequence,tasks:snap.tasks};
    app.liveRevision=snap.revision;
    syncPlotControls();
    renderDetail();
}

function installMonitor() {
    $('tasks-tab').onclick=()=>showSequenceTab(false);
    $('charts-tab').onclick=()=>showSequenceTab(true);
    document.querySelector('.sequence-switch').onkeydown=event=>{
        if(['ArrowRight','ArrowLeft','Home','End'].includes(event.key)) {
            event.preventDefault();
            showSequenceTab(event.key==='End'||(event.key!=='Home'&&!monitor.charts),true);
        }
    };
    $('retry-sequence').onclick=()=>selectSequence(app.selected,false);
    for(const [id,step] of [['task-prev',-1],['task-next',1]]) $(id).onclick=()=>{
        monitor.page+=step;
        renderGroupedJobs(false);
        $('task-totals').scrollIntoView({block:'nearest'});
    };
    $('task-search').oninput=()=>renderGroupedJobs();
    $('task-filter').onchange=()=>renderGroupedJobs();
    $('select-all-tasks').onchange=e=>{
        for(const id of monitor.visible)
            e.target.checked?app.selectedTasks.add(id):app.selectedTasks.delete(id);
        updateSelection();
    };
    $('clear-selected-tasks').onclick=()=>{app.selectedTasks.clear();updateSelection();};
    $('points-table').addEventListener('change',e=>{
        const d=e.target.dataset;
        const ids=d.selectTask?[d.selectTask]:monitor.groups.get(d.selectGroup)?.ids;
        if(!ids) return;
        for(const id of ids) e.target.checked?app.selectedTasks.add(id):app.selectedTasks.delete(id);
        updateSelection();
    });
    $('points-table').addEventListener('toggle',e=>{
        const group=e.target;
        if(!group.dataset.group) return;
        monitor.folded.set(group.dataset.group,!group.open);
        if(group.classList.contains('code-group')&&!monitor.foldFrame) {
            monitor.foldFrame=requestAnimationFrame(()=>{monitor.foldFrame=null;updateFoldButton();});
        }
    },true);
    $('toggle-groups').onclick=()=>{
        const fold=$('toggle-groups').dataset.fold==='yes';
        for(const [key,{group}] of monitor.groups) {
            group.open=!fold;
            monitor.folded.set(key,fold);
        }
        updateFoldButton();
    };
    $('points-table').addEventListener('click',e=>{
        const button=e.target.closest('button');
        if(!button) return;
        if(button.dataset.taskOptions) {
            renderTaskOptions(button.dataset.taskOptions);
            $('task-options').showModal();
        }
        if(button.dataset.groupCsv) {
            e.preventDefault();
            const ids=monitor.groups.get(button.dataset.groupCsv).ids;
            selectedExport(ids,'csv').catch(error=>toast(error.message));
        }
    });
    $('task-actions').addEventListener('click',e=>{
        if(e.target.closest('button')) $('task-options').close();
    });
}
