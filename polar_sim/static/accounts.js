'use strict';

const people={data:null,query:'',filter:'',request:0,page:0};
function groupName(key){
    return ({__proto__:null,admin:bi('管理员','Administrator'),researcher:bi('研究员','Researcher'),
        guest:bi('只读','Viewer'),author:bi('开发者','Developer')})[key]||key;
}
function memberLabel(member){
    return member.email||bi('原管理员 · 待绑定邮箱','Legacy administrator · Add email');
}
function renderAccess(system){
    if(!system.user)return;
    const me=system.user;
    if(app.account&&app.account.id!==me.id){location.replace('/');return;}
    const permissionsChanged=me.can_import!==app.account?.can_import||me.can_run!==app.account?.can_run;
    app.account=me;
    if(permissionsChanged&&library.items.length)renderPrograms();
    document.documentElement.classList.toggle('limited',!me.admin);
    document.documentElement.classList.toggle('no-compute',!me.can_run);
    $('program-import').hidden=!me.can_import;
    const counts=system.activity,label=$('shared-activity');
    label.hidden=!counts;
    if(counts){
        const description=bi('正在运行的用户数与任务数','Users and tasks running on this server');
        label.dataset.tip=description;
        label.setAttribute('aria-label',description);
        const html=`<svg class="ui-icon" aria-hidden="true"><use href="#ui-accounts"/></svg>
            <span>${fmt(counts.users)} ${bi('人',counts.users===1?'user':'users')}</span><span>·</span>
            <span>${fmt(counts.tasks)} ${bi('任务',counts.tasks===1?'task':'tasks')}</span>`;
        htmlIfChanged(label,html);
    }
    $('logout').dataset.tip=memberLabel(me)+' · '+bi('退出登录','Sign out');
    document.querySelectorAll('#resources-form :is(input,select,button)').forEach(el=>{
        if(!me.admin)el.disabled=true;
    });
}

function groupOptions(value='',all=false){
    const groups=Object.keys(people.data.groups);
    return (all?`<option value="">${bi('全部用户组','All groups')}</option>`:'')+
        groups.map(g=>`<option value="${esc(g)}" ${g===value?'selected':''}>${esc(groupName(g))}</option>`).join('');
}

async function loadAccounts(){
    const me=app.account;
    if(!me)return;
    const request=++people.request;
    const data=me.admin?await api('/api/admin/accounts'):null;
    if(app.view!=='accounts'||request!==people.request||!app.csrf)return;
    people.data=data;
    $('accounts').innerHTML=`<div class="panel account-identity">
        <span class="account-avatar" aria-hidden="true">${esc((me.email||'A')[0].toUpperCase())}</span>
        <div class="account-text"><strong>${esc(memberLabel(me))}</strong>
        <small>${esc(groupName(me.group))} · ${bi('权重','Weight')} ${me.weight}
        · ${me.can_import?bi('可导入程序','Can import programs'):bi('共享程序库','Shared program library')}
        ${me.can_run?'':' · '+bi('只读','Read only')}</small></div>
        <button id="edit-profile">${bi('修改邮箱或密码','Edit email or password')}</button></div>
        <div id="access-tokens"></div>`;
    $('edit-profile').onclick=()=>accountEditor(me,true);
    document.dispatchEvent(new CustomEvent('polar-account'));
    if(!me.admin)return;
    $('accounts').insertAdjacentHTML('beforeend',`
    <div class="panel account-settings">
        <label class="check"><input id="registration-open" type="checkbox" ${data.registration?'checked':''}>
        ${bi('开放邮箱注册','Open registration')}</label>
        <label class="check"><input id="activity-visible" type="checkbox" ${data.show_activity?'checked':''}>
        ${bi('所有用户可见全局运行人数与任务数','Show running user and task counts to everyone')}</label>
        <small>${bi('注册账号默认为研究员，邮箱用作登录名，不发送邮件。','New accounts join the researcher group. Email is a login name. No emails are sent.')}</small>
    </div>
    <div class="panel">
        <div class="panel-heading"><h2>${bi('用户','Users')} <span id="account-count" class="pill"></span></h2>
        <button class="primary" id="account-create">${icon('plus')}${bi('添加用户','Add user')}</button></div>
        <div class="account-search"><input id="account-search" type="search" maxlength="128"
            aria-label="${bi('搜索账号','Search accounts')}" placeholder="${bi('搜索邮箱或用户组','Search email or group')}" value="${esc(people.query)}">
            <select id="account-filter" aria-label="${bi('用户组','Group')}">${groupOptions(people.filter,true)}</select></div>
        <div id="account-list"></div>
        <div id="account-pager" class="actions"></div>
    </div>
    <div class="panel"><div class="panel-heading"><h2>${bi('权限组与调度','Groups & scheduling')}</h2>
        <button id="group-create">${bi('新建用户组','New group')}</button></div>
        <div class="form-pad">
        <p class="muted small">${bi('权重在 1 到 16 之间。多人同时运行时，按权重分配工作时间。单个用户的权重优先于组权重。程序库全局共享，导入程序会执行第三方代码，请仅授权可信用户组。','Weights range from 1 to 16. Active users share worker time by weight. A personal weight overrides the group value. All users share the catalog. Importing runs third-party code. Only authorize trusted groups.')}</p></div>
        <div id="group-list">${Object.entries(data.groups).map(([name,g])=>`<div class="account-row"><div class="account-text"><strong>${esc(groupName(name))}</strong>
            <small>${esc(name)} · ${bi('权重','Weight')} ${g.priority}</small></div>
            <span class="permissions">${g.can_run?bi('可计算','Compute'):bi('只读','View')}
            ${g.can_import?' · '+bi('可导入','Import'):''}</span>
            ${name==='admin'?'':`<button data-edit-group="${esc(name)}">${bi('编辑','Edit')}</button>`}</div>`).join('')}</div></div>`);
    $('account-create').onclick=()=>accountEditor(null,false);
    $('group-create').onclick=()=>groupEditor();
    $('group-list').onclick=e=>{
        const name=e.target.closest('[data-edit-group]')?.dataset.editGroup;
        if(name)groupEditor(name);
    };
    $('account-search').oninput=e=>{people.page=0;people.query=e.target.value;renderPeople();};
    $('account-filter').onchange=e=>{people.page=0;people.filter=e.target.value;renderPeople();};
    for(const [id,key] of [['registration-open','registration'],['activity-visible','show_activity']]){
        const field=$(id);
        field.onchange=async()=>{
            field.disabled=true;
            try{
                await api('/api/admin/policy',{[key]:field.checked});
                toast(bi('设置已保存','Settings saved'));await refresh();
            }catch(e){field.checked=!field.checked;toast(e.message);}
            finally{field.disabled=false;}
        };
    }
    renderPeople();
}

