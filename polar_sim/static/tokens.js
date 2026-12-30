'use strict';

function scopeLabel(key){
    return ({read:bi('读取与预览','Read and preview'),templates:bi('管理个人模板','Manage personal templates'),
        run:bi('造码和运行任务','Generate codes and run jobs'),programs:bi('管理第三方程序','Manage third-party programs')})[key]||key;
}
async function loadTokens(){
    const host=$('access-tokens');
    if(!host||app.view!=='accounts')return;
    try{
        const data=await api('/api/tokens');
        if(host!==$('access-tokens')||app.view!=='accounts')return;
        host.innerHTML=`<div class="panel token-panel">
            <div class="token-head"><div class="account-text"><strong>API · MCP</strong>
            <small>${bi('使用独立令牌连接 Agent，可随时撤销。','Connect an agent using a separate, revocable token.')}</small></div>
            <a class="token-guide" target="_blank" rel="noopener" href="/api/mcp/guide?lang=${uiLocale}">${bi('接入指南','Setup guide')} ↗</a>
            <button type="button" id="token-create" ${data.items.length>=data.limit?'disabled':''} data-tip="${bi('选择权限和期限，生成仅显示一次的令牌','Choose scopes and lifetime. The secret is shown once.')}">${bi('创建令牌','Create token')}</button></div>
            ${data.items.map(t=>`<div class="account-row"><div class="account-text"><strong>${esc(t.name)}</strong>
            <small>${esc(t.scopes.map(scopeLabel).join(' · '))}</small>
            <small>${bi('到期','Expires')} ${esc(new Date(t.expires*1000).toLocaleString(uiLocale))}</small></div>
            <button type="button" data-revoke-token="${esc(t.id)}">${bi('撤销','Revoke')}</button></div>`).join('')}
            </div>`;
        $('token-create').onclick=()=>newToken(data.available);
        host.querySelectorAll('[data-revoke-token]').forEach(el=>el.onclick=()=>{
            const t=data.items.find(v=>v.id===el.dataset.revokeToken);
            const d=smallForm('token-revoke',bi('撤销令牌','Revoke token'),`<p class="token-name">${esc(t.name)}</p>
                <p>${bi('使用该令牌的客户端将无法再发出请求。已提交的任务继续运行。','Clients with this token will lose access. Submitted jobs will continue running.')}</p>`,bi('撤销','Revoke'));
            savePersonal(d,async()=>{
                await api('/api/tokens/'+t.id+'/revoke',{});
                await loadTokens();
            });
        });
    }catch(error){host.textContent=error.message;}
}
function newToken(available){
    const d=smallForm('token-editor',bi('创建访问令牌','Create access token'),`
        <label>${bi('令牌名称','Name')}<input name="agent_name" maxlength="60" required autocomplete="off" placeholder="${bi('例如 本机科研助手','e.g. Local research agent')}"></label>
        <label>${bi('有效期（天）','Lifetime in days')}<input type="number" name="days" min="1" max="365" required value="30"></label>
        <fieldset><legend>${bi('允许的操作','Allowed actions')}</legend>${available.map(k=>`<label class="check">
            <input type="checkbox" name="scope" value="${k}" ${k==='read'?'checked disabled':''}>${scopeLabel(k)}</label>`).join('')}</fieldset>
        <p id="token-warning" class="small" hidden>${bi('程序库由所有账号共享。仅向可信客户端开放程序管理。开启本机执行后，兼容性测试会以本机账户权限运行第三方代码。','The program library is shared. Grant this permission only to a trusted client. Enabling local execution runs third-party code with the OS account’s permissions.')}</p>
        <label>${bi('当前密码','Current password')}<input type="password" name="password" maxlength="256" required autocomplete="current-password"></label>`,
        bi('生成令牌','Generate token'));
    d.onchange=()=>{d.querySelector('#token-warning').hidden=!d.querySelector('[value=programs]')?.checked;};
    const f=d.querySelector('form').elements;
    d.addEventListener('close',()=>{f.password.value='';});
    savePersonal(d,async form=>{
        const scopes=[...form.querySelectorAll('[name=scope]:checked')].map(el=>el.value);
        const result=await api('/api/tokens',{name:f.agent_name.value,days:+f.days.value,scopes,password:f.password.value});
        f.password.value='';
        if(!app.csrf||!d.open){await loadTokens();return;}
        const secret=smallForm('token-secret',bi('请立即保存令牌','Save the token now'),`
            <p>${bi('只显示一次。将它保存到 MCP 客户端的安全环境变量中，勿粘贴到对话、脚本或仓库中。','Shown once. Store this in your MCP host’s secret environment. Keep it out of chats, scripts and repositories.')}</p>
            <label>POLARSIM_API_TOKEN<textarea id="token-value" readonly rows="3" spellcheck="false" autocomplete="off"></textarea></label>
            <button type="button" id="token-copy">${bi('复制令牌','Copy token')}</button>`,bi('已保存','Done'));
        const area=$('token-value');
        area.value=result.token;
        secret.querySelector('.dialog-footer [data-close]').remove();
        secret.querySelector('form').onsubmit=e=>{e.preventDefault();secret.close();};
        secret.addEventListener('close',()=>{area.value='';});
        $('token-copy').onclick=async e=>{
            const b=e.currentTarget;
            try{
                await navigator.clipboard.writeText(area.value);
                b.textContent=bi('已复制','Copied');
            }catch{
                area.focus();area.select();
                b.textContent=bi('已选中，请手动复制','Selected. Copy manually.');
            }
        };
        await loadTokens();
    });
}
document.addEventListener('polar-account',loadTokens);
