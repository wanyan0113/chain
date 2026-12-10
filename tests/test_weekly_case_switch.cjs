// Check the actual inline switch handler, including destination and restoration.
const assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm');
const source=fs.readFileSync('excel_entry/weekly_analysis.js','utf8');
const fn=source.slice(source.indexOf('function sectionSwitchers(){'),source.indexOf('function caseTitle('));
for(const chapter of ['edges','paths']){
 const elements=new Map();
 function element(){return {dataset:{},children:[],append(e){this.children.push(e)},before(e){elements.set(e.id,e)},getBoundingClientRect(){return {top:50}}};}
 const heading=element(),route=element();route.firstElementChild=element();route.querySelector=()=>heading;
 elements.set(chapter==='edges'?'route-edges':'route-paths',route);
 const calls=[],doc={createElement:element,getElementById:id=>elements.get(id)};
 const ctx={step:chapter,activeCase:'route_validation',pendingSection:null,frame:{contentDocument:doc,getBoundingClientRect:()=>({top:100})},caseTitle:n=>n,jobs:{selected:'cached'},changeCase:async n=>calls.push(n),$:()=>({scrollIntoView(){calls.push('run')}}),requestAnimationFrame:f=>f(),window:{scrollY:0,scrollTo:p=>calls.push(p.top)}};
 ctx.ui=()=>({presentationState:()=>({current:{models:[{nodes:Array(9),edges:Array(6),weights:{}}]}}),network:m=>{assert.equal(m.nodes.length,9);assert.equal(m.edges.length,6);return '<svg>three-task-chains</svg>';}});
 vm.createContext(ctx);vm.runInContext(fn,ctx);ctx.sectionSwitchers();
 const bar=elements.get('case-switch-'+chapter+'-functional');
 assert.equal(bar.children.length,1);assert.equal(bar.children[0].disabled,false);
 assert(bar.innerHTML.includes('功能退化表格和图片已隐藏'));
 const structure=elements.get('case-switch-'+chapter+'-structure');
 assert.equal(structure.children.length,1);
 assert.equal(structure.children[0].textContent,'冗余网 · 结构验证');
 (async()=>{await bar.children[0].onclick();assert.equal(calls[0],'selected');assert.equal(ctx.pendingSection.part,'functional');ctx.activeCase='selected';ctx.sectionSwitchers();assert.equal(ctx.pendingSection,null);assert(calls.includes(126));const diagram=bar.children.find(e=>e.className==='functional-case-network');assert(diagram,'Both chapters must show the selected case network');assert(diagram.innerHTML.includes('<svg>three-task-chains</svg>'));})().catch(e=>{console.error(e);process.exitCode=1});
}
const css=fs.readFileSync('excel_entry/edge_analysis_lab.css','utf8');
assert(css.includes('#panel-edges>:not(#route-edges)'));
assert(css.includes('#panel-paths>:not(#route-paths)'));
assert(fs.readFileSync('excel_entry/edge_analysis_lab.js','utf8').includes("classList.toggle('redundancy-structure-only',model.id==='route_validation')"));
console.log('Inline case switch: both chapters, cached destination, functional anchor and active buttons checked.');
