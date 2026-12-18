// Isolated headless browser; never controls the user's desktop or browser profile.
import {spawn} from 'node:child_process';
import fs from 'node:fs/promises';
import path from 'node:path';
import assert from 'node:assert/strict';
const args={};for(let i=2;i<process.argv.length;i+=2)args[process.argv[i]]=process.argv[i+1];
for(const k of ['--browser','--profile','--output-dir','--url'])assert(args[k]);
const base=new URL(args['--url']);assert.equal(base.hostname,'127.0.0.1');
for(const dir of [args['--profile'],args['--output-dir']]){await fs.mkdir(dir,{recursive:true});assert.equal((await fs.readdir(dir)).length,0);}
const child=spawn(args['--browser'],['--headless=new','--disable-gpu','--no-first-run','--no-default-browser-check','--disable-background-networking','--remote-debugging-port=0',`--user-data-dir=${path.resolve(args['--profile'])}`,'about:blank'],{windowsHide:true,stdio:['ignore','ignore','pipe']});
let endpoint='';child.stderr.on('data',v=>{const match=String(v).match(/DevTools listening on (ws:\/\/[^\s]+)/);if(match)endpoint=match[1];});
let socket,client;const errors=[];
const pause=ms=>new Promise(r=>setTimeout(r,ms));
async function until(fn,label){const end=Date.now()+30000;while(Date.now()<end){if(await fn())return;await pause(100);}throw Error('Timeout: '+label);}
async function connect(url){socket=new WebSocket(url);await new Promise((resolve,reject)=>{socket.addEventListener('open',resolve,{once:true});socket.addEventListener('error',reject,{once:true});});let next=0;const pending=new Map(),events=[];
 socket.addEventListener('message',e=>{const v=JSON.parse(e.data);if(!v.id){events.push(v);if(v.method==='Runtime.exceptionThrown')errors.push(v.params.exceptionDetails);return;}const p=pending.get(v.id);if(p){pending.delete(v.id);v.error?p.reject(Error(JSON.stringify(v.error))):p.resolve(v.result);}});
 return{events,send(method,params={}){return new Promise((resolve,reject)=>{const id=++next;pending.set(id,{resolve,reject});socket.send(JSON.stringify({id,method,params}));});}};}
