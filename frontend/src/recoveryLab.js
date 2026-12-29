// A real, transactional database for isolated copies of imported records.
// No external services, PostgreSQL writes, or arbitrary SQL execution.
import {parseData,profile,suggestLinks,catalogFor,missing,validateSize} from './datasets.js';
import {analyzeChange} from './sqlImpact.js';

const DB='DataAfterlife-RecoveryLab-v1';
const STORES=['runs','records','snapshots'];
const request=req=>new Promise((resolve,reject)=>{req.onsuccess=()=>resolve(req.result);req.onerror=()=>reject(req.error)});
const check=(ok,message)=>{if(!ok)throw Error(message)};
const now=()=>new Date().toISOString();
const stamp=(event,message)=>({event,message,at:now()});
const keyOf=r=>[r.run,r.table,r.index];
const same=(a,b)=>{
  if(Object.is(a,b))return true;
  if(!a||!b||typeof a!=='object'||typeof b!=='object'||Array.isArray(a)!==Array.isArray(b))return false;
  const keys=Object.keys(a);return keys.length===Object.keys(b).length&&keys.every(k=>Object.hasOwn(b,k)&&same(a[k],b[k]));
};

function open(){
  if(!globalThis.indexedDB)throw Error('This browser does not support the local database. Use Chrome or Edge on the live dashboard.');
  return new Promise((resolve,reject)=>{
    const req=indexedDB.open(DB,1);
    req.onupgradeneeded=()=>{
      const db=req.result;
      db.createObjectStore('runs',{keyPath:'id'});
      for(const name of STORES.slice(1))db.createObjectStore(name,{keyPath:['run','table','index']}).createIndex('run','run');
    };
    req.onsuccess=()=>resolve(req.result);
    req.onerror=()=>reject(req.error||Error('Unable to open the local database.'));
    req.onblocked=()=>reject(Error('Close other DataAfterlife tabs and retry.'));
  });
}
async function transaction(mode,work){
  const db=await open();
  try{
    const tx=db.transaction(STORES,mode);
    const done=new Promise((resolve,reject)=>{
      tx.oncomplete=resolve;tx.onabort=()=>reject(tx.error||Error('The database transaction was rolled back.'));
      tx.onerror=()=>{};
    });
    // Attach a rejection handler immediately; errors in requests abort the transaction.
    done.catch(()=>{});
    const stores=Object.fromEntries(STORES.map(k=>[k,tx.objectStore(k)]));
    try{const result=await work(stores);await done;return result}
    catch(e){try{tx.abort()}catch{}await done.catch(()=>{});throw e}
  }finally{db.close()}
}
const rowsFor=(store,id)=>request(store.index('run').getAll(id));

// Compare values as well as the internal immutable record IDs. Index positions
// keep duplicate records distinguishable even in files without a primary key.
export function compareRecords(current,snapshot){
  const currentById=new Map(current.map(r=>[JSON.stringify(keyOf(r)),r]));
  const oldById=new Map(snapshot.map(r=>[JSON.stringify(keyOf(r)),r]));
  let missingRows=0,changed=0,added=0;
  for(const [key,r] of oldById){const value=currentById.get(key);if(!value)missingRows++;else if(!same(value.value,r.value))changed++}
  for(const key of currentById.keys())if(!oldById.has(key))added++;
  return {missing:missingRows,changed,added,exact:missingRows+changed+added===0,current:current.length,original:snapshot.length};
}

export function references(records,links){
  const tables=new Map();
  for(const {table,value} of records){if(!tables.has(table))tables.set(table,[]);tables.get(table).push(value)}
  return links.map(e=>{
    const from=e.columns[0],to=e.target_columns[0];
    const parents=new Set((tables.get(e.target)||[]).filter(r=>!missing(r[to])).map(r=>String(r[to])));
    const children=(tables.get(e.source)||[]).filter(r=>!missing(r[from]));
    const broken=children.filter(r=>!parents.has(String(r[from]))).length;
    return {source:e.source,target:e.target,from,to,matched:children.length-broken,broken};
  });
}

export function planLab(catalog,rows,sql,label='Imported dataset'){
  check(catalog.engine==='local','Import a dataset first.');
  const result=analyzeChange(sql,catalog,rows);
  const {stmt,changes}=result;
  check(stmt.filters.length>0,'Use a matching condition; whole-table changes are not allowed in this lab.');
  check(changes.length>0,'No records matched this change.');
  check(stmt.operation==='DELETE'||changes.some(c=>!same(c.before,c.after)),'The requested update does not change any stored values. Choose a different value.');
  const targetRows=rows[stmt.target];
  const selected=new Set(changes.map(c=>c.before));
  const positions=targetRows.flatMap((r,i)=>selected.has(r)?[i]:[]);
  check(positions.length===changes.length,'The preview no longer matches the input.');
  const tables=catalog.tables.map(t=>({name:t.name,names:t.columns.map(c=>c.name),rows:rows[t.name]}));
  validateSize(tables);
  return {label,tables,target:stmt.target,operation:stmt.operation,positions,patch:Object.fromEntries(stmt.assignments.map(a=>[a.name,a.value])),sql,
    risk:result.level,score:result.score,linked:result.related,blockers:result.blockers,
    links:catalog.edges.filter(e=>!e.external).map(({source,target,columns,target_columns})=>({source,target,columns,target_columns})),graph:{counts:result.counts,edges:result.edges}};
}

