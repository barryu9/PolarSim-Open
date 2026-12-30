/* Real-browser checks with local fixtures, native pointer events and independent viewport sizes. */
const {spawn} = require('node:child_process');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const [port, profile, sequence, password, output, tag, docs] = process.argv.slice(2);
const origin = 'http://127.0.0.1:'+port;
const browserPath = [
    path.join(process.env.ProgramFiles, 'Google/Chrome/Application/chrome.exe'),
    path.join(process.env['ProgramFiles(x86)'], 'Microsoft/Edge/Application/msedge.exe')
].find(p=>fs.existsSync(p));
const browser = spawn(browserPath, ['--headless=new','--disable-gpu','--no-first-run',
    '--disable-extensions','--disable-background-networking','--remote-debugging-port=0',
    '--user-data-dir='+profile,'about:blank'],{windowsHide:true,stdio:'ignore'});
const delay = ms=>new Promise(resolve=>setTimeout(resolve,ms));
const pending = new Map();
const errors = [];
const pages = {};
let socket, serial=0;

async function cdp(method, params={}) {
    const id=++serial;
    const promise=new Promise((resolve,reject)=>pending.set(id,{resolve,reject}));
    socket.send(JSON.stringify({id,method,params}));
    return promise;
}
async function evaluate(expression) {
    const r=await cdp('Runtime.evaluate',{expression,awaitPromise:true,returnByValue:true});
    if(r.exceptionDetails) throw Error(r.exceptionDetails.exception?.description||r.exceptionDetails.text);
    return r.result.value;
}
async function wait(expr) {
    let result;
    for(let n=0;n<90;n++) {
        try { result=await evaluate(expr); } catch(e) {
            if(!String(e).includes('context'))throw e;
        }
        if(result)return result;
        await delay(100);
    }
    const state=await evaluate('({url:location.pathname,view:typeof app==="undefined"?null:app.view,'+
        'code:document.querySelector("#code-name")?.value,toast:document.querySelector("#toast")?.textContent,progress:typeof app==="undefined"?null:{error:app.system?.runtime?.error,tasks:app.detail?.tasks.slice(0,4).map(t=>[t.status,t.error,t.total_frames]),last:app.checkedAt},'+
        'dialog:document.querySelector("dialog[open]")?.id,events:window.acceptanceClicks?.slice(-8)})');
    throw Error('Timed out waiting for '+expr+' '+JSON.stringify({state,errors}));
}
const qs=selector=>'document.querySelector('+JSON.stringify(selector)+')';
async function click(selector) {
    const expr=qs(selector);
    await wait(expr);
    await evaluate(expr+'.scrollIntoView({block:"center",inline:"nearest",behavior:"instant"})');
    let coords;
    try {
        coords=await wait('(()=>{const e='+expr+';if(!e||e.disabled)return null;const r=e.getBoundingClientRect();'+
          'if(r.width<1||r.height<1)return null;const x=r.left+r.width/2,y=r.top+r.height/2;'+
          'const top=document.elementFromPoint(x,y);return e.contains(top)?{x,y}:null;})()');
    } catch(err) {
        const diagnostics=await evaluate('(()=>{const e='+expr+',r=e.getBoundingClientRect();return [r.toJSON(),document.elementFromPoint(r.x+r.width/2,r.y+r.height/2)?.outerHTML.slice(0,250)];})()');
        throw Error('Unreachable '+selector+' '+JSON.stringify(diagnostics)+' '+err);
    }
    await cdp('Input.dispatchMouseEvent',{type:'mousePressed',button:'left',clickCount:1,...coords});
    await cdp('Input.dispatchMouseEvent',{type:'mouseReleased',button:'left',clickCount:1,...coords});
}
async function closeDialog(selector) {
    if(!await evaluate(qs(selector)+'?.open'))return;
    await cdp('Input.dispatchKeyEvent',{type:'keyDown',key:'Escape',code:'Escape',windowsVirtualKeyCode:27});
    await cdp('Input.dispatchKeyEvent',{type:'keyUp',key:'Escape',code:'Escape',windowsVirtualKeyCode:27});
    await wait('!'+qs(selector)+'?.open');
}
async function resize(width,height) {
    await cdp('Emulation.setDeviceMetricsOverride',{width,height,deviceScaleFactor:1,mobile:false});
    await delay(150);
}
async function openNav(target) {
    if(await evaluate('innerWidth<=720 && '+qs('#nav-open')+'?.getAttribute("aria-expanded")!=="true"'))
        await click('#nav-open');
    await click('nav [data-view="'+target+'"]');
    await wait('app.view==='+JSON.stringify(target)+'&&!document.getElementById(app.view).hidden');
    assert.equal(await evaluate(qs('nav [data-view="'+target+'"]')+'.getAttribute("aria-current")'),'page');
}
async function measure(name,width) {
    await delay(85);
    const m=await evaluate('(()=>{const d=document.documentElement;return {content:d.scrollWidth,viewport:d.clientWidth,'+
        'outside:[...document.querySelectorAll("main :is(section,form,button,input,select,div,h1,h2)")].filter(e=>{'+
        'const r=e.getBoundingClientRect();return r.width>0&&r.right>d.clientWidth+2&&!e.closest(".table-wrap,dialog");'+
        '}).slice(0,8).map(e=>e.id||e.className||e.tagName)}})()');
    assert(m.content<=m.viewport+2,name+' @'+width+' overflow '+JSON.stringify(m));
    (pages[width]??=[]).push(name);
}
async function capture(name) {
    await evaluate('window.scrollTo({top:0,behavior:"instant"})');
    await delay(100);
    const {data}=await cdp('Page.captureScreenshot',{format:'png',captureBeyondViewport:false});
    fs.writeFileSync(path.join(output,name+'.png'),Buffer.from(data,'base64'));
}
async function textInput(selector, value) {
    await click(selector);
    await evaluate(qs(selector)+'.select()');
    await cdp('Input.insertText',{text:value});
}
async function navigateHomeAndStart() {
    await cdp('Page.navigate',{url:origin+'/sequences/'+sequence});
    await wait("typeof app!=='undefined' && app.initialized && document.getElementById('password')");
    await evaluate('window.acceptanceClicks=[];["pointerdown","pointerup","click"].forEach(type=>document.addEventListener(type,e=>{'+
        'window.acceptanceClicks.push([type,e.target.tagName,e.target.id||e.target.className,e.target.dataset.editCode?.slice(0,8),e.target.textContent?.slice(0,20)]);'+
        'if(window.acceptanceClicks.length>12)window.acceptanceClicks.shift()},true))');
    await choose('#auth-language','en');
    await wait("$('auth-submit').textContent==='Sign in'");
    await inspect('sign in');
    await capture('sign-in');
    await textInput('#password','deliberately-incorrect');
    await click('#auth-submit');
    await wait('$("auth-error").textContent.includes("Incorrect")');
    await choose('#auth-language','zh-CN');
    await wait('$("auth-error").textContent.includes("密码")');
    await choose('#auth-language','en');
    await textInput('#password',password);
    await choose('#auth-language','zh-CN');
    assert(await evaluate("$('password').value.length>0"));
    await click('#auth-submit');
    await wait('app.detail?.id==='+JSON.stringify(sequence)+'&&app.view==="sequence"');
    await measure('direct sequence',1440);
    await click('#detail-resume');
    await wait('app.detail?.tasks.some(t=>["queued","running"].includes(t.status))');
    await openNav('dashboard');
    await wait("Number(document.querySelector('#metric-frames').textContent.replace(/[^0-9]/g,''))>0");
    return Number(await evaluate("document.querySelector('#metric-frames').textContent.replace(/[^0-9]/g,'')"));
}
async function testPages(width, height) {
    await resize(width,height);
    await openNav('dashboard');
    await measure('dashboard',width);
    await click('#new-sequence');
    await wait(qs('#sequence-dialog')+'.open');
    await closeDialog('#sequence-dialog');
    if(width===390) {
        await capture('mobile');
        await click('#nav-open');
        await closeDrawerAndCheck();
    }
    await openNav('sequences');
    await wait(qs('#tasks-table [data-sequence="'+sequence+'"]'));
    await measure('sequences',width);
    await click('#tasks-table [data-sequence="'+sequence+'"]');
    await wait('app.detail?.id==='+JSON.stringify(sequence)+'&&app.view==="sequence"');
    await measure('sequence',width);
    await wait('document.querySelector("#points-table [data-counter]")');
    if(width!==800)await capture('tasks-'+width);
    await click('#charts-tab');
    await click('.sequence-more > summary');
    assert(await evaluate(qs('#detail-export')+'.getBoundingClientRect().width>0'));
    await click('.sequence-more > summary');
    await click('#chart-panel .chart-settings > summary');
    assert(await evaluate(qs('#chart-xaxis')+'.getBoundingClientRect().width>0'));
    await click('#chart-panel .chart-settings > summary');
    await click('#tasks-tab');
    await click('#detail-add');
    await wait(qs('#batch-dialog')+'.open');
    await measure('task dialog',width);
    await closeDialog('#batch-dialog');
    await click('#detail-logs');
    await wait('app.view==="sequence-logs"');
    await measure('sequence logs',width);
    await openNav('codes');
    await wait(qs('#codes-grid [data-edit-code]'));
    await measure('codes',width);
    if(width!==800) await capture('codes-'+width);
    await textInput('#code-search','PAC');
    await wait("document.querySelectorAll('#codes-grid .code-card').length===1");
    await click('#codes-grid [data-edit-code]');
    await wait("app.view==='editor'&&document.getElementById('code-name').value.includes('PAC')");
    await measure('editor',width);
    await openNav('generator');
    await measure('generator',width);
    if(width===1440) await capture('generator');
    await click('#generate-preview');
    await wait('app.generated?.code_hash');
    if(width===1440)await capture('preview');
    await openNav('resources');
    await wait("document.querySelector('#hardware')?.textContent.includes('CPU')");
    await click('#recommend-resources');
    assert((await evaluate(qs('#resources-form [name=workers]')+'.valueAsNumber'))>=1);
    await measure('resources',width);
    await openNav('plots');
    await wait(qs('#plot-sequences [data-plot-sequence]'));
    await click('#plot-sequence-all');
    await click('#plot-sequence-load');
    await wait(qs('#compare-curves [data-compare]'));
    await measure('plots',width);
    await openNav('backups');
    await wait(qs('#backup-sequences [data-backup]'));
    await measure('backups',width);
    await click('#backup-sequences [data-backup]');
    assert.equal(await evaluate(qs('#compact-selected')+'.disabled'),false);
    await click('#backup-sequences [data-backup]');
    await click('#maintenance-tab-library');
    assert(await evaluate(qs('#library-import')+'.getBoundingClientRect().width>0'));
    await click('#maintenance-tab-maintenance');
    assert(await evaluate(qs('#safe-exit')+'.getBoundingClientRect().width>0'));
    await click('#maintenance-tab-sequences');
    await evaluate('history.back()');
    await wait('app.view==="plots" && location.pathname==="/plots"');
}
async function closeDrawerAndCheck() {
    const open=qs('#nav-open');
    await wait(open+'.getAttribute("aria-expanded")==="true"');
    await click('#nav-close');
    await wait(open+'.getAttribute("aria-expanded")==="false"');
}

