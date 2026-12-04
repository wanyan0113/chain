const fs=require('fs'),vm=require('vm'),assert=require('assert');
const root='docs/task-flow/member-analysis-evidence/',read=n=>JSON.parse(fs.readFileSync(root+n,'utf8'));
const analysis=read('analysis.json'),recovery=read('recovery_comparison.json');
const elements=new Map(),element=id=>{if(!elements.has(id))elements.set(id,{value:'',checked:false,disabled:false,innerHTML:'',textContent:'',addEventListener(){}});return elements.get(id);};
const source={normal_job:'baseline',normal_source_hash:'a'.repeat(64),normal:{members:[],selected:[]},config:analysis.config,graph:read('functional_network.json'),recovery_supported:true,archived:{analysis,recovery}};
const context={document:{getElementById:element,querySelectorAll:()=>[]},location:{search:''},URLSearchParams,fetch:async()=>({ok:true,json:async()=>source}),ExperimentGraph:{mount(){}},setTimeout,console,Blob,URL};
vm.createContext(context);vm.runInContext(fs.readFileSync('excel_entry/member_analysis_lab.js','utf8'),context);
setImmediate(()=>{assert(element('metrics').textContent.includes('0.877667'));assert(element('ranking').innerHTML.includes('A68 / D101'));assert(element('recovery').innerHTML.includes('30.4'));assert(element('impact').textContent.includes('job-T14'));assert(element('status').textContent.includes('尚未现场重新计算'));assert.deepEqual(JSON.parse(element('config').value),analysis.config);console.log('Member analysis UI: archived metrics, physical identity, timed recovery and saved-result labels passed (DOM stub).');});