function renderPeople(){
    const query=people.query.trim().toLowerCase();
    const rows=people.data.users.filter(u=>(!people.filter||u.group===people.filter)&&
        [u.email,u.group,groupName(u.group)].join(' ').toLowerCase().includes(query));
    const size=25,last=Math.max(0,Math.ceil(rows.length/size)-1);
    people.page=Math.max(0,Math.min(last,people.page));
    $('account-count').textContent=rows.length;
    $('account-list').innerHTML=rows.slice(size*people.page,size*(people.page+1)).map(u=>`
        <div class="account-row">
            <div class="account-text"><strong>${esc(memberLabel(u))}</strong>
            <small>${esc(groupName(u.group))} · ${bi('权重','Weight')} ${u.weight}
            ${u.priority==null?bi('（继承）',' (inherited)'):''}</small></div>
            <span class="pill ${u.disabled?'bad':'info'}">${u.disabled?bi('已停用','Disabled'):u.id===app.account.id?
            bi('本人','You'):bi('已启用','Active')}</span>
            ${u.admin?'':`<button data-edit-member="${esc(u.id)}">${bi('管理','Manage')}</button>`}
        </div>`).join('')||`<p class="form-pad muted">${bi('未找到用户','No accounts match')}</p>`;
    $('account-list').onclick=e=>{
        const id=e.target.closest('[data-edit-member]')?.dataset.editMember;
        if(id)accountEditor(rows.find(u=>u.id===id),false);
    };
    $('account-pager').hidden=!last;
    if(last){
        $('account-pager').innerHTML=`<button ${people.page?'':'disabled'}>${bi('上一页','Previous')}</button>
            <span>${people.page+1} / ${last+1}</span><button ${people.page<last?'':'disabled'}>${bi('下一页','Next')}</button>`;
        $('account-pager').firstElementChild.onclick=()=>{people.page--;renderPeople();};
        $('account-pager').lastElementChild.onclick=()=>{people.page++;renderPeople();};
    }
}

function accessDialog(title,fields,save){
    const d=document.createElement('dialog');
    d.id='account-dialog';
    d.setAttribute('aria-labelledby','account-dialog-title');
    d.innerHTML=`<form><div class="dialog-heading"><h2 id="account-dialog-title">${title}</h2></div>
        <div class="dialog-body">${fields}<div class="error" role="alert"></div></div>
        <div class="dialog-footer"><button type="button" data-close="account-dialog">${bi('取消','Cancel')}</button>
        <button type="submit" class="primary">${bi('保存','Save')}</button></div></form>`;
    document.body.append(d);
    d.onclose=()=>d.remove();
    const f=d.querySelector('form');
    f.onsubmit=async evt=>{
        evt.preventDefault();
        const b=f.querySelector('[type=submit]');
        if(b.disabled)return;
        b.disabled=true;
        try{
            const signin=await save(f.elements);
            d.close();d.remove();
            if(signin){showLogin();location.replace('/');return;}
            await loadAccounts();
        }catch(e){
            d.querySelector('[role=alert]').textContent=e.message;
        }finally{b.disabled=false;}
    };
    d.showModal();
    return f;
}


