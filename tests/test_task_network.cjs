const assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm');
const source=fs.readFileSync('excel_entry/edge_analysis_lab.js','utf8');
const code=source.slice(source.indexOf('function network('),source.indexOf('function showSource('));
const context={document:{body:{classList:{contains:()=>false}}},esc:v=>String(v).replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c])),displayNode:String,friendlyLabel:String};
vm.createContext(context);vm.runInContext(code,context);
const nodes=['O1','O2','O3','C','F1','F2','F3'].map(id=>({id,label:id}));
const contexts=[1,2,3].map(i=>({task:'T'+i,edges:[['O'+i,'C'],['C','F'+i]]}));
const edges=contexts.flatMap(c=>c.edges.map(([feeder,receiver])=>({feeder,receiver})));
const model={nodes,edges,route_criticality:{route_scope:'task_bound',contexts}};
function taskColors(svg){return [...svg.matchAll(/<path data-skip="[^"]*" data-task="([^"]*)"[^>]*stroke="([^"]*)"/g)];}
const paths=taskColors(context.network(model));assert.equal(paths.length,6);
for(const task of ['T1','T2','T3']){const own=paths.filter(p=>p[1]===task);assert.equal(own.length,2);assert.equal(new Set(own.map(p=>p[2])).size,1);}
assert.equal(new Set(paths.map(p=>p[2])).size,3);
assert.equal((context.network(model).match(/<g data-selected-node=/g)||[]).length,7);
const preview={nodes,edges,edge_tasks:contexts.flatMap(c=>c.edges.map(([feeder,receiver])=>({feeder,receiver,tasks:[c.task]})))};
assert.deepEqual(taskColors(context.network(preview)).map(p=>p[1]),paths.map(p=>p[1]));
assert(taskColors(context.network({nodes,edges})).every(p=>p[1]===''));
console.log('Task graph passed: seven shared identities; each task keeps one color on both edges; preview and result bindings agree.');
