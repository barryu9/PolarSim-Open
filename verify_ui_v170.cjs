/* Real-browser checks with local fixtures, native pointer events and independent viewport sizes. */
const {spawn} = require('node:child_process');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const [port, profile, sequence, password, output] = process.argv.slice(2);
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
    for(let n=0;n<150;n++) {
        try { result=await evaluate(expr); } catch(e) {
            if(!String(e).includes('context'))throw e;
        }
        if(result)return result;
        await delay(100);
    }
    const state=await evaluate('({url:location.pathname,view:typeof app==="undefined"?null:app.view,'+
        'code:document.querySelector("#code-name")?.value,toast:document.querySelector("#toast")?.textContent,'+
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
    await cdp('Input.dispatchKeyEvent',{type:'keyDown',key:'Escape',code:'Escape',windowsVirtualKeyCode:27});
    await cdp('Input.dispatchKeyEvent',{type:'keyUp',key:'Escape',code:'Escape',windowsVirtualKeyCode:27});
    await wait('!'+qs(selector)+'.open');
}
async function resize(width,height) {
    await cdp('Emulation.setDeviceMetricsOverride',{width,height,deviceScaleFactor:1,mobile:false});
    await delay(130);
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
    await textInput('#password',password);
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
    await click('.sequence-more > summary');
    assert(await evaluate(qs('#detail-export')+'.getBoundingClientRect().width>0'));
    await click('.sequence-more > summary');
    await click('#chart-panel .chart-settings > summary');
    assert(await evaluate(qs('#chart-xaxis')+'.getBoundingClientRect().width>0'));
    await click('#chart-panel .chart-settings > summary');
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
    if(width===1440) await capture('codes');
    await textInput('#code-search','PAC');
    await wait("document.querySelectorAll('#codes-grid .code-card').length===1");
    await click('#codes-grid [data-edit-code]');
    await wait("app.view==='editor'&&document.getElementById('code-name').value.includes('PAC')");
    await measure('editor',width);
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
    await cdp('Runtime.enable');await cdp('Page.enable');await cdp('Network.enable');
    await resize(1440,960);
    const initial=await navigateHomeAndStart();
    await wait("Number(document.querySelector('#metric-frames').textContent.replace(/[^0-9]/g,''))>"+initial);
    // Wait for multiple real scheduler snapshots rather than adding chart fixture values.
    await wait("document.querySelector('#overview-trace-line')?.getAttribute('d')?.includes('L')");
    await wait("Number(document.querySelector('#overview-rate').textContent.replace(/,/g,''))>0");
    await delay(6500);
    await capture('overview');
    await click('[data-rate-window="5"]');
    assert(await evaluate(qs('[data-rate-window="5"]')+'.getAttribute("aria-pressed")==="true"'));
    await click('[data-rate-window="1"]');
    const latest=Number(await evaluate("document.querySelector('#metric-frames').textContent.replace(/[^0-9]/g,'')"));
    for(const [width,height] of [[1440,960],[800,900],[390,844]])await testPages(width,height);
    assert.deepEqual(errors,[]);
    console.log(JSON.stringify({viewports:pages,live_frames:[initial,latest],direct_link:true,history_back:true,
        mobile_drawer:true,task_dialog:true,edited_code_from_search:true,resources_recommended:true,
        comparative_curves_loaded:true,backup_selection:true,errors}));
}
main().catch(e=>{console.error(e);process.exitCode=1;}).finally(async()=>{
    if(socket?.readyState===1){socket.send(JSON.stringify({id:++serial,method:'Browser.close'}));socket.close();}
    for(let i=0;i<40&&browser.exitCode===null;i++)await delay(100);
    if(browser.exitCode===null)browser.kill();
});
