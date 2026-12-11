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
 const c=await connect(targets.find(t=>t.type==='page').webSocketDebuggerUrl);
 await c.send('Page.enable');await c.send('Runtime.enable');await c.send('Network.enable');
 await c.send('Emulation.setDeviceMetricsOverride',{width:1440,height:1050,deviceScaleFactor:1,mobile:false});
 await c.send('Page.navigate',{url:new URL('/physical-input/lab',base).href});
 await until(()=>evaluate(c,"document.querySelector('#run')?.disabled===false"),'example loaded');
 const posts=()=>c.events.filter(e=>e.method==='Network.requestWillBeSent'&&e.params.request.method==='POST').length;
 assert.equal(posts(),0,'Loading the example must not trigger reasoning');
 await evaluate(c,"document.querySelector('#run').click()");
 await until(async()=>{const r=await evaluate(c,"({error:document.querySelector('#status').className==='error',text:document.querySelector('#status').textContent,hidden:document.querySelector('#results').hidden})");if(r.error)throw Error(r.text);return !r.hidden;},'actual OWL and replay',60000);
 assert.equal(posts(),1);assert.equal(await evaluate(c,"document.querySelectorAll('#candidates tbody tr').length"),3);
 assert.equal(await evaluate(c,"[...document.querySelectorAll('#candidates tbody tr')].filter(r=>r.children[0].textContent==='equipment-multi').length"),2);
 assert.equal(await evaluate(c,"[...document.querySelectorAll('#coverage tbody tr')].filter(r=>r.children[1].textContent==='equipment-unknown').length"),6);
 const downloaded=await evaluate(c,"fetch(document.querySelector('#download').href).then(r=>r.json()).then(r=>({status:r.verification.status,ready:r.result.planner_ready,count:r.result.role_entries.length,assignments:r.result.assignments.length}))");
 assert.deepEqual(downloaded,{status:'passed',ready:false,count:3,assignments:6});
 await evaluate(c,"document.querySelector('#results').scrollIntoView()");await snap(c,'01_role_candidates.png');
 // Recompute after a meaningful input change: unavailable equipment cannot be offered.
 await evaluate(c,"{const field=document.querySelector('#input'),input=JSON.parse(field.value);input.equipment[0].available=false;field.value=JSON.stringify(input,null,2);field.dispatchEvent(new Event('input'));}");
 assert.equal(await evaluate(c,"document.querySelector('#results').hidden"),true);
 assert.equal(await evaluate(c,"document.querySelector('#download').hasAttribute('href')"),false);
 await evaluate(c,"document.querySelector('#run').click()");
 await until(()=>evaluate(c,"!document.querySelector('#results').hidden"),'changed equipment preview');
 assert.equal(await evaluate(c,"document.querySelectorAll('#candidates tbody tr').length"),1);
 await c.send('Emulation.setDeviceMetricsOverride',{width:390,height:844,deviceScaleFactor:1,mobile:true});
 await evaluate(c,"document.querySelector('#results').scrollIntoView()");
 const size=await evaluate(c,"({width:innerWidth,scroll:document.documentElement.scrollWidth})");assert(size.scroll<=size.width,JSON.stringify(size));await snap(c,'02_mobile.png');
 await evaluate(c,"{const field=document.querySelector('#input');field.value='{bad';field.dispatchEvent(new Event('input'));document.querySelector('#run').click();}");
 await until(()=>evaluate(c,"document.querySelector('#status').className==='error'"),'invalid JSON error');
 assert.equal(await evaluate(c,"document.querySelector('#results').hidden"),true);
 const errors=c.events.filter(e=>e.method==='Runtime.exceptionThrown');assert.equal(errors.length,0,JSON.stringify(errors));
 const result={status:'passed',checks:['preview does not run reasoning','actual HermiT and source replay','three role candidates from unique equipment','shared physical identity','unknown states','downloadable verified draft','dirty results invalidated','unavailable equipment blocks candidates','mobile containment','malformed JSON error','no JavaScript exceptions']};
 await fs.writeFile(path.join(output,'verification.json'),JSON.stringify(result,null,2));console.log(JSON.stringify(result));
} finally {for(const ws of sockets)ws.close();child.kill();}
