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
async function finished(c,label,timeout=240000){await until(async()=>{const r=await evaluate(c,"({error:document.querySelector('#status').className==='error',text:document.querySelector('#status').textContent,hidden:document.querySelector('#results').hidden})");if(r.error)throw Error(r.text);return !r.hidden;},label,timeout);}
try {
 await until(()=>endpoint,'browser startup');const remote=new URL(endpoint),targets=await fetch(`http://${remote.host}/json/list`).then(r=>r.json());
 const c=await connect(targets.find(t=>t.type==='page').webSocketDebuggerUrl);await c.send('Page.enable');await c.send('Runtime.enable');await c.send('Network.enable');
 await c.send('Emulation.setDeviceMetricsOverride',{width:1440,height:1050,deviceScaleFactor:1,mobile:false});
 await c.send('Page.navigate',{url:new URL('/physical-input',base).href});
 await until(()=>evaluate(c,"document.querySelector('#run')?.disabled===false"),'exclusive entry');
 assert.equal(await evaluate(c,"document.querySelectorAll('[name=input-mode]:checked').length"),1);
 assert.equal(await evaluate(c,"document.querySelector('[name=input-mode]:checked').value"),'equipment_only');
 const posts=()=>c.events.filter(e=>e.method==='Network.requestWillBeSent'&&e.params.request.method==='POST').length;
 assert.equal(posts(),0);await snap(c,'01_input_choices.png');
 await evaluate(c,"globalThis.autoInput=document.querySelector('#input').value;document.querySelector('#run').click()");await finished(c,'actual automatic members and optimization');
 assert.equal(await evaluate(c,"document.querySelectorAll('#chains tbody tr').length"),16);
 const automatic=await evaluate(c,"fetch(document.querySelector('#download').href).then(r=>r.json()).then(r=>({mode:r.input_mode,generated:r.automatic_member_generation,score:r.engine_report.optimization_report.network.score,nativeType:r.engine_report.optimization_report.format_version}))");
 assert.equal(automatic.mode,'equipment_only');assert.equal(automatic.generated,true);assert.equal(automatic.score,.5);
 const autoNative=await evaluate(c,"fetch(document.querySelector('#native-download').href).then(r=>r.json()).then(r=>({format:r.format_version,hasSource:!!r.source_report,wrapped:'input_mode' in r}))");
 assert.equal(autoNative.format,automatic.nativeType);assert.equal(autoNative.hasSource,true);assert.equal(autoNative.wrapped,false);
 await evaluate(c,"document.querySelector('#results').scrollIntoView()");await snap(c,'02_automatic_result.png');
 await evaluate(c,"{const m=document.querySelector('[name=input-mode][value=equipment_members]');m.checked=true;m.dispatchEvent(new Event('change'));}");
 assert.equal(await evaluate(c,"document.querySelector('#results').hidden"),true);assert.equal(await evaluate(c,"document.querySelector('#download').hasAttribute('href')"),false);
 await until(()=>evaluate(c,"!document.querySelector('#run').disabled&&JSON.parse(document.querySelector('#input').value).format_version==='declared-members-input-1.0'"),'declared member input');
 assert.equal(posts(),1);assert.equal(await evaluate(c,"document.querySelectorAll('[name=input-mode]:checked').length"),1);
 assert.equal(await evaluate(c,"JSON.parse(document.querySelector('#input').value).scene.artifacts.length"),22);
 await evaluate(c,"globalThis.manualInput=document.querySelector('#input').value;document.querySelector('#run').click()");await finished(c,'actual original members and optimization');
 assert.equal(await evaluate(c,"document.querySelectorAll('#members tbody tr').length"),22);
 assert.equal(await evaluate(c,"document.querySelectorAll('#chains tbody tr').length"),144);
 assert.equal(await evaluate(c,"document.querySelectorAll('#selected tbody tr').length"),3);
 assert.equal(await evaluate(c,"document.querySelectorAll('#standby tbody tr').length"),9);
 const manual=await evaluate(c,"fetch(document.querySelector('#download').href).then(r=>r.json()).then(r=>({mode:r.input_mode,generated:r.automatic_member_generation,score:r.engine_report.network.score,nets:r.engine_report.source_report.feasible_networks.length,owner:r.physical_identity.role_to_physical.D101,ids:r.engine_report.source_report.input_snapshot.scene.artifacts.map(a=>a.id)}))");
 assert.equal(manual.mode,'equipment_members');assert.equal(manual.generated,false);assert.equal(manual.nets,5118);assert.equal(manual.owner,'physical-201');assert(Math.abs(manual.score-.6262585267336361)<1e-12);assert(manual.ids.includes('D101'));assert(manual.ids.every(id=>!id.startsWith('role-candidate-')&&!id.startsWith('scoped-role-')));
 const native=await evaluate(c,"fetch(document.querySelector('#native-download').href).then(r=>r.json()).then(r=>({format:r.format_version,mode:r.organization_mode,first:r.selected_candidate_ids.length}))");
 assert.equal(native.format,'task-flow-team-optimization-1.3');assert.equal(native.mode,'primary_standby');assert.equal(native.first,3);
 await evaluate(c,"document.querySelector('#selected').scrollIntoView()");await snap(c,'03_manual_result.png');
 await c.send('Emulation.setDeviceMetricsOverride',{width:390,height:844,deviceScaleFactor:1,mobile:true});await evaluate(c,"document.querySelector('#results').scrollIntoView()");
 const width=await evaluate(c,"({width:innerWidth,scroll:document.documentElement.scrollWidth})");assert(width.scroll<=width.width,JSON.stringify(width));await snap(c,'04_mobile.png');
 // Wrong schema remains rejected in manual mode, with no automatic fallback.
 await evaluate(c,"{const f=document.querySelector('#input');f.value=autoInput;f.dispatchEvent(new Event('input'));document.querySelector('#run').click();}");
 await until(()=>evaluate(c,"!document.querySelector('#run').disabled&&document.querySelector('#status').className==='error'"),'wrong mode rejection');
 assert.equal(await evaluate(c,"document.querySelector('#results').hidden"),true);assert.equal(await evaluate(c,"document.querySelector('#native-download').hasAttribute('href')"),false);
 // Preserve raw JSON duplicate keys through the browser request body.
 await evaluate(c,"{const f=document.querySelector('#input');f.value='{\"format_version\":\"declared-members-input-1.0\",'+manualInput.trim().slice(1);f.dispatchEvent(new Event('input'));document.querySelector('#run').click();}");
 await until(()=>evaluate(c,"!document.querySelector('#run').disabled&&document.querySelector('#status').className==='error'"),'duplicate key rejection');
 assert(await evaluate(c,"document.querySelector('#status').textContent.includes('JSON')"));
 await evaluate(c,"{const m=document.querySelector('[name=input-mode][value=equipment_only]');m.checked=true;m.dispatchEvent(new Event('change'));}");
 await until(()=>evaluate(c,"!document.querySelector('#run').disabled&&JSON.parse(document.querySelector('#input').value).format_version==='physical-optimization-input-1.0'"),'automatic input restored');
 assert.equal(await evaluate(c,"document.querySelector('#results').hidden"),true);assert.equal(posts(),4);
 await c.send('Page.navigate',{url:new URL('/physical-input/lab',base).href});
 await until(()=>evaluate(c,"document.querySelector('#stage')&&document.querySelector('#run')?.disabled===false"),'legacy lab preserved');
 assert.equal(c.events.filter(e=>e.method==='Runtime.exceptionThrown').length,0);
 const result={status:'passed',automatic,manual,native,checks:['one exclusive choice','no automatic computation on mode switch','automatic generation actually runs','manual IDs roles and counts preserved','manual original optimum retained','static standby display','raw native downstream exports','old results and downloads cleared','wrong mode no fallback','duplicate JSON keys rejected','mobile containment','legacy lab preserved','no JavaScript exceptions']};
 await fs.writeFile(path.join(output,'verification.json'),JSON.stringify(result,null,2));console.log(JSON.stringify(result));
}finally{for(const ws of sockets)ws.close();child.kill();}
