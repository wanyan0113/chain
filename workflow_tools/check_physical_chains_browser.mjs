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
 await until(()=>evaluate(c,"document.querySelector('#run')?.disabled===false"),'first-step example');
 await evaluate(c,"document.querySelector('#stage').value='chains';document.querySelector('#stage').dispatchEvent(new Event('change'))");
 await until(()=>evaluate(c,"!document.querySelector('#run').disabled&&document.querySelector('#input').value.includes('physical-chain-input-1.0')"),'second-step input');
 const posts=()=>c.events.filter(e=>e.method==='Network.requestWillBeSent'&&e.params.request.method==='POST').length;
 assert.equal(posts(),0);await evaluate(c,"document.querySelector('#run').click()");
 await until(async()=>{const r=await evaluate(c,"({error:document.querySelector('#status').className==='error',text:document.querySelector('#status').textContent,hidden:document.querySelector('#chain-results').hidden})");if(r.error)throw Error(r.text);return !r.hidden;},'actual business filtering and chains',90000);
 assert.equal(await evaluate(c,"document.querySelectorAll('#chains-table tbody tr').length"),2);
 assert(await evaluate(c,"document.querySelector('#chain-summary').textContent.includes('1组')"));
 const download=await evaluate(c,"fetch(document.querySelector('#chain-download').href).then(r=>r.json()).then(r=>({verified:r.verification.status,optimality:r.result.optimality,chains:Object.keys(r.result.team_report.candidates).length,sets:r.result.team_report.feasible_networks.length,strictRoutes:r.result.compiled_input.config.execution.declared_routes_only}))");
 assert.deepEqual(download,{verified:'passed',optimality:'not_run',chains:2,sets:1,strictRoutes:true});
 await evaluate(c,"document.querySelector('#chain-results').scrollIntoView()");await snap(c,'01_available_chains.png');
 // Same individual chains, but simultaneous tasks exceed shared capacity.
 await evaluate(c,"{const f=document.querySelector('#input'),v=JSON.parse(f.value);v.task_starts['task-B']=0;f.value=JSON.stringify(v,null,2);f.dispatchEvent(new Event('input'));}");
 assert.equal(await evaluate(c,"document.querySelector('#chain-results').hidden"),true);
 assert.equal(await evaluate(c,"document.querySelector('#chain-download').hasAttribute('href')"),false);
 await evaluate(c,"document.querySelector('#run').click()");
 await until(()=>evaluate(c,"!document.querySelector('#chain-results').hidden"),'shared capacity rejection',90000);
 assert.equal(await evaluate(c,"document.querySelectorAll('#chains-table tbody tr').length"),2);
 assert(await evaluate(c,"document.querySelector('#chain-summary').textContent.includes('0组')"));
 assert(await evaluate(c,"document.querySelector('#chain-rejections').textContent.includes('PHYSICAL_CAPACITY')"));
 await c.send('Emulation.setDeviceMetricsOverride',{width:390,height:844,deviceScaleFactor:1,mobile:true});
 await evaluate(c,"document.querySelector('#chain-results').scrollIntoView()");
 const width=await evaluate(c,"({width:innerWidth,scroll:document.documentElement.scrollWidth})");assert(width.scroll<=width.width);await snap(c,'02_shared_capacity_mobile.png');
 // Missing metric is a blocked, explicitly verified input, never an invented time.
 await evaluate(c,"{const f=document.querySelector('#input'),v=JSON.parse(f.value);v.config.execution.member_metrics=v.config.execution.member_metrics.filter(r=>r.activity!=='decide');f.value=JSON.stringify(v,null,2);f.dispatchEvent(new Event('input'));document.querySelector('#run').click();}");
 await until(()=>evaluate(c,"!document.querySelector('#chain-results').hidden"),'missing metric diagnostic',60000);
 assert.equal(await evaluate(c,"document.querySelectorAll('#chains-table tbody tr').length"),0);
 assert(await evaluate(c,"document.querySelector('#chain-rejections').textContent.includes('MISSING_OR_AMBIGUOUS_ACTIVITY_METRIC')"));
 assert.equal(c.events.filter(e=>e.method==='Runtime.exceptionThrown').length,0);
 const result={status:'passed',checks:['first-step compatibility','preview without computation','real physical-to-chain pipeline','two chains and one feasible set','unscored verified export','input edit invalidates old output','shared physical capacity rejects simultaneous tasks','mobile containment','missing metrics block without defaults','no JavaScript exceptions']};
 await fs.writeFile(path.join(output,'verification.json'),JSON.stringify(result,null,2));console.log(JSON.stringify(result));
}finally{for(const ws of sockets)ws.close();child.kill();}
