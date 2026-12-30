/* Drive an isolated headless browser through the released UI. */
const { spawn } = require('node:child_process');
const fs = require('node:fs');
const path = require('node:path');
const assert = require('node:assert/strict');
const [port, profile, sequence] = process.argv.slice(2);
const browserPath = [
  path.join(process.env.ProgramFiles, 'Google/Chrome/Application/chrome.exe'),
  path.join(process.env['ProgramFiles(x86)'], 'Microsoft/Edge/Application/msedge.exe')
].find(p => fs.existsSync(p));
const browser = spawn(browserPath, ['--headless=new','--disable-gpu','--no-first-run','--disable-extensions',
  '--disable-background-networking','--remote-debugging-port=0','--user-data-dir='+profile,'about:blank'],
  {windowsHide:true, stdio:'ignore'});
const delay = ms => new Promise(resolve=>setTimeout(resolve,ms));
let counter=0, socket;
const pending=new Map(), errors=[];
async function call(method,params={}){
  const id=++counter;
  const result=new Promise((resolve,reject)=>pending.set(id,{resolve,reject}));
  socket.send(JSON.stringify({id,method,params}));return result;
}
async function evaluate(expression){
  const r=await call('Runtime.evaluate',{expression,awaitPromise:true,returnByValue:true});
  if(r.exceptionDetails)throw Error(r.exceptionDetails.exception?.description||r.exceptionDetails.text);
  return r.result.value;
}
async function waitFor(expr){
  for(let i=0;i<150;i++){
    if(await evaluate(expr))return;
    await delay(100);
  }
  throw Error('Timed out: '+expr+' '+JSON.stringify(errors));
}
async function main(){
  const file=path.join(profile,'DevToolsActivePort');
  for(let n=0;!fs.existsSync(file)&&n<200;n++)await delay(75);
  const devport=fs.readFileSync(file,'utf8').split(/\r?\n/)[0];
  const pages=await (await fetch('http://127.0.0.1:'+devport+'/json/list')).json();
  socket=new WebSocket(pages.find(p=>p.type==='page').webSocketDebuggerUrl);
  await new Promise((r,j)=>{socket.onopen=r;socket.onerror=j;});
  socket.onmessage=msg=>{
    const data=JSON.parse(msg.data);
    if(data.method==='Runtime.exceptionThrown')errors.push(data.params.exceptionDetails.exception?.description||data.params.exceptionDetails.text);
    if(!data.id)return;
    const deferred=pending.get(data.id);pending.delete(data.id);
    if(data.error)deferred.reject(Error(JSON.stringify(data.error)));else deferred.resolve(data.result);
  };
  await call('Runtime.enable');await call('Page.enable');
  await call('Page.navigate',{url:'http://127.0.0.1:'+port+'/resources'});
  await waitFor("document.querySelector('#auth-form [type=submit]')&&typeof app!=='undefined'&&app.initialized");
  await evaluate("document.getElementById('password').value='UpgradeTest!2026'; document.querySelector('#auth-form [type=submit]').click()");
  await waitFor("app.view==='resources'&&app.system?.runtime?.resources?.scheduling==='legacy'");
  await waitFor("document.querySelector('[name=scheduling]').value==='legacy'");
  await evaluate("document.querySelector('[name=scheduling]').value='balanced';document.getElementById('resources-form').requestSubmit()");
  await waitFor("app.system.runtime.resources.scheduling==='balanced'");
  await evaluate('selectSequence('+JSON.stringify(sequence)+')');
  await waitFor("document.querySelectorAll('#points-table [data-counter]').length===4");
  const ids=await evaluate('app.detail.tasks.map(t=>t.id)');
  await evaluate('openBatch('+JSON.stringify(sequence)+')');
  await evaluate("document.querySelector('[name=adaptive]').checked=true;document.querySelector('[name=stop_rule]').value='fer_upper';document.querySelector('[name=stop_rule]').dispatchEvent(new Event('change',{bubbles:true}))");
  assert(await evaluate("!document.querySelector('[name=fer_target]').disabled && !!document.querySelector('[name=baseline_task]')"));
  await evaluate("document.getElementById('batch-dialog').close();view('plots')");
  await evaluate("document.getElementById('pair-a').closest('details').open=true");
  await waitFor("document.getElementById('baseline-options').children.length>=4");
  await evaluate("document.getElementById('pair-a').value="+JSON.stringify(ids[0])+";document.getElementById('pair-b').value="+JSON.stringify(ids[1])+";document.getElementById('pair-compare').click()");
  await waitFor("!document.getElementById('pair-compare').disabled");
  assert(await evaluate("/共同样本|不能逐帧配对/.test(document.getElementById('pair-result').textContent)"));
  await evaluate("view('backups')");
  await waitFor("document.getElementById('backup-download')&&!document.getElementById('backups').hidden");
  assert.deepEqual(errors,[]);
  process.stdout.write(JSON.stringify({passed:true,scheduler_switch:true,sequence_rows:ids.length,stop_controls:true,pair_comparison:true,backup_page:true,errors}));
}
main().catch(e=>{console.error(e);process.exitCode=1;}).finally(async()=>{
  if(socket?.readyState===1){socket.send(JSON.stringify({id:++counter,method:'Browser.close'}));socket.close();}
  await delay(600);if(browser.exitCode===null)browser.kill();
});
