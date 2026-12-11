// Isolated headless Edge: real computation, case switching, restore and layout.
import {spawn} from 'node:child_process';
import fs from 'node:fs/promises';
import path from 'node:path';
import assert from 'node:assert/strict';
const options={};for(let i=2;i<process.argv.length;i+=2)options[process.argv[i]]=process.argv[i+1];
for(const key of ['--browser','--profile','--output-dir','--url'])assert(options[key]);
const base=new URL(options['--url']);assert.equal(base.hostname,'127.0.0.1');
const output=path.resolve(options['--output-dir']),profile=path.resolve(options['--profile']);assert.notEqual(output,profile);
for(const dir of [output,profile]){try{assert.equal((await fs.readdir(dir)).length,0);}catch(e){if(e.code!=='ENOENT')throw e;}await fs.mkdir(dir,{recursive:true});}
const child=spawn(options['--browser'],['--headless=new','--disable-gpu','--no-first-run','--no-default-browser-check','--disable-background-networking','--remote-debugging-port=0',`--user-data-dir=${profile}`,'about:blank'],{windowsHide:true,stdio:['ignore','ignore','pipe']});
let endpoint='';child.stderr.on('data',data=>{const match=String(data).match(/DevTools listening on (ws:\/\/[^\s]+)/);if(match)endpoint=match[1];});
const sockets=[];
async function until(fn,label,timeout=60000){const end=Date.now()+timeout;while(Date.now()<end){if(await fn())return;await new Promise(r=>setTimeout(r,180));}throw Error('Timed out: '+label);}
async function connect(url){const ws=new WebSocket(url);await new Promise((resolve,reject)=>{ws.addEventListener('open',resolve,{once:true});ws.addEventListener('error',reject,{once:true});});sockets.push(ws);let id=0;const pending=new Map(),events=[];
 ws.addEventListener('message',event=>{const value=JSON.parse(event.data);if(!value.id){events.push(value);return;}const item=pending.get(value.id);if(item){pending.delete(value.id);clearTimeout(item.timer);value.error?item.reject(Error(JSON.stringify(value.error))):item.resolve(value.result);}});
 return {events,send(method,params={}){return new Promise((resolve,reject)=>{const current=++id,timer=setTimeout(()=>{pending.delete(current);reject(Error(method));},20000);pending.set(current,{resolve,reject,timer});ws.send(JSON.stringify({id:current,method,params}));});}};
}
async function evaluate(c,expression){const result=await c.send('Runtime.evaluate',{expression,returnByValue:true,awaitPromise:true,userGesture:true});if(result.exceptionDetails)throw Error(JSON.stringify(result.exceptionDetails));return result.result.value;}
async function snap(c,name){const result=await c.send('Page.captureScreenshot',{format:'png',captureBeyondViewport:false});await fs.writeFile(path.join(output,name),Buffer.from(result.data,'base64'));}
try {
 await until(()=>endpoint,'browser startup');const remote=new URL(endpoint),targets=await fetch(`http://${remote.host}/json/list`).then(r=>r.json());
 const c=await connect(targets.find(t=>t.type==='page').webSocketDebuggerUrl);await c.send('Page.enable');await c.send('Runtime.enable');await c.send('Network.enable');
 await c.send('Emulation.setDeviceMetricsOverride',{width:1440,height:1050,deviceScaleFactor:1,mobile:false});
 await c.send('Page.navigate',{url:new URL('/physical-input/lab',base).href});
 await until(()=>evaluate(c,"document.querySelector('#run')?.disabled===false"),'initial mode');
 await evaluate(c,"document.querySelector('#stage').value='intake';document.querySelector('#stage').dispatchEvent(new Event('change'))");
 await until(()=>evaluate(c,"!document.querySelector('#run').disabled&&document.querySelector('#input').value.includes('physical-migration-intake-1.0')"),'original fifteen snapshot');
 assert(await evaluate(c,"document.querySelector('#load').textContent.includes('原十五')&&document.querySelector('#run').textContent.includes('迁移前检查')"));
 assert.equal(c.events.filter(e=>e.method==='Network.requestWillBeSent'&&e.params.request.method==='POST').length,0);
 await evaluate(c,"document.querySelector('#run').click()");
 await until(async()=>{const r=await evaluate(c,"({error:document.querySelector('#status').className==='error',text:document.querySelector('#status').textContent,hidden:document.querySelector('#intake-results').hidden})");if(r.error)throw Error(r.text);return !r.hidden;},'real intake');
 assert.equal(await evaluate(c,"document.querySelectorAll('#intake-equipment tbody tr').length"),15);
 assert.equal(await evaluate(c,"document.querySelectorAll('#intake-differences tbody tr').length"),63);
 const metadata=await evaluate(c,"fetch(document.querySelector('#intake-download').href).then(r=>r.json()).then(d=>({summary:d.result.summary,status:d.result.status,executable:d.result.executable,comparison:d.result.comparison_status,method:d.verification.method}))");
 assert.equal(metadata.status,'review_required');assert.equal(metadata.executable,false);assert.equal(metadata.comparison,'not_run');assert.equal(metadata.method,'static_intake_replay');
 assert.equal(metadata.summary.role_entries,22);assert.equal(metadata.summary.role_gated_capability_axioms,5);
 await evaluate(c,"document.querySelector('#intake-results').scrollIntoView()");await snap(c,'01_intake.png');
 await c.send('Emulation.setDeviceMetricsOverride',{width:390,height:844,deviceScaleFactor:1,mobile:true});
 const width=await evaluate(c,"({width:innerWidth,scroll:document.documentElement.scrollWidth})");assert(width.scroll<=width.width,JSON.stringify(width));await snap(c,'02_mobile.png');
 await evaluate(c,"document.querySelector('#input').dispatchEvent(new Event('input'))");
 assert.equal(await evaluate(c,"document.querySelector('#intake-results').hidden"),true);
 assert.equal(await evaluate(c,"document.querySelector('#intake-download').hasAttribute('href')"),false);
 for(const [mode,version] of [['optimization','physical-optimization-input-1.0'],['chains','physical-chain-input-1.0'],['candidates','physical-candidate-input-1.0']]){
  await evaluate(c,`document.querySelector('#stage').value=${JSON.stringify(mode)};document.querySelector('#stage').dispatchEvent(new Event('change'))`);
  await until(()=>evaluate(c,`!document.querySelector('#run').disabled&&document.querySelector('#input').value.includes(${JSON.stringify(version)})`),'old mode '+mode);
 }
 assert.equal(c.events.filter(e=>e.method==='Runtime.exceptionThrown').length,0);
 const result={status:'passed',metadata,checks:['preview without computation','actual fifteen static intake','all equipment and differences','export semantics','mobile containment','editing clears stale download','previous three modes','no JavaScript exceptions']};
 await fs.writeFile(path.join(output,'verification.json'),JSON.stringify(result,null,2));console.log(JSON.stringify(result));
}finally{for(const ws of sockets)ws.close();child.kill();}
