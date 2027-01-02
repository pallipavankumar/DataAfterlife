import React,{useEffect,useState} from 'react';
import {ArrowRight,Database,Download,History,ShieldCheck,TriangleAlert,RefreshCw,Trash2} from 'lucide-react';
import {Button,Panel,PageHeading,ErrorLine,Status,Table,Pager,Modal} from './ui.jsx';
import {go,exportJson,fmtNum,fmtTime} from './api.js';
import {campusPlan,createLab,listLabs,loadLab,applyIncident,recoverLab,removeLab,isServerRecovery} from './recoveryLab.js';
import {ImpactMap} from './SqlImpact.jsx';
import {asCsv} from './guided.js';
import './recovery-lab.css';

const labels={READY:'Snapshot ready',INCIDENT:'Incident open',RECOVERED:'Recovery verified'};
const status=v=>v==='READY'?'READY':v==='RECOVERED'?'VERIFIED':'HIGH';
const sumBroken=refs=>refs.reduce((n,r)=>n+r.broken,0);
const nameOf=meta=>meta.operation==='DELETE'?'Delete':'Update';

export function RecoveryLab({id}){
  const [runs,setRuns]=useState([]),[data,setData]=useState(null),[busy,setBusy]=useState(false),[loading,setLoading]=useState(true),[error,setError]=useState(null),[confirm,setConfirm]=useState('');
  const [refresh,setRefresh]=useState(0);
  useEffect(()=>{let active=true;setLoading(true);setError(null);setConfirm('');
    Promise.all([listLabs(),id?loadLab(id):Promise.resolve(null)]).then(([runs,data])=>{if(active){setRuns(runs);setData(data)}}).catch(e=>{if(active)setError(e)}).finally(()=>{if(active)setLoading(false)});
    return ()=>{active=false};
  },[id,refresh]);
  async function action(fn){setBusy(true);setError(null);setConfirm('');try{await fn();setRefresh(n=>n+1)}catch(e){setError(e)}finally{setBusy(false)}}
  const start=()=>action(async()=>go('lab',await createLab(campusPlan())));
  const meta=data?.meta;
  const incident=meta?.status==='INCIDENT',recovered=meta?.status==='RECOVERED';
  const saved=meta&&meta.id===id&&!loading;
  const report=()=>exportJson({format:'dataafterlife-recovery-lab-v1',database:meta.storage||'IndexedDB',...meta,observed:data.diff,references:data.references},'recovery-evidence.json');
  return <div className="recovery-lab">
    <PageHeading title="Recovery lab" description="Create a real database copy, introduce a controlled incident, then recover and verify its records." actions={id?<a className="btn da-btn secondary" href="#lab"><History size={16}/> Saved workspaces</a>:null}/>
    <div className="lab-privacy"><Database size={19}/><div><strong>{(meta?meta.storage==='SQLite':isServerRecovery())?'Persistent SQLite database':'Offline browser database'}</strong><span>{(meta?meta.storage==='SQLite':isServerRecovery())?'Records and snapshots are stored on this computer by the local server.':'Records and snapshots persist in this browser using IndexedDB.'} Original files and live PostgreSQL stores are not changed. No sign-in needed.</span></div></div>
    <ErrorLine error={error}/>
    {loading?<div className="panel muted">Reading saved workspaces…</div>:!id?<>
      <div className="lab-entry">
        <Panel title="Use your own dataset" subtitle="Upload CSV, Excel or JSON. Confirm relationships, select a deletion or update, then open the recovery lab from its impact preview.">
          <a className="btn da-btn primary" href="#datasets">Upload and analyze data <ArrowRight size={16}/></a>
        </Panel>
        <Panel title="Try a campus example" subtitle="Three related tables, eight records. Delete one student to see how a real missing record creates broken references.">
          <Button kind="secondary" icon={Database} disabled={busy} onClick={start}>{busy?'Creating database.':'Create campus database'}</Button>
        </Panel>
      </div>
      <Panel title="Saved workspaces" subtitle="Reopen a saved database and continue where you left off.">
        {runs.length?<div className="lab-list">{runs.map(r=><a href={'#lab/'+r.id} key={r.id}><div><strong>{r.label}</strong><small>{r.storage||'IndexedDB'} · {nameOf(r)} · {r.target} · {fmtTime(r.created)}</small></div><Status value={status(r.status)}>{labels[r.status]}</Status><ArrowRight size={16}/></a>)}</div>:<p className="muted mb-0">No saved workspaces yet. Create a campus database or import your own.</p>}
      </Panel>
    </>:saved?<>
      <div className="lab-title"><div><h2>{meta.label}</h2><span className="muted">{meta.tables.length} tables · {meta.original} original records</span></div><Status value={status(meta.status)}>{labels[meta.status]}</Status></div>
      <div className="lab-steps" aria-label="Recovery progress">{[['Snapshot saved',true],['Incident created',incident||recovered],['Recovery verified',recovered]].map(([label,done],i)=><div key={label} className={done?'done':''}><span>{done?'✓':i+1}</span>{label}</div>)}</div>
      <div className="lab-metrics">{[[data.diff.current,'Records now',meta.original+' in snapshot'],[data.diff.missing,'Missing records',data.diff.changed+' modified'],[sumBroken(data.references),'Broken references',sumBroken(meta.initialReferences)+' before incident'],[data.diff.exact?'Exact match':'Different','Snapshot comparison',recovered?'Verified recovery':'Current database']].map(([value,label,sub])=><div key={label}><small>{label}</small><strong>{typeof value==='number'?fmtNum(value):value}</strong><span>{sub}</span></div>)}</div>
      <Panel title={recovered?'Recovery verified':incident?'Recover the incident':'Ready to create an incident'} className="lab-action" subtitle={recovered?'Every stored record and value matches the independent snapshot.':incident?'Restore the exact records that were removed or modified, then compare the entire database.':'The original records are stored in the database and a separate snapshot is already committed.'}>
        <div className="lab-action-info"><div><b>{nameOf(meta)} {meta.positions.length} matching record{meta.positions.length===1?'':'s'} in {meta.target}</b><small>{meta.linked} linked record(s) identified · {meta.risk} risk ({meta.score}/100)</small></div>{!incident&&!recovered&&<Status value={meta.risk}>{meta.risk} risk</Status>}</div>
        {!incident&&!recovered&&<><p className="muted">This deliberately introduces a fault into the isolated copy, including any modeled reference violation. It does not bypass constraints in PostgreSQL.</p><Button icon={TriangleAlert} kind="primary" disabled={busy} onClick={()=>setConfirm('incident')}>Create controlled incident</Button></>}
        {incident&&<Button icon={ShieldCheck} kind="primary" disabled={busy} onClick={()=>action(()=>recoverLab(id))}>{busy?'Recovering…':'Recover and verify'}</Button>}
        {recovered&&<div className="lab-success"><ShieldCheck size={23}/><div><strong>All {meta.verification.original} records match the original snapshot</strong><small>Recovered: {meta.incident.missing} missing · {meta.incident.changed} modified</small></div></div>}
        <details className="lab-sql"><summary>View planned change</summary><pre>{meta.sql}</pre>{meta.blockers.map((b,i)=><p key={i} className="muted">{b}</p>)}</details>
      </Panel>
      <Panel title="Dependency impact" subtitle="Predicted linked records before the incident. The table below shows actual reference checks against the stored database.">
        <ImpactMap result={{...meta.graph,stmt:{target:meta.target},changes:[]}}/>
        {data.references.length?<Table headers={['Referencing table','Parent table','Matched now','Broken now','Broken before']}>
          {data.references.map((r,i)=><tr key={i}><td>{r.source}.{r.from}</td><td>{r.target}.{r.to}</td><td>{r.matched}</td><td className={r.broken?'lab-danger':''}>{r.broken}</td><td>{meta.initialReferences[i].broken}</td></tr>)}
        </Table>:<p className="muted">No confirmed cross-table relationships were supplied.</p>}
      </Panel>
      <StoredRecords key={id} data={data}/>
      {meta.snapshotHash&&<Panel title="Integrity evidence" subtitle="The SHA-256 hash represents all saved record identities and values."><div className="lab-integrity"><small>Original snapshot</small><code style={{overflowWrap:'anywhere'}}>{meta.snapshotHash}</code>{meta.recoveryHash&&<><small>Recovered database</small><code style={{overflowWrap:'anywhere'}}>{meta.recoveryHash}</code><Status value="VERIFIED">Identical SHA-256</Status></>}</div></Panel>}
      <Panel title="Database audit trail" action={<Button icon={Download} onClick={report}>Export evidence</Button>}>
        <div className="lab-audit">{meta.audit.map((a,i)=><div key={i}><span className="lab-audit-dot"/><div><strong>{a.event==='SNAPSHOT'?'Snapshot committed':a.event==='INCIDENT'?'Incident committed':a.event==='RECOVERY'?'Recovery committed':'Verified'}</strong><p>{a.message}</p><small>{fmtTime(a.at)}</small></div></div>)}</div>
      </Panel>
      <div className="lab-footer"><Button icon={RefreshCw} disabled={busy} onClick={()=>setRefresh(n=>n+1)}>Read database again</Button><Button icon={Trash2} disabled={busy} onClick={()=>setConfirm('remove')}>Remove workspace</Button></div>
    </>:null}
    {confirm&&<Modal title={confirm==='incident'?'Create this controlled incident?':'Remove this saved workspace?'} onClose={()=>setConfirm('')}>
      <p>{confirm==='incident'?`This will actually ${nameOf(meta).toLowerCase()} ${meta.positions.length} matching record(s) in your isolated database copy. The saved snapshot remains available for recovery.`:'This deletes this lab copy, its snapshot and audit history from local storage. Original files and PostgreSQL are unaffected. Export the evidence first if you need it.'}</p>
      <div className="modal-actions"><Button onClick={()=>setConfirm('')}>Cancel</Button><Button kind="primary" disabled={busy} onClick={()=>action(confirm==='incident'?()=>applyIncident(id):async()=>{await removeLab(id);go('lab')})}>{confirm==='incident'?'Confirm and apply':'Remove saved copy'}</Button></div>
    </Modal>}
  </div>
}