async function choose(selector,value) {
    const input=qs(selector);
    await wait(input);
    await evaluate(`(()=>{
        const e=${input};e.value=${JSON.stringify(value)};
        if(e.value!==${JSON.stringify(value)})throw Error("No such value for "+e.name);
        e.dispatchEvent(new Event('input',{bubbles:true}));e.dispatchEvent(new Event('change',{bubbles:true}));
    })()`);
}
async function language(lang) {
    await choose('#language-select',lang);
    await wait(`document.documentElement.lang===${JSON.stringify(lang)}`);
}
const chineseText={},layoutIssues=[];
async function inspect(label) {
    const result=await evaluate(`(()=>{
        const dialog=document.querySelector('dialog[open]:last-of-type')||[...document.querySelectorAll('dialog[open]')].at(-1);
        const root=dialog||document.body;
        const visible=e=>e.getClientRects().length&&getComputedStyle(e).visibility!=='hidden';
        const names=[...(app.codes||[]),...(app.sequences||[])].flatMap(c=>[c.name,c.description]).filter(Boolean);
        const leaks=new Set();
        const outside=[];
        const w=document.documentElement.clientWidth;
        if(document.documentElement.scrollWidth>w+1)outside.push('document');
        const walker=document.createTreeWalker(root,NodeFilter.SHOW_TEXT);
        while(walker.nextNode()) {
            const e=walker.currentNode.parentElement,raw=walker.currentNode.data.trim();
            if(!raw||!/[\\u4e00-\\u9fff]/.test(raw)||!visible(e)||
               e.closest('.log-entry p,.log-entry small,.language,.nav[href],#toast,select option,textarea,[hidden]'))continue;
            const visibleText=names.reduce((s,n)=>s.split(n).join(''),raw);
            if(/[\\u4e00-\\u9fff]/.test(visibleText))leaks.add(visibleText.slice(0,85));
        }
        for(const e of root.querySelectorAll('button,summary,select,input,textarea,article,form,section,.panel,.table-wrap,header,.dialog-body,.dialog-footer,.bit-key,td,.actions')) {
            if(!visible(e)||e.closest('[hidden],#workspace-sidebar:not(.is-open)')&&innerWidth<=720)continue;
            const rect=e.getBoundingClientRect(),tag=e.id||e.className||e.tagName;
            if((rect.right>w+2||rect.left< -2)&&!e.closest('.table-wrap'))outside.push(tag+' viewport '+Math.round(rect.right));
            if(!e.matches('textarea,select,input,.code-name,.code-notes summary,.code-notes,td')&&e.clientWidth>0&&e.scrollWidth>e.clientWidth+3)
                outside.push(tag+' '+e.scrollWidth+'/'+e.clientWidth);
            if(e.getAttribute('placeholder')?.match(/[\\u4e00-\\u9fff]/))leaks.add(e.placeholder);
            if(e.tagName==='SELECT'&&!e.closest('.language')&&e.selectedOptions[0]?.textContent.match(/[\\u4e00-\\u9fff]/))
                leaks.add(e.selectedOptions[0].textContent);
        }
        return {leaks:[...leaks],outside:outside.slice(0,8),lang:document.documentElement.lang,width:innerWidth};
    })()`);
    if(result.lang==='en'&&result.leaks.length)chineseText[label]=result.leaks;
    if(result.outside.length)layoutIssues.push([label,result.width,result.outside]);
}
async function testEnglish() {
    await resize(1440,960);
    await language('en');
    await openNav('dashboard');
    await wait('$("page-title").textContent==="Overview"');
    await inspect('overview');
    await capture('en-overview');
    await click('#new-sequence');
    await inspect('create');
    await closeDialog('#sequence-dialog');
    await openNav('sequences');
    await inspect('sequences');
    await capture('en-sequences');
    await click('#tasks-table [data-sequence="'+sequence+'"]');
    await wait('app.detail?.id==='+JSON.stringify(sequence));
    await inspect('sequence');
    await capture('en-tasks');
    await click('[data-task-options]');
    await inspect('options');
    await capture('task-options');
    await click('#task-actions [data-scl-diagnostics]');
    await wait('$("scl-diagnostics-dialog").open');
    await inspect('diagnostics');
    await closeDialog('#scl-diagnostics-dialog');
    await click('#detail-budget');
    await inspect('budget');
    await closeDialog('#budget-dialog');
    await click('#charts-tab');
    await click('#chart-panel .chart-settings > summary');
    await inspect('charts');
    await click('#chart-panel .chart-settings > summary');
    await click('#detail-add');
    await wait('$("batch-dialog").open');
    await inspect('batch');
    await capture('en-batch');
    await click('#sequence-codes [name=code_ids]');
    await click('#batch-form [type=submit]');
    await wait('$("task-review").open');
    await inspect('review');
    await capture('review');
    await closeDialog('#task-review');
    await closeDialog('#batch-dialog');
    await click('#detail-logs');
    await wait('app.view==="sequence-logs"');
    await inspect('logs');
    await openNav('codes');

    await evaluate('$("code-search").value="";$("code-search").dispatchEvent(new Event("input",{bubbles:true}))');
    await inspect('library');
    await capture('en-codes');
    await click('.code-identifiers>summary');
    await inspect('identifiers');
    await click('#codes-grid [data-edit-code]');
    await inspect('editor');
    await capture('en-editor');
    await openNav('generator');
    await inspect('generator');
    await capture('en-generator');
    await openNav('resources');
    await inspect('resources');
    await openNav('plots');
    await wait('!$("plot-sequence-load").disabled');
    await inspect('plots');
    await openNav('backups');
    await wait('$("backup-sequences").children.length>0');
    await inspect('backups');
    await click('#maintenance-tab-library');
    await inspect('library backup');
    await click('#maintenance-tab-maintenance');
    await inspect('maintenance');
    await capture('en-maintenance');
    await click('#maintenance-tab-sequences');
    await resize(320,720);
    for(const name of ['dashboard','sequences','codes','generator','editor','resources','plots','backups']){
        await openNav(name);
        await inspect('small '+name);
    }
    await openNav('sequences');
    await click('#tasks-table [data-sequence="'+sequence+'"]');
    await wait('app.detail?.tasks.length');
    await inspect('small sequence');
    await click('.sequence-more > summary');
    await inspect('small menu');
    await click('#detail-export');
    await wait('$("export-dialog").open');
    await inspect('small export');
    await closeDialog('#export-dialog');
    await click('#detail-add');
    await wait('$("batch-dialog").open');
    await inspect('small batch');
    await closeDialog('#batch-dialog');
    await click('#charts-tab');
    await inspect('small charts');
    await resize(390,844);
    await click('#tasks-tab');
    await capture('en-mobile-tasks');
    await openNav('codes');
    await capture('en-mobile-codes');
    await language('zh-CN');
}


