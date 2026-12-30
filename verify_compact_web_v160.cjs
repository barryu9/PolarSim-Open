/* Drive an isolated headless browser through the released UI. */
const { spawn } = require('node:child_process');
const fs = require('node:fs');
const path = require('node:path');
const assert = require('node:assert/strict');
const [port, profile, sequence, chunks] = process.argv.slice(2);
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
  const files=()=>fs.readdirSync(chunks).filter(n=>n.endsWith('.json')||n.endsWith('.npz')).sort();
  const initial=files();
  assert.equal(initial.length,4);
  await call('Page.navigate',{url:'http://127.0.0.1:'+port+'/sequences/'+sequence});
  await waitFor("document.querySelector('#auth-form [type=submit]')&&typeof app!=='undefined'&&app.initialized");
  await evaluate("document.getElementById('password').value='Compact-demo-password'; document.querySelector('#auth-form [type=submit]').click()");
  await waitFor("app.view==='sequence'&&app.detail?.id==="+JSON.stringify(sequence));
  await evaluate("document.getElementById('compact-sequence').click()");
  await waitFor("document.querySelector('[data-compact-action=review]')");
  assert.deepEqual(files(),initial);
  await evaluate("document.querySelector('[data-compact-action=review]').click()");
  assert(await evaluate("document.getElementById('compact-confirm').open"));
  await evaluate("document.getElementById('compact-confirm-back').click()");
  await evaluate("document.querySelector('[data-compact-action=keep]').click()");
  await waitFor("document.getElementById('compact-history').textContent.includes('已保留原文件')");
  assert.deepEqual(files(),initial);
  await evaluate("document.querySelector('[data-backup='+CSS.escape("+JSON.stringify(sequence)+")+']').click()");
  await waitFor("!document.getElementById('compact-selected').disabled");
  await evaluate("document.getElementById('compact-selected').click()");
  await waitFor("document.querySelector('[data-compact-action=review]')");
  await call('Page.reload',{});
  await waitFor("document.querySelector('[data-compact-action=review]')");
  assert.deepEqual(files(),initial);
  await evaluate("document.querySelector('[data-compact-action=review]').click()");
  const summary=await evaluate("document.getElementById('compact-confirm-scope').textContent+' '+document.getElementById('compact-confirm-size').textContent");
  assert(summary.includes(sequence) && summary.includes('4'));
  await evaluate("document.getElementById('compact-confirm-delete').click()");
  await waitFor("document.getElementById('compact-history').textContent.includes('整理完成')");
  assert.deepEqual(files(),[]);
  assert.deepEqual(errors,[]);
  process.stdout.write(JSON.stringify({passed:true,sequence_entry:true,multi_select_entry:true,original_files:initial.length,
    files_preserved_after_keep:true,scope_before_delete:summary,survived_reload:true,loose_files_after_confirm:0,errors}));
}
main().catch(e=>{console.error(e);process.exitCode=1;}).finally(async()=>{
  if(socket?.readyState===1){socket.send(JSON.stringify({id:++counter,method:'Browser.close'}));socket.close();}
  await delay(600);if(browser.exitCode===null)browser.kill();
});
