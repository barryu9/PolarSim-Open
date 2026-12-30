'use strict';
// Opt-in browser preferences never include credentials or code documents.
const preferenceForms={'batch-form':['seed','decoder','list_sizes','snr_mode','snrs','snr_start','snr_stop','snr_step','priority','min_frames','max_frames','extended_max_frames','adaptive','auto_extend','chunk_size','batch_size','alpha','relative_halfwidth','start'], 'generator-form':['family','method','N','payload','beta','erasure_probability','design_snr_db','ebch_distance','ebch_polynomial','pac_generator','systematic','bit_reversal','crc_enabled','crc_width','crc_polynomial'], 'resources-form':['mode','workers','core_count','max_active_sequences']};
function accountKey(key){return app.account?.id==='local'?key:'polar-user-'+(app.account?.id||'anonymous')+'-'+key;}
function preferenceKey(id){return accountKey('polar-opt-in:'+id);}
function rememberForm(id){const f=$(id),toggle=$(id+'-remember');if(!toggle?.checked)return;const fields={};for(const k of preferenceForms[id]){const e=f.elements[k]||f.querySelector(`[name="${k}"]`);if(e)fields[k]=e.type==='checkbox'?e.checked:e.value;}try{localStorage.setItem(preferenceKey(id),JSON.stringify(fields));}catch{toast(tr('浏览器无法保存参数记忆'));}}
function restoreForm(id){const f=$(id);try{const text=localStorage.getItem(preferenceKey(id));$(id+'-remember').checked=!!text;if(!text)return;const fields=JSON.parse(text);for(const k of preferenceForms[id]){const e=f.elements[k]||f.querySelector(`[name="${k}"]`);if(e&&Object.hasOwn(fields,k)){if(e.type==='checkbox')e.checked=fields[k];else e.value=fields[k];}}}catch{}}
function installPreferences(){for(const id of Object.keys(preferenceForms)){const f=$(id),panel=document.createElement('div');panel.className='preference-controls';panel.innerHTML=`<label class="check"><input type="checkbox" id="${id}-remember">记住这些参数（仅此浏览器）</label>`;(f.querySelector('.dialog-body')||f).append(panel);$(id+'-remember').onchange=()=>{if($(id+'-remember').checked)rememberForm(id);else try{localStorage.removeItem(preferenceKey(id));toast(tr('已清除参数记忆'));}catch{}};f.addEventListener('change',()=>rememberForm(id));f.addEventListener('input',()=>rememberForm(id));restoreForm(id);}}
const previousContextFields=contextFields;contextFields=function(){previousContextFields();for(const id of ['batch-form','budget-form'])adaptiveFields(id);for(const prefix of ['edit','generator']){const enabled=prefix==='edit'?$('edit-crc').checked:$('generator-form').elements.crc_enabled.checked;const panel=$(prefix+'-crc-advice')?.closest('.crc-advice');if(panel)panel.hidden=!enabled;}};
function adaptiveFields(id){const f=$(id),adaptive=f.elements.adaptive.checked;f.elements.max_frames.closest('label').childNodes[0].textContent=adaptive?tr('首轮每点帧数上限'):tr('固定累计帧数上限');field(f.elements.min_frames,adaptive);field(f.elements.auto_extend,adaptive);field(f.elements.extended_max_frames,adaptive&&f.elements.auto_extend.checked);if(f.elements.relative_halfwidth)field(f.elements.relative_halfwidth,adaptive);}
const previousBudgetFields=budgetFields;budgetFields=function(){previousBudgetFields();adaptiveFields('budget-form');};
const previousPrepareBatch=prepareBatch;prepareBatch=function(identity,clone){clearTaskCustomization();previousPrepareBatch(identity,clone);if(!clone)restoreForm('batch-form');else $('batch-form').elements.adaptive.checked=clone.config.adaptive!==false;contextFields();batchCount();};
const previousOpenBudget=openBudget;openBudget=function(ids){previousOpenBudget(ids);$('budget-form').elements.adaptive.checked=app.budgetTasks[0]?.config.adaptive!==false;budgetFields();};
$('budget-form').onsubmit=async event=>{event.preventDefault();const f=event.target,b=f.querySelector('[type=submit]');if(b.disabled)return;b.disabled=true;try{const adaptive=f.elements.adaptive.checked,budget={adaptive,min_frames:adaptive?f.elements.min_frames.value:1,max_frames:f.elements.max_frames.value,extended_max_frames:adaptive&&f.elements.auto_extend.checked?f.elements.extended_max_frames.value:f.elements.max_frames.value,auto_extend:adaptive&&f.elements.auto_extend.checked};await api('/api/sequences/'+app.selected+'/budget',{task_ids:app.budgetTasks.map(t=>t.id),expected_revisions:Object.fromEntries(app.budgetTasks.map(t=>[t.id,t.budget_revision])),budget});$('budget-dialog').close();await refresh();toast(tr('帧数与模式已更新'));}catch(e){$('budget-error').textContent=e.message;}finally{b.disabled=false;}};
for(const id of ['batch-form','budget-form'])$(id).elements.adaptive.onchange=()=>contextFields();

