'use strict';
// Progress comes from the existing system poll; this panel never scans files.
function verificationText(v){
 const labels={idle:tr('尚未执行校验'),running:v.mode==='full'?tr('正在完整校验'):tr('后台增量核验'),completed:tr('校验完成'),failed:tr('校验发现问题'),cancelled:tr('校验已安全取消')};
 return (labels[v.status]||v.status)+(v.started_at?` · ${v.tasks_done} / ${v.tasks_total}${bi(" 个任务"," tasks")} · ${fmt(v.chunks_done)}${bi(" 个批次"," chunks")} · ${duration(v.elapsed_seconds)}`:'');
}
function renderVerification(){
 const v=app.system?.runtime?.verification;if(!v)return;
 const busy=v.status==='running'||app.verificationRequest;
 const active=(app.sequences||[]).some(s=>s.tasks?.some(t=>['queued','running','pausing'].includes(t.status))||['queued','running','pausing'].includes(s.status));
 $('verify-full').disabled=Boolean(busy||active||app.system.runtime.pending);
 $('verify-status').textContent=verificationText(v);
 $('verify-counters').textContent=v.started_at?bi(`复用缓存 ${fmt(v.reused)} 个 · 读取提交记录 ${fmt(v.metadata_read)} 个 · 完整核验归档 ${fmt(v.archives_checked)} 个`,`${fmt(v.reused)} cached · ${fmt(v.metadata_read)} commit records read · ${fmt(v.archives_checked)} archives checked`):tr('启动时先检查配置；待续跑任务在后台恢复统计。');
 $('verify-current').textContent=v.current_name?tr('当前任务：')+v.current_name:active?tr('完整校验前请暂停所有序列，并等待在途批次结束。'):tr('完整校验结束后任务保持暂停，可按需手动续跑。');
 const progress=$('verify-progress');progress.hidden=v.status!=='running';progress.max=Math.max(1,v.chunks_total);progress.value=v.chunks_done;
 $('verify-errors').textContent=(v.errors||[]).slice(0,5).map(e=>e.task_id+'：'+e.error).join('\n');
}
const verificationPanel=document.createElement('div');verificationPanel.className='panel';
verificationPanel.innerHTML='<div class="panel-heading"><h2>数据校验</h2><span class="pill info">v1.2.1 · 增量启动</span></div><div class="form-pad"><p class="muted small">默认跳过已完成任务的历史归档。待续跑任务核对提交记录，复用文件大小与修改时间未变的缓存，并完整检查变化的归档及最后两个批次。首次升级需读取待续跑任务的全部提交记录。</p><p class="muted small">需要逐字节检查历史数据时可执行完整校验：每个已提交归档均校验 SHA-256 和逐帧计数。校验只更新派生统计与缓存，保留原始 chunks。</p><button id="verify-full" class="primary">完整校验所有保留 chunks</button><p id="verify-current" class="muted small"></p><progress id="verify-progress" hidden></progress><p id="verify-status" role="status"></p><p id="verify-counters" class="muted small"></p><pre id="verify-errors" class="error"></pre></div>';
$('backups').append(verificationPanel);
$('verify-full').onclick=async()=>{if(app.verificationRequest)return;app.verificationRequest=true;renderVerification();try{await api('/api/verification/start',{mode:'full'});await poll();}catch(error){toast(error.message);}finally{app.verificationRequest=false;renderVerification();}};
const priorVerificationRuntime=renderRuntime;
renderRuntime=function(){priorVerificationRuntime();const v=app.system?.runtime?.verification;if(v?.status==='running'){if(app.system.runtime.activity==='verifying')$('runtime-strip').querySelector('strong').textContent=v.mode==='full'?tr('后台完整核验'):tr('后台增量核验');const info=document.createElement('span');info.textContent=verificationText(v);$('runtime-strip').append(info);}renderVerification();};
