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
 await evaluate(c,"document.querySelector('#stage').value='scoping';document.querySelector('#stage').dispatchEvent(new Event('change'))");
 await until(()=>evaluate(c,"!document.querySelector('#run').disabled&&document.querySelector('#input').value.includes('physical-scoping-request-1.0')"),'scoping request');
 assert.equal(c.events.filter(e=>e.method==='Network.requestWillBeSent'&&e.params.request.method==='POST').length,0);
 await evaluate(c,"document.querySelector('#run').click()");
 await until(async()=>{const r=await evaluate(c,"({error:document.querySelector('#status').className==='error',text:document.querySelector('#status').textContent,hidden:document.querySelector('#scoping-results').hidden})");if(r.error)throw Error(r.text);return !r.hidden;},'scoped draft');
 assert.equal(await evaluate(c,"document.querySelectorAll('#scoping-equipment tbody tr').length"),15);
 assert.equal(await evaluate(c,"document.querySelectorAll('#scoping-components tbody tr').length"),22);
 const metadata=await evaluate(c,"fetch(document.querySelector('#scoping-download').href).then(r=>r.json()).then(d=>({summary:d.result.summary,status:d.result.status,executable:d.result.executable,roundtrip:d.verification.input_roundtrip,owl:d.verification.owl_reinference,states:d.result.scoped_input.equipment.map(e=>e.physical_available),components:d.result.scoped_input.equipment.flatMap(e=>e.components).filter(c=>['D101','A68','C33'].includes(c.id)).map(c=>({id:c.id,enabled:c.enabled,controller:c.attributes.is_controller,targets:c.attributes.target_types}))}))");
 assert.equal(metadata.status,'scoped_draft');assert.equal(metadata.executable,false);assert.equal(metadata.roundtrip,true);assert.equal(metadata.owl,'not_run');
 assert.equal(metadata.summary.equipment,15);assert.equal(metadata.summary.components,22);assert.equal(metadata.summary.links_preserved,342);assert.equal(metadata.summary.metrics_preserved,19);
 assert(metadata.states.every(v=>v===null));assert.equal(metadata.components.find(c=>c.id==='C33').enabled,false);assert.equal(metadata.components.find(c=>c.id==='D101').controller,true);assert.equal(metadata.components.find(c=>c.id==='A68').controller,false);
 assert.deepEqual(metadata.components.find(c=>c.id==='A68').targets,['air']);
 await evaluate(c,"document.querySelector('#scoping-results').scrollIntoView()");await snap(c,'01_scoped_equipment.png');
 await evaluate(c,"document.querySelector('#scoping-components').scrollIntoView()");await snap(c,'02_components.png');
 await c.send('Emulation.setDeviceMetricsOverride',{width:390,height:844,deviceScaleFactor:1,mobile:true});
 await evaluate(c,"document.querySelector('#scoping-results').scrollIntoView()");
 const width=await evaluate(c,"({width:innerWidth,scroll:document.documentElement.scrollWidth})");assert(width.scroll<=width.width,JSON.stringify(width));await snap(c,'03_mobile.png');
 await evaluate(c,"globalThis.scopingOriginal=document.querySelector('#input').value;document.querySelector('#input').dispatchEvent(new Event('input'))");
 assert.equal(await evaluate(c,"document.querySelector('#scoping-results').hidden"),true);
 assert.equal(await evaluate(c,"document.querySelector('#scoping-download').hasAttribute('href')"),false);
 // Deliberately disagree on public position: reject instead of selecting a value.
 await evaluate(c,"{const f=document.querySelector('#input'),v=JSON.parse(scopingOriginal);v.source.scene.artifacts.find(a=>a.id==='D101').attributes.pos_x.value+=1;f.value=JSON.stringify(v);f.dispatchEvent(new Event('input'));document.querySelector('#run').click();}");
 await until(()=>evaluate(c,"!document.querySelector('#run').disabled&&document.querySelector('#status').className==='error'"),'public conflict');
 assert.equal(await evaluate(c,"document.querySelector('#scoping-results').hidden"),true);
 for(const [mode,version] of [['intake','physical-migration-intake-1.0'],['optimization','physical-optimization-input-1.0'],['chains','physical-chain-input-1.0'],['candidates','physical-candidate-input-1.0']]){
  await evaluate(c,`document.querySelector('#stage').value=${JSON.stringify(mode)};document.querySelector('#stage').dispatchEvent(new Event('change'))`);
  await until(()=>evaluate(c,`!document.querySelector('#run').disabled&&document.querySelector('#input').value.includes(${JSON.stringify(version)})`),'old mode '+mode);
 }
 assert.equal(c.events.filter(e=>e.method==='Runtime.exceptionThrown').length,0);
 const result={status:'passed',metadata,checks:['no automatic computation','scoped draft and lossless input roundtrip','role attribute differences retained','disabled component separate from physical state','all 15 physical states unassigned','JSON export','mobile layout','public conflict rejected','dirty output invalidation','previous four modes','no JavaScript exceptions']};
 await fs.writeFile(path.join(output,'verification.json'),JSON.stringify(result,null,2));console.log(JSON.stringify(result));
}finally{for(const ws of sockets)ws.close();child.kill();}
