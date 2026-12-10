const assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm');
const source=fs.readFileSync('excel_entry/edge_analysis_lab.js','utf8');
const start=source.indexOf('async function upgradeSharedExample()');
const fn=source.slice(start,source.indexOf('async function runStructure()',start));
(async()=>{
 const config={targets:{F1:1,F2:1,F3:1},retained_fractions:[0,.5,1],primary_fraction:.5};
 const old={input:{id:'old',task_conditioning:null}}, calls=[],elements=new Map();
 const ctx={busy:false,source:old,preview:null,pendingImport:false,buildConfig:()=>config,setBusy:v=>{ctx.busy=v;},dirty:()=>calls.push('dirty'),status:(message,kind='')=>{el('status').className=kind;},$:id=>el(id),fillForm:c=>assert.equal(c,config),showSource:()=>{},api:async(url,request)=>{
  if(url.endsWith('/examples/capabilities'))return {request:{input:{id:'new',task_conditioning:{mode:'independent_task_inputs'}}}};
  assert(url.endsWith('/api/preview'));assert.equal(request.config,config);assert.equal(request.input.id,'new');return {source_sha256:'new-digest'};
 },run:async()=>{calls.push('run');assert.equal(ctx.preview.source_sha256,'new-digest');assert.equal(ctx.source.input.task_conditioning.mode,'independent_task_inputs');assert.equal(ctx.source.config,config);},BASE:'/analysis'};
 function el(id){if(!elements.has(id))elements.set(id,{});return elements.get(id);}
 vm.createContext(ctx);vm.runInContext(fn,ctx);assert.equal(await ctx.upgradeSharedExample(),true);assert(calls.includes('run'));assert.equal(old.input.task_conditioning,null);
 ctx.api=async()=>{throw Error('failed preview')};calls.length=0;assert.equal(await ctx.upgradeSharedExample(),false);assert(!calls.includes('run'));assert.equal(ctx.busy,false);
 console.log('Shared upgrade passed: latest task semantics, retained config, fresh preview, no stale rerun, recoverable error.');
})().catch(e=>{console.error(e);process.exitCode=1});
