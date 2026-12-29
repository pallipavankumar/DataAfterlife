import React,{useState,useEffect} from 'react';
import {Download,ShieldCheck,ArrowUpRight,Check,X,Inbox} from 'lucide-react';
import {API,call,exportJson,fmtMoney,fmtTime,short,words,go} from './api.js';
import {AdminGate,Button,Empty,ErrorLine,KeyValue,Loading,Modal,PageHeading,Pager,Panel,Refresh,Status,useApi} from './ui.jsx';
import {reviewState} from './reviewLogic.js';
import './approvals.css';

export function ReportButton({id,token}){
  const [busy,setBusy]=useState(false),[error,setError]=useState(null);
  async function download(){
    setBusy(true);setError(null);
    try{exportJson(await call(API+'/incidents/'+encodeURIComponent(id)+'/report',{token}),'incident-'+id+'.json')}
    catch(e){setError(e)}finally{setBusy(false)}
  }
  return <><Button icon={Download} disabled={busy} onClick={download}>{busy?'Preparing report…':'Incident report'}</Button><ErrorLine error={error}/></>
}

function Deadline({seconds}){
  const [left,setLeft]=useState(seconds);
  useEffect(()=>{
    setLeft(seconds);
    const timer=setInterval(()=>setLeft(v=>Math.max(0,v-1)),1000);
    return ()=>clearInterval(timer)
  },[seconds]);
  if(!seconds)return null;
  return <KeyValue label="Time left"><span className={left<=15?'text-amber':'text-teal'}>{left}s</span></KeyValue>
}

function ReviewDetail({item,actor,role,token,onReview,offline,disabled}){
  const [choice,setChoice]=useState(''),[reason,setReason]=useState(''),[busy,setBusy]=useState(false),[error,setError]=useState(null);
  const {count,voted,pending,final,canVote}=reviewState(item,actor,role);
  async function submit(){
    if(!canVote||busy||disabled||!choice||reason.trim().length<3)return;
    setBusy(true);setError(null);
    try{await onReview(item.request_id,{decision:choice,reason:reason.trim()});setChoice('');setReason('')}
    catch(e){setError(e)}finally{setBusy(false)}
  }
  const status=item.execution_state||item.display_status;
  return <Panel className="review-details" title={words(item.plan_type)} subtitle={'Incident '+short(item.incident_id)+' / '+words(item.failed_step)} action={<Status value={status}/>}>
    <div className="review-facts">
      <KeyValue label="Checkout">{fmtMoney(item.amount_minor)}</KeyValue>
      <KeyValue label="Risk">{words(item.risk_tier)} · {item.risk_score??'—'}</KeyValue>
      <KeyValue label="Policy">{item.policy_version}</KeyValue>
      <KeyValue label="Snapshot">{short(item.snapshot_hash)}</KeyValue>
      {pending&&!offline&&<Deadline seconds={item.seconds_left}/>}
    </div>
    <div className="review-note"><small>{item.requested_by} · {fmtTime(item.created_at)}</small><p>{item.reason}</p></div>
    <h3 className="section-label">Proposed actions</h3>
    <ol className="review-steps">{item.action_list.map((a,i)=><li key={i}><span>{i+1}</span>{words(a.action||a.action_type)}<small>{words(a.service||a.target_service)}</small></li>)}</ol>
    <div className="inline justify"><h3 className="section-label">Decision history</h3><strong>{count} of {item.required_votes} approved</strong></div>
    <div className="vote-track">{Array.from({length:item.required_votes},(_,i)=><span key={i} className={i<count?'filled':''}/>)}</div>
    {item.decisions.map(v=><div className="review-note" key={v.actor}><small>{v.actor} · {fmtTime(v.at)}</small><p><b>{v.decision==='approve'?'Approved':'Rejected'}</b> · {v.reason}</p></div>)}
    {pending&&<p className="muted">{voted?'Your decision is recorded. A different administrator must continue.':role!=='admin'?'Waiting for administrator review.':final?'Your approval will queue the recovery.':'A second administrator must approve before recovery can start.'}</p>}
    {status==='STALE'&&<p className="text-amber">The evidence changed. Simulate a new plan and submit a fresh request.</p>}
    {status==='REJECTED'&&<p className="muted">Closed without execution. Review the reason before simulating a new plan.</p>}
    <div className="inline wrap review-actions">
      {canVote&&<><Button kind="primary" disabled={disabled||busy} icon={Check} onClick={()=>setChoice('approve')}>Approve</Button>
        <Button disabled={disabled||busy} icon={X} onClick={()=>setChoice('reject')}>Reject</Button></>}
      {!offline&&<><Button icon={ArrowUpRight} onClick={()=>go('incidents',item.incident_id)}>Incident</Button><ReportButton id={item.incident_id} token={token}/></>}
    </div>
    {choice&&<Modal title={choice==='reject'?'Reject request':'Approve recovery'} onClose={()=>!busy&&setChoice('')}>
      <p>{words(item.plan_type)} · {fmtMoney(item.amount_minor)} · Incident {short(item.incident_id)}</p>
      <div className="notice warn">{offline?'Rehearsal only. No database writes.':choice==='reject'?'Rejection closes this request.':'The last required approval queues real changes in the demo databases.'}</div>
      <ErrorLine error={error}/>
      <label htmlFor="decision-note" className="field-label">Reason for this decision</label>
      <textarea id="decision-note" rows={3} className="form-control" value={reason} maxLength={500} onChange={e=>setReason(e.target.value)}/>
      <div className="modal-actions"><Button disabled={busy} onClick={()=>setChoice('')}>Cancel</Button>
        <Button kind="primary" icon={ShieldCheck} disabled={disabled||!canVote||busy||reason.trim().length<3} onClick={submit}>{choice==='reject'?'Confirm rejection':final?'Approve and queue':'Record approval'}</Button>
      </div>
    </Modal>}
  </Panel>
}