async function evaluate(expression){const r=await client.send('Runtime.evaluate',{expression,returnByValue:true,awaitPromise:true,userGesture:true});if(r.exceptionDetails)throw Error(JSON.stringify(r.exceptionDetails));return r.result.value;}
async function snap(name){const image=await client.send('Page.captureScreenshot',{format:'png',captureBeyondViewport:false});await fs.writeFile(path.join(args['--output-dir'],name),Buffer.from(image.data,'base64'));}
const checks=[];
try{
 await until(()=>endpoint,'browser');const remote=new URL(endpoint),targets=await fetch('http://'+remote.host+'/json/list').then(r=>r.json());client=await connect(targets.find(t=>t.type==='page').webSocketDebuggerUrl);
 await client.send('Page.enable');await client.send('Runtime.enable');await client.send('Network.enable');
 await client.send('Emulation.setDeviceMetricsOverride',{width:1440,height:1000,deviceScaleFactor:1,mobile:false});
 await client.send('Page.navigate',{url:base.href});await until(()=>evaluate("!document.querySelector('#content').hidden"),'data');
 assert.equal(await evaluate("document.querySelectorAll('[data-section]').length"),6);
 assert.equal(await evaluate("document.querySelectorAll('iframe').length"),0);
 assert.equal(await evaluate("document.querySelectorAll('#task-select option').length"),15);
 assert.equal(await evaluate("document.querySelectorAll('#equipment-select option').length"),60);
 assert(!await evaluate("/法器|灵偶|裂隙|魔法|具现/.test(document.body.innerText)"));
 assert(await evaluate("document.querySelector('#task-attributes').textContent.includes('开始时间')"));
 assert(await evaluate("document.querySelector('#task-requirements').textContent.includes('任务完成')"));
 assert.equal(await evaluate("document.querySelectorAll('#task-contexts tbody tr').length"),3);
 await evaluate("document.querySelector('#context-scope').value='all';document.querySelector('#context-scope').dispatchEvent(new Event('change'))");
 assert.equal(await evaluate("document.querySelectorAll('#task-contexts tbody tr').length"),76);
 checks.push('task request, initial state and 76 member-specific contexts loaded');
 await snap('01_任务与装备.png');checks.push('15 tasks, 60 renamed equipment, one page');
 await evaluate("document.querySelector('[data-section=inference]').click()");
 assert(await evaluate("document.querySelector('#inference-flow').textContent.includes('成员')"));await snap('02_能力与成员.png');
 await evaluate("document.querySelector('[data-section=planning]').click();document.querySelector('#task-select').value='job-T5';document.querySelector('#task-select').dispatchEvent(new Event('change'))");
 assert(await evaluate("document.querySelector('#message-details').textContent.includes('中继')"));
 await evaluate("document.querySelector('#load-candidates').click()");await until(()=>evaluate("!document.querySelector('#candidate-pager').hidden"),'candidate pool');
 assert.equal(await evaluate("document.querySelectorAll('#candidate-table tbody tr').length"),15);
 assert(!await evaluate("document.querySelector('#weights').textContent.includes('0.333333')"));
 await snap('03_构链与中继.png');checks.push('T5 actual relay and lazy candidate pagination');
 await evaluate("document.querySelector('[data-section=network]').click()");
 assert.equal(await evaluate("document.querySelectorAll('#dependency-graph [data-node]').length"),45);
 await evaluate("document.querySelector('#dependency-graph [data-node]').dispatchEvent(new MouseEvent('click',{bubbles:true}))");
 assert.equal(await evaluate("document.querySelector('#node-detail').hidden"),false);await snap('04_能力依赖网.png');checks.push('45 task outputs, shared-equipment highlight');
 assert(await evaluate("document.querySelector('#task-caption').textContent.startsWith(document.querySelector('#task-select').selectedOptions[0].textContent+' ·')"));
 await evaluate("document.querySelector('[data-section=analysis]').click();document.querySelector('#se-slider').value='10';document.querySelector('#se-slider').dispatchEvent(new Event('input'))");
 assert(await evaluate("document.querySelector('#response-values').textContent.includes('外推')"));
 const actual=await evaluate("fetch('/presentation/data.json').then(r=>r.json()).then(d=>{const id=document.querySelector('#task-select').value;const series=d.curves.series.filter(r=>r.task_id===id&&r.model==='free_delta'&&r.group==='normal');const r=series.find(s=>s.source_role==='insight'),v=series.find(s=>s.source_role==='coordination');return {r:r.baseline_source,d:v.baseline_source,middle:Object.values(r.intermediate_outputs)[0][10],a:r.grid_y[10],decisionA:v.grid_y[10]};})");
 let shown=await evaluate("[...document.querySelectorAll('#propagation-diagram [data-value]')].map(n=>Number(n.dataset.value))");
 assert.deepEqual(shown,[10,actual.middle,actual.a]);
 await evaluate("document.querySelector('#source-select').value='coordination';document.querySelector('#source-select').dispatchEvent(new Event('change'))");
 shown=await evaluate("[...document.querySelectorAll('#propagation-diagram [data-value]')].map(n=>Number(n.dataset.value))");
 assert.deepEqual(shown,[actual.r,10,actual.decisionA]);
 assert.equal(await evaluate("Number(document.querySelector('#propagation-diagram [data-role=coordination]').dataset.baseline)"),actual.d);
 await evaluate("document.querySelector('#source-select').value='insight';document.querySelector('#source-select').dispatchEvent(new Event('change'));document.querySelector('#se-slider').value='70';document.querySelector('#se-slider').dispatchEvent(new Event('input'))");
 checks.push('R-D-A values match archived points; D intervention leaves R unchanged; endogenous baseline retained');
 await evaluate("document.querySelector('#model-select').value='base';document.querySelector('#model-select').dispatchEvent(new Event('change'))");
 assert.equal(await evaluate("document.querySelectorAll('#response-chart svg').length"),1);await snap('05_拟合与传播.png');checks.push('actual scan lookup, model switch and extrapolation marking');
 await evaluate("document.querySelector('[data-section=workflow]').click()");
 assert.equal(await evaluate("document.querySelectorAll('#stage-timeline .stage').length"),40);
 assert(await evaluate("document.querySelector('#performance').textContent.includes('28分29秒')"));
 await snap('06_全流程与优化.png');checks.push('40 committed stages and matching historical timing interval');
 await client.send('Emulation.setDeviceMetricsOverride',{width:390,height:844,deviceScaleFactor:1,mobile:true});
 await evaluate("document.querySelector('[data-section=input]').click()");await snap('07_移动布局.png');
 assert.equal(await evaluate("document.documentElement.scrollWidth<=innerWidth+1"),true);
 const posts=client.events.filter(e=>e.method==='Network.requestWillBeSent'&&e.params.request.method==='POST');assert.equal(posts.length,0);assert.equal(errors.length,0);
 await fs.writeFile(path.join(args['--output-dir'],'verification.json'),JSON.stringify({status:'passed',checks,compute_posts:posts.length,uncaught_errors:errors.length,desktop:'1440x1000',mobile:'390x844'},null,2));console.log(JSON.stringify({status:'passed',checks}));
}finally{if(client){try{await client.send('Browser.close');}catch{}}if(child.exitCode===null)child.kill();if(socket?.readyState===WebSocket.OPEN)socket.close();}
