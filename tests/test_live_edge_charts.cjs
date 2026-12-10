const assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm');
const source=fs.readFileSync('excel_entry/edge_analysis_lab.js','utf8');
const elements=new Map(),notes=new Map();
const ctx={$:id=>{if(!elements.has(id))elements.set(id,{remove(){elements.delete(id)}});return elements.get(id)},esc:s=>String(s).replaceAll('&','&amp;').replaceAll('<','&lt;'),displayNode:id=>id,snapshotChart:(id,matches,note)=>{elements.get(id).hidden=!matches;notes.set(id,note)}};
vm.createContext(ctx);vm.runInContext(source.slice(source.indexOf('function liveEdgeCharts('),source.indexOf('function renderEdges(')),ctx);
const row=(fraction,loss)=>({feeder:'D101',receiver:'A68',fraction,mean_loss:loss,covered_mean_loss:loss/2});
const model={rankings:[row(0,.14),row(.5,.07),row(1,0)],covered_rankings:[row(0,.14),row(.5,.07),row(1,0)]};
function svg(id){return decodeURIComponent(elements.get(id).src.split(',').slice(1).join(','))}
ctx.liveEdgeCharts(model,.5,false,[model.rankings[1]],'mean_loss',['A','B']);
assert(svg('ranking-chart').includes('0.0700'));assert(!svg('ranking-chart').includes('0.1400'));assert(svg('ranking-chart').includes('50%'));
ctx.liveEdgeCharts(model,.5,true,[model.covered_rankings[1]],'covered_mean_loss',['A']);
assert(svg('ranking-chart').includes('0.0350'));assert(svg('response-chart').includes('训练覆盖内共同基准 1 个'));assert.equal(elements.get('ranking-chart').hidden,false);
ctx.liveEdgeCharts({rankings:[],covered_rankings:[]},0,true,[],'covered_mean_loss',[]);
assert(svg('ranking-chart').includes('不能生成排名'));assert(svg('response-chart').includes('没有可用响应数据'));
console.log('Live edge charts passed: fraction, covered values, sample scope, empty data.');
