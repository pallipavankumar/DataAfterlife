import {Graph} from './Graph.jsx';
import {Sandbox,Replay} from './Insights.jsx';
import examples from './rehearsal.json';
import {fmtMoney} from './api.js';
import {Blueprint,Switch} from './Graph.jsx';
import React from 'react';
import {ArrowRight,Database,Download,GitBranch,RefreshCw,BrainCircuit,ShoppingCart,TriangleAlert,BarChart3} from 'lucide-react';
import {API,fmtTime,pct,fmtMs,short} from './api.js';
import {PageHeading,Panel,Status,ErrorLine,Loading,Button,Table,useApi,ExportButton} from './ui.jsx';

const phases=[
 {title:'Establish the baseline',desc:'Confirm all four independent stores are ready, then create one normal checkout. Inspect its five steps and terminal verification.',page:'overview',label:'Overview',icon:Database},
 {title:'Reproduce a confirmation failure',desc:'Open operator and two administrator tabs first. As admin choose F6 with PHONE-01. The checkout deadline is 60 seconds.',page:'faults',label:'Fault lab',icon:TriangleAlert},
 {title:'Inspect and request recovery',desc:'As operator, inspect the dependency graph, simulate fresh plans and request eligible compensation with a reason.',page:'incidents',label:'Incident workbench',icon:GitBranch},
 {title:'Review the recovery',desc:'Approve in each administrator tab with different credentials. After verification, open the incident report as auditor and check the refund, stock and cancellation.',page:'approvals',label:'Approvals',icon:GitBranch},
 {title:'Preview a proposed SQL change',desc:'In the shop example, compare the blocked order deletion with a paid cancellation. Inspect the impacted tables and explain why the business rules matter.',page:'sql',label:'SQL impact',icon:GitBranch},
 {title:'Explain prediction',desc:'Read the current advisory status separately from the held-out synthetic evaluation. Sparse telemetry can safely fall back; a score never authorizes recovery.',page:'predictions',label:'Predictions',icon:BrainCircuit},
 {title:'Defend the measurements',desc:'Compare paired isolated outcomes, inspect raw cases and export measurements. Explain the sample size, failed baselines and limitations, including any absent model-scored windows.',page:'research',label:'Research',icon:BarChart3},
];
function VerifyRow({label,ok,detail}){return <div className="demo-check"><div><strong>{label}</strong><small>{detail}</small></div><Status value={ok==null?'UNKNOWN':ok?'PASS':'FAIL'}>{ok==null?'Not checked':ok?'Passed':'Review'}</Status></div>}
export function Rehearsal(){
 const [code,setCode]=React.useState('F6'),[view,setView]=React.useState('graph');
 const d=examples[code];
 return <div className="rehearsal">
   <div className="rehearse-head"><div><small>OFFLINE REHEARSAL · SYNTHETIC DATA</small>
   <h2>{code==='F6'?'Order rejected after payment':'Payment acknowledgement lost'}</h2>
   <p>{code==='F6'?'A headset was paid for, but confirmation failed. Should the customer receive a refund?':'The payment service charged once. Can we finish the checkout without charging again?'}</p></div>
   <select className="form-select map-pick" aria-label="Rehearsal scenario" value={code} onChange={e=>{setCode(e.target.value);setView('graph')}}><option value="F6">F6 · Rejected order</option><option value="F2">F2 · Lost acknowledgement</option></select></div>
   <div className="section-nav"><Switch name="Rehearsal step" options={[[ 'graph','1  Impact'],['sandbox','2  Compare plans'],['replay','3  Replay outcome']]} value={view} onChange={setView}/>
   <span className="rehearsal-amount">At failure · {fmtMoney(d.alert.exposure_minor)} exposed · {d.alert.held} unit held</span></div>
   {view==='graph'&&<Graph key={code} graph={d.graph} source="Example at failure / Drag to explore"/>}
   {view==='sandbox'&&<Sandbox sample={d.variants}/>}
   {view==='replay'&&<Replay sample={d.frames}/>}
 </div>
}
export function Faculty({health,onCheckout,demoDone:done,setDemoDone:setDone,demoTab:tab,setDemoTab:setTab}){
 const query=useApi(API+'/release/evidence');
 const d=query.data,b=d?.benchmark,ml=d?.model?.heldout;
 const checked=Object.values(done).filter(Boolean).length;
 const live=health.error?null:health.data?.ready??null;
 return <>
  <PageHeading title="Checkout recovery" description="Explore a failure, then follow a checkout through recovery." actions={<><a className="btn da-btn secondary" href="#schema">Schema explorer</a><a className="btn da-btn secondary" href="#faults">Open fault lab <ArrowRight size={15}/></a><Button kind="primary" icon={ShoppingCart} onClick={onCheckout}>New checkout</Button></>}/>
  <div className="section-nav"><Switch name="Demonstration view" options={[[ 'lab','Rehearsal'],['walk','Walkthrough'],['checks','Readiness'],['results','Saved results']]} value={tab} onChange={setTab}/>
    <span className="muted small-text">{checked} of {phases.length} reviewed</span></div>
  {tab==='lab'&&<Rehearsal/>}
  {tab==='walk'&&<><Blueprint/>
  <Panel title="Live walkthrough" subtitle="Mark each step after you verify it in the console.">
    <div className="demo-checklist">{phases.map((p,i)=><div className="demo-step" key={p.page}>
      <input type="checkbox" aria-label={'Mark '+p.title+' reviewed'} checked={!!done[i]} onChange={e=>{const value=e.target.checked;setDone(v=>({...v,[i]:value}))}}/>
      <div><div className="demo-step-title"><p.icon size={17}/><strong>{p.title}</strong></div><p>{p.desc}</p></div>
      <a href={'#'+p.page+(p.page==='research'&&b?'/'+b.experiment_id:'')}>{p.label} <ArrowRight size={13}/></a>
    </div>)}</div>
  </Panel></>}
  {tab!=='lab'&&tab!=='walk'&&<><div className="inline wrap"><Button icon={RefreshCw} onClick={()=>{query.refresh();health.refresh()}}>Refresh checks</Button><ExportButton data={d} name="dataafterlife-release-evidence.json"/></div>
   {query.loading&&!d&&<Loading/>}<ErrorLine error={query.error} stale={!!d}/></>}
  {tab==='checks'&&<> 
   <Panel title="Evidence readiness" subtitle="Live readiness and saved artifact checks are separate. No checkout or fault is triggered by checking evidence.">
    <div className="demo-checks">
      <VerifyRow label="Four databases" ok={live} detail="Current API health; actual schema and reachability."/>
      <VerifyRow label="Dashboard bundle" ok={d?.dashboard_bundle} detail="Compiled assets referenced by index.html exist."/>
      <VerifyRow label="Generated dataset" ok={d?.dataset_integrity} detail="SHA-256 content matches the synthetic dataset manifest."/>
      <VerifyRow label="Model artifact" ok={d?.model_integrity} detail="Checksum and dataset linkage; separate from runtime score eligibility."/>
      <VerifyRow label="Complete benchmark export" ok={d?!!b:null} detail="Seeded case pairing, stored metrics and CSV exports rechecked."/>
      <VerifyRow label="Observed faults and controls" ok={b?.protocol_checks_pass} detail="All faults observed, healthy controls verified and no extra logical effects."/>
    </div>
    {b&&<div className="notice warn">{b.research_configuration?'Full study configuration measured; interpret uncertainty and model coverage.':'Pilot evidence only. Thirty repeats, all eight faults and all seven arms are required for the intended study.'}</div>}
    {d?.excluded_reports>0&&<p className="muted small-text">{d.excluded_reports} incomplete or inconsistent report(s) excluded from this handoff.</p>}
   </Panel>
  </>}
  {tab==='results'&&<>
  {b&&!b.research_configuration&&<div className="notice warn">Pilot only / {b.repeats} repeat(s) across {b.scenario_count} scenarios. Results are preliminary.</div>}
  <Panel title="Measured comparison" subtitle={b?'Saved isolated run '+short(b.experiment_id)+' | Seed '+b.seed+' | '+fmtTime(b.finished_at):'No completed, consistent benchmark available.'} action={b&&<a className="btn da-btn secondary" href={'#research/'+b.experiment_id}>Open case evidence <ArrowRight size={15}/></a>}>
   {b?<><div className="demo-provenance"><Status value="COMPLETED">Saved run</Status><span>{b.completed_batches} complete batches</span><span>{b.model_windows} model-scored windows</span><span>{b.warnings} advisory warnings</span></div><Table headers={['Strategy','Verified / affected','Completed','Compensated','Unresolved','Median recovery (verified)','Mean cost proxy']}>{b.strategy_metrics.map(m=><tr key={m.strategy}><td><strong>{m.label}</strong></td><td>{m.verified}/{m.n} <small className="muted">{pct(m.success_rate)}</small></td><td>{m.completed}</td><td>{m.compensated}</td><td>{m.unresolved}</td><td>{fmtMs(m.recovery.median_ms)}</td><td>{m.mean_cost==null?'-':m.mean_cost.toFixed(3)}</td></tr>)}</Table><div className="inline wrap demo-exports">{[['report','JSON evidence'],['cases','Case CSV'],['plots','Printable charts']].map(([kind,label])=><a key={kind} className="btn da-btn secondary" href={API+'/experiments/'+b.experiment_id+'/export/'+kind}><Download size={15}/>{label}</a>)}</div><p className="muted small-text">Recovery durations exclude unresolved cases. Cancellation, refund fraction and stock hold duration contribute to an illustrative cost index, not currency loss. Saved results describe the earlier run, not current database performance.</p></>:<p className="muted">Run the isolated benchmark from PowerShell, then refresh evidence.</p>}
  </Panel>
  <Panel title="Prediction evidence" subtitle="Held-out synthetic evaluation, not live forecasting accuracy">
    {ml?<><Table headers={['Method','Precision','Recall','F1','Average precision','False alerts / 100 windows']}>{[['Random forest',ml.random_forest],['Error-rate threshold',ml.error_rate_threshold]].map(([name,m])=><tr key={name}><td><strong>{name}</strong></td><td>{pct(m.precision)}</td><td>{pct(m.recall)}</td><td>{pct(m.f1)}</td><td>{pct(m.pr_auc_average_precision)}</td><td>{m.false_alerts_per_100_windows.toFixed(1)}</td></tr>)}</Table><p className="muted small-text">The model has higher recall in this held-out evaluation but may raise many false warnings. It uses a {d.model.horizon_s}-second forecast horizon and never controls safety gates.</p></>:<p className="muted">Model integrity or held-out metrics unavailable. Inspect Predictions for runtime status.</p>}
  </Panel>
  <Panel title="Next experiment" subtitle="Run after the quick study succeeds; the benchmark never alters normal demo databases."><pre className="research-command">{'powershell -ExecutionPolicy Bypass -File .\\scripts\\run-experiments.ps1 -UseSystemPython -Repeats 2'}</pre><p className="muted small-text">All eight scenarios, all seven arms, two repeats. For the extended study use -Repeats 30 -WarmupSeconds 40 after validation; it can take hours.</p></Panel>
 </>}
 </>;
}
