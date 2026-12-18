const assert=require('node:assert/strict');
const {state}=require('../excel_entry/formation_propagation.js');
const data={nodes:[{id:'r',member:'mr',task:'T1',role:'insight'},{id:'d',member:'md',task:'T1',role:'coordination'},{id:'a',member:'ma',task:'T1',role:'manifestation'}],curves:{grid_x:[0,30,100],series:[
 {task_id:'T1',model:'delta',group:'normal',source_role:'insight',baseline_source:100,baseline_target:60,grid_y:[-1,18,60],intermediate_outputs:{d:[-2,24,80]},inside_affected_training_support:[false,true,false]},
 {task_id:'T1',model:'delta',group:'normal',source_role:'coordination',baseline_source:80,baseline_target:60,grid_y:[-3,22.5,75],intermediate_outputs:{},inside_affected_training_support:[false,true,false]}]}};
const recon=state(data,'T1','delta','normal','insight',30);
assert.deepEqual(recon.nodes.map(n=>n.current),[30,24,18]);
assert.deepEqual(recon.nodes.map(n=>n.baseline),[100,80,60]);
assert.equal(recon.nodes[1].isSource,false);assert.equal(recon.nodes[1].affected,true);
const decision=state(data,'T1','delta','normal','coordination',30);
assert.deepEqual(decision.nodes.map(n=>n.current),[100,30,22.5]);
assert.equal(decision.nodes[0].affected,false);assert.equal(decision.suspendedIncoming,true);
const outside=state(data,'T1','delta','normal','insight',0);
assert.equal(outside.supported,false);assert.equal(outside.nodes[2].current,-1);assert.equal(outside.nodes[2].outsideRange,true);
assert.throws(()=>state(data,'T1','delta','normal','insight',15),/扫描点/);
assert.throws(()=>state(data,'T1','delta','normal','manifestation',30),/起点/);
const incomplete=structuredClone(data);delete incomplete.curves.series[0].intermediate_outputs.d;
assert.throws(()=>state(incomplete,'T1','delta','normal','insight',30),/缺少/);
console.log('Propagation display: intermediate node, unchanged upstream, real baseline, no negative clipping, and missing-point rejection passed.');