const validations=[];
const responsiveWidths=[320,390,540,720,721,800,900,961,1024,1191,1280,1440];
async function testWidthTransitions() {
    await resize(1440,900);
    await openNav('codes');
    await wait('app.codes.length===31&&document.querySelectorAll("#codes-grid .code-card").length===24');
    await click('#code-next');
    await wait('app.catalogPage===1&&document.querySelectorAll("#codes-grid .code-card").length===7');
    await choose('#code-method','5g');
    await wait('app.catalogPage===0&&document.querySelectorAll("#codes-grid .code-card").length===1');
    await choose('#code-method','');
    await choose('#code-search','LongName_');
    validations.push('31-code catalog pagination and construction filter');
    await wait('document.querySelectorAll("#codes-grid .code-card").length===1');
    await click('#codes-grid .code-notes summary');
    await click('#codes-grid .code-identifiers summary');
    for(const w of responsiveWidths) {
        await resize(w,840);
        if(await evaluate('getComputedStyle($("filter-toggle")).display!=="none"&&!$("code-filters").classList.contains("show-filters")'))
            await click('#filter-toggle');
        await inspect('long code '+w);
        if(w===320) {
            assert(await evaluate('$("runtime-label").scrollWidth<=$("runtime-label").clientWidth+1'));
            await capture('long-code');
        }
    }
    await choose('#code-search','');
    await openNav('sequences');
    for(const w of [540,720,721,900,961,1024,1191,1280]) {
        await resize(w,840);
        await inspect('sequences '+w);
    }
    await click('#tasks-table [data-sequence="'+sequence+'"]');
    await wait('app.detail?.tasks.length===3');
    await click('#tasks-tab');
    for(const w of [540,720,721,900,961,1024,1191,1280]) {
        await resize(w,840);
        await inspect('tasks '+w);
    }
    await click('#charts-tab');
    for(const w of [721,1024,1100,1191,1280]) {
        await resize(w,840);
        await inspect('charts '+w);
    }
    await click('#tasks-tab');
    await resize(1440,960);
    validations.push('long labels, identifiers and descriptions at responsive breakpoints');
}
async function verifyHint(selector,expected) {
    const element=qs(selector);
    await evaluate(element+'.scrollIntoView({block:"center",behavior:"instant"})');
    const point=await evaluate('(()=>{const r='+element+'.getBoundingClientRect();return {x:r.left+r.width/2,y:r.top+r.height/2};})()');
    await cdp('Input.dispatchMouseEvent',{type:'mouseMoved',...point});
    await wait('$("ui-tip").hidden===false');
    const tip=await evaluate('$("ui-tip").textContent');
    assert(tip.includes(expected),tip);
    assert(await evaluate('(()=>{const box=$("ui-tip").getBoundingClientRect();return box.left>=0&&box.right<=innerWidth&&box.top>=0&&box.bottom<=innerHeight;})()'));
    await cdp('Input.dispatchKeyEvent',{type:'keyDown',key:'Escape',code:'Escape',windowsVirtualKeyCode:27});
    await cdp('Input.dispatchKeyEvent',{type:'keyUp',key:'Escape',code:'Escape',windowsVirtualKeyCode:27});
    await wait('$("ui-tip").hidden');
}
async function testLiveSelection() {
    await resize(1440,960);
    await openNav('sequences');
    await click('#tasks-table [data-sequence="'+sequence+'"]');
    await wait('app.detail?.tasks.length===3');
    await click('#tasks-tab');
    await click('#points-table [data-select-group]');
    await wait('app.selectedTasks.size===3');
    await textInput('#task-search','not-a-task');
    await wait('monitor.visible.length===0&&app.selectedTasks.size===3');
    await choose('#task-search','');
    await click('#clear-selected-tasks');
    await click('#points-table [data-select-task]');
    await wait('app.selectedTasks.size===1');
    const before=await evaluate('window.startRow=document.querySelector("[data-select-task]:checked");app.detail.total_frames');
    await wait('app.detail.total_frames>'+before);
    assert(await evaluate('window.startRow.isConnected&&window.startRow.checked&&app.selectedTasks.size===1'));
    await click('#toggle-groups');
    await wait('!document.querySelector(".code-group").open');
    await language('en');
    await wait('!document.querySelector(".code-group").open&&app.selectedTasks.size===1');
    await click('#toggle-groups');
    await wait('document.querySelector(".code-group").open');
    await click('#clear-selected-tasks');
    await verifyHint('#detail-add','Review');
    await click('[data-task] [data-pause]');
    await wait('app.detail.tasks.some(t=>t.status==="paused")');
    await choose('#task-filter','paused');
    await wait('monitor.visible.length===1');
    await click('[data-task] [data-resume]');
    await wait('monitor.visible.length===0&&!app.detail.tasks.some(t=>t.status==="paused")');
    await choose('#task-filter','');
    await wait('monitor.visible.length===3');
    await click('#detail-pause');
    await wait('app.detail.status==="paused"');
    await click('#detail-resume');
    await wait('app.detail.status==="running"');
    validations.push('live frame update preserves checkbox and row identity','group selection, folding and filters','pause/resume one task and sequence','SVG hint hover and Escape');
}

