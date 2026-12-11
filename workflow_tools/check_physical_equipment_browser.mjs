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
 await c.send('Page.navigate',{url:new URL('/analysis/config',base).href});
 await until(()=>evaluate(c,"document.querySelector('#run')?.disabled===false"),'initial preview');
 await evaluate(c,"document.querySelector('#example').value='physical';document.querySelector('#load-example').click()");
 await until(()=>evaluate(c,"document.querySelector('#source-label').textContent.includes(document.querySelector('#example').selectedOptions[0].textContent)&&!document.querySelector('#run').disabled"),'physical preview');
 await evaluate(c,"document.querySelector('#run').click()");
 await until(async()=>{const s=await evaluate(c,"document.querySelector('#status').textContent");if(await evaluate(c,"document.querySelector('#status').className==='error'"))throw Error(s);return s.includes('分析及独立核验完成');},'physical calculation');
 await evaluate(c,"document.querySelector('#tab-nodes').click();document.querySelector('#panel-nodes').scrollIntoView()");
 assert.equal(await evaluate(c,"document.querySelectorAll('#node-table tbody tr').length"),9);
 await evaluate(c,"document.querySelector('#intervention-level').value='equipment';document.querySelector('#intervention-level').dispatchEvent(new Event('change'))");
 assert.equal(await evaluate(c,"document.querySelectorAll('#equipment-view .equipment-ranking tbody tr').length"),7);
 assert.equal(await evaluate(c,"document.querySelector('#node-table').hidden"),true);
 await evaluate(c,"document.querySelector('[data-equipment=physical-201]').click()");
 assert.match(await evaluate(c,"document.querySelector('#equipment-detail').textContent"),/D101/);
 assert.match(await evaluate(c,"document.querySelector('#equipment-detail').textContent"),/A68/);
 assert.match(await evaluate(c,"document.querySelector('#equipment-detail').textContent"),/0.273|0.249333/);
 await snap(c,'01_equipment_201.png');
 await evaluate(c,"document.querySelector('#node-fraction').value='1';document.querySelector('#node-fraction').dispatchEvent(new Event('change'))");
 assert.equal(await evaluate(c,"[...document.querySelectorAll('#equipment-view .equipment-ranking tbody tr')].every(r=>r.children[3].textContent==='0.000000')"),true);
 await evaluate(c,"document.querySelector('#node-fraction').value='0.5';document.querySelector('#node-fraction').dispatchEvent(new Event('change'));document.querySelector('[data-equipment=physical-201]').click()");
 assert.match(await evaluate(c,"document.querySelector('#equipment-detail').textContent"),/50%/);
 await snap(c,'02_joint_partial_clamp.png');
 await evaluate(c,"document.querySelector('#intervention-level').value='capability';document.querySelector('#intervention-level').dispatchEvent(new Event('change'))");
 assert.equal(await evaluate(c,"document.querySelector('#node-table').hidden"),false);
 assert.equal(await evaluate(c,"document.querySelectorAll('#node-table tbody tr').length"),9);
 const downloads=await evaluate(c,"Promise.all(['download-json','download-zip'].map(async id=>{const r=await fetch(document.getElementById(id).href);const bytes=new Uint8Array(await r.arrayBuffer());let roles=null,equipment=false;if(id==='download-json'){const report=JSON.parse(new TextDecoder().decode(bytes));equipment=!!report.jobs[0].equipment_analysis;roles=report.jobs[0].model_snapshot.mapping.sidecar.physical_identity.equipment['physical-201'].role_ids.length;}return {id,status:r.status,size:bytes.length,signature:[...bytes.slice(0,2)],equipment,roles};}))");
 assert(downloads.every(d=>d.status===200&&d.size>100));assert.deepEqual(downloads[1].signature,[80,75]);
 assert(downloads[0].equipment);assert.equal(downloads[0].roles,2);
 const job=await evaluate(c,"new URLSearchParams(location.search).get('job')");
 await c.send('Page.navigate',{url:new URL('/analysis/config?job='+job,base).href});
 await until(()=>evaluate(c,"document.querySelector('#status')?.className==='success'"),'restored physical report');
 await evaluate(c,"document.querySelector('#tab-nodes').click();document.querySelector('#intervention-level').value='equipment';document.querySelector('#intervention-level').dispatchEvent(new Event('change'))");
 assert.equal(await evaluate(c,"document.querySelectorAll('#equipment-view .equipment-ranking tbody tr').length"),7);
 await c.send('Emulation.setDeviceMetricsOverride',{width:390,height:844,deviceScaleFactor:1,mobile:true});
 await evaluate(c,"document.querySelector('#panel-nodes').scrollIntoView()");await snap(c,'03_mobile_equipment.png');
 // Old reports/cases remain capability-only, without silently guessed equipment.
 await evaluate(c,"document.querySelector('#example').value='selected';document.querySelector('#load-example').click()");
 await until(()=>evaluate(c,"document.querySelector('#source-label').textContent.includes(document.querySelector('#example').selectedOptions[0].textContent)&&!document.querySelector('#run').disabled"),'old-case preview');
 await evaluate(c,"document.querySelector('#run').click()");
 await until(()=>evaluate(c,"document.querySelector('#status').textContent.includes('分析及独立核验完成')"),'old-case calculation');
 assert.equal(await evaluate(c,"document.querySelector('#intervention-level').options[1].disabled"),true);
 const errors=c.events.filter(e=>e.method==='Runtime.exceptionThrown');assert.equal(errors.length,0,JSON.stringify(errors));
 const result={status:'passed',job,checks:['physical preview','real worker and independent audit','equipment expansion','joint zero and partial clamp','100% baseline','capability mode','JSON and ZIP export','history restore','mobile screenshot','legacy case disables equipment intervention','no JavaScript exceptions']};
 await fs.writeFile(path.join(output,'verification.json'),JSON.stringify(result,null,2));console.log(JSON.stringify(result));
} finally {for(const ws of sockets)ws.close();child.kill();}