function baseBatchRequest(){const f=$('batch-form'),cfg={};for(const k of ['seed','decoder','min_frames','max_frames','extended_max_frames','chunk_size','batch_size','alpha','relative_halfwidth'])cfg[k]=f.elements[k].value;cfg.adaptive=f.elements.adaptive.checked;cfg.auto_extend=f.elements.auto_extend.checked;if(f.elements.snr_mode.value==='points'){if(f.elements.snrs.value.split(',').some(v=>!v.trim()))throw Error(tr('指定 SNR 点不能有空项'));cfg.snrs=f.elements.snrs.value.split(',').map(Number);}else for(const k of ['snr_start','snr_stop','snr_step'])cfg[k]=f.elements[k].value;return {code_ids:[...app.batchCodes],list_sizes:f.elements.list_sizes.value.split(',').map(v=>v.trim()),config:cfg,priority:Number(f.elements.priority.value),scheduled:f.elements.scheduled.value?new Date(f.elements.scheduled.value).getTime()/1000:0,start:f.elements.start.checked};}
function batchRequest(){const body=baseBatchRequest();if(app.customPlan){if(JSON.stringify(body)!==app.customSignature){clearTaskCustomization();throw Error(tr('创建参数或选码已变化，请重新设置单点模式，或直接采用统一参数。'));}body.overrides={};for(const p of app.customPlan.tasks)body.overrides[p.index]={adaptive:$('batch-custom-rows').querySelector(`[data-batch-adaptive="${p.index}"]`).checked,max_frames:$('batch-custom-rows').querySelector(`[data-batch-cap="${p.index}"]`).value};}return body;}
function groupBatchPlan(plan){const groups=new Map();for(const p of plan.tasks){const key=p.code.code_hash+':'+p.config.list_size;if(!groups.has(key))groups.set(key,{code:p.code,L:p.config.list_size,tasks:[],rules:new Map()});const g=groups.get(key);g.tasks.push(p);const c=p.config,ruleKey=JSON.stringify([c.adaptive,c.min_frames,c.max_frames,c.auto_extend,c.extended_max_frames]);if(!g.rules.has(ruleKey))g.rules.set(ruleKey,{config:c,snrs:[]});g.rules.get(ruleKey).snrs.push(c.snrs[0]);}return [...groups.values()];}
function stoppingRule(c){return c.adaptive?tr('自适应 · 至少 ')+fmt(c.min_frames)+tr(' 帧 / 首轮上限 ')+fmt(c.max_frames)+(c.auto_extend?tr(' / 未收敛扩展至 ')+fmt(c.extended_max_frames):tr(' / 无自动扩展')):tr('固定 ')+fmt(c.max_frames)+tr(' 帧');}
function reviewRows(plan){app.reviewPlan=plan;$('review-create').disabled=false;$('review-error').textContent='';const c=plan.tasks[0].config,groups=groupBatchPlan(plan);$('review-summary').innerHTML=`<strong>${esc(plan.sequence_name)}</strong><span class="muted"> · ${groups.length}${bi(" 个码/L/信道分组"," groups")} · ${plan.tasks.length}${bi(" 个任务"," tasks")}</span><dl class="review-meta"><dt>${bi("采样","Sampling")}</dt><dd>seed ${esc(c.seed)} · ${esc(decoderSummary(c))} · chunk ${fmt(c.chunk_size)} / batch ${fmt(c.batch_size)}</dd><dt>${bi("精度","Precision")}</dt><dd>${bi("置信水平 ","Confidence ")}${((1-c.alpha)*100).toFixed(2)}% · ${bi("目标相对半宽 ","Target relative half-width ")}${(c.relative_halfwidth*100).toFixed(2)}%</dd><dt>${bi("调度","Scheduling")}</dt><dd>${bi("优先级 ","Priority ")}${plan.priority} · ${plan.scheduled?esc(new Date(plan.scheduled*1000).toLocaleString(uiLocale)):tr('立即可调度')} · ${plan.start?tr('创建后进入队列'):tr('创建后暂停')}</dd></dl>`;$('review-table').innerHTML='<table><thead><tr><th>'+bi('码 / 列表大小','Code / list size')+'</th><th>Eb/N₀ (dB)</th><th>'+bi('帧数规则','Frame budget')+'</th></tr></thead><tbody>'+groups.map(g=>`<tr><td>${esc(g.code.name)} · L=${g.L}<small>${esc(g.channel_label)}</small><small>N=${g.code.N} · payload=${g.code.payload} · ${g.code.crc?'CRC '+g.code.crc.width:tr('无 CRC')}</small><small title="${esc(g.code.code_hash)}">${g.code.code_hash.slice(0,12)} · ${g.tasks.length}${bi(" 个任务"," tasks")}</small></td><td>${g.tasks.map(p=>p.config.snrs[0]).join(', ')}</td><td>${[...g.rules.values()].map(r=>`<div>${esc(stoppingRule(r.config))}${g.rules.size>1?'<small>'+bi("适用于 ","For ")+''+r.snrs.join(', ')+' dB</small>':''}</div>`).join('')}</td></tr>`).join('')+'</tbody></table>';}
function clearTaskCustomization(){app.customPlan=null;app.customSignature=null;if($('batch-custom-rows'))$('batch-custom-rows').innerHTML='';}
function installTaskCustomization(){const section=document.createElement('details');section.id='batch-custom';section.innerHTML='<summary>单点模式与帧数（可选）</summary><p class="muted small">默认使用上面的统一设置。需要为不同任务设置模式或上限时，先生成任务列表；其他参数变更后需重新生成。</p><div class="actions"><button id="batch-customize" type="button">生成单点设置</button><button id="batch-custom-clear" type="button">恢复统一设置</button></div><div id="batch-custom-rows"></div>';$('batch-error').before(section);$('batch-custom-clear').onclick=clearTaskCustomization;$('batch-customize').onclick=async()=>{const f=$('batch-form'),b=$('batch-customize');if(b.disabled||!f.reportValidity())return;b.disabled=true;try{const body=baseBatchRequest(),plan=await api('/api/sequences/'+app.batchSequence+'/tasks/preview',body);app.customPlan=plan;app.customSignature=JSON.stringify(body);$('batch-custom-rows').innerHTML=groupBatchPlan(plan).map(g=>`<details class="list-group" open><summary>${esc(g.code.name)} · L=${g.L} · ${esc(g.channel_label)}</summary><div class="table-wrap"><table><thead><tr><th>Eb/N₀（dB）</th><th>${bi("自适应","Adaptive")}</th><th>${bi("首轮 / 固定帧数上限","Initial / fixed frame limit")}</th></tr></thead><tbody>${g.tasks.map(p=>`<tr><td>${p.config.snrs[0]}</td><td><input type="checkbox" data-batch-adaptive="${p.index}" aria-label="${p.config.snrs[0]} dB L=${g.L} ${bi("自适应","Adaptive")}" ${p.config.adaptive?'checked':''}></td><td><input type="number" min="1" max="1000000000000" required value="${p.config.max_frames}" data-batch-cap="${p.index}" aria-label="${p.config.snrs[0]} dB L=${g.L} ${bi("帧数上限","Frame limit")}"></td></tr>`).join('')}</tbody></table></div></details>`).join('');$('batch-error').textContent='';}catch(e){$('batch-error').textContent=e.message;}finally{b.disabled=false;}};}
$('batch-form').onsubmit=async event=>{event.preventDefault();const b=event.target.querySelector('[type=submit]');if(b.disabled)return;b.disabled=true;try{app.reviewRequest=batchRequest();app.reviewSequence=app.batchSequence;reviewRows(await api('/api/sequences/'+app.reviewSequence+'/tasks/preview',app.reviewRequest));$('task-review').showModal();}catch(e){$('batch-error').textContent=e.message;}finally{b.disabled=false;}};
$('review-create').onclick=async()=>{if(app.reviewBusy)return;app.reviewBusy=true;$('review-create').disabled=true;try{const jobs=await api('/api/sequences/'+app.reviewSequence+'/tasks/batch',app.reviewRequest);rememberForm('batch-form');$('task-review').close();$('batch-dialog').close();toast(tr('已创建 ')+jobs.length+tr(' 个经确认的任务'));await refresh();await selectSequence(app.reviewSequence);}catch(e){$('review-error').textContent=e.message;}finally{app.reviewBusy=false;$('review-create').disabled=false;}};