async function testChartTools() {
    await click('#charts-tab');
    await wait('app.chartPoints?.length>0&&app.berState.chartPoints?.length>0');
    await inspect('FER and BER');
    assert.deepEqual(await evaluate('Array.from(document.querySelectorAll("[id]"),e=>e.id).filter((id,i,ids)=>id&&ids.indexOf(id)!==i)'),[]);
    await capture('charts');
    await click('#ber-chart-panel .chart-settings > summary');
    await choose('#ber-chart-xaxis','es');
    await wait('app.berState.plot.xaxis==="es"&&app.plot.xaxis!=="es"');
    await choose('#ber-chart-xaxis','eb');
    await click('#ber-chart-panel .chart-settings > summary');
    const result=await evaluate(`(()=>{
        const old=rawChartSeries;
        let count=0;
        const first=$("chart-legend").querySelector('input');
        rawChartSeries=()=>{count++;return old();};
        try {drawChart();} finally {rawChartSeries=old;}
        return {calls:count,same:first.isConnected};
    })()`);
    assert.deepEqual(result,{calls:2,same:true});
    for(const prefix of ['','ber-']) {
        const metric=prefix?'ber':'fer';
        await click('#'+prefix+'plot-png');
        const file=path.join(output,'polarsim_'+metric+'.png');
        for(let i=0;i<80&&!fs.existsSync(file);i++)await delay(50);
        const png=fs.readFileSync(file);
        assert.equal(png.subarray(1,4).toString(),'PNG');
        assert(png.length>2000);
        await click('#'+prefix+'chart-enlarge');
        await wait('$("chart-dialog").open');
        await evaluate(qs('#'+prefix+'fer-chart')+'.focus()');
        await cdp('Input.dispatchKeyEvent',{type:'keyDown',key:'ArrowRight',code:'ArrowRight',windowsVirtualKeyCode:39});
        await wait('!'+qs('#'+prefix+'chart-point-info')+'.hidden');
        assert(await evaluate(qs('#chart-dialog')+'.contains('+qs('#'+prefix+'chart-point-info')+')'));
        await click('#'+prefix+'chart-zoom-in');
        await click('#'+prefix+'chart-reset');
        await closeDialog('#chart-dialog');
        await wait('!$("chart-dialog").querySelector("canvas")');
    }
    const png=metric=>fs.readFileSync(path.join(output,'polarsim_'+metric+'.png'));
    assert(!png('fer').equals(png('ber')));
    await click('#chart-host [data-metric-visible=fer]');
    await wait('$("chart-panel").hidden');
    await click('#chart-host [data-metric-visible=ber]');
    await wait('!$("chart-panel").hidden&&$("ber-chart-panel").hidden');
    await click('#chart-host [data-metric-visible=ber]');
    await wait('!$("ber-chart-panel").hidden');
    await click('#tasks-tab');
    validations.push('one data pass per visible chart','separate FER and BER PNG files','enlarged keyboard charts and legend stability');
}
async function testPaging() {
    await openNav('sequences');
    const extreme=await wait('app.sequences.find(s=>s.name.startsWith("Sequence_"))?.id');
    await click('#tasks-table [data-sequence="'+extreme+'"]');
    await wait('app.detail?.id==='+JSON.stringify(extreme));
    await resize(320,720);
    await click('#detail-notes summary');
    await inspect('expanded long description');
    await resize(1440,960);
    await openNav('sequences');
    const large=await wait('app.sequences.find(s=>s.tasks_count===144)?.id');
    await click('#tasks-table [data-sequence="'+large+'"]');
    await wait('app.detail?.tasks.length===144&&monitor.rows.size===60');
    await click('#points-table .list-group [data-select-group]');
    await wait('app.selectedTasks.size===72&&$("selected-count").textContent.includes("12 on other pages")');
    await click('#task-next');
    await wait('monitor.page===1&&document.querySelectorAll("#points-table [data-select-task]:checked").length===12');
    await click('#select-all-tasks');
    await wait('app.selectedTasks.size===144');
    await click('#task-next');
    await wait('monitor.page===2&&monitor.rows.size===24');
    await click('#selected-csv');
    const file=()=>fs.readdirSync(output).find(s=>s.endsWith('.csv'));
    for(let i=0;i<80&&!file();i++)await delay(50);
    assert(file(),'Missing selection CSV');
    const csv=fs.readFileSync(path.join(output,file()),'utf8');
    assert.equal(csv.trim().split(/\r?\n/).length,145);
    assert(csv.includes('9223372036854775807'));
    await click('#clear-selected-tasks');
    await textInput('#task-search','L=8');
    await wait('monitor.page===0&&monitor.visible.length===72&&monitor.rows.size===60');
    await inspect('many tasks');
    await click('#task-next');
    await wait('monitor.rows.size===12');
    await resize(320,720);
    await inspect('small page');
    await click('#task-prev');
    await wait('monitor.rows.size===60');
    await resize(1440,960);
    validations.push('144 real tasks across three pages','cross-page group and filter selection','144 CSV rows and exact 63-bit seed');
}
async function testDesign() {
    await openNav('generator');
    const field=k=>'#generator-form [name='+k+']';
    const form='$("generator-form")';
    const invalid=async key=>{
        const el=qs(field(key));
        await wait(el+'.getAttribute("aria-invalid")==="true"');
        await click('#generate-preview');
        assert(await evaluate('!app.generated&&$("generator-actions").hidden&&$("generator-store").disabled'));
    };
    await choose(field('method'),'5g');
    await choose(field('N'),'2048');
    await invalid('N');
    await choose(field('N'),'64');
    await choose(field('payload'),'57');
    await click(field('crc_enabled'));
    await invalid('payload');
    await choose(field('payload'),'20');
    await choose(field('crc_polynomial'),'0x106');
    await invalid('crc_polynomial');
    await wait('!$("generator-crc-use").disabled');
    await click('#generator-crc-use');
    await wait('!document.querySelector("#generator-form [aria-invalid=true]")');
    await inspect('CRC suggestions');
    await click(field('crc_enabled'));
    await choose(field('family'),'pac');
    await choose(field('pac_generator'),'0,1,0');
    await invalid('pac_generator');
    await choose(field('family'),'polar_subcode');
    await choose(field('expressions'),'u[3] = u[5]');
    await invalid('expressions');
    await choose(field('family'),'ebch');
    await click('#ebch-example-small');
    await choose(field('payload'),'8');
    await invalid('payload');
    await inspect('invalid eBCH');
    await capture('invalid');
    await choose(field('payload'),'6');
    await choose(field('ebch_polynomial'),'0x15');
    await click('#generate-preview');
    await wait('$("generator-error").textContent.includes("primitive")');
    assert.equal(await evaluate('app.generated'),null);
    await language('zh-CN');
    await wait('$("generator-error").textContent.includes("本原")');
    await language('en');
    await wait('$("generator-error").textContent.includes("primitive")');
    await choose(field('ebch_polynomial'),'');
    await click('#generate-preview');
    await wait('app.generated?.metadata?.construction?.distance_certificate?.distance_lower_bound===6');
    assert(await evaluate('constructionInfo(app.generated).bound'));
    await inspect('eBCH');
    await evaluate('document.querySelector("#generator-result .bit-track").focus()');
    await cdp('Input.dispatchKeyEvent',{type:'keyDown',key:'End',code:'End',windowsVirtualKeyCode:35});
    await wait('document.querySelector("#generator-result .bit-track").getAttribute("aria-valuenow")==="15"');
    assert(await evaluate('document.querySelector("#generator-result .bit-readout").textContent.includes("u[15]")'));
    await cdp('Input.dispatchKeyEvent',{type:'keyDown',key:'ArrowLeft',code:'ArrowLeft',windowsVirtualKeyCode:37});
    await wait('document.querySelector("#generator-result .bit-readout").textContent.includes("u[14]")');
    validations.push('bit inspection and keyboard navigation');
    await capture('ebch');
    await choose(field('erasure_probability'),'0');
    await invalid('erasure_probability');
    await choose(field('erasure_probability'),'0.5');
    await evaluate(form+'.requestSubmit();');
    await choose(field('payload'),'5');
    await wait('!$("generator-form").dataset.busy');
    assert(await evaluate('!app.generated&&$("generator-store").disabled&&!$("generator-json").value'));
    await choose(field('family'),'polar');
    await choose(field('method'),'ga');
    await choose(field('design_snr_db'),'41');
    await invalid('design_snr_db');
    await choose(field('design_snr_db'),'2');
    await choose(field('method'),'pw');
    await choose(field('beta'),'0.5');
    await invalid('beta');
    await choose(field('beta'),'1.189207115002721');
    await click('.design-meta summary');
    await textInput(field('name'),'运行概览');
    await click('#generate-preview');
    await wait('app.generated?.name==="运行概览"');
    const count=await evaluate('app.codes.length');
    await click('#generator-store');
    await wait('!app.savingGenerated&&app.codes.length==='+String(count+1));
    assert(await evaluate('$("generator-store").disabled&&app.codes.some(c=>c.name==="运行概览")'));
    await click('#generator-save');
    await wait('app.view==="editor"&&!app.originalCode&&app.unsavedDraft');
    await language('zh-CN');
    assert(await evaluate('$("code-error").textContent.includes("新草稿")'));
    await language('en');
    assert(await evaluate('$("code-error").textContent.includes("new draft")'));
    validations.push('immediate language switch for errors and draft notes');
    assert.equal(await evaluate('$("code-name").value'),'运行概览');
    assert(await evaluate('!app.originalCode&&app.unsavedDraft'));
    await click('#edit-bit-reversal');
    await click('#editor-apply');
    await wait('!app.editorBusy&&!app.editorDirty&&constructionInfo(app.editorCode).modified');
    await click('#code-form [type=submit]');
    await wait('!app.editorBusy&&!!app.originalCode&&!app.unsavedDraft&&app.codes.length==='+String(count+2));
    await choose('#edit-profile','1,1,2,3,4');
    await wait('$("edit-profile").getAttribute("aria-invalid")==="true"');
    await choose('#edit-profile','3 9 10 11 12');
    await choose('#edit-family','pac');
    await choose('#edit-pac','1,1');
    await choose('#edit-family','polar_subcode');
    await wait('!app.pacMode&&$("edit-expressions").value.includes("u[4] = u[3]")');
    await click('#editor-apply');
    await wait('!app.editorBusy&&!app.editorDirty&&app.editorCode.support["4"][0]===3');
    await choose('#code-name','Preserve draft');
    await choose('#code-json','{}');
    await click('#code-form [type=submit]');
    await wait('$("code-error").textContent.includes("Both")');
    assert(await evaluate('$("code-name").value==="Preserve draft"&&$("code-json").value==="{}"'));
    await click('#editor-apply');
    await wait('!app.editorBusy&&!app.editorDirty&&!app.jsonDirty');
    await language('zh-CN');
    await language('en');
    assert(await evaluate('$("code-name").value==="Preserve draft"'));
    validations.push('5G lengths and CRC capacity','PAC taps and causal inputs','PW, GA and BEC ranges','eBCH dimension and server polynomial rejection','invalidated preview','duplicate prevention and separate draft','historical metadata','PAC mode switch','conflicting JSON and field edits');
}
async function testDocumentation(offline) {
    const base=offline ? require('node:url').pathToFileURL(path.join(docs,'help.en.html')).href : origin+'/help?lang=en';
    const named=(name,lang)=>`document.body?.dataset.guide===${JSON.stringify(name)}&&document.documentElement.lang===${JSON.stringify(lang)}&&document.querySelector(".doc-tools")?.hidden===false`;
    const key=async(key,code,keyCode)=>{
        for(const type of ['keyDown','keyUp'])await cdp('Input.dispatchKeyEvent',{type,key,code,windowsVirtualKeyCode:keyCode});
    };
    const mode=offline?'Offline':'Online';
    await cdp('Page.navigate',{url:base});
    await wait(named('help','en'));
    await resize(1440,960);
    await measure(mode+' guide EN',1440);
    if(!offline)await capture('guide-en');
    await resize(320,720);
    await measure(mode+' guide EN',320);
    await key('/','Slash',191);
    await wait("document.activeElement.id==='guide-find'");
    await cdp('Input.insertText',{text:'llr-input'});
    const result=offline?'#guide-matches a[href*="waveforms.en.html#"]':'#guide-matches a[href*="signals/contract?lang=en#"]';
    await wait(qs(result));
    await measure(mode+' guide search',320);
    await key('ArrowDown','ArrowDown',40);
    await wait('document.activeElement.matches("#guide-matches a")');
    await key('ArrowUp','ArrowUp',38);
    await wait('document.activeElement.id==="guide-find"');
    await click(result);
    await wait(named('waveforms','en')+'&&document.querySelector(":is(h2,h3):target")');
    await measure(mode+' waveform reference EN',320);
    assert(await evaluate('document.querySelectorAll("pre").length===document.querySelectorAll(".doc-copy").length&&!!document.querySelector("pre")'));
    await click('.doc-lang');
    await wait(named('waveforms','zh-CN'));
    await measure(mode+' waveform reference ZH',320);
    if(!offline)await capture('guide-mobile');
    await textInput('#guide-find','OFDM');
    await wait('document.querySelector("#guide-matches a")');
    await key('Escape','Escape',27);
    await wait('!document.getElementById("guide-find").value&&document.getElementById("guide-matches").hidden');
    await resize(1440,960);
    await textInput('#guide-find','OFDM');
    await wait('document.querySelector("#guide-matches a")');
    const target=await evaluate('document.querySelector("#guide-matches a").href');
    await key('Enter','Enter',13);
    await wait('location.href==='+JSON.stringify(target)+'&&document.querySelector(":is(h2,h3):target")');
    await wait('document.readyState==="complete"');
    assert(await evaluate('document.querySelector(":is(h2,h3):target").getBoundingClientRect().top>=document.querySelector(".doc-tools").getBoundingClientRect().bottom-3'));
    validations.push(mode+' bilingual guide search, keyboard and section links');
    if(!offline){
        await cdp('Page.navigate',{url:origin+'/generator'});
        await wait("typeof app!=='undefined'&&app.csrf&&app.view==='generator'&&document.documentElement.lang==='en'");
    }
}

