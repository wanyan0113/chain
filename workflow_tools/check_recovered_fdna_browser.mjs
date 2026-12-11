// Isolated headless Edge: real recovery import, explicit review and FDNA evaluation.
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
async function downloadBundle(c,id,name){const value=await evaluate(c,`fetch(document.querySelector('#${id}').href).then(async r=>{if(!r.ok)throw Error(r.status);const bytes=new Uint8Array(await r.arrayBuffer());let text='';for(let i=0;i<bytes.length;i+=32768)text+=String.fromCharCode(...bytes.subarray(i,i+32768));return btoa(text);})`);const bytes=Buffer.from(value,'base64');assert.equal(bytes.subarray(0,2).toString(),'PK');await fs.writeFile(path.join(output,name),bytes);}
async function finished(c,label){await until(async()=>{const r=await evaluate(c,"({disabled:document.querySelector('#import').disabled,error:document.querySelector('#status').className==='error',text:document.querySelector('#status').textContent})");if(r.error)throw Error(r.text);return !r.disabled;},label,300000);}
try {
 assert(options['--recovery']);
 await until(()=>endpoint,'browser startup');const remote=new URL(endpoint),targets=await fetch(`http://${remote.host}/json/list`).then(r=>r.json());
 const c=await connect(targets.find(t=>t.type==='page').webSocketDebuggerUrl);await c.send('Page.enable');await c.send('Runtime.enable');await c.send('DOM.enable');
 await c.send('Emulation.setDeviceMetricsOverride',{width:1440,height:1050,deviceScaleFactor:1,mobile:false});
 await c.send('Page.navigate',{url:new URL('/recovery-fdna',base).href});
 await until(()=>evaluate(c,"!!document.querySelector('#source')"),'page ready');
 const root=await c.send('DOM.getDocument'),input=await c.send('DOM.querySelector',{nodeId:root.root.nodeId,selector:'#source'});
 await c.send('DOM.setFileInputFiles',{nodeId:input.nodeId,files:[path.resolve(options['--recovery'])]});
 await evaluate(c,"document.querySelector('#import').click()");await finished(c,'real recovery import and independent audit');
 assert.equal(await evaluate(c,"document.querySelectorAll('#nodes tbody tr').length"),9);
 assert(await evaluate(c,"document.querySelector('#score').textContent.includes('不输出')"));
 const pending=await evaluate(c,"fetch(document.querySelector('#report-download').href).then(r=>r.json()).then(r=>({status:r.status,score:r.weighted_effectiveness,rootCount:r.review.roots.length}))");
 assert.equal(pending.status,'blocked_pending_review');assert.equal(pending.score,null);assert.equal(pending.rootCount,7);
 await evaluate(c,"document.querySelector('#context').scrollIntoView()");await snap(c,'01_pending_context.png');
 await evaluate(c,"document.querySelector('#synthetic').click()");
 assert.equal(await evaluate(c,"document.querySelector('#results').hidden"),true);
 assert.equal(await evaluate(c,"document.querySelector('#report-download').hasAttribute('href')"),false);
 assert.equal(await evaluate(c,"document.querySelector('#synthetic-note').hidden"),false);
 await evaluate(c,"document.querySelector('#evaluate').click()");await finished(c,'reviewed FDNA calculation');
 const result=await evaluate(c,"fetch(document.querySelector('#report-download').href).then(r=>r.json()).then(r=>({status:r.status,score:r.weighted_effectiveness,audit:r.independent_verification,assumption:r.review.decision.status,comparison:r.comparison_with_fixed_assignment}))");
 assert.equal(result.status,'complete');assert(Math.abs(result.score-.7176666666666667)<1e-12);assert.equal(result.audit.maximum_error,0);
 assert.equal(result.assumption,'approved_assumption');assert.equal(result.comparison,'not_run');
 await downloadBundle(c,'bundle-download','recovery_snapshot.zip');
 await evaluate(c,"document.querySelector('#results').scrollIntoView()");await snap(c,'02_reviewed_result.png');
 assert.equal(await evaluate(c,"document.querySelector('#comparison-entry').hidden"),false);
 await evaluate(c,"document.querySelector('#prepare-comparison').click()");await finished(c,'fixed baseline and comparison review');
 assert.equal(await evaluate(c,"document.querySelectorAll('#baseline-tasks tbody tr').length"),3);
 assert(await evaluate(c,"document.querySelector('#comparison-score').textContent.includes('不输出')"));
 await evaluate(c,"globalThis.pendingComparison=document.querySelector('#comparison-review').value;document.querySelector('#synthetic-comparison').click()");
 assert.equal(await evaluate(c,"document.querySelector('#comparison-results').hidden"),true);
 assert.equal(await evaluate(c,"document.querySelector('#comparison-download').hasAttribute('href')"),false);
 await evaluate(c,"document.querySelector('#calculate-comparison').click()");await finished(c,'reviewed numerical comparison');
 const comparison=await evaluate(c,"fetch(document.querySelector('#comparison-download').href).then(r=>r.json()).then(r=>({status:r.status,fixed:r.fixed_weighted_output,recovered:r.recovered_weighted_output,gain:r.recovery_gain,rows:r.rows,audit:r.independent_verification}))");
 assert.equal(comparison.status,'complete');assert(Math.abs(comparison.gain-.219)<1e-12);
 assert(Math.abs(comparison.fixed-.49866666666666665)<1e-12);assert.equal(comparison.rows[0].fixed_fdna_state,null);
 assert.equal(comparison.rows[0].fixed_contribution,0);assert.equal(comparison.audit.scalar_maximum_error,0);
 assert.equal(await evaluate(c,"document.querySelectorAll('#comparison-rows tbody tr').length"),3);
 await downloadBundle(c,'comparison-bundle-download','comparison_snapshot.zip');
 await evaluate(c,"globalThis.goodComparison=document.querySelector('#comparison-review').value;document.querySelector('#comparison-results').scrollIntoView()");await snap(c,'04_comparison_result.png');
 await c.send('Emulation.setDeviceMetricsOverride',{width:390,height:844,deviceScaleFactor:1,mobile:true});
 const widths=await evaluate(c,"({width:innerWidth,scroll:document.documentElement.scrollWidth})");assert(widths.scroll<=widths.width,JSON.stringify(widths));await snap(c,'03_mobile_result.png');
 await evaluate(c,"document.querySelector('#comparison-results').scrollIntoView()");await snap(c,'05_mobile_comparison.png');
 // Keep duplicate review keys intact in the request so the server can reject them.
 await evaluate(c,"{const box=document.querySelector('#comparison-review');box.value='{\"format_version\":\"timed-fdna-comparison-review-1.0\",'+goodComparison.trim().slice(1);box.dispatchEvent(new Event('input'));document.querySelector('#calculate-comparison').click();}");
 await until(()=>evaluate(c,"!document.querySelector('#calculate-comparison').disabled&&document.querySelector('#status').className==='error'"),'duplicate comparison keys rejected');
 assert(await evaluate(c,"document.querySelector('#status').textContent.includes('JSON')"));
 assert.equal(await evaluate(c,"document.querySelector('#comparison-download').hasAttribute('href')"),false);
 assert.equal(await evaluate(c,"document.querySelector('#comparison-bundle-download').hasAttribute('href')"),false);
 await evaluate(c,"{const box=document.querySelector('#comparison-review');const r=JSON.parse(goodComparison);r.recovered_review_sha256='stale';box.value=JSON.stringify(r);box.dispatchEvent(new Event('input'));document.querySelector('#calculate-comparison').click();}");
 await until(()=>evaluate(c,"!document.querySelector('#calculate-comparison').disabled&&document.querySelector('#status').className==='error'"),'stale comparison review rejected',300000);
 assert(await evaluate(c,"document.querySelector('#status').textContent.includes('不一致')"));
 // Editing a review clears all old result links, then an altered binding is rejected server-side.
 await evaluate(c,"{const box=document.querySelector('#review');const r=JSON.parse(box.value);r.ledger_sha256='stale';box.value=JSON.stringify(r);box.dispatchEvent(new Event('input'));document.querySelector('#evaluate').click();}");
 await until(()=>evaluate(c,"!document.querySelector('#evaluate').disabled&&document.querySelector('#status').className==='error'"),'stale review rejection');
 assert.equal(await evaluate(c,"document.querySelector('#results').hidden"),true);
 assert.equal(await evaluate(c,"document.querySelector('#report-download').hasAttribute('href')"),false);
 assert.equal(await evaluate(c,"document.querySelector('#comparison-context').hidden"),true);
 assert.equal(await evaluate(c,"document.querySelector('#comparison-download').hasAttribute('href')"),false);
 assert(await evaluate(c,"document.querySelector('#status').textContent.includes('不一致')"));
 await evaluate(c,"{document.querySelector('#review').value='invalid';document.querySelector('#synthetic').click();}");
 assert(await evaluate(c,"document.querySelector('#status').textContent.includes('格式有误')"));
 assert.equal(c.events.filter(e=>e.method==='Runtime.exceptionThrown').length,0);
 await c.send('Page.navigate',{url:new URL('/physical-input',base).href});
 await until(()=>evaluate(c,"!!document.querySelector('a[href=\"/recovery-fdna\"]')"),'navigation link');
 const verification={status:'passed',pending,result,comparison,checks:['actual recovery scheduling audit','pending never scores','explicit synthetic review','independent scalar verification','fixed assignment availability','reviewed completion-gated comparison','absent output stays null','both snapshot ZIPs downloaded','comparison review duplicate keys rejected','stale comparison binding rejected','upstream edits clear comparison','old links cleared on review edits','stale binding rejected','malformed JSON handled','mobile containment','entry navigation','no unhandled JavaScript errors']};
 await fs.writeFile(path.join(output,'verification.json'),JSON.stringify(verification,null,2));console.log(JSON.stringify(verification));
}finally{for(const ws of sockets)ws.close();child.kill();}
