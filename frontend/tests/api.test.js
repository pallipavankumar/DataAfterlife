import test from 'node:test';
import assert from 'node:assert/strict';
import {ApiError,call,canExecute,routeHash,fmtMoney,newKey,pct} from '../src/api.js';
const batch={incident_id:'i',fresh:true,snapshot_stable:true,snapshot_hash:'a'.repeat(64)};
const candidate={status:'ELIGIBLE'};
const incident={incident_id:'i',status:'OPEN'};
test('approval requires all local preconditions',()=>{
  assert.equal(canExecute(batch,candidate,incident,'demo'),true);
  for(const b of [{...batch,fresh:false},{...batch,snapshot_stable:false},{...batch,snapshot_hash:null},{...batch,incident_id:'different'}])assert.equal(canExecute(b,candidate,incident,'demo'),false);
  for(const c of [{status:'REJECTED'},{status:'STALE'},{status:'ELIGIBLE',execution_run_id:'existing'}])assert.equal(canExecute(batch,c,incident,'demo'),false);
  for(const i of [null,{...incident,status:'RESOLVED'},{...incident,status:'UNKNOWN'}])assert.equal(canExecute(batch,candidate,i,'demo'),false);
  assert.equal(canExecute(batch,candidate,incident,''),false);
  assert.equal(canExecute(batch,candidate,incident,'demo',true),false);
});
test('hash routing and unknown values',()=>{assert.deepEqual(routeHash('#incidents/abc'),{page:'incidents',id:'abc'});assert.equal(routeHash('#not-a-view').page,'home');assert.equal(pct(null),'—');assert.match(fmtMoney(10000),/100/);assert.notEqual(newKey(),newKey())});
test('API passes token only via request header and serializes approval',async()=>{const original=globalThis.fetch;try{globalThis.fetch=async(path,options)=>{assert.equal(path,'/execute');assert.equal(options.headers['X-Admin-Token'],'demo');assert.deepEqual(JSON.parse(options.body),{plan_id:'p',expected_snapshot_version:batch.snapshot_hash});return new Response('{"state":"QUEUED"}',{status:202})};assert.equal((await call('/execute',{token:'demo',method:'POST',body:{plan_id:'p',expected_snapshot_version:batch.snapshot_hash}})).state,'QUEUED')}finally{globalThis.fetch=original}});
test('503 readiness is explicitly distinguished from request failures',async()=>{const original=globalThis.fetch;try{globalThis.fetch=async()=>new Response('{"status":"degraded","stores":[]}',{status:503});assert.equal((await call('/health/ready',{allow503:true})).status,'degraded');await assert.rejects(()=>call('/health/ready'),e=>e instanceof ApiError&&e.status===503);globalThis.fetch=async()=>new Response('{"detail":{"code":"STALE","message":"Snapshot changed"}}',{status:409});await assert.rejects(()=>call('/execute'),e=>e.code==='STALE')}finally{globalThis.fetch=original}});

test('research route resolves the measured experiment view',()=>{assert.deepEqual(routeHash('#research'),{page:'research',id:null})});
test('faculty demo route and research evidence link resolve',()=>{assert.deepEqual(routeHash('#faculty'),{page:'faculty',id:null});assert.deepEqual(routeHash('#research/abc'),{page:'research',id:'abc'})});
