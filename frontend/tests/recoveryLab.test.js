import test from 'node:test';
import assert from 'node:assert/strict';
import {campusPlan,planLab,compareRecords,references} from '../src/recoveryLab.js';
import {parseData,profile,catalogFor} from '../src/datasets.js';
import {routeHash} from '../src/api.js';
const flatten=plan=>plan.tables.flatMap(t=>t.rows.map((value,index)=>({run:'test',table:t.name,index,value})));
test('campus lab plans one real deletion and four linked records',()=>{
  const p=campusPlan(),snapshot=flatten(p);
  assert.equal(snapshot.length,8);assert.deepEqual(p.positions,[0]);assert.equal(p.target,'students');assert.equal(p.operation,'DELETE');assert.equal(p.linked,4);
  assert.equal(references(snapshot,p.links).reduce((n,r)=>n+r.broken,0),0);
  const current=snapshot.filter(r=>r.table!==p.target||!p.positions.includes(r.index));
  assert.deepEqual(compareRecords(current,snapshot),{missing:1,changed:0,added:0,exact:false,current:7,original:8});
  assert.equal(references(current,p.links).reduce((n,r)=>n+r.broken,0),2);
  assert.equal(compareRecords([...current,snapshot.find(r=>r.table==='students'&&r.index===0)],snapshot).exact,true);
});
test('record identities preserve duplicates and verification checks content types',()=>{
  const rows=[0,1].map(index=>({run:'test',table:'a',index,value:{id:'001',score:0,meta:[{x:true}]}}));
  const current=structuredClone(rows);current[1].value.score='0';
  assert.equal(compareRecords(current,rows).changed,1);assert.equal(compareRecords(current,rows).exact,false);
  assert.equal(compareRecords([rows[1]],rows).missing,1);
  assert.equal(compareRecords([...rows,{...rows[1],index:2}],rows).added,1);
  assert.equal(compareRecords(structuredClone(rows).reverse(),rows).exact,true);
});
test('arbitrary dataset update maps matching identities without altering original input',()=>{
  const tables=parseData('sales.csv','sku,qty\n001,3\n001,3\n002,5');
  const prof=new Map(tables.map(t=>[t.name,profile(t)]));
  const catalog=catalogFor(tables,prof,[],new Map());
  const rows={sales:tables[0].rows};
  const p=planLab(catalog,rows,"UPDATE sales SET qty=8 WHERE sku='001';");
  assert.deepEqual(p.positions,[0,1]);assert.deepEqual(p.patch,{qty:8});assert.equal(rows.sales[0].qty,'3');
  assert.throws(()=>planLab(catalog,rows,'DELETE FROM sales;'),/matching condition/);
  assert.throws(()=>planLab(catalog,rows,"DELETE FROM sales WHERE sku='no match';"),/No records/);
  assert.deepEqual(routeHash('#lab/abc'),{page:'lab',id:'abc'});
});
