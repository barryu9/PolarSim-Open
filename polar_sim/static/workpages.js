'use strict';

(() => {
    const byId=id=>document.getElementById(id);
    byId('sequence-search').addEventListener('input',renderSequences);
    byId('sequence-filter').addEventListener('change',renderSequences);

    const more=document.querySelector('.sequence-more');
    const moreButton=more.querySelector('summary');
    document.addEventListener('pointerdown',event=>{
        if(more.open&&!more.contains(event.target))more.open=false;
    });
    more.addEventListener('keydown',event=>{
        if(event.key==='Escape'&&more.open){
            event.preventDefault();
            more.open=false;
            moreButton.focus();
        }
    });
    more.addEventListener('focusout',event=>{
        if(event.relatedTarget&&!more.contains(event.relatedTarget))more.open=false;
    });
    more.addEventListener('click',event=>{
        if(!event.target.closest('button'))return;
        more.open=false;
        const modal=document.querySelector('dialog[open]');
        if(modal)modal.addEventListener('close',()=>moreButton.focus({preventScroll:true}),{once:true});
        else if(!byId('sequence').hidden)moreButton.focus({preventScroll:true});
    });

    // Keep each plot's original form and its event handlers inside its own disclosure.
    for(const id of ['chart-panel','ber-chart-panel']){
        const chart=byId(id);
        const settings=document.createElement('details');
        settings.className='chart-settings';
        const summary=document.createElement('summary');
        summary.textContent='坐标设置与代码导出';
        settings.append(summary,chart.querySelector('.chart-controls'),chart.querySelector('.chart-error'),
            chart.querySelector('.chart-code-actions'),chart.querySelector('.chart-hint'));
        chart.querySelector('.panel-heading').after(settings);
    }

    // Organize existing maintenance panels without replacing inputs or pending jobs.
    const backups=byId('backups');
    const backupCard=id=>byId(id).closest('.panel');
    const groups=[
        {name:'序列备份',id:'sequences',cards:['backup-download','restore-upload','compact-history']},
        {name:'码库备份',id:'library',cards:['library-import']},
        {name:'维护与更新',id:'maintenance',cards:['update-file','verify-full','safe-exit']}
    ];
    const bar=document.createElement('div');
    bar.className='maintenance-tabs';
    bar.setAttribute('role','tablist');
    bar.setAttribute('aria-label','备份与维护');
    backups.prepend(bar);
    let current=0;
    function activate(index,focus=false){
        groups.forEach(({tab,region},i)=>{
            const active=i===index;
            tab.setAttribute('aria-selected',String(active));
            tab.tabIndex=active?0:-1;
            region.hidden=!active;
        });
        current=index;
        if(focus)groups[index].tab.focus();
    }
    const oldGrid=backups.querySelector('.backup-grid');
    for(const [i,group] of groups.entries()){
        const tab=document.createElement('button');
        tab.type='button';
        tab.id='maintenance-tab-'+group.id;
        tab.textContent=group.name;
        tab.setAttribute('role','tab');
        const region=document.createElement('div');
        region.id='maintenance-'+group.id;
        region.className='maintenance-section';
        region.setAttribute('role','tabpanel');
        region.setAttribute('aria-labelledby',tab.id);
        tab.setAttribute('aria-controls',region.id);
        Object.assign(group,{tab,region});
        bar.append(tab);
        for(const id of group.cards)region.append(backupCard(id));
        backups.append(region);
        tab.addEventListener('click',()=>activate(i));
    }
    if(!oldGrid.children.length)oldGrid.remove();
    bar.addEventListener('keydown',event=>{
        let next;
        if(event.key==='ArrowRight')next=(current+1)%groups.length;
        if(event.key==='ArrowLeft')next=(current+groups.length-1)%groups.length;
        if(event.key==='Home')next=0;
        if(event.key==='End')next=groups.length-1;
        if(next!==undefined){event.preventDefault();activate(next,true);}
    });
    activate(0);
    // Direct navigation must reveal the job history even after visiting another tab.
    byId('compact-sequence').addEventListener('click',()=>activate(0),{capture:true});
})();