function accountEditor(member,own){
    const title=own?bi('账号设置','Profile settings'):member?bi('管理用户','Manage user'):bi('添加用户','Add user');
    const fields=`<label>${tr('邮箱')}<input type="email" autocomplete="off" name="email" required maxlength="254" value="${esc(member?.email||'')}"></label>
        ${own?`<label>${bi('当前密码','Current password')}<input name="current_password" type="password" required autocomplete="current-password"></label>`:''}
        <label>${member?bi('新密码（留空不改）','New password (optional)'):bi('初始密码','Initial password')}
            <input type="password" name="password" minlength="10" maxlength="256" autocomplete="new-password" ${member?'':'required'}
                placeholder="${bi('至少 10 个字符','10 characters minimum')}"></label>
        ${own?`<p class="muted small">${bi('保存后需要重新登录。','Sign in again after saving.')}</p>`:`
        <div class="form-grid">
            <label>${bi('用户组','Group')}<select name="group">${groupOptions(member?.group||'researcher')}</select></label>
            <label>${bi('个人权重','Individual weight')}<input name="priority" type="number" min="1" max="16" step="1"
                placeholder="${bi('继承组权重','Inherit')}" value="${member?.priority??''}"></label>
        </div>
        ${member?`<label class="check"><input type="checkbox" name="disabled" ${member.disabled?'checked':''}>
            ${bi('停用账号，并在当前批次结束后暂停任务','Disable account and pause after in-flight batches finish')}</label>`:''}
        <label hidden id="admin-prompt" class="check"><input type="checkbox" name="promote">
            ${bi('授予管理员完整权限后，我将无法再修改此账号。','After granting full administrator access I will no longer be able to edit this account.')}</label>`}`;
    const form=accessDialog(title,fields,async f=>{
        const data={email:f.email.value.trim()};
        if(f.password.value)data.password=f.password.value;
        if(own){
            await api('/api/auth/profile',{...data,current_password:f.current_password.value});
            return true;
        }
        if(f.group.value==='admin'&&!f.promote.checked)throw Error(bi('请确认管理员权限','Confirm administrator access.'));
        data.group=f.group.value;
        data.priority=f.priority.value?Number(f.priority.value):null;
        if(member){
            data.disabled=f.disabled.checked;
            for(const k of ['email','group','priority','disabled'])if(data[k]===member[k])delete data[k];
        }
        if(Object.keys(data).length)await api('/api/admin/accounts'+(member?'/'+member.id:''),data);
    });
    if(!own)form.elements.group.onchange=()=>{
        $('admin-prompt').hidden=form.elements.group.value!=='admin';
        form.elements.promote.checked=false;
    };
}

function groupEditor(name=''){
    const group=people.data.groups[name]||{priority:1,can_run:true,can_import:false};
    const fields=`<label>${bi('用户组标识','Group ID')}<input name="group" required pattern="[a-z][a-z0-9_\\-]{1,30}" maxlength="31"
        placeholder="lab_team" value="${esc(name)}" ${name?'readonly':''}></label>
        <label>${bi('调度权重','Scheduling weight')}<input name="priority" required type="number" min="1" max="16" step="1" value="${group.priority}"></label>
        <label class="check"><input type="checkbox" name="can_run" ${group.can_run?'checked':''}>${bi('运行仿真和修改实验','Run simulations and edit experiments')}</label>
        <label class="check"><input type="checkbox" name="can_import" ${group.can_import?'checked':''}>${bi('允许导入、更新和卸载第三方程序','Allow third-party installation, updates and removal')}</label>
        <p class="muted small">${bi('兼容性测试会运行程序代码。仅向已审阅代码的可信成员授权。权限有变化时需重新登录。','Compatibility checks execute program code. Only authorize trusted reviewers. Permission changes require a fresh sign-in.')}</p>`;
    accessDialog(name?bi('编辑用户组','Edit group'):bi('新建用户组','New group'),fields,async f=>{
        if(!name&&Object.hasOwn(people.data.groups,f.group.value))throw Error(bi('该用户组已存在','Group already exists.'));
        await api('/api/admin/groups/'+f.group.value,{priority:Number(f.priority.value),
            can_run:f.can_run.checked,can_import:f.can_import.checked});
    });
}

document.addEventListener('polar-language',()=>{
    if(app.system&&app.csrf)renderAccess(app.system);
    if(app.view==='accounts'&&app.csrf)loadAccounts().catch(e=>toast(e.message));
});
