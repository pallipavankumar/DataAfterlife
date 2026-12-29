import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {reachable,preview,recordGraph,positions,nodeTone} from '../src/graph.js';
import {routeHash} from '../src/api.js';
const workflow=JSON.parse(readFileSync(new URL('../src/workflow.json',import.meta.url),'utf8'));
test('F6 highlights the rejection and the downstream stock commitment only',()=>{
 const graph=preview(workflow,'CONFIRM_ORDER');
 assert.deepEqual(graph.nodes.filter(n=>n.affected).map(n=>n.id),['CONFIRM_ORDER','COMMIT_STOCK']);
 assert.deepEqual(graph.nodes.map(n=>nodeTone(n,graph)),['design','design','design','fault','impact']);
 assert.equal(preview(workflow,'').affected_count,0);
 assert.equal(preview(workflow,'CAPTURE_PAYMENT').affected_count,3);
 assert.equal(workflow.nodes.some(n=>'state' in n),false);
});
test('edges support branching, reverse traversal and disconnected steps',()=>{
 const edges=[['C','D'],['A','B'],['A','C'],['B','D']].map(([source,target])=>({source,target}));
 assert.deepEqual(new Set(reachable(edges,'A')), new Set(['B','C','D']));
 assert.deepEqual(new Set(reachable(edges,'D',true)), new Set(['A','B','C']));
 assert.deepEqual(reachable(edges,'Z'),[]);
});
test('records group by service AND identity, retaining acknowledgement evidence',()=>{
 const input={...workflow,nodes:workflow.nodes.map((n,i)=>({...n,affected:i>=3,record:{record_id:'same',evidence:i===0?'step_acknowledged':'expected_identity_only'}}))};
 const view=recordGraph(input);
 assert.equal(view.nodes.length,8);assert.equal(view.edges.length,5);
 const order=view.nodes.find(n=>n.kind&&n.service==='order');
 assert.equal(order.record.evidence,'step_acknowledged');
 assert.equal(order.affected,true);
 assert.equal(view.edges.filter(e=>e.target===order.id).length,2);
 assert.equal(input.nodes[1].id,'RESERVE_STOCK');
 assert.equal(recordGraph({...input,nodes:input.nodes.map(n=>({...n,record:null}))}).edges.length,0);
});
test('live graph keeps unknowns distinct from acknowledged steps',()=>{
 const n={id:'RESERVE_STOCK',state:'UNKNOWN',affected:false};
 assert.equal(nodeTone(n,{}),'attention');
 assert.equal(nodeTone({...n,state:'SUCCEEDED'},{}),'ok');
 assert.equal(nodeTone({...n,state:'SUCCEEDED'},{failed_step:n.id}),'fault');
});
test('both layouts position all nodes distinctly inside the canvas',()=>{
 for(const narrow of [false,true])for(const records of [false,true]){
  const graph=preview(workflow,'CONFIRM_ORDER');
  const data=records?recordGraph(graph):graph;
  const pos=positions(data.nodes,records,narrow);
  assert.equal(new Set(Object.values(pos).map(p=>p.x+','+p.y)).size,data.nodes.length);
  for(const p of Object.values(pos))assert.ok(p.x>0&&p.x<100&&p.y>0&&p.y<100);
 }
 assert.deepEqual(routeHash('#dependencies/abc'),{page:'dependencies',id:'abc'});
});

import {network,networkLayout,pointAfterDrag} from '../src/graph.js';
test('network preserves workflow and branches to shared service records',()=>{
 const graph=preview(workflow,'CONFIRM_ORDER'),combined=network(graph);
 assert.equal(combined.nodes.length,8);
 assert.deepEqual(combined.edges.filter(e=>!e.reference),workflow.edges);
 assert.equal(combined.edges.filter(e=>e.reference).length,5);
 for(const narrow of [true,false]){
   const layout=networkLayout(combined.nodes,narrow);
   assert.equal(new Set(Object.values(layout).map(p=>p.x+','+p.y)).size,8);
 }
 assert.equal(graph.nodes.length,5);
});
test('drag is zoom-aware and bounded',()=>{
 const p={x:50,y:50};
 assert.deepEqual(pointAfterDrag(p,100,40,1000,400,2),{x:55,y:55});
 const edge=pointAfterDrag(p,-10000,15000,1000,400,1);
 assert.ok(edge.x>0 && edge.y<90);
 assert.deepEqual(p,{x:50,y:50});
});

