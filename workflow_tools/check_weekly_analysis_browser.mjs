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
const doc="document.querySelector('#analysis').contentDocument",ui="document.querySelector('#analysis').contentWindow.EdgeAnalysisUI";
try{
 await until(()=>endpoint,'browser startup');const remote=new URL(endpoint),targets=await fetch(`http://${remote.host}/json/list`).then(r=>r.json());
 const c=await connect(targets.find(t=>t.type==='page').webSocketDebuggerUrl);await c.send('Page.enable');await c.send('Runtime.enable');await c.send('Network.enable');
 await c.send('Emulation.setDeviceMetricsOverride',{width:1440,height:1050,deviceScaleFactor:1,mobile:false});
 await c.send('Page.navigate',{url:new URL('/',base).href});
 await until(()=>evaluate(c,"document.querySelector('#calculate')?.disabled===false"),'initial preview');
 await until(()=>evaluate(c,"document.querySelectorAll('#case-network g[data-selected-node]').length===9"),'initial network before calculation');
 assert.equal(await evaluate(c,"document.querySelectorAll('#notes,#toggle-notes,#print').length"),0);
 const posts=()=>c.events.filter(e=>e.method==='Network.requestWillBeSent'&&e.params.request.method==='POST'&&e.params.request.url.endsWith('/api/run')).length;
 assert.equal(posts(),0);await snap(c,'01_preview.png');
 await evaluate(c,"document.querySelector('#calculate').click()");
 await until(async()=>{assert.equal(await evaluate(c,"document.querySelector('#run-status').classList.contains('error')"),false);return evaluate(c,"document.querySelector('#analysis').hidden===false");},'fifteen real calculation');
 const selected=await evaluate(c,ui+'.presentationState().current.job_id');
 assert.equal(await evaluate(c,doc+".querySelectorAll('#node-table tbody tr').length"),9);
 await snap(c,'02_nodes.png');
 await evaluate(c,doc+".querySelector('button[data-node-index]').click()");await until(()=>evaluate(c,doc+".querySelectorAll('#node-detail > table:first-of-type tbody tr').length===2"),'node detail');
 await evaluate(c,"document.querySelector('[data-step=edges]').click()");
 assert.equal(await evaluate(c,doc+".querySelectorAll('#edge-table tbody tr').length"),6);
 assert.equal(await evaluate(c,doc+".querySelector('[data-edge]').textContent.includes('K_')"),false);
 await evaluate(c,doc+".querySelector('[data-edge]').click()");await until(()=>evaluate(c,doc+".querySelectorAll('#edge-detail tbody tr').length===2"),'edge detail');
 await until(()=>evaluate(c,"[..."+doc+".querySelectorAll('#edge-charts img')].every(img=>img.complete&&img.naturalWidth>0)"),'edge chart images');
 const chartSizes=await evaluate(c,"[..."+doc+".querySelectorAll('#edge-charts img')].map(img=>{const r=img.getBoundingClientRect();return {x:r.x,y:r.y,width:r.width,height:r.height};})");
 assert(chartSizes[1].x>chartSizes[0].x,'Desktop edge charts must be side by side');assert(chartSizes.every(r=>r.height<=360.1),'Edge charts must remain compact');
 await evaluate(c,doc+".querySelector('#edge-charts').scrollIntoView()");await snap(c,'03_edges.png');
 await evaluate(c,"document.querySelector('[data-step=paths]').click()");await until(()=>evaluate(c,doc+".querySelectorAll('#path-table tbody tr').length===3"),'paths');
 await evaluate(c,doc+".querySelector('[data-path]').click()");await until(()=>evaluate(c,doc+".querySelectorAll('#path-detail tbody tr').length===2"),'path detail');await snap(c,'04_paths.png');
 await evaluate(c,"document.querySelector('[data-step=shared]').click();scrollTo(0,0)");
 await until(()=>evaluate(c,"document.querySelector('#case').value==='capabilities'&&!document.querySelector('#calculate').disabled"),'shared preview');
 await until(()=>evaluate(c,"document.querySelectorAll('#case-network g[data-selected-node]').length===7"),'shared network before calculation');
 assert.equal(await evaluate(c,"document.querySelector('#analysis').hidden"),true);assert.equal(posts(),1);
 await evaluate(c,"document.querySelector('#calculate').click()");await until(async()=>{if(await evaluate(c,"document.querySelector('#run-status').classList.contains('error')"))throw Error(await evaluate(c,"document.querySelector('#run-status').textContent"));return evaluate(c,"document.querySelector('#analysis').hidden===false");},'shared real calculation');
 const shared=await evaluate(c,ui+'.presentationState().current.job_id');assert.notEqual(shared,selected);
 assert.equal(await evaluate(c,doc+".querySelectorAll('#node-table tbody tr').length"),7);
 assert.equal(await evaluate(c,doc+".body.classList.contains('report-graph')"),true);await snap(c,'05_shared.png');
 assert.equal(await evaluate(c,doc+".querySelector('#binding').textContent.includes('结果任务')"),false);
 assert.equal(await evaluate(c,doc+".querySelector('#binding').textContent.includes('60343bd')"),false);
 assert.equal(await evaluate(c,doc+".querySelector('#model-select').closest('label').hidden"),true);
 await until(()=>evaluate(c,"['侦察','决策','打击'].every(word=>"+doc+".querySelector('#network').textContent.includes(word))"),'updated network terminology');
 await evaluate(c,"[..."+doc+".querySelectorAll('[data-node-index]')].find(b=>b.textContent.includes('C_shared')).click()");
 await until(()=>evaluate(c,doc+".querySelectorAll('#node-detail > table:nth-of-type(2) tbody tr').length>=6"),'shared downstream SE table');
 for(const member of ['F1','F2','F3'])assert(await evaluate(c,doc+".querySelector('#node-detail').textContent.includes('"+member+"')"));
 await evaluate(c,"document.querySelector('[data-step=structure]').click()");await until(()=>evaluate(c,doc+".querySelectorAll('#structure-table tbody tr').length===7"),'structure');
 await evaluate(c,"document.querySelector('[data-step=audit]').click()");await until(()=>evaluate(c,doc+".body.dataset.reportTab==='audit'&&"+doc+".querySelectorAll('#audit-details table').length===2"),'detailed audit');assert.equal(posts(),2);
 assert.equal(await evaluate(c,doc+".querySelector('#audit-details table').querySelectorAll('tbody tr').length"),6);
 assert(await evaluate(c,doc+".querySelector('#audit-details').textContent.includes('不是实际预测误差')"));
 await evaluate(c,"document.querySelector('.result-heading').scrollIntoView()");await snap(c,'07_audit.png');
 await c.send('Page.reload');await until(()=>evaluate(c,"document.querySelector('#analysis')?.hidden===false"),'restore without calculation');assert.equal(posts(),2);
 assert.equal(await evaluate(c,ui+'.presentationState().current.job_id'),shared);
 await evaluate(c,"document.querySelector('[data-step=nodes]').click();document.querySelector('#case').value='selected';document.querySelector('#case').dispatchEvent(new Event('change'))");
 await until(()=>evaluate(c,"document.querySelector('#analysis').hidden===false"),'restore selected case');assert.equal(await evaluate(c,ui+'.presentationState().current.job_id'),selected);assert.equal(posts(),2);
 await c.send('Emulation.setDeviceMetricsOverride',{width:390,height:844,deviceScaleFactor:1,mobile:true});await evaluate(c,'scrollTo(0,0)');
 assert(await evaluate(c,'document.documentElement.scrollWidth<=innerWidth+1'));await snap(c,'06_mobile.png');
 const errors=c.events.filter(e=>e.method==='Runtime.exceptionThrown');assert.deepEqual(errors,[]);
 const result={status:'passed',method:'isolated_headless_Edge_CDP',selected_job:selected,shared_job:shared,run_posts:posts(),checks:['preview without calculation','no speaker notes','nine-node fifteen case','node edge path details','human-readable edge labels','shared case hides stale results','seven-node shared capability','structure and audit','reload and case restore without recomputation','mobile no page overflow','no uncaught JS errors']};
 await fs.writeFile(path.join(output,'verification.json'),JSON.stringify(result,null,2)+'\n');console.log(JSON.stringify(result));
}finally{if(endpoint){try{const control=await connect(endpoint);await control.send('Browser.close');}catch{}}if(child.exitCode===null)child.kill();for(const ws of sockets)if(ws.readyState===WebSocket.OPEN)ws.close();}
