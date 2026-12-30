'use strict';

// Rates come from the same live snapshot as the sequence list. The browser
// retains only five minutes of samples and never backfills missing intervals.
const overviewRates = [];
let overviewMinutes = 1;

function sampleOverviewRate(sequences, now = Date.now()) {
    let rate = 0;
    for (const sequence of sequences) {
        const value = sequence.metrics?.current_frames_per_second;
        if (!Number.isFinite(value) || value < 0) {
            if (!['running','pausing'].includes(sequence.status)) continue;
            rate = null;
            break;
        }
        rate += value;
    }
    while (overviewRates.length && overviewRates[0].at < now - 300000) overviewRates.shift();
    const last = overviewRates.at(-1);
    if (last && now >= last.at && now - last.at < 500) overviewRates.pop();
    if (last && now < last.at) overviewRates.length = 0;
    overviewRates.push({at: now, rate});
}

function renderOverviewTrend() {
    const now = Date.now(), windowMs = overviewMinutes * 60000;
    const recent = overviewRates.filter(s => s.at >= now - windowMs);
    const historyMs = now - (overviewRates[0]?.at ?? now);
    const span = Math.min(windowMs, Math.max(10000, Math.ceil(historyMs / 5000) * 5000));
    const latest = recent.at(-1), hasRate = Number.isFinite(latest?.rate);
    const maximum = recent.reduce((peak,s) => Math.max(peak, s.rate || 0), 0);
    const unit = maximum ? 10 ** Math.floor(Math.log10(maximum)) : 1;
    const top = Math.max(1,Math.ceil(maximum/unit) * unit);
    const segments = [];
    let last = null;
    for (const sample of recent) {
        if (!Number.isFinite(sample.rate)) { last = null; continue; }
        if (!last || sample.at - last.at > 7000) segments.push([]);
        const x = Math.max(0, Math.min(360, 360 * (sample.at - now + span) / span));
        const y = 70 - 68 * sample.rate / top;
        segments.at(-1).push([x.toFixed(2), y.toFixed(2)]);
        last = sample;
    }
    const path = points => 'M' + points.map(([x,y]) => x + ' ' + y).join(' L');
    $('overview-trace-line').setAttribute('d', segments.map(path).join(' '));
    $('overview-trace-area').setAttribute('d', segments.map(points =>
        path(points) + ' L' + points.at(-1)[0] + ' 72 L' + points[0][0] + ' 72 Z').join(' '));
    const number = hasRate ? speed(latest.rate) : '—';
    $('overview-rate').textContent = number;
    $('overview-trace').setAttribute('aria-label', tr('最近 ') + overviewMinutes + tr(' 分钟仿真吞吐量，') +
        (hasRate ? tr('当前 ') + number + tr(' 帧每秒') : tr('等待采样')));
    $('overview-ymax').textContent = maximum ? fmt(top) : '';
    $('overview-xstart').textContent = (span % 60000 === 0 ? span / 60000 + tr(' 分钟') : span / 1000 + tr(' 秒')) + tr('前');
    const dot = $('overview-latest');
    dot.hidden = !hasRate;
    if (hasRate) {
        const [x, y] = segments.at(-1).at(-1);
        dot.style.left = x / 360 * 100 + '%';
        dot.style.top = y / 72 * 100 + '%';
    }
    const message = $('overview-plot-state');
    const isActive = app.sequences.some(s => ['running','pausing'].includes(s.status));
    message.hidden = maximum > 0 || (hasRate && isActive);
    message.textContent = hasRate && !isActive ? tr('暂无正在运行的仿真') : tr('等待速度采样');
}

