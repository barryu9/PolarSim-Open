'use strict';

(()=>{
    const en=document.documentElement.lang==='en';
    const label=(zh,english)=>en?english:zh;
    const panel=document.querySelector('.doc-tools');
    const q=document.querySelector('#guide-find'),box=document.querySelector('#guide-matches');
    const count=document.querySelector('#guide-count');
    const current=document.body.dataset.guide;
    const offline=location.protocol==='file:';
    const paths={help:'/help',api:'/api/docs',programs:'/api/programs/contract',waveforms:'/api/signals/contract',mcp:'/api/mcp/guide'};
    const fold=s=>s.normalize('NFKC').toLowerCase().replace(/[‐‑–—]/g,'-');
    function path(page,id){
        if(page===current)return '#'+id;
        return (offline?page+(en?'.en':'')+'.html':paths[page]+(en?'?lang=en':''))+'#'+id;
    }

    for(const pre of document.querySelectorAll('pre')){
        const copy=document.createElement('button');
        copy.type='button';
        copy.className='doc-copy';
        const text=pre.textContent;
        const normal=label('复制示例','Copy example');
        copy.textContent=normal;
        pre.before(copy);
        let reset;
        copy.onclick=async()=>{
            try{
                await navigator.clipboard.writeText(text);
                copy.textContent=label('已复制','Copied');
            }catch{
                const range=document.createRange();
                range.selectNodeContents(pre);
                const selection=window.getSelection();
                selection.removeAllRanges();selection.addRange(range);
                copy.textContent=label('已选中 · Ctrl+C','Selected · Ctrl+C');
            }
            clearTimeout(reset);reset=setTimeout(()=>copy.textContent=normal,2200);
        };
    }
    if(!panel||typeof guideSections==='undefined')return;
    panel.hidden=false;
    const index=guideSections.map(([page,group,id,heading,body])=>({
        page,group,id,heading,body,title:fold(heading),content:fold(body),category:fold(group)
    }));
    function close(){
        box.hidden=true;
        count.textContent='';
    }
    function results(){
        const terms=[...new Set(fold(q.value.trim()).split(/\s+/).filter(Boolean))];
        box.replaceChildren();
        close();
        if(!terms.length)return;
        const hits=[];
        for(const item of index){
            let score=item.page===current?1:0,offset=Infinity;
            for(const term of terms){
                const position=item.content.indexOf(term);
                if(item.title.includes(term))score+=10;
                else if(item.category.includes(term))score+=4;
                else if(position>=0)score+=2;
                else {score=-1;break;}
                if(position>=0)offset=Math.min(offset,position);
            }
            if(score>=0)hits.push({...item,score,offset});
        }
        hits.sort((a,b)=>b.score-a.score);
        count.textContent=hits.length?hits.length+label(' 个章节',hits.length===1?' section':' sections'):label('没有匹配的章节，试试 BER 或 OFDM','No matches. Try BER or OFDM.');
        for(const item of hits){
            const link=document.createElement('a');
            link.href=path(item.page,item.id);
            const title=document.createElement('strong');
            title.textContent=item.group+'  /  '+item.heading;
            const sample=document.createElement('small');
            const start=Number.isFinite(item.offset)?Math.max(0,item.offset-33):0;
            sample.textContent=(start?'…':'')+item.body.slice(start,start+146)+(start+146<item.body.length?'…':'');
            link.append(title,sample);
            link.onclick=()=>{
                close();
                if(item.page===current){
                    const section=document.getElementById(item.id);
                    section.tabIndex=-1;
                    section.focus({preventScroll:true});
                }
            };
            box.append(link);
        }
        box.hidden=!hits.length;
        box.scrollTop=0;
    }
    q.addEventListener('input',results);
    q.addEventListener('focus',results);
    document.addEventListener('keydown',e=>{
        if(e.altKey||e.metaKey||e.ctrlKey||e.isComposing)return;
        if(e.key==='/'&&document.activeElement!==q){
            e.preventDefault();q.focus();q.select();return;
        }
        if(e.key==='Escape'&&panel.contains(e.target)){
            e.preventDefault();q.value='';close();q.blur();return;
        }
        if(box.hidden||!panel.contains(e.target))return;
        if(e.key==='Enter'&&e.target===q){
            e.preventDefault();box.firstElementChild?.click();
        }
        if(e.key==='ArrowDown'||e.key==='ArrowUp'){
            e.preventDefault();
            if(e.key==='ArrowDown')(e.target===q?box.firstElementChild:e.target.nextElementSibling)?.focus();
            else (e.target===q?box.lastElementChild:e.target.previousElementSibling||q)?.focus();
        }
    });
    document.addEventListener('pointerdown',e=>{if(!panel.contains(e.target))close();});
    panel.addEventListener('focusout',e=>{if(e.relatedTarget&&!panel.contains(e.relatedTarget))close();});
})();
