import React,{useEffect,useRef,useState} from 'react';
import {AlertTriangle,CheckCircle2,ChevronLeft,ChevronRight,CircleDashed,Database,Download,KeyRound,RefreshCw,ShieldCheck,X,ArrowRight,Activity} from 'lucide-react';
import {call,fmtNum,fmtTime,words,exportJson} from './api.js';

export function useApi(path,{token='',interval=0,allow503=false}={}){
  const [state,setState]=useState({data:null,error:null,loading:!!path});
  const refreshRef=useRef(()=>{});
  useEffect(()=>{
    let alive=true,working=false;const controller=new AbortController();
    setState({data:null,error:null,loading:!!path});
    const run=async()=>{
      if(!path||working)return;working=true;
      try{const data=await call(path,{token,allow503,signal:controller.signal});if(alive)setState({data,error:null,loading:false})}
      catch(error){if(alive&&error.name!=='AbortError')setState(p=>({...p,error,loading:false}))}
      finally{working=false}
    };
    refreshRef.current=run;run();const timer=interval&&path?setInterval(run,interval):null;
    return ()=>{alive=false;controller.abort();if(timer)clearInterval(timer)};
  },[path,token,interval,allow503]);
  return {...state,refresh:()=>refreshRef.current()};
}
export function Status({value,children}){
  const s=String(value??'UNKNOWN').toUpperCase();
  let tone=['READY','COMPLETED','COMPENSATED','RESOLVED','VERIFIED','SUCCEEDED','PASS','ELIGIBLE','LOW','SELECTED','CONNECTED','MODEL','EXECUTED','PROJECTED_PASS'].includes(s)?'good':
    ['HIGH','FAILED','REJECTED','UNAVAILABLE','DEGRADED','FAIL','PROJECTED_FAIL'].includes(s)?'bad':
    ['WAITING','MANUAL_REQUIRED','UNKNOWN','STALE','MEDIUM','DETERMINISTIC','MIGRATION_REQUIRED','DEFERRED'].includes(s)?'warn':'neutral';
  return <span className={'status-pill '+tone}><i/>{children||words(s)}</span>
}
export function Button({children,icon:Icon,kind='secondary',className='',...props}){return <button className={'btn da-btn '+kind+' '+className} {...props}>{Icon&&<Icon size={16}/>}<span>{children}</span></button>}
export function Panel({title,subtitle,action,children,className=''}){return <section className={'panel '+className}>{(title||action)&&<div className="panel-head"><div>{title&&<h2>{title}</h2>}{subtitle&&<p>{subtitle}</p>}</div>{action}</div>}{children}</section>}
export function Empty({title='No records yet',message,icon:Icon=CircleDashed,action}){return <div className="empty"><div className="empty-icon"><Icon size={24}/></div><strong>{title}</strong>{message&&<p>{message}</p>}{action}</div>}
export function ErrorLine({error,stale=false}){return error?<div role="alert" className="notice error"><AlertTriangle size={17}/><div>{error.message||String(error)}{stale&&<small>Showing the last successful response; it may be outdated.</small>}</div></div>:null}
export function Loading(){return <div className="loading"><span className="spinner-border spinner-border-sm"/> Loading from the API…</div>}
export function PageHeading({title,description,actions}){return <header className="page-heading"><div><h1>{title}</h1><p>{description}</p></div><div className="heading-actions">{actions}</div></header>}
export function KeyValue({label,children}){return <div className="kv"><span>{label}</span><strong>{children??'—'}</strong></div>}
export function Progress({value,tone='teal'}){const w=Math.min(100,Math.max(0,Number(value)||0));return <div className="mini-progress"><span className={tone} style={{width:w+'%'}}/></div>}
export function Table({headers,children,empty}){return <div className="table-responsive"><table className="table da-table"><thead><tr>{headers.map((h,i)=><th key={i}>{h}</th>)}</tr></thead><tbody>{children}</tbody></table>{empty&&<Empty title="No matching records" message="Try another filter."/>}</div>}
export function Pager({offset,limit,total,onChange,more}){return <div className="pager"><small>{total!=null?total===0?'0 records':`${offset+1}–${Math.min(offset+limit,total)} of ${total}`: `Page ${Math.floor(offset/limit)+1}`}</small><div><button aria-label="Previous page" className="icon-btn" disabled={offset===0} onClick={()=>onChange(Math.max(0,offset-limit))}><ChevronLeft size={17}/></button><button aria-label="Next page" className="icon-btn" disabled={total!=null?offset+limit>=total:!more} onClick={()=>onChange(offset+limit)}><ChevronRight size={17}/></button></div></div>}
export function Modal({title,children,onClose,wide=false}){
  const close=useRef(null),dialog=useRef(null),onCloseRef=useRef(onClose);onCloseRef.current=onClose;
  useEffect(()=>{const previous=document.activeElement;close.current?.focus();
    function key(e){if(e.key==='Escape'){e.preventDefault();onCloseRef.current();return}if(e.key==='Tab'){
      const focusable=Array.from(dialog.current?.querySelectorAll('button:not(:disabled),input:not(:disabled),textarea:not(:disabled),select:not(:disabled),a[href],summary,[tabindex="0"]')||[]);
      if(!focusable.length)return;const first=focusable[0],last=focusable.at(-1);
      if(e.shiftKey&&document.activeElement===first){e.preventDefault();last.focus()}else if(!e.shiftKey&&document.activeElement===last){e.preventDefault();first.focus()}
    }}
    document.addEventListener('keydown',key);const prev=document.body.style.overflow;document.body.style.overflow='hidden';
    return()=>{document.removeEventListener('keydown',key);document.body.style.overflow=prev;previous?.focus?.()}
  },[]);
  return <div className="modal-overlay" onMouseDown={e=>{if(e.target===e.currentTarget)onClose()}}><section ref={dialog} role="dialog" aria-modal="true" aria-label={title} className={'da-modal '+(wide?'wide':'')}><div className="modal-heading"><h2>{title}</h2><button ref={close} onClick={onClose} aria-label="Close dialog" className="icon-btn"><X size={20}/></button></div>{children}</section></div>
}
export function AdminGate({onConnect,children,token}){return token?children:<Empty icon={KeyRound} title="Sign in to continue" message="Use a local role token to open this workspace." action={<Button icon={KeyRound} kind="primary" onClick={onConnect}>Sign in</Button>}/>}
export function ExportButton({data,name}){return <Button icon={Download} onClick={()=>exportJson(data,name)} disabled={data==null}>Export JSON</Button>}
export function Refresh({onClick}){return <button className="icon-btn" title="Refresh" aria-label="Refresh" onClick={onClick}><RefreshCw size={17}/></button>}
export function JsonDetails({data,title='Evidence (JSON)'}){return data!=null&&<details className="json-details"><summary>{title}</summary><pre>{JSON.stringify(data,null,2)}</pre></details>}
export function Verify({result}){if(!result)return <Empty title="Verification pending" message="A terminal result requires authoritative checks."/>;return <div><div className="verify-heading"><Status value={result.result||result.verification}/><strong>{words(result.target||result.projected_state||'Verification')}</strong></div><div className="verification-list">{Object.entries(result.checks||{}).map(([key,value])=><div key={key}><span>{key}</span><Status value={value?'PASS':'FAIL'}/></div>)}</div><JsonDetails data={result}/></div>}
