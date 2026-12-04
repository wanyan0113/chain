const assert=require('node:assert/strict');
const graph=require('../excel_entry/experiment_graph.js');
const source={selected:[
 {id:'c1',task:'T1',stages:[{activity:'observe',members:['sensor']},{activity:'decide',members:['controller']},{activity:'act',members:['a1']}]},
 {id:'c2',task:'T2',stages:[{activity:'observe',members:['sensor']},{activity:'decide',members:['other']},{activity:'act',members:['a2']}]}],
 members:[{id:'controller',attributes:{physical_id:'p1'}},{id:'a1',attributes:{physical_id:'p1'}}],
 network:{relations:[{kind:'parallel',chains:['c1','c2']}]}};
const before=JSON.stringify(source),m=graph.model(source);
assert.equal(m.nodes.filter(n=>n.kind==='task').length,2);
assert.equal(m.nodes.filter(n=>n.kind!=='task').length,6);
assert.equal(m.edges.filter(e=>e.kind==='sequence').length,4);
assert.equal(m.edges.filter(e=>e.kind==='completion').length,2);
assert.equal(m.edges.filter(e=>e.kind==='reuse'&&e.label==='sensor').length,1);
assert.equal(m.edges.filter(e=>e.kind==='physical'&&e.label==='p1').length,1);
assert.equal(m.edges.filter(e=>e.kind==='parallel').length,1);
assert.equal(JSON.stringify(source),before);
assert.equal(graph.memberLabel(source,'controller'),'成员#p1');
assert.equal(graph.memberLabel(source,'a1'),'成员#p1');
const identityModel=graph.model(source);
assert.equal(identityModel.nodes.find(n=>n.candidate==='c1'&&n.stage===1).label,'成员#p1（controller）');
assert.equal(identityModel.nodes.find(n=>n.candidate==='c1'&&n.stage===2).label,'成员#p1（a1）');
assert.equal(identityModel.nodes.filter(n=>n.candidate==='c1'&&n.kind!=='task').length,3);
const separate=structuredClone(source);separate.network.relations=[];separate.selected[1].stages[0].members=['newSensor'];
assert.equal(graph.model(separate).edges.filter(e=>['parallel','reuse'].includes(e.kind)).length,0);
const malicious=structuredClone(source);malicious.selected[0].stages[0].members=['<script>alert(1)</script>'];
assert.ok(graph.svgText(malicious).includes('&lt;script&gt;'));
assert.ok(!graph.svgText(malicious).includes('<script>'));
assert.equal(graph.svgText({selected:[]}), '');
const long=structuredClone(source);
long.members.push({id:'sensor',attributes:{physical_id:'physical-sensor'}});
assert.equal(graph.memberLabel(long,'sensor'),'sensor');
long.selected[0].stages[0].members=['Long-member-identifier-for-layout-check'];
const fitted=graph.model(long);
for(const n of fitted.nodes.filter(n=>n.kind!=='task')){
 assert.ok(n.x-n.width/2>=0&&n.x+n.width/2<=fitted.width);
 assert.ok(n.width>=Array.from(n.label).reduce((sum,c)=>sum+(c.charCodeAt(0)>255?11:7.5),0)+32);
}
assert.ok(!graph.svgText(source).includes('width="114"'));
console.log('Graph data semantics and escaping passed.');
