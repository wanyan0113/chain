// Exercise the actual presentation controller without launching a browser.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const html = fs.readFileSync('excel_entry/weekly_analysis.html', 'utf8');
const source = fs.readFileSync('excel_entry/weekly_analysis.js', 'utf8');
const chapters = [...html.matchAll(/data-step="([^"]+)"/g)].map(m => m[1]);
assert.deepEqual(chapters, ['nodes', 'edges', 'paths', 'structure', 'audit']);
assert(html.indexOf('id="selected-results"') > html.indexOf('id="analysis"'));
assert(html.includes('preset-reference'));

function controller(query = '') {
  const elements = new Map();
  const controls = chapters.map(id => ({dataset:{step:id},classList:{toggle(){}},setAttribute(){},removeAttribute(){}}));
  const frameDocument = {body:{scrollHeight:400},getElementById:()=>({value:'0',checked:false})};
  const state = {ready:true,busy:false,current:null};
  const api = {presentationState:()=>state,presentationTab:()=>{},presentationLoad:async()=>true,network:()=>''};
  const scheduled={};
  const el = id => {
    if (!elements.has(id)) elements.set(id, {style:{},value:'',textContent:'',className:'',hidden:false,addEventListener(){}});
    return elements.get(id);
  };
  Object.assign(el('analysis'), {contentDocument:frameDocument,contentWindow:{EdgeAnalysisUI:api}});
  const context = {URLSearchParams,location:{search:query},history:{replaceState(){}},
    document:{getElementById:el,querySelectorAll:s=>s==='[data-step]'?controls:[]},
    window:{addEventListener(){}},setInterval(fn){scheduled.tick=fn;},clearInterval(){},
    fetch:async()=>({ok:true,json:async()=>({request:{input:{model:{nodes:[],edges:[]}},config:{targets:{}}}})})};
  vm.runInNewContext(source, context);
  return {el,controls,state,api,tick:()=>scheduled.tick()};
}
(async()=>{
  const c = controller();
  assert.equal(c.el('page-count').textContent,'01 / 05');
  for(let i=1;i<5;i++) {
    c.el('next').onclick();
    assert.equal(c.el('page-count').textContent,`0${i+1} / 05`);
    assert.equal(c.controls.find(x=>x.dataset.step===chapters[i]).dataset.step,chapters[i]);
  }
  assert.equal(c.el('next').disabled,true);
  c.el('previous').onclick();
  assert.equal(c.el('chapter-title').textContent,'结构指标与功能对照');
  c.el('case').value='capabilities';await c.el('case').onchange();
  assert.equal(c.el('chapter-title').textContent,'结构指标与功能对照','case change must preserve chapter');
  const old = controller('?step=shared');
  assert.equal(old.el('case').value,'capabilities');
  assert.equal(old.el('chapter-title').textContent,'关键节点识别');
  const route = fs.readFileSync('excel_entry/route_criticality.js','utf8');
  assert(route.includes("section('route-comparison'"));
  assert(!route.includes("nodeHtml+='<details><summary>按初始静态排名"));
  assert(!html.includes('文献路线方法'));
  const legacy=controller();
  legacy.state.current={job_id:'a'.repeat(32),models:[{nodes:[],edges:[],route_criticality:{format_version:'capability-route-criticality-1.0'}}]};
  legacy.tick();
  assert.equal(legacy.el('analysis').hidden,true);
  assert(legacy.el('live-conclusion').textContent.includes('历史结果'));
  const shared=controller('?case=capabilities');let upgrades=0,runs=0;
  shared.state.current={job_id:'b'.repeat(32),models:[{nodes:[],edges:[],route_criticality:{format_version:'capability-route-criticality-1.1'}}]};
  shared.api.presentationUpgradeShared=async()=>{upgrades++;shared.state.busy=true;return true;};shared.api.presentationRun=()=>runs++;
  shared.tick();assert(shared.el('calculate').textContent.includes('加载新版'));
  await shared.el('calculate').onclick();assert.equal(upgrades,1);assert.equal(runs,0,'must not rerun old source');
  assert.equal(shared.el('analysis').hidden,true);
  console.log('Weekly navigation passed: five chapters, sequential controls, case retention, legacy link, reference placement and comparison section.');
})().catch(e=>{console.error(e);process.exitCode=1;});