export function ReviewInbox({items,offset,total,onPage,...props}){
  const [selected,setSelected]=useState(null);
  const item=items.find(i=>i.request_id===selected)||items[0];
  useEffect(()=>{if(item)setSelected(item.request_id)},[item?.request_id]);
  return <div className="review-grid">
    <Panel title="Requests" subtitle="Pending reviews first" className="review-list">
      {items.map(r=><button key={r.request_id} aria-pressed={r===item} onClick={()=>setSelected(r.request_id)}>
        <span className="inline justify wrap"><strong>{words(r.plan_type)}</strong><Status value={r.execution_state||r.display_status}/></span>
        <span className="inline justify wrap"><span>{fmtMoney(r.amount_minor)}</span><small>{short(r.incident_id)}</small></span>
        <small>{fmtTime(r.created_at)}</small>
      </button>)}
      {!props.offline&&<Pager offset={offset} total={total} limit={25} onChange={onPage}/>}
    </Panel>
    {item&&<ReviewDetail key={item.request_id} item={item} {...props}/>}
  </div>
}

export function Approvals({token,role,actor,onConnect}){
  const [offset,setOffset]=useState(0),[result,setResult]=useState(null);
  const queue=useApi(token?API+'/approvals?limit=25&offset='+offset:null,{token,interval:3500});
  async function onReview(id,body){
    const response=await call(API+'/approvals/'+id+'/decision',{method:'POST',token,body});
    setResult(response);queue.refresh();
  }
  return <><PageHeading title="Recovery approvals" description="Review the proposed changes and the evidence behind each decision." actions={<Button icon={ArrowUpRight} onClick={()=>go('incidents')}>Incidents</Button>}/>
    <AdminGate token={token} onConnect={onConnect}>
      <div className="context-strip"><div className="inline wrap"><ShieldCheck size={18}/><strong>{actor}</strong>
        {queue.data&&<span>Two administrators required from {fmtMoney(queue.data.dual_threshold_minor)}. One below.</span>}</div><Refresh onClick={queue.refresh}/></div>
      <ErrorLine error={queue.error} stale={!!queue.data}/>
      {result&&<div role="status" className="notice good">Request {short(result.request_id)} · {result.status==='QUEUED'?'Queued for the worker. Check execution before reporting success.':result.status==='PENDING'?'First approval recorded. Awaiting a second administrator.':'Rejected without execution.'}</div>}
      {queue.loading?<Loading/>:queue.data?.items.length?<ReviewInbox items={queue.data.items} offset={offset} total={queue.data.total} onPage={setOffset} token={token} role={role} actor={actor} onReview={onReview} disabled={!!queue.error}/>:
        !queue.error&&<Panel><Empty icon={Inbox} title="No requests here" message="An operator can open an incident, simulate plans and request approval for an eligible plan." action={offset?<Button onClick={()=>setOffset(0)}>First page</Button>:<Button onClick={()=>go('incidents')}>Browse incidents</Button>}/></Panel>}
    </AdminGate>
  </>
}