async function crcAdvice(prefix) {
    const width=prefix==='edit'?$('edit-crc-width'):$('generator-form').elements.crc_width;
    const select=$(prefix+'-crc-advice'),button=$(prefix+'-crc-use');
    const token=select.dataset.request=String(Number(select.dataset.request||0)+1);
    button.disabled=true;
    select.replaceChildren();
    $(prefix+'-crc-note').textContent='';
    if(!width.value||!width.validity.valid)return;
    try{
        const r=await api('/api/crc-suggestions?'+new URLSearchParams({width:width.value}));
        if(token!==select.dataset.request)return;
        for(const o of r.options)select.add(new Option(tr(o.name)+' · '+o.polynomial,o.polynomial));
        $(prefix+'-crc-note').textContent=tr(r.note);
        button.disabled=false;
    }catch(e){if(token===select.dataset.request)$(prefix+'-crc-note').textContent=e.message;}
}
function installCRC(){
    for(const prefix of ['edit','generator']){
        const f=prefix==='edit'?$('code-form'):$('generator-form');
        const width=prefix==='edit'?$('edit-crc-width'):f.elements.crc_width;
        const poly=prefix==='edit'?$('edit-crc-poly'):f.elements.crc_polynomial;
        const panel=document.createElement('div');
        panel.className='crc-advice';
        panel.innerHTML='<label>按 CRC 位数推荐<select id="'+prefix+'-crc-advice"></select></label>'+
            '<button type="button" id="'+prefix+'-crc-use" disabled>采用所选多项式</button><p class="muted small" id="'+prefix+'-crc-note"></p>';
        poly.closest('label').after(panel);
        width.addEventListener('input',()=>crcAdvice(prefix));
        (prefix==='edit'?$('edit-crc'):f.elements.crc_enabled).addEventListener('change',e=>{if(e.target.checked)crcAdvice(prefix);});
        $(prefix+'-crc-use').onclick=()=>{
            poly.value=$(prefix+'-crc-advice').value;
            poly.dispatchEvent(new Event('input',{bubbles:true}));
        };
    }
}
const previousSyncPlot=syncPlotControls;syncPlotControls=function(){previousSyncPlot();$('chart-xaxis').value=app.plot.xaxis||'eb';$('chart-controls').elements.ymax.value=app.plot.ymax??1;$('chart-controls').elements.ymin.placeholder=app.plot.yscale==='linear'?'0':tr('自动（正数）');};
$('chart-xaxis').onchange=()=>{app.plot.xaxis=$('chart-xaxis').value;delete app.plot.xmin;delete app.plot.xmax;syncPlotControls();persistPlot();drawChart();};
function installBackups(){const page=document.createElement('section');page.id='backups';page.className='view';page.hidden=true;page.innerHTML='<div class="backup-grid"><div class="panel"><div class="panel-heading"><h2>序列备份</h2><span class="muted small">包含 chunks</span></div><div class="form-pad"><p class="muted small">可在仿真运行时备份。后台作业固定已提交样本和日志边界，关闭网页后继续打包，完成后可在 24 小时内下载。</p><label>搜索序列<input id="backup-search" placeholder="输入序列名称"></label><div id="backup-sequences" class="code-picker"></div><label>备份限速（MiB/s，0 为不限）<input id="backup-rate" type="number" min="0" max="4096" step="1" value="64"></label><button id="backup-download" class="primary">创建后台备份</button><div id="backup-job-list" aria-live="polite"></div></div></div><div class="panel"><div class="panel-heading"><h2>恢复序列</h2><span class="muted small">校验后恢复</span></div><div class="form-pad"><p class="muted small">选择本页面生成的 ZIP。恢复为新序列，保留采样参数、随机流和 chunks；未完成任务恢复为暂停状态。</p><label>序列备份文件<input id="restore-file" type="file" accept=".zip"></label><button id="restore-upload" class="primary">校验并恢复为新序列</button><progress id="restore-progress" max="100" value="0" hidden></progress><p id="restore-status" class="muted small" role="status"></p></div></div><div class="panel"><div class="panel-heading"><h2>码库备份与批量导入</h2></div><div class="form-pad"><p class="muted small">导出全部码，或选择多个 JSON 批量导入。重复构造会明确报告。</p><div class="actions"><a href="/api/backups/codes" class="button" download>备份完整码库 JSON</a></div><label>码文件<input id="library-files" type="file" accept=".json" multiple></label><label class="check"><input id="library-skip" type="checkbox" checked>跳过科学构造相同的码，并报告重复项</label><button id="library-import" class="primary">批量导入码</button><p id="library-status" class="muted small" role="status"></p></div></div><div class="panel"><div class="panel-heading"><h2>便携目录与安全退出</h2></div><div class="form-pad"><p class="muted small">所有数据保存在便携目录的 data 子目录。安全退出完成后，可复制整个 data 文件夹进行完整手动备份。</p><button id="safe-exit" class="danger-outline">安全退出仿真服务</button><p id="safe-exit-status" class="muted small" role="status"></p></div></div></div>';document.querySelector('main').append(page);app.backupSelection=new Set();$('backup-search').oninput=renderBackups;$('backup-sequences').onchange=e=>{const id=e.target.dataset.backup;if(id){e.target.checked?app.backupSelection.add(id):app.backupSelection.delete(id);$('backup-sequences').renderedContent=null;}};$('backup-download').onclick=submitBackupJob;$('restore-upload').onclick=restoreUpload;$('library-import').onclick=importLibrary;$('safe-exit').onclick=async()=>{if(!confirm(bi('安全退出将停止所有用户的仿真服务。确认继续？','Shut down the simulation service for all users?')))return;const b=$('safe-exit');b.disabled=true;$('safe-exit-status').textContent=tr('正在停止新分配，等待在途批次与磁盘提交…');try{await api('/api/system/shutdown',{});app.safeExit=true;$('connection').textContent=tr('服务已安全退出');$('connection-dot').classList.add('off');$('runtime-strip').textContent=tr('在途批次已提交，服务已安全退出。');$('safe-exit-status').textContent=tr('在途批次已提交，可安全备份 data。请使用 SafeStart.cmd 安全启动。');}catch(e){$('safe-exit-status').textContent=e.message;b.disabled=false;}};}
function renderBackups(){if(!$('backup-sequences')||app.view!=='backups')return;const q=$('backup-search').value.trim().toLowerCase();htmlIfChanged($('backup-sequences'),app.sequences.filter(s=>matchesSequence(s,q)).map(s=>`<label class="code-option"><input type="checkbox" data-backup="${s.id}" ${app.backupSelection.has(s.id)?'checked':''}><span>${esc(s.name)}<small>${esc(tr(names[s.status]))} · ${s.tasks_count}${bi(" 个任务"," tasks")} · ${fmt(s.total_frames)}${tr(" 帧")}</small></span></label>`).join('')||'<p>'+bi('没有符合条件的序列','No matching sequences.')+'</p>');}
const previousRenderOverview=renderOverview;renderOverview=function(){previousRenderOverview();renderBackups();};
const previousView=view;view=function(name,navigate=true){previousView(name,navigate);if(name==='backups')renderBackups();if(name==='editor'&&$('edit-crc').checked)crcAdvice('edit');if(name==='generator'){showGenerator();if($('generator-form').elements.crc_enabled.checked)crcAdvice('generator');}};
function restoreUpload(){const file=$('restore-file').files[0];if(!file){toast(tr('请选择序列备份 ZIP'));return;}const b=$('restore-upload');if(b.disabled)return;b.disabled=true;$('restore-progress').hidden=false;$('restore-status').textContent=tr('上传中…');const xhr=new XMLHttpRequest();xhr.open('POST','/api/backups/restore?preview=true');xhr.setRequestHeader('X-CSRF-Token',app.csrf);xhr.setRequestHeader('Content-Type','application/zip');xhr.upload.onprogress=e=>{if(e.lengthComputable)$('restore-progress').value=e.loaded/e.total*100;};xhr.upload.onload=()=>{$('restore-status').textContent=tr('上传完成，正在校验哈希、chunks 和恢复文件…');};xhr.onload=async()=>{try{const plan=JSON.parse(xhr.responseText);if(xhr.status>=400)throw Error(plan.error||plan.detail||tr('恢复失败'));
const cancel=!(await reviewRestore(plan));
$('restore-status').textContent=cancel?bi('已取消恢复。','Restore cancelled.'):bi('正在完整校验和恢复…','Verifying and restoring…');
const r=await api('/api/backups/restore/confirm',{token:plan.token,sha256:plan.sha256,cancel});
if(cancel)return;
$('restore-status').textContent=tr('已恢复 ')+r.restored.length+tr(' 个序列；未完成任务为暂停状态。');app.epoch++;await reloadCodes();await refresh();renderBackups();}catch(e){$('restore-status').textContent=e.message;}finally{b.disabled=false;$('restore-progress').hidden=true;}};xhr.onerror=()=>{b.disabled=false;$('restore-status').textContent=tr('上传连接中断，请重新选择备份恢复');};xhr.send(file);}
async function importLibrary(){const b=$('library-import');if(b.disabled)return;b.disabled=true;try{const codes=[];for(const f of $('library-files').files){const raw=JSON.parse((await f.text()).replace(/^\uFEFF/,''));codes.push(...(Array.isArray(raw)?raw:Array.isArray(raw.codes)?raw.codes:[raw]));}if(!codes.length)throw Error(tr('请选择一个或多个码 JSON'));const r=await api('/api/backups/import-codes',{json:codes,skip_duplicates:$('library-skip').checked});$('library-status').textContent=tr('导入 ')+r.imported.length+tr(' 个，跳过 ')+r.skipped.length+tr(' 个重复码。')+r.skipped.map(c=>c.name+' ['+c.code_hash.slice(0,12)+']').join('；');await reloadCodes();}catch(e){$('library-status').textContent=e.message;}finally{b.disabled=false;}}
const previousRenderResources=renderResources;renderResources=function(){previousRenderResources();restoreForm('resources-form');};
installPreferences();installCRC();installBackups();installTaskCustomization();contextFields();syncPlotControls();


