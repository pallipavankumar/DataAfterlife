import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {impact,neighborhood,validateCatalog} from '../src/schema.js';
import {routeHash} from '../src/api.js';
const sample=JSON.parse(readFileSync(new URL('../src/schema-example.json',import.meta.url),'utf8'));
test('schema viewer uses actual foreign keys to separate direct and indirect impact',()=>{
  assert.equal(routeHash('#schema').page,'schema');
  const view=neighborhood(validateCatalog(sample),'orders');
  assert.deepEqual(view.parents.map(p=>p.name),['customers','warehouses']);
  assert.deepEqual(view.children.map(p=>p.name),['order_items','payments','shipments']);
  assert.deepEqual(new Set(view.affected),new Set(['order_items','payments','shipments','returns','refunds']));
  assert.deepEqual(neighborhood(sample,'returns').parents[0].keys[0].target_columns,['order_id','sku']);
});
test('same-name remote references, cycles and self links never cause false traversals',()=>{
  const data={schema:'public',edges:[{source:'a',target:'b'},{source:'b',target:'a'},
    {source:'a',target:'a'},{source:'c',target:'a',external:true,target_schema:'other'},
    {source:'a',target:'b'}]};
  assert.deepEqual(impact(data,'a'),['b']);
  const n=neighborhood(data,'a');
  assert.equal(n.self.length,1);
  assert.equal(n.parents.length,1);
  assert.equal(n.parents[0].keys.length,2);
  assert.equal(n.children.length,1);
});
test('invalid, misleading or oversized schema files are rejected',()=>{
  for(const bad of [null,{}, {...sample,edges:[{}]}, {...sample,tables:Array(201).fill(null)},
    {...sample,edges:[{...sample.edges[0],external:true}]},
    {...sample,tables:[sample.tables[0],sample.tables[0]]}]){
    assert.throws(()=>validateCatalog(bad));
  }
});

