import {Switch} from './Graph.jsx';
import React,{useMemo,useState} from 'react';
import {BarChart3,Download,FlaskConical,RefreshCw,ShieldCheck,Clock,ClipboardCheck} from 'lucide-react';
import {API,fmtNum,fmtTime,fmtMs,fmtMoney,pct,short} from './api.js';
import {useApi,Panel,PageHeading,Status,ErrorLine,Loading,Empty,Table,Progress,Button,JsonDetails,KeyValue} from './ui.jsx';

const command='powershell -ExecutionPolicy Bypass -File .\\scripts\\run-experiments.ps1 -UseSystemPython -Quick -Repeats 1';
const names={F1:'Timeout before commit',F2:'Lost payment ACK',F3:'Payment unavailable',F4:'Order unavailable',F5:'Deadlock',F6:'Permanent rejection',F7:'Interrupted capture',F8:'Interrupted refund'};
const labels={fixed_retry:'Fixed retry',fixed_saga:'Fixed saga',proposed:'DataAfterlife',no_predictor:'Without predictor',fifo_priority:'FIFO priority',no_graph:'Fixed dependency impact',no_ranking:'Fixed plan preference'};
function ci(s){return s.success_ci95?s.success_ci95.map(pct).join(' – '):'—'}
function Metric({icon:Icon,label,value,sub}){return <div className="research-metric"><div className="research-metric-label"><span>{label}</span><Icon size={18}/></div><strong>{value}</strong><small>{sub}</small></div>}
function StrategyBars({rows}){return <div className="research-bars">{rows.map(row=><div key={row.strategy} className={'research-bar-row '+(row.strategy==='proposed'?'proposed':'')}><div className="research-bar-label"><strong>{labels[row.strategy]||row.label}</strong><small>{row.verified}/{row.n} verified</small></div><div><div className="research-track" aria-label={row.n?pct(row.success_rate)+' verified':'No measured cases'}>{row.n>0&&<><div className="research-complete" style={{width:(100*row.completed/row.n)+'%'}}/><div className="research-compensated" style={{width:(100*row.compensated/row.n)+'%'}}/><div className="research-unresolved" style={{width:(100*row.unresolved/row.n)+'%'}}/></>}</div><small>{row.n?'95% CI '+ci(row)+' · '+row.ci_method:'Not measured'}</small></div><strong className="research-bar-value">{pct(row.success_rate)}</strong></div>)}</div>}
function ExportLink({id,kind,label}){return <a className="btn da-btn secondary" href={API+'/experiments/'+id+'/export/'+kind}><Download size={15}/><span>{label}</span></a>}
export function Research({id:initialId}){
 const [tab,setTab]=useState('summary');
 const list=useApi(API+'/experiments',{interval:5000});
 const items=list.data?.items||[];
 const [selected,setSelected]=useState(initialId||''),[scenario,setScenario]=useState('all'),[trialStrategy,setTrialStrategy]=useState('all'),[showRows,setShowRows]=useState(20);
 const id=selected||items[0]?.experiment_id;
 const report=useApi(id?API+'/experiments/'+id:null,{interval:5000});
 const d=report.data?.manifest?.experiment_id===id?report.data:null;
 const summaries=d?(scenario==='all'?d.strategies:d.scenarios.filter(x=>x.scenario===scenario)):[];
 const pairs=d?(scenario==='all'?d.paired:d.paired_scenarios.filter(x=>x.scenario===scenario)):[];
 const rows=d?.rows||[];const affected=rows.filter(r=>r.scenario!=='H0'&&(scenario==='all'||r.scenario===scenario));
 const measured=affected.length,verified=affected.filter(r=>r.verified).length;
 const displayRows=rows.filter(r=>(scenario==='all'||r.scenario===scenario)&&(trialStrategy==='all'||r.strategy===trialStrategy));
 const observations=d?.batch_observations||[];const warnings=observations.reduce((sum,o)=>sum+o.warnings,0),modelSamples=observations.reduce((sum,o)=>sum+o.model_samples,0);
 return <>
   <PageHeading title="Research experiments" description="Compare recovery strategies on identical seeded cases, using isolated PostgreSQL databases." actions={<Button icon={RefreshCw} onClick={()=>{list.refresh();report.refresh()}}>Refresh results</Button>}/>
   <ErrorLine error={list.error}/><ErrorLine error={report.error}/>
   <Panel title="">
     {list.loading?<Loading/>:items.length===0?<div className="bench-empty"><div className="empty-icon"><FlaskConical size={30}/></div><h3>No benchmark results yet</h3><p>The benchmark creates fresh Docker containers on ports 56431–56434. Your normal orders and inventory remain untouched. Run this in PowerShell from D:\IDB to measure a quick pilot.</p><pre className="research-command">{command}</pre><Button icon={RefreshCw} onClick={list.refresh}>Check for results</Button></div>:<div className="inline justify wrap"><label className="research-select-label">Experiment<select aria-label="Select experiment" className="form-select" value={id||''} onChange={e=>{setSelected(e.target.value);setScenario('all');setTrialStrategy('all')}}>{selected&&!items.some(x=>x.experiment_id===selected)&&<option value={selected}>{short(selected)} / Selected report</option>}{items.map(x=><option key={x.experiment_id} value={x.experiment_id}>{short(x.experiment_id)} • Seed {x.seed} • {x.status} • {fmtTime(x.updated_at)}</option>)}</select></label><div className="inline wrap">{d&&<><Status value={d.status}/><ExportLink id={id} kind="report" label="Report JSON"/>{rows.length>0&&<><ExportLink id={id} kind="cases" label="Cases CSV"/><ExportLink id={id} kind="plots" label="Plots HTML"/></>}</>}</div></div>}
   </Panel>
   {id&&report.loading&&!d&&<Loading/>}
   {d&&<>
     {d.status!=='COMPLETED'&&<div className="notice warn">Partial experiment: only {d.completed_batches} of {d.expected_batches} batches measured. Compare sample counts before interpreting.</div>}
     {d.manifest.pilot&&<div className="notice warn">Pilot study: {d.manifest.repeats} repeat{d.manifest.repeats===1?'':'s'} per strategy/scenario. Use 30 repeats for the intended research study and report uncertainty.</div>}
     <div className="research-kpis">
       <Metric icon={FlaskConical} label={scenario==='all'?'Affected cases measured':scenario+' affected cases'} value={fmtNum(measured)} sub={d.completed_batches+' / '+d.expected_batches+' batches complete'}/>
       <Metric icon={ShieldCheck} label="Verified resolutions" value={fmtNum(verified)} sub={measured?pct(verified/measured)+' across measured arms':'No affected results yet'}/>
       <Metric icon={Clock} label="Run-wide warnings" value={fmtNum(warnings)} sub={modelSamples+' actual model-scored windows'}/>
       <Metric icon={ClipboardCheck} label="Seed / repeats" value={d.manifest.seed+' / '+d.manifest.repeats} sub="Identical paired workloads"/>
     </div>
     <Panel title="Verified recovery by strategy" subtitle="Completed and compensated are shown separately. Unknown and unresolved are not successes." action={<select className="form-select research-filter" aria-label="Fault scenario" value={scenario} onChange={e=>{setScenario(e.target.value);setShowRows(20)}}><option value="all">All affected scenarios</option>{d.manifest.scenarios.map(key=><option key={key} value={key}>{key} · {names[key]}</option>)}</select>}>
       <div className="research-legend"><span><i className="research-complete"/>Completed</span><span><i className="research-compensated"/>Compensated</span><span><i className="research-unresolved"/>Unresolved</span></div>
       <StrategyBars rows={summaries}/>
     </Panel>
     <Switch name="Study detail" value={tab} onChange={setTab} options={[[ 'summary','Comparison'],['cases','Case evidence'],['methods','Method & limits']]}/>
     {tab==='summary'&&<>
     <Panel title="Measured comparison" subtitle="Recovery timings exclude unresolved cases. n indicates the sample sizes; no missing duration is replaced with zero." action={rows.length>0&&<ExportLink id={id} kind={scenario==='all'?'strategies':'scenarios'} label="Metrics CSV"/>}>
       <Table headers={['Strategy','Affected n','Verified','Detection p95','Recovery median / p95','Decision median','Unresolved','Duplicate effects','Refunds (mock)','Mean cost']} empty={!summaries.length}>{summaries.map(s=><tr key={s.strategy}><td><strong>{labels[s.strategy]||s.label}</strong>{s.strategy==='proposed'&&<span className="tiny-label"> Proposed</span>}</td><td>{s.n}</td><td>{s.verified}/{s.n} <small className="muted">{pct(s.success_rate)}</small></td><td>{fmtMs(s.detection.p95_ms)} <small className="muted">n={s.detection.n}</small></td><td>{fmtMs(s.recovery.median_ms)} / {fmtMs(s.recovery.p95_ms)} <small className="muted">n={s.recovery.n}</small></td><td>{fmtMs(s.decision.median_ms)}</td><td>{s.unresolved}</td><td>{fmtNum(s.duplicates)} <small className="muted">n={s.duplicate_observed_n}</small></td><td>{s.refund_observed_n?fmtMoney(s.refund_minor):'—'}</td><td>{s.mean_cost==null?'—':s.mean_cost.toFixed(3)}</td></tr>)}</Table>
     </Panel>
     {d.manifest.strategies.includes('proposed')&&pairs.length>0&&<Panel title="Paired strategy comparison" subtitle="DataAfterlife minus comparator, using only matching seeded cases. Positive resolution difference favors DataAfterlife; negative recovery-time difference is faster." action={rows.length>0&&<ExportLink id={id} kind="paired" label="Paired CSV"/>}>
       <Table headers={['Comparator','Matched affected n','Proposed only verified','Comparator only verified','Resolution difference','Both verified n','Median recovery difference']} empty={!pairs.length}>{pairs.map(p=><tr key={p.comparator}><td><strong>{labels[p.comparator]}</strong></td><td>{p.paired_n}</td><td>{p.proposed_only}</td><td>{p.comparator_only}</td><td>{p.delta_percentage_points==null?'—':(p.delta_percentage_points>0?'+':'')+p.delta_percentage_points.toFixed(1)+' pp'}</td><td>{p.both_verified_n}</td><td>{p.median_recovery_delta_ms==null?'—':(p.median_recovery_delta_ms>0?'+':'')+p.median_recovery_delta_ms.toFixed(0)+' ms'}</td></tr>)}</Table>
     </Panel>}
     </>}
     {tab==='methods'&&
     <div className="two-col">
       <Panel title="Reproducibility"><div className="kv-grid"><KeyValue label="Run ID">{short(id)}</KeyValue><KeyValue label="Workload SHA-256">{d.manifest.workload_hash.slice(0,16)}…</KeyValue><KeyValue label="Model version">{d.manifest.model_version||'Fallback'}</KeyValue><KeyValue label="Warm-up">{d.manifest.warmup_seconds} s</KeyValue><KeyValue label="Policy">{d.manifest.policy_version}</KeyValue><KeyValue label="Interrupted workers">{observations.reduce((s,o)=>s+o.interruptions,0)}</KeyValue></div><JsonDetails title="Full run manifest" data={d.manifest}/></Panel>
       <Panel title="Interpretation & limits"><ul className="research-notes"><li>Same invariant gates apply to every strategy. Baseline failures remain unresolved instead of being counted as successful.</li><li>Cost is a normalized proxy: cancellation or unresolved 50%, refund fraction 30%, stock hold time / 60 s 20%.</li><li>Prediction changes only polling cadence. Sparse telemetry can cause deterministic fallback.</li><li>Wilson intervals for a single scenario; repeat-cluster bootstrap for grouped cases. With a single repeat, grouped uncertainty is unavailable.</li><li>Queue and timing results are local, synthetic experiments; they are not evidence of production performance or research novelty.</li></ul></Panel>
     </div>
     }
     {tab==='cases'&&
     <Panel title="Case-level evidence" subtitle="Inspect exact synthetic fault, final state, verified facts and measured time for each trial." action={<select className="form-select research-filter" aria-label="Filter strategy" value={trialStrategy} onChange={e=>{setTrialStrategy(e.target.value);setShowRows(20)}}><option value="all">All strategies</option>{d.manifest.strategies.map(k=><option key={k} value={k}>{labels[k]}</option>)}</select>}>
       <Table headers={['Case','Strategy','State','Verification','Detection','Recovery','Plan','Attempts']} empty={!displayRows.length}>{displayRows.slice(0,showRows).map(r=><tr key={r.saga_id}><td><strong>{r.case_id}</strong><small className="muted d-block">{short(r.saga_id)}</small></td><td>{labels[r.strategy]}</td><td><Status value={r.final_state}/></td><td><Status value={r.verified?'PASS':r.verification==='FAIL'?'FAIL':'UNKNOWN'}/></td><td>{fmtMs(r.detection_ms)}</td><td>{fmtMs(r.recovery_ms)}</td><td>{r.chosen_plan||'—'}</td><td>{r.attempts}</td></tr>)}</Table>
       {showRows<displayRows.length&&<div className="pager"><small>Showing {showRows} of {displayRows.length} cases</small><Button onClick={()=>setShowRows(n=>n+20)}>Show more</Button></div>}
     </Panel>
     }
   </>}
 </>;
}
