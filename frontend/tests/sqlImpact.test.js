import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {DatabaseSync} from 'node:sqlite';
import {analyzeChange,graphLayout} from '../src/sqlImpact.js';
import {parseChange,quote} from '../src/sqlParser.js';
import {routeHash} from '../src/api.js';
const load=file=>JSON.parse(readFileSync(new URL('../src/'+file,import.meta.url),'utf8'));
const catalog=load('schema-example.json'),rows=load('shop-rows.json');
const review=sql=>analyzeChange(sql,catalog,rows);
const proposed='DELETE FROM orders WHERE order_id = 1001;';
test('matches the selected order and traces both indirect branches once',()=>{
  assert.equal(routeHash('#sql').page,'sql');
  const original=structuredClone(rows),r=review(proposed);
  assert.equal(r.changes.length,1);
  assert.equal(r.related,5);
  assert.equal(r.blockers.length,3);
  assert.deepEqual(r.context,{orders:1,customers:1,gross:249900,refunded:50000,net:199900});
  assert.equal(r.counts.length,6);
  assert.equal(r.score,90);
  assert.deepEqual(rows,original);
  const {positions}=graphLayout(r.counts,r.edges);
  assert.equal(positions.get('refunds').level,2);
  assert.equal(positions.get('payments').level,1);
});
test('business rules can block a cancellation even when keys remain valid',()=>{
  const r=review("UPDATE orders SET status = 'CANCELLED' WHERE order_id=1002");
  assert.equal(r.blockers.length,0);
  assert.equal(r.warnings.length,2);
  assert.equal(r.changes[0].after.status,'CANCELLED');
  assert.equal(rows.orders[1].status,'CONFIRMED');
});
test('quotes, null handling, named schema and AND filters',()=>{
  const r=review("UPDATE main.shipments SET tracking_code='A; B''s' WHERE tracking_code IS NULL AND shipment_id >= 802;");
  assert.equal(r.changes.length,1);
  assert.equal(r.changes[0].after.tracking_code,"A; B's");
  assert.equal(r.verdict,'Sample checks passed');
  assert.equal(review("delete from shipments where tracking_code is not null").changes.length,1);
  assert.equal(review('DELETE FROM "orders" WHERE order_id=9999;').verdict,'No matches');
  assert.equal(review('DELETE FROM orders').score,100);
  assert.equal(quote('foo"bar'),'"foo""bar"');
});
test('no simulation on an external schema, even a byte-for-byte copy of the shop catalog',()=>{
  const r=analyzeChange(proposed,structuredClone(catalog));
  assert.equal(r.verdict,'Schema only');
  for(const key of ['context','changes','related'])assert.equal(r[key],null);
  assert.ok(r.counts.every(c=>c.count===null));
  assert.equal(r.counts.length,6);
});
test('no unsupported expressions, comments, identifiers or extra commands are accepted',()=>{
  for(const sql of ['','DELETE FROM absent','DELETE FROM orders WHERE qty = 1','DELETE FROM other.orders',
    'DELETE FROM orders; DELETE FROM orders','DELETE FROM orders WHERE order_id = NULL',
    'UPDATE orders SET order_id = order_id + 2','UPDATE orders SET status=1',
    "UPDATE orders SET status='OK',status='PENDING'",'DELETE FROM orders -- comment',
    'DELETE FROM orders WHERE order_id=1 OR order_id=2','UPDATE orders SET amount_minor=10.25',
    'DELETE FROM orders WHERE order_id IN (1,2)','DELETE FROM orders WHERE order_id=9999999999999999999',
    'DELETE FROM orders WHERE '+ ' '.repeat(4100),'DELETE FROM orders WHERE order_id = 1; junk']){
      assert.throws(()=>review(sql),Error,sql);
  }
});
test('composite relationships and duplicates use the complete key',()=>{
  assert.equal(review("DELETE FROM order_items WHERE order_id=1001 AND sku='HEADSET-01'").related,1);
  assert.equal(review("UPDATE order_items SET sku='PHONE-01', order_id=1002 WHERE order_id=1001").blockers.length,2);
  assert.equal(review('UPDATE orders SET amount_minor = NULL WHERE order_id = 1004').blockers.length,1);
  assert.ok(review('UPDATE payments SET order_id = 9999 WHERE payment_id=501').blockers.length);
});
test('cyclic schemas terminate and quoted names resolve exactly',()=>{
  const c={schema:'main',tables:['left a','right b'].map(name=>({name,columns:[{name:'id'}],primary_key:['id']})),
    edges:[['left a','left a'],['right b','left a'],['left a','right b']].map(([source,target])=>({source,target,columns:['id'],target_columns:['id']}))};
  const r=analyzeChange('DELETE FROM "left a" WHERE id = 1',c);
  assert.equal(r.counts.length,2);
  assert.equal(graphLayout(r.counts,r.edges).positions.size,2);
  assert.throws(()=>parseChange('DELETE FROM "LEFT A"',c));
});

// Only the hard-coded test cases below are executed, on a disposable in-memory database.
test('sample match counts and constraints agree with SQLite on reference cases',()=>{
  const db=new DatabaseSync(':memory:');
  try{
    const fixture=readFileSync(new URL('../../backend/app/schema_example.py',import.meta.url),'utf8').split('DDL = """')[1].split('"""')[0];
    db.exec('PRAGMA foreign_keys=ON;'+fixture);
    for(const [name,items] of Object.entries(rows)){
      for(const row of items){
        const values=Object.values(row);
        db.prepare('INSERT INTO '+quote(name)+' ('+Object.keys(row).map(quote)+') VALUES ('+values.map(()=>'?')+')').run(...values);
      }
    }
    for(const statement of [proposed,'DELETE FROM orders WHERE order_id=1004;',
        "UPDATE shipments SET tracking_code='DEMO-802' WHERE shipment_id=802;",
        "UPDATE orders SET status='CANCELLED' WHERE order_id=1002;",
        'UPDATE orders SET customer_id=9999 WHERE order_id=1003;',
        'DELETE FROM orders;', 'DELETE FROM shipments WHERE tracking_code IS NULL',
        "UPDATE order_items SET sku='PHONE-01' WHERE order_id=1001;"]){
      db.exec('SAVEPOINT example');
      const result=review(statement);
      if(result.blockers.length)assert.throws(()=>db.prepare(statement).run(),/constraint failed/i);
      else assert.equal(db.prepare(statement).run().changes,result.changes.length);
      db.exec('ROLLBACK TO example; RELEASE example;');
    }
    assert.equal(db.prepare('SELECT COUNT(*) AS n FROM orders').get().n,4);
  }finally{db.close()}
});