async function testReload() {
    await openNav('generator');
    await cdp('Page.reload',{ignoreCache:true});
    await delay(240);
    await wait("typeof app!=='undefined'&&app.csrf&&app.view==='generator'&&document.documentElement.lang==='en'");
    await inspect('saved language');
    for(const id of ['guide-link','api-docs-link']) {
        const html=await evaluate('fetch($("'+id+'").href).then(r=>r.text())');
        assert(html.includes('<html lang="en">'));
    }
    validations.push('English documentation');
    if(tag&&tag!=='v180')await testDocumentation(false);
    await openNav('dashboard');
    await wait('app.system&&app.view==="dashboard"');
    await inspect('saved overview');
    await language('zh-CN');
    await wait('$("page-title").textContent==="运行概览"');
    const beforeLogout=await evaluate('performance.timeOrigin');
    await click('#logout');
    await wait(`performance.timeOrigin!==${beforeLogout}&&document.readyState==='complete'&&typeof app!=='undefined'&&typeof $==='function'&&!$("auth-screen").hidden&&!app.csrf`);
    assert(await evaluate('$("setup-token-label").hidden&&!$("setup-token").value&&!$("password").value'));
    validations.push('saved language','sign out');
}

async function main() {
    const active=path.join(profile,'DevToolsActivePort');
    for(let i=0;i<150&&!fs.existsSync(active);i++)await delay(80);
    const debugPort=fs.readFileSync(active,'utf8').split(/\r?\n/)[0];
    const tabs=await(await fetch('http://127.0.0.1:'+debugPort+'/json/list')).json();
    socket=new WebSocket(tabs.find(p=>p.type==='page').webSocketDebuggerUrl);
    await new Promise((resolve,reject)=>{socket.onopen=resolve;socket.onerror=reject;});
    socket.onmessage=event=>{
        const msg=JSON.parse(event.data);
        if(msg.method==='Runtime.exceptionThrown')errors.push(msg.params.exceptionDetails.exception?.description||msg.params.exceptionDetails.text);
        if(msg.method==='Network.responseReceived' && msg.params.response.status>=400 &&
            ['Document','Script','Stylesheet'].includes(msg.params.type))
            errors.push('HTTP '+msg.params.response.status+' '+msg.params.response.url);
        if(!msg.id)return;
        const reply=pending.get(msg.id);if(!reply)return;pending.delete(msg.id);
        if(msg.error)reply.reject(Error(msg.error.message));else reply.resolve(msg.result);
    };
    await cdp('Browser.setDownloadBehavior',{behavior:'allow',downloadPath:path.resolve(output)});
    await cdp('Runtime.enable');await cdp('Page.enable');await cdp('Network.enable');
    await resize(1440,960);
    const initial=await navigateHomeAndStart();
    await wait("Number(document.querySelector('#metric-frames').textContent.replace(/[^0-9]/g,''))>"+initial);
    // Wait for multiple real scheduler snapshots rather than adding chart fixture values.
    await wait("document.querySelector('#overview-trace-line')?.getAttribute('d')?.includes('L')");
    await wait("Number(document.querySelector('#overview-rate').textContent.replace(/,/g,''))>0");
    await delay(1500);
    await capture('overview');
    await click('[data-rate-window="5"]');
    assert(await evaluate(qs('[data-rate-window="5"]')+'.getAttribute("aria-pressed")==="true"'));
    await click('[data-rate-window="1"]');
    const latest=Number(await evaluate("document.querySelector('#metric-frames').textContent.replace(/[^0-9]/g,'')"));
    for(const [width,height] of [[1440,960],[800,900],[390,844]])await testPages(width,height);
    await testEnglish();
    await testLiveSelection();
    await testChartTools();
    await testPaging();
    await testWidthTransitions();
    await testDesign();
    if(tag&&tag!=='v180')
        await require('./verify_workspace.cjs')({cdp,password,click,closeDialog,inspect,openNav,resize,measure,language,capture,choose,wait,textInput,evaluate,validations,qs,delay});
    await testReload();
    if(docs&&tag!=='v180')await testDocumentation(true);
    assert.deepEqual(errors,[]);
    assert.deepEqual(chineseText,{});
    assert.deepEqual(layoutIssues,[]);
    console.log(JSON.stringify({chineseText,layoutIssues,validations,responsiveWidths,viewports:pages,live_frames:[initial,latest],direct_link:true,history_back:true,
        mobile_drawer:true,task_dialog:true,edited_code_from_search:true,resources_recommended:true,
        comparative_curves_loaded:true,backup_selection:true,errors}));
}
main().catch(e=>{console.error(e);process.exitCode=1;}).finally(async()=>{
    if(socket?.readyState===1){socket.send(JSON.stringify({id:++serial,method:'Browser.close'}));socket.close();}
    for(let i=0;i<40&&browser.exitCode===null;i++)await delay(100);
    if(browser.exitCode===null)browser.kill();
});
