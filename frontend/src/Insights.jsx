import React,{useEffect,useState} from 'react';
import {ArrowRight,ChevronLeft,ChevronRight,Pause,Play,RotateCcw,ShieldCheck,Activity,Timer,Boxes,Wallet,Users} from 'lucide-react';
import {API,fmtMoney,fmtNum,fmtTime,fmtMs,words,short} from './api.js';
import {Button,Empty,ErrorLine,ExportButton,Loading,Panel,Refresh,Status,Table,useApi} from './ui.jsx';

const clock=t=>new Date(t).toLocaleTimeString('en-GB',{hour12:false,fractionalSecondDigits:3,hour:'2-digit',minute:'2-digit',second:'2-digit'});
const actionName=k=>({RESUME_FORWARD:'Resume checkout',COMPENSATE:'Compensate',RECONCILE_ONLY:'Reconcile receipts',
 WAIT_AND_RECHECK:'Wait and recheck',MANUAL_REQUIRED:'Manual review'}[k]||words(k));
const scenarios=[['baseline','Current rules'],['payment_offline','Payment store offline'],['no_compensation','Compensation disabled'],['deadline','Deadline passed']];
function Request({read,children}){
  if(read.loading)return <Loading/>;
  if(read.error)return <div className="inline"><ErrorLine error={read.error.status===404&&read.error.message==='Not Found'?{message:'Restart the local API to load the new dashboard endpoints.'}:read.error}/><Refresh onClick={read.refresh}/></div>;
  return read.data?children:null;
}
export function Exposure({data}){
  return <div className="impact-figures">
    {[[Wallet,'Payment exposure',fmtMoney(data.exposure_minor)],[Boxes,'Units on hold',fmtNum(data.held)],
      [Users,'Customers',fmtNum(data.customers)],[Timer,'Past deadline',fmtNum(data.overdue)]].map(([Icon,label,value])=>
      <div key={label}><small><Icon size={15}/>{label}</small><strong>{value}</strong></div>)}
  </div>
}
export function Watch({read,offset,onOffset}){
  const d=read.data;
  return <Panel title="Business impact" subtitle="Cross-store checks refresh every 15 seconds while Overview is open." action={<div className="inline"><Refresh onClick={read.refresh}/><ExportButton data={read.error?null:d} name="impact-scan.json"/></div>}>
    <Request read={read}>{d&&<>
      <Exposure data={d}/>
      <div className="scan-scope"><Activity size={15}/>{d.checked} stable checkouts checked at {clock(d.as_of)} · Page {offset/100+1} · Open incidents first</div>
      {d.changing>0&&<div className="notice warn">{d.changing} changing checkouts excluded until a stable read.</div>}
      {d.items.length?<Table headers={['Checkout','Signals','Held','Exposure','Review']}>{d.items.map(a=>
        <tr key={a.saga_id}><td><a className="mono" href={'#sagas/'+a.saga_id}>{short(a.saga_id)}</a><small className="block muted">{a.sku}</small></td>
          <td><strong>{a.issues[0]||'Unresolved incident'}</strong>{a.issues.slice(1).map(i=><small key={i} className="block muted">{i}</small>)}<small className="block muted">Deadline {fmtTime(a.deadline)}</small></td>
          <td>{a.held}</td><td>{fmtMoney(a.exposure_minor)}</td><td><a href={a.incident_id?'#incidents/'+a.incident_id:'#sagas/'+a.saga_id}>{a.incident_id?'Incident':'Checkout'} <ArrowRight size={14}/></a></td></tr>)}</Table>:
          <Empty icon={ShieldCheck} title={d.checked?'No alerts on this page':'No stable checkouts on this page'}/>}
      <div className="scan-foot"><span>Page totals only. Exposure is net mock payment on flagged checkouts, not confirmed loss. Scans never trigger recovery.</span>
        {(offset>0||d.more)&&<div className="inline"><Button disabled={!offset} onClick={()=>onOffset(offset-100)}>Previous</Button><Button disabled={!d.more} onClick={()=>onOffset(offset+100)}>Next</Button></div>}</div>
    </>}</Request>
  </Panel>
}
export function Replay({id,sample}){
  const read=useApi(sample?null:API+'/sagas/'+id+'/replay');
  if(sample)return <Player frames={sample} demo/>;
  return <Request read={read}>{read.data&&<Player key={read.data.as_of} frames={read.data.frames} read={read}/>}</Request>
}
function Player({frames,demo,read}){
  const [index,setIndex]=useState(0),[playing,setPlaying]=useState(false);
  const end=frames.length-1;
  const f=frames[index],last=frames[index-1];
  const seek=n=>{setIndex(n);setPlaying(false)};
  useEffect(()=>{
    if(!playing)return;
    if(index>=end){setPlaying(false);return}
    const timer=setTimeout(()=>setIndex(index+1),1350);
    return ()=>clearTimeout(timer)
  },[index,playing,end]);
  if(!f)return <Empty title="No replay events yet"/>;
  const delta=Math.max(0,new Date(f.at)-new Date(frames[0].at));
  const fields=[['order_state','Order'],['reservation_state','Reservation'],['held','Held units'],['captured_minor','Captured'],['refunded_minor','Refunded']];
  function format(key,v){return v==null?'No receipt':key.endsWith('_minor')?fmtMoney(v):typeof v==='number'?v:words(v)}
  return <Panel title="Transaction replay" subtitle={demo?'Illustrative receipt sequence · Times relative to checkout':'Read-only history · Service receipts and control events in timestamp order'}
    action={!demo&&<div className="inline"><Refresh onClick={read.refresh}/><ExportButton data={read.data} name="receipt-history.json"/></div>}>
    {read?.data.changing&&<div className="notice warn">Checkout changed during the read. Refresh to include new events.</div>}
    <div className="play-stage">
      <div className="inline justify"><span className="stage-time">EVENT {index+1} / {frames.length}　+{(delta/1000).toFixed(3)} s</span><Status value={f.outcome==='APPLIED'?'SUCCEEDED':f.outcome}>{words(f.outcome)}</Status></div>
      <div className="stage-heading" aria-live="polite">{words(f.action)}</div>
      <div className="muted">{words(f.service)} {f.detail&&' / '+words(f.detail)} {!demo&&' / '+fmtTime(f.at)+' · '+clock(f.at)}</div>
      <div className="frame-values">{fields.map(([key,name])=>{
        const changed=last&&last[key]!==f[key];
        return <div key={key} className={changed?'changed':''}><small>{name}</small><strong>{format(key,f[key])}</strong><span>{changed?'Was '+format(key,last[key]):' '}</span></div>
      })}</div>
      <input aria-label="Replay event" type="range" min="0" max={end} value={index} onChange={e=>seek(+e.target.value)}/>
      <div className="inline justify"><div className="inline">
        <Button aria-label="Previous event" disabled={!index} icon={ChevronLeft} onClick={()=>seek(index-1)}/>
        <Button kind="primary" icon={playing?Pause:index===end?RotateCcw:Play} onClick={()=>{if(index===end)setIndex(0);setPlaying(!playing)}}>{playing?'Pause':index===end?'Replay':'Play'}</Button>
        <Button aria-label="Next event" disabled={index===end} icon={ChevronRight} onClick={()=>seek(index+1)}/></div>
        <select className="form-select map-pick" aria-label="Jump to event" value={index} onChange={e=>seek(+e.target.value)}>{frames.map((r,i)=><option key={i} value={i}>{i+1}. {words(r.action)} / {words(r.outcome)}</option>)}</select>
      </div>
    </div>
    <div className="scan-foot">Values reflect this checkout’s receipts only. An acknowledgement can be lost after a charge is recorded. Scrubbing never reissues commands.</div>
  </Panel>
}
export function Sandbox({id,sample}){
  const [scenario,setScenario]=useState('baseline');
  return <Panel title="Recovery sandbox" subtitle={sample?'Example at the point of failure · Computed with the checkout planner':'Two read-only passes · Each scenario reads a fresh copy of current facts'}
    action={<select className="form-select map-pick" aria-label="Sandbox condition" value={scenario} onChange={e=>setScenario(e.target.value)}>{scenarios.map(([k,label])=><option key={k} value={k}>{label}</option>)}</select>}>
    {sample?<Comparison key={scenario} data={sample[scenario]}/>:<LoadComparison key={scenario} id={id} scenario={scenario}/>}
  </Panel>
}
function LoadComparison({id,scenario}){
  const read=useApi(API+'/incidents/'+id+'/sandbox?scenario='+scenario);
  return <Request read={read}>{read.data&&<Comparison data={read.data} key={read.data.observed_at} refresh={read.refresh}/>}</Request>
}
function Comparison({data,refresh}){
  const [choice,setChoice]=useState(data.selected);
  const c=data.candidates.find(a=>a.plan_type===choice),r=c.result;
  const hasProjection=r.verification==='PROJECTED_PASS'&&c.status==='ELIGIBLE';
  const cells=[['Order','order_state'],['Reservation','reservation_state'],['Payment','payment_state'],['Net payment','net_payment_minor'],['Available units','available']];
  function value(item,k){
    const x=k==='available'?item.stock?.available:item[k];
    return x==null?'—':k.endsWith('_minor')?fmtMoney(x):typeof x==='number'?fmtNum(x):words(x);
  }
  return <>
    <div className="sandbox-answer"><div><small>{data.scenario==='baseline'?'Planner recommendation':'What-if recommendation'}</small><strong>{actionName(data.selected)}</strong></div>
      <div className="inline"><Status value="PREVIEW">No writes</Status>{refresh&&<Refresh onClick={refresh}/>}</div></div>
    {(!data.stable||data.unavailable.length>0)&&<div className="notice warn">{!data.stable?'Checkout changed during the read. ':''}{data.unavailable.length?'Unavailable databases / '+data.unavailable.join(', '):''}</div>}
    <div className="plan-compare">{data.candidates.map(a=><button key={a.plan_type} aria-pressed={choice===a.plan_type} onClick={()=>setChoice(a.plan_type)}>
      <strong>{actionName(a.plan_type)}</strong><small>{a.status==='REJECTED'?'Blocked':a.plan_type===data.selected?'Recommended':'Eligible'}</small></button>)}</div>
    <div className="comparison-grid">
      <div><h3>{actionName(choice)}</h3>
        {c.reasons.map((reason,i)=><div className="gate-reason" key={i}>{reason}</div>)}
        {c.status==='ELIGIBLE'&&<><div className="scan-scope">Estimate {fmtMs(c.estimated_ms)} · {c.source==='observed'?'Observed timings':'Includes demo defaults'}</div>
          <ol>{c.actions.map((a,i)=><li key={i}>{words(a)}</li>)}</ol></>}
      </div>
      {hasProjection?<Table headers={['Record','Before','Projected']}>{cells.map(([label,k])=><tr key={k}><td>{label}</td><td>{value(data.before,k)}</td><td className={value(data.before,k)!==value(r,k)?'delta-cell':''}>{value(r,k)}</td></tr>)}</Table>:
        <div className="no-outcome">{c.status==='REJECTED'?'The safety checks blocked this plan.':'This option defers a decision.'} No final business state is projected.</div>}
    </div>
    <div className="scan-foot">Copied-state estimates only. Scenarios cannot approve or queue actions. {data.observed_at&&'Read '+clock(data.observed_at)}</div>
  </>
}