function StoredRecords({data}){
  const [table,setTable]=useState(data.meta.target),[offset,setOffset]=useState(0),[snapshot,setSnapshot]=useState(false);
  const def=data.meta.tables.find(t=>t.name===table);
  const records=(snapshot?data.snapshot:data.records).filter(r=>r.table===table);
  const display=v=>v==null?'Missing':typeof v==='object'?JSON.stringify(v):String(v);
  const downloaded=()=>{
    const rows=records.map(r=>r.value);
    if(rows.some(r=>Object.values(r).some(v=>v!==null&&typeof v==='object')))return exportJson(rows,`${table}-${snapshot?'snapshot':'current'}.json`);
    const url=URL.createObjectURL(new Blob([asCsv(def.names,rows)],{type:'text/csv;charset=utf-8'}));
    const a=document.createElement('a');a.href=url;a.download=`${table}-${snapshot?'snapshot':'current'}.csv`;a.click();setTimeout(()=>URL.revokeObjectURL(url),1000);
  };
  return <Panel title="Stored records" subtitle="Read the actual database contents or the independent snapshot." action={<div className="inline wrap"><Button icon={Download} onClick={downloaded}>Export table</Button><Button icon={Download} onClick={()=>exportJson(Object.fromEntries(data.meta.tables.map(t=>[t.name,(snapshot?data.snapshot:data.records).filter(r=>r.table===t.name).map(r=>r.value)])),snapshot?'database-snapshot.json':'database-current.json')}>Export all (JSON)</Button></div>}>
    <div className="lab-controls"><label className="ds-field"><span>Table</span><select className="form-select" value={table} onChange={e=>{setTable(e.target.value);setOffset(0)}}>{data.meta.tables.map(t=><option key={t.name}>{t.name}</option>)}</select></label>
      <div className="switcher" role="group" aria-label="Database version"><button aria-pressed={!snapshot} onClick={()=>{setSnapshot(false);setOffset(0)}}>Current database</button><button aria-pressed={snapshot} onClick={()=>{setSnapshot(true);setOffset(0)}}>Original snapshot</button></div></div>
    <Table empty={!records.length} headers={['Record',...def.names]}>{records.slice(offset,offset+15).map(r=><tr key={r.index}><td>{r.index+1}</td>{def.names.map(k=><td key={k}>{display(r.value[k])}</td>)}</tr>)}</Table><Pager offset={offset} onChange={setOffset} limit={15} total={records.length}/>
  </Panel>
}