export function campusPlan(){
  const tables=parseData('campus.json',JSON.stringify({
    students:[{student_id:'S01',name:'Asha',department:'CSE',score:86},{student_id:'S02',name:'Vikram',department:'ECE',score:78},{student_id:'S03',name:'Meera',department:'CSE',score:92}],
    enrolments:[{enrolment_id:'E11',student_id:'S01',course:'Databases'},{enrolment_id:'E12',student_id:'S01',course:'Networks'},{enrolment_id:'E13',student_id:'S02',course:'Databases'}],
    results:[{result_id:1,enrolment_id:'E11',grade:'A'},{result_id:2,enrolment_id:'E12',grade:'B'}]
  }));
  const profiles=new Map(tables.map(t=>[t.name,profile(t)]));
  return planLab(catalogFor(tables,profiles,suggestLinks(tables,profiles),new Map(tables.map(t=>[t.name,profiles.get(t.name).suggestion]))),Object.fromEntries(tables.map(t=>[t.name,t.rows])),"DELETE FROM students WHERE student_id = 'S01';",'Campus recovery');
}

export async function createLab(plan){
  // Stored at this browser's origin. A committed snapshot is made before any incident.
  const id=crypto.randomUUID();
  const {tables,...info}=plan;
  const records=tables.flatMap(t=>t.rows.map((value,index)=>({run:id,table:t.name,index,value})));
  const meta={...info,id,tables:tables.map(({name,names,rows})=>({name,names,count:rows.length})),status:'READY',created:now(),
    original:records.length,audit:[stamp('SNAPSHOT','Database copy and independent recovery snapshot committed.')],initialReferences:references(records,info.links)};
  await transaction('readwrite',async s=>{
    check(await request(s.runs.count())<20,'The recovery lab can store 20 runs. Remove an unneeded run after exporting its report.');
    for(const r of records){s.records.add(r);s.snapshots.add(r)}
    s.runs.add(meta);
  });
  return id;
}

export async function listLabs(){return transaction('readonly',async s=>(await request(s.runs.getAll())).sort((a,b)=>b.created.localeCompare(a.created)))}
export async function loadLab(id){
  return transaction('readonly',async s=>{
    const meta=await request(s.runs.get(id));check(meta,'Recovery workspace not found in this browser.');
    const [records,snapshot]=await Promise.all([rowsFor(s.records,id),rowsFor(s.snapshots,id)]);
    return {meta,records,snapshot,diff:compareRecords(records,snapshot),references:references(records,meta.links)};
  });
}

// Single transaction: verify the saved copy, actually delete/update records,
// then store the incident and its observed before/after difference atomically.
export async function applyIncident(id){
  return transaction('readwrite',async s=>{
    const meta=await request(s.runs.get(id));check(meta?.status==='READY','This incident has already been applied or the workspace is missing. Refresh the page.');
    const [current,snapshot]=await Promise.all([rowsFor(s.records,id),rowsFor(s.snapshots,id)]);
    check(compareRecords(current,snapshot).exact,'Database copy differs from its saved snapshot. No change was made.');
    const positions=new Set(meta.positions);
    const matches=current.filter(r=>r.table===meta.target&&positions.has(r.index));
    check(matches.length===positions.size,'The saved change does not match the database.');
    for(const row of matches){
      if(meta.operation==='DELETE')s.records.delete(keyOf(row));
      else s.records.put({...row,value:{...row.value,...meta.patch}});
    }
    const after=await rowsFor(s.records,id);
    const diff=compareRecords(after,snapshot);
    check(meta.operation==='DELETE'?diff.missing===positions.size&&diff.changed===0&&diff.added===0:diff.missing===0&&diff.added===0,'The observed result was unexpected; the transaction was rolled back.');
    check(!diff.exact,'The requested values are already present. No incident was created.');
    meta.status='INCIDENT';meta.incident=diff;meta.incidentReferences=references(after,meta.links);
    meta.audit.push(stamp('INCIDENT',`${matches.length} matching record(s) processed; ${diff.missing} missing and ${diff.changed} modified in the database.`));
    s.runs.put(meta);
  });
}

// Restore only missing or modified records. Verify the entire saved snapshot
// before commit, not merely a projected count or a UI state.
export async function recoverLab(id){
  return transaction('readwrite',async s=>{
    const meta=await request(s.runs.get(id));check(meta?.status==='INCIDENT','There is no open incident to recover.');
    const [current,snapshot]=await Promise.all([rowsFor(s.records,id),rowsFor(s.snapshots,id)]);
    const before=compareRecords(current,snapshot);
    check(before.added===0,'Unexpected new records found. Recovery was not applied.');
    const currentById=new Map(current.map(r=>[JSON.stringify(keyOf(r)),r]));
    for(const row of snapshot){const found=currentById.get(JSON.stringify(keyOf(row)));if(!found||!same(found.value,row.value))s.records.put(row)}
    const after=await rowsFor(s.records,id),verification=compareRecords(after,snapshot);
    check(verification.exact,'Recovery verification failed. All recovery writes were rolled back.');
    meta.status='RECOVERED';meta.verification=verification;
    meta.audit.push(stamp('RECOVERY',`${before.missing} missing record(s) restored and ${before.changed} modified record(s) reverted.`),stamp('VERIFIED',`Compared all ${verification.original} records with the snapshot: exact match.`));
    s.runs.put(meta);
  });
}

export async function removeLab(id){
  return transaction('readwrite',async s=>{
    const meta=await request(s.runs.get(id));check(meta,'Workspace not found.');
    for(const store of [s.records,s.snapshots])for(const key of await request(store.index('run').getAllKeys(id)))store.delete(key);
    s.runs.delete(id);
  });
}
