import React,{useState} from 'react';
import {createRoot} from 'react-dom/client';
import {RotateCcw,Download} from 'lucide-react';
import 'bootstrap/dist/css/bootstrap.min.css';
import './styles.css';
import './console.css';
import './insights.css';
import {ReviewInbox} from './approvals.jsx';
import {reviewState} from './reviewLogic.js';
import {Button,PageHeading} from './ui.jsx';
import {exportJson} from './api.js';

function samples(){
  return [1500000,249900].map((amount,i)=>({
    request_id:'sample-'+i,incident_id:['F6-10001','F6-10002'][i],amount_minor:amount,
    policy_version:'v1',snapshot_hash:['ef8591cb','31bd343a'][i],plan_type:'COMPENSATE',
    failed_step:'CONFIRM_ORDER',risk_tier:i?'MEDIUM':'HIGH',risk_score:i?57:84,
    required_votes:i?1:2,display_status:'PENDING',decisions:[],requested_by:'demo-operator',
    created_at:new Date(Date.now()-i*120000).toISOString(),
    reason:'Order confirmation failed after payment capture. Refund the customer and release the reserved stock.',
    action_list:[{action:'REFUND_PAYMENT',service:'payment'},{action:'RELEASE_STOCK',service:'inventory'},
                 {action:'CANCEL_ORDER',service:'order'},{action:'VERIFY_COMPENSATION',service:'control'}]
  }))
}

function Practice(){
  const [items,setItems]=useState(samples),[actor,setActor]=useState('demo-admin');
  const role=actor==='demo-auditor'?'auditor':'admin';
  function decide(id,body){
    setItems(previous=>previous.map(item=>{
      if(item.request_id!==id)return item;
      const {canVote,final}=reviewState(item,actor,role);
      if(!canVote)return item;
      return {...item,decisions:[...item.decisions,{actor,...body,at:new Date().toISOString()}],
        display_status:body.decision==='reject'?'REJECTED':final?'QUEUED':'PENDING'}
    }))
  }
  return <main className="workspace offline">
    <header className="offline-brand"><b>Data<span>Afterlife</span></b><small>Offline rehearsal · Synthetic cases · No database writes</small></header>
    <PageHeading title="Recovery approvals" description="Review a failed checkout. The ₹15,000 case requires two different administrators. The smaller case needs one."
      actions={<><Button icon={RotateCcw} onClick={()=>{setItems(samples());setActor('demo-admin')}}>Reset cases</Button>
        <Button icon={Download} onClick={()=>exportJson({rehearsal:true,items},'sample-decisions.json')}>Export decisions</Button></>}/>
    <div className="context-strip"><strong>Practice as</strong><div className="switcher" role="group" aria-label="Practice role">
      {['demo-admin','demo-reviewer','demo-auditor'].map((a,i)=><button key={a} aria-pressed={a===actor} onClick={()=>setActor(a)}>{['Admin 1','Admin 2','Auditor'][i]}</button>)}
    </div></div>
    <ReviewInbox items={items} offline actor={actor} role={role} onReview={decide}/>
    <p className="muted">This rehearsal ends at queueing. Only the live worker can execute and verify recovery.</p>
  </main>
}
createRoot(document.getElementById('root')).render(<Practice/>);