function renderOverviewSequenceList(sequences) {
    const rank = {running:0,pausing:1,queued:2,failed:3,initial_done:4,paused:5,empty:6,completed:7};
    const rows = sequences.filter(s => s.status !== 'completed').sort((a,b) =>
        (rank[a.status] ?? 8) - (rank[b.status] ?? 8)).slice(0,8);
    const host = $('dashboard-tasks');
    if(!rows.length) {
        const label=sequences.length?tr('当前序列均已完成'):tr('还没有仿真序列');
        const help=sequences.length?tr('可在序列列表查看已完成的任务与结果。'):tr('新建序列后，可以批量添加不同码、SNR 和列表大小的任务。');
        htmlIfChanged(host,`<div class="overview-empty"><strong>${label}</strong><p>${help}</p></div>`);
        return;
    }
    // Updating counters in place keeps links and keyboard focus stable even
    // when a running sequence is committing a new chunk every poll.
    if(host.renderedContent) {
        host.replaceChildren();
        host.renderedContent=null;
    }
    const existing=new Map([...host.children].map(el=>[el.dataset.sequence,el]));
    let next=host.firstElementChild;
    for(const s of rows) {
        let link=existing.get(s.id);
        existing.delete(s.id);
        if(!link) {
            link=document.createElement('a');
            link.className='overview-sequence';
            link.href='/sequences/'+s.id;
            link.dataset.sequence=s.id;
            link.innerHTML=`<div class="overview-seq-name"><strong></strong><small></small></div><span></span>
                <div class="overview-completion"><small></small><progress></progress></div>
                <span class="overview-seq-rate"></span><span class="overview-chevron" aria-hidden="true">›</span>`;
        }
        if(link!==next) host.insertBefore(link,next);
        next=link.nextElementSibling;
        const [name,status,completion,speedLabel]=link.children;
        const count=s.tasks_count,done=s.completed_tasks,rate=s.metrics?.current_frames_per_second;
        link.dataset.tip=s.name;
        textIfChanged(name.firstElementChild,s.name);
        textIfChanged(name.lastElementChild,fmt(count)+bi(' 个任务',' tasks')+' · '+fmt(s.total_frames)+tr(' 帧'));
        status.className='pill '+s.status;
        textIfChanged(status,tr(names[s.status]||s.status));
        textIfChanged(completion.firstElementChild,tr('已完成')+' '+fmt(done)+' / '+fmt(count));
        const progress=completion.lastElementChild;
        progress.max=Math.max(1,count);
        progress.value=done;
        progress.setAttribute('aria-label',tr('已完成任务'));
        textIfChanged(speedLabel,rate==null?tr('采样中'):speed(rate)+tr(' 帧/s'));
    }
    for(const link of existing.values()) link.remove();
}

function updateOverview() {
    const system = app.system, runtime = system.runtime;
    const pool = runtime.effective_resources || runtime.resources;
    const seqs = app.sequences;
    const count = status => seqs.filter(sequence => sequence.status === status).length;
    const sum = field => seqs.reduce((n,sequence) => n + sequence[field], 0);
    $('metric-frames').textContent = fmt(sum('total_frames'));
    $('overview-seq-count').textContent = tr('共 ') + fmt(seqs.length) + tr(' 个序列');
    $('metric-running').textContent = fmt(count('running'));
    $('metric-queued').textContent = count('queued') + tr(' 个排队 · ')+count('paused') + tr(' 个暂停');
    $('metric-workers').textContent = fmt(runtime.pending) + ' / ' + fmt(pool.workers);
    $('metric-mode').textContent = pool.mode === 'thread' ? tr('在途批次 / 线程数') : tr('在途批次 / 进程数');
    $('metric-converged').textContent = fmt(sum('converged_tasks')) + ' / ' + fmt(sum('tasks_count'));
    for (const [name, percent] of [['cpu',system.cpu_percent],['memory',system.memory_used_percent]]) {
        const meter = $('overview-'+name+'-meter');
        meter.hidden = !Number.isFinite(percent);
        $('overview-'+name).textContent = meter.hidden ? '—' : percent.toFixed(0) + '%';
        if (!meter.hidden) meter.value = percent;
    }
    $('overview-disk').textContent = Number.isFinite(system.disk_free) ?
        (system.disk_free / 1024 ** 3).toLocaleString(uiLocale,{maximumFractionDigits:1})+' GiB' : '—';
    renderOverviewTrend();
    renderOverviewSequenceList(seqs);
}

document.querySelector('.overview-range').addEventListener('click', event => {
    const button = event.target.closest('[data-rate-window]');
    if (!button) return;
    overviewMinutes = Number(button.dataset.rateWindow);
    for (const option of button.parentElement.children)
        option.setAttribute('aria-pressed', String(option===button));
    renderOverviewTrend();
});
$('logout').addEventListener('click', () => { overviewRates.length = 0; });