let backupPollTimer;
let backupRequestPending = false;
const backupLabels = {queued:'已排队', capturing:'固定提交边界', writing:'正在打包', cancelling:'正在取消',
    ready:tr('可下载'),failed:tr('失败'),cancelled:tr('已取消'),downloaded:tr('已下载')};

async function submitBackupJob() {
    const button = $('backup-download');
    if (button.disabled) return;
    button.disabled = true;
    try {
        await api('/api/backups/jobs', {sequence_ids:[...app.backupSelection],rate_mib_s:Number($('backup-rate').value)});
        await refreshBackupJobs();
    } catch (error) {
        toast(error.message);
    } finally {
        button.disabled = false;
    }
}

async function refreshBackupJobs() {
    clearTimeout(backupPollTimer);
    if (app.view !== 'backups' || !app.csrf || backupRequestPending) return;
    backupRequestPending = true;
    try {
        const rows = await api('/api/backups/jobs');
        const host = $('backup-job-list');
        host.replaceChildren();
        for (const row of rows) {
            const div = document.createElement('div');
            div.className = 'form-pad';
            const title = document.createElement('strong');
            const names = row.names || row.sequence_ids.map(id => app.sequences.find(s => s.id === id)?.name || id);
            title.textContent = names.join('、') + ' · ' + (tr(backupLabels[row.status]) || row.status);
            const meta = document.createElement('p');
            meta.className = 'muted small';
            meta.textContent = new Date(row.created * 1000).toLocaleString() +
                (row.frames != null ? tr(' · 快照 ') + fmt(row.frames) + tr(' 帧') : '') +
                (row.bytes || row.archive_bytes ? ' · ' + ((row.archive_bytes || row.bytes)/1048576).toFixed(1)+' MiB' : '') +
                (row.error ? ' · ' + row.error : '');
            div.append(title,meta);
            if (row.sha256) {
                const hash=document.createElement('code');
                hash.textContent='SHA-256 · '+row.sha256;
                div.append(hash);
            }
            if(row.archive_bytes&&row.bytes)meta.textContent+=' · '+bi('压缩后为 ','Compressed to ')+(100*row.archive_bytes/row.bytes).toFixed(1)+'%';
            if (row.status === 'ready') {
                const link = document.createElement('a');
                link.className = 'button';
                link.textContent = tr('下载 ZIP');
                link.download = '';
                link.href='/api/backups/jobs/'+row.id+'/download';
                div.append(link);
            } else if (['queued','capturing','writing'].includes(row.status)) {
                const cancel = document.createElement('button');
                cancel.textContent = tr('取消备份');
                cancel.onclick = async () => {
                    cancel.disabled = true;
                    try { await api('/api/backups/jobs/'+row.id+'/cancel',{}); await refreshBackupJobs(); }
                    catch(error) { toast(error.message); cancel.disabled=false; }
                };
                div.append(cancel);
            }
            host.append(div);
        }
    } catch (error) {
        $('backup-job-list').textContent = error.message;
    } finally {
        backupRequestPending = false;
        if (app.view === 'backups') backupPollTimer = setTimeout(refreshBackupJobs,2500);
    }
}

const viewBeforeBackupJobs = view;
view = function(name,navigate=true) {
    viewBeforeBackupJobs(name,navigate);
    if (name==='backups') refreshBackupJobs();
    else clearTimeout(backupPollTimer);
};

