import React,{useState,useId,useRef,useLayoutEffect,useEffect} from 'react';
import {ZoomIn,ZoomOut,Scan,ShoppingCart,Package,Wallet,ClipboardCheck,PackageCheck,Database,ArrowRight,Maximize2,Minimize2,AlertTriangle,Check,Search,ChevronRight} from 'lucide-react';
import {API,words,fmtTime,fmtMoney,short,go} from './api.js';
import {useApi,ErrorLine,Loading,Button,Status,Refresh,Empty,PageHeading} from './ui.jsx';
import definition from './workflow.json';
import {network,networkLayout,pointAfterDrag,preview,reachable,nodeTone,positions,recordGraph} from './graph.js';

const icons={CREATE_ORDER:ShoppingCart,RESERVE_STOCK:Package,CAPTURE_PAYMENT:Wallet,CONFIRM_ORDER:ClipboardCheck,COMMIT_STOCK:PackageCheck};
const titles={CREATE_ORDER:'Create order', RESERVE_STOCK:'Reserve stock',CAPTURE_PAYMENT:'Capture payment',CONFIRM_ORDER:'Confirm order',COMMIT_STOCK:'Commit stock'};
const labels={order:'Order',inventory:'Inventory',payment:'Payment'};
const purpose={
  CREATE_ORDER:'Creates the order with the product, quantity and frozen price.',
  RESERVE_STOCK:'Holds the requested units so another checkout cannot take them.',
  CAPTURE_PAYMENT:'Records a mock charge. Check the receipt before retrying a missing acknowledgement.',
  CONFIRM_ORDER:'Confirms the order after the reservation and payment. A permanent rejection can require a refund.',
  COMMIT_STOCK:'Converts the reservation into committed inventory after confirmation.'
};
const label=n=>n.kind?words(n.record?.record_type||n.service)+' record':titles[n.id]||words(n.id);
const names={fault:'Failure point',impact:'Affected',ok:'Succeeded',store:'Record',design:'Workflow',attention:'Check state',pending:'Other state'};
const palette={fault:'#ff817d',impact:'#f5bd64',ok:'#49d8ae',store:'#79c8fa',design:'#9cafff',attention:'#f5bd64',pending:'#8095ac'};

export function Switch({options,value,onChange,name}) {
  return <div className="switcher" role="group" aria-label={name}>{options.map(([k,v])=><button type="button" aria-pressed={value===k} key={k} onClick={()=>onChange(k)}>{v}</button>)}</div>
}
function useSurface() {
  const ref=useRef(null);
  const [size,setSize]=useState({width:960,height:300});
  useLayoutEffect(()=>{
    const observer=new ResizeObserver(([entry])=>{const {width,height}=entry.contentRect;if(width&&height)setSize({width,height})});
    observer.observe(ref.current);
    return ()=>observer.disconnect();
  },[]);
  return [ref,size];
}

function Canvas({graph,mode,selected,onSelect}) {
  const [ref,{width,height}]=useSurface();
  const uid='edge'+useId().replace(/[^a-z0-9]/gi,'');
  const records=mode==='records', combined=mode==='network', narrow=width<710;
  const [zoom,setZoom]=useState(1),[pan,setPan]=useState({x:0,y:0}),[moves,setMoves]=useState({});
  const drag=useRef(), moved=useRef(false);
  useEffect(()=>{setPan({x:0,y:0});setMoves({});setZoom(1)},[narrow,mode]);
  function start(e){
    if(e.button!==0)return;
    const id=e.target.closest('[data-node]')?.dataset.node;
    moved.current=false;
    drag.current={id,x:e.clientX,y:e.clientY,pan,point:pos[id],pointer:e.pointerId};
  }
  function move(e){
    const d=drag.current;if(!d||d.pointer!==e.pointerId)return;
    const dx=e.clientX-d.x,dy=e.clientY-d.y;
    if(!moved.current && Math.hypot(dx,dy)<5)return;
    if(!moved.current)e.currentTarget.setPointerCapture(e.pointerId);
    moved.current=true;
    if(d.id)setMoves(prev=>({...prev,[d.id]:pointAfterDrag(d.point,dx,dy,width,height,zoom)}));
    else setPan({x:d.pan.x+dx,y:d.pan.y+dy});
  }
  function reset(){setZoom(1);setMoves({});setPan({x:0,y:0})}
  function scale(delta){setZoom(z=>Math.max(.6,Math.min(2.4,+(z+delta).toFixed(1))))}
  const {nodes,edges}=combined?network(graph):records?recordGraph(graph):graph;
  const pos={...(combined?networkLayout(nodes,narrow):positions(nodes,records,narrow)),...moves};
  const focus=selected || (graph.nodes.some(n=>n.id===graph.failed_step)?graph.failed_step:null) || graph.nodes.find(n=>n.state!=='SUCCEEDED')?.id || graph.nodes.at(-1)?.id;
  const links=new Set([focus,...edges.filter(e=>e.source===focus||e.target===focus).flatMap(e=>[e.source,e.target])]);
  const find=id=>nodes.find(n=>n.id===id);
  const xy=id=>[pos[id].x*width/100,pos[id].y*height/100];
  return <div ref={ref} className={'map-surface '+(narrow?'vertical ':'')+mode}>
    <div className="graph-tools">
      <button aria-label="Zoom out" disabled={zoom<=.6} onClick={()=>scale(-.2)}><ZoomOut size={15}/></button>
      <button aria-label="Reset graph layout" title="Reset graph layout" onClick={reset}>{Math.round(zoom*100)}% <Scan size={13}/></button>
      <button aria-label="Zoom in" disabled={zoom>=2.4} onClick={()=>scale(.2)}><ZoomIn size={15}/></button>
    </div>
    <div className="graph-pan" onPointerDown={start} onPointerMove={move}
      onPointerUp={()=>drag.current=null} onPointerCancel={()=>drag.current=null} onPointerLeave={()=>{if(!moved.current)drag.current=null}}>
    <div className="graph-world" style={{transform:'translate('+pan.x+'px,'+pan.y+'px) scale('+zoom+')'}}>

    <svg width="100%" height="100%" className="map-lines" aria-hidden="true">
      <defs>{Object.entries(palette).map(([key,color])=><marker key={key} id={uid+key} markerWidth="8" markerHeight="8" refX="7" refY="4" orient="auto" markerUnits="userSpaceOnUse"><path d="M0 0 L8 4 L0 8 L2 4 Z" fill={color}/></marker>)}</defs>
      {edges.map(({source,target,reference})=>{
        if(!pos[source]||!pos[target])return null;
        const [a,b]=xy(source),[x,y]=xy(target);
        const usingRecord=records||reference;
        const horizontal=usingRecord?narrow:!narrow;
        const r=narrow?25:29;
        const above=y<b && !horizontal;
        const startX=a+(horizontal?r:0), startY=b+(horizontal?0:above?-r:r+47);
        const endX=x-(horizontal?r+4:0),endY=y-(horizontal?0:above?-r-47:r+4);
        const midX=(startX+endX)/2, midY=(startY+endY)/2;
        const curve=horizontal?[midX,startY,midX,endY]:[startX,midY,endX,midY];
        const path='M'+startX+' '+startY+' C'+curve.join(' ')+' '+endX+' '+endY;
        const active=source===focus||target===focus;
        const tone=usingRecord?(find(source).affected?'impact':'store'):nodeTone(find(target),graph);
        return <g key={source+target} opacity={selected && !active ? 0.32 : 1}>
          <path d={path} stroke="#0d1725" strokeWidth="6" fill="none"/>
          <path d={path} stroke={palette[tone]} strokeWidth={active?2.4:1.8} className={tone==='impact'?'propagate':''} markerEnd={usingRecord?undefined:'url(#'+uid+tone+')'} strokeDasharray={usingRecord||tone==='impact'?'6 5':undefined} fill="none"/>
        </g>
      })}
    </svg>
    {nodes.map(n=>{
      const Icon=icons[n.id]||Database,tone=nodeTone(n,graph),active=n.id===focus;
      const descriptor=n.kind?(n.affected?'Affected':labels[n.service]):graph.preview?(n.affected?names[tone]:labels[n.service]):words(n.state);
      return <button key={n.id} type="button" aria-pressed={active} aria-label={label(n)+', '+descriptor+', '+names[tone]} data-node={n.id} onClick={e=>{if(!moved.current||!e.detail)onSelect(n.id)}}
        className={'map-point '+tone+(active?' picked':'')+(selected&&!links.has(n.id)?' distant':'')}
        style={{left:pos[n.id].x+'%',top:pos[n.id].y+'%','--node':palette[tone]}}>
        <span className="map-orb"><Icon size={narrow?20:23} strokeWidth={1.8}/>{(tone==='fault'||tone==='ok')&&<i>{tone==='fault'?<AlertTriangle size={12}/>:<Check size={13}/>}</i>}</span>
        <span className="map-label"><strong>{label(n)}</strong><small>{descriptor}</small></span>
      </button>
    })}
    </div></div>
  </div>
}

export function Graph({graph,source,steps=[],action}) {
  const [mode,setMode]=useState('network'),[selected,setSelected]=useState(null),[wide,setWide]=useState(false);
  const box=useRef(null),focusButton=useRef(null);
  useEffect(()=>{setSelected(null)},[graph?.failed_step]);
  useEffect(()=>{
    if(!wide)return;
    const old=document.body.style.overflow;document.body.style.overflow='hidden';
    const key=e=>{
      if(e.key==='Escape')setWide(false);
      if(e.key==='Tab'){
        const all=[...box.current.querySelectorAll('button:not(:disabled),a[href],summary,select')];
        if(e.shiftKey&&document.activeElement===all[0]){e.preventDefault();all.at(-1)?.focus()}
        else if(!e.shiftKey&&document.activeElement===all.at(-1)){e.preventDefault();all[0]?.focus()}
      }
    };
    document.addEventListener('keydown',key);
    return ()=>{document.removeEventListener('keydown',key);document.body.style.overflow=old;focusButton.current?.focus()};
  },[wide]);
  if(!graph?.nodes?.length)return <Empty title="No workflow graph available"/>;
  const {nodes,edges}=mode==='network'?network(graph):mode==='records'?recordGraph(graph):graph;
  const byId=id=>nodes.find(n=>n.id===id);
  const current=byId(selected)||byId(graph.failed_step)||graph.nodes.find(n=>n.state!=='SUCCEEDED')||graph.nodes.at(-1);
  const step=steps.find(s=>s.step_name===current.id);
  const peers=edges.filter(e=>e.source===current.id||e.target===current.id);
  const downstream=reachable(graph.edges,current.id);
  const affected=graph.nodes.filter(n=>n.affected);
  const select=id=>setSelected(id);
  const fullLabel=wide?'Close expanded view':'Expand graph';
  return <section ref={box} className={'graph-card'+(wide?' expanded':'')} role={wide?'dialog':'region'} aria-modal={wide||undefined} aria-label="Dependency graph">
    <header className="map-head"><div><h2>Dependency graph</h2><span>{source}</span></div>
      <div className="inline wrap"><Switch name="Graph view" options={[['network','Network'],['flow','Workflow'],['records','Records']]} value={mode} onChange={v=>{setMode(v);if(current.kind)setSelected(null)}}/>
        {action}<button ref={focusButton} className="icon-btn" type="button" title={fullLabel} aria-label={fullLabel} onClick={()=>setWide(!wide)}>{wide?<Minimize2 size={16}/>:<Maximize2 size={16}/>}</button>
      </div>
    </header>
    <Canvas graph={graph} mode={mode} selected={byId(selected)?.id} onSelect={select}/>
    <div className="map-key"><div className="inline wrap">
      {Array.from(new Set(nodes.map(n=>nodeTone(n,graph)))).map(t=><span key={t}><i style={{background:palette[t]}}/>{names[t]}</span>)}
      {mode!=='records'&&<span><ArrowRight size={16}/>Step order</span>}{mode!=='flow'&&<span><span className="dash-link"/>Record link</span>}
    </div><span>{affected.length} of {graph.nodes.length} steps affected</span></div>
    {graph.scope==='verification_cross_store_conservative'&&<div className="notice warn">Cross-store verification failed. All steps are in scope.</div>}
    <div className="node-inspector" aria-live="polite">
      <div className="inspect-intro"><div className="inline wrap"><h3>{label(current)}</h3>{!graph.preview&&!current.kind&&<Status value={current.state}/>}</div>
        <p>{current.kind?'Operations connected to this record share its identity.':purpose[current.id]}</p>
        {step&&<small>{step.attempt_count} attempts {step.last_error&&' / '+words(step.last_error)}</small>}
      </div>
      <div className="inspect-links"><small>{mode==='records'?'Record links':'Direct dependencies'}</small>
        {peers.map(e=>{const incoming=e.target===current.id;const peer=byId(incoming?e.source:e.target);return peer&&<button key={peer.id} onClick={()=>select(peer.id)}>{mode!=='records'&&<span>{e.reference?(incoming?'Used by':'Uses'):incoming?'Needs':'Enables'}</span>}{label(peer)} <ChevronRight size={13}/></button>})}
        {!peers.length&&<span>No links</span>}
      </div>
      <div className="inspect-meta"><small>{graph.preview?(current.kind?'Shared record':'Potential impact'):'Record evidence'}</small>
        {graph.preview?<><b>{current.kind?peers.length+' linked operation'+(peers.length===1?'':'s'):downstream.length+' downstream step'+(downstream.length===1?'':'s')}</b><span>{labels[current.service]} database</span></>:<>
          <b>{current.record?.evidence==='step_acknowledged'?'Acknowledged step':'Expected identity only'}</b>
          <span>{labels[current.service]} / {words(current.record?.record_type)}</span></>}
      </div>
    </div>
    {!current.kind&&<div className="trace-row"><small>Downstream path</small>{downstream.length?downstream.map(id=><button key={id} onClick={()=>select(id)}><ArrowRight size={13}/>{titles[id]||words(id)}</button>):<span>Final step</span>}<small>Drag a node or pan the canvas</small></div>}
    <details className="map-details"><summary>Inspect nodes and edges ({nodes.length} nodes, {edges.length} links)</summary>
      {nodes.map(n=><div key={n.id}><strong>{label(n)}</strong><span>{edges.filter(e=>e.source===n.id).map(e=>byId(e.target)).filter(Boolean).map(label).join(', ')||'No outgoing links'}</span><code>{n.record?.record_id||n.service}</code></div>)}
      {graph.reverse_completed_candidates?.length>0&&<p>Reverse review order: {graph.reverse_completed_candidates.map(v=>titles[v]||words(v)).join(' → ')}. Each action still requires a safe plan.</p>}
    </details>
  </section>
}

export function LiveGraph({sagaId,incident,steps,initial='current'}){
  const [view,setView]=useState(initial);
  const read=useApi(API+'/sagas/'+sagaId+'/dependencies',{interval:6000});
  const archived=incident?.dependency_analysis?.nodes?.length?incident.dependency_analysis:null;
  const recorded=view==='recorded'&&archived;
  const graph=recorded?archived:read.data;
  return <div className="map-group">

    {!recorded&&<ErrorLine error={read.error} stale={!!read.data}/>}
    {graph?<Graph key={sagaId} graph={graph} steps={recorded?[]:steps}
       source={recorded?'Recorded impact / '+fmtTime(incident.assessed_at):read.error?'Last received checkout state':'Checkout '+short(sagaId)+' / Forward steps'}
       action={<>{archived&&<select aria-label="Dependency source" className="form-select map-pick" value={recorded?'recorded':'current'} onChange={e=>setView(e.target.value)}><option value="recorded">At assessment</option><option value="current">Current checkout</option></select>}{!recorded&&<Refresh onClick={read.refresh}/>}</>}/>:read.loading?<Loading/>:<Empty title="Current graph unavailable" action={<div className="inline"><Button onClick={read.refresh}>Retry</Button>{archived&&<Button onClick={()=>setView('recorded')}>View assessment</Button>}</div>}/>}
  </div>
}

export function Blueprint(){
  const [failed,setFailed]=useState('CONFIRM_ORDER');
  return <Graph graph={preview(definition,failed)} source="What-if preview / No database changes"
    action={<select className="form-select map-pick" aria-label="Preview failure point" value={failed} onChange={e=>setFailed(e.target.value)}><option value="">No failure</option>{definition.nodes.map(n=><option key={n.id} value={n.id}>Failure at {label(n)}</option>)}</select>}/>;
}

function SelectedCheckout({id}){
  const detail=useApi(API+'/sagas/'+id,{interval:5500});
  const d=detail.data;
  const incident=useApi(d?.incident_id?API+'/incidents/'+d.incident_id:null,{interval:6000});
  return <><ErrorLine error={detail.error} stale={!!d}/><ErrorLine error={incident.error} stale={!!incident.data}/>
    {d&&<div className="context-strip"><div className="inline wrap"><strong>{d.sku}</strong><span>{fmtMoney(d.amount_minor)}</span><Status value={d.state}/></div><div className="inline wrap"><a href={'#sagas/'+id}>Open checkout</a>{d.incident_id&&<a href={'#incidents/'+d.incident_id}>Inspect incident</a>}</div></div>}
    <LiveGraph sagaId={id} steps={d?.steps} incident={incident.data}/>
  </>
}
export function Explorer({id,onCheckout}){
  const [search,setSearch]=useState(''),[query,setQuery]=useState('');
  useEffect(()=>{const t=setTimeout(()=>setQuery(search.trim()),250);return()=>clearTimeout(t)},[search]);
  const list=useApi(API+'/sagas?limit=15&search='+encodeURIComponent(query),{interval:10000});
  const items=list.data?.items||[];
  return <><PageHeading title="Dependencies" description="Trace a checkout or explore the effect of a failed step." actions={<Button kind="primary" onClick={onCheckout}>New checkout</Button>}/>
    <div className="map-controls"><div className="search-box"><Search size={16}/><input className="form-control" placeholder="Find order, SKU or checkout" aria-label="Find a checkout" value={search} onChange={e=>setSearch(e.target.value)}/></div>
      <select className="form-select" aria-label="Choose a checkout" value={id||''} onChange={e=>go('dependencies',e.target.value)}>
       <option value="">Workflow preview</option>
       {id&&!items.some(s=>s.saga_id===id)&&<option value={id}>Selected checkout / {short(id)}</option>}
       {items.map(s=><option key={s.saga_id} value={s.saga_id}>{short(s.saga_id)} / {s.sku} / {words(s.state)} / {fmtTime(s.created_at)}</option>)}
      </select>
    </div>
    <ErrorLine error={list.error}/>{query&&!items.length&&!list.loading&&!list.error&&<p className="muted">No matching checkouts</p>}
    {query&&items.length>0&&<div className="search-results" aria-label="Checkout search results">{items.slice(0,5).map(s=><a key={s.saga_id} href={'#dependencies/'+s.saga_id}><strong>{s.sku}</strong> <span>{short(s.saga_id)}</span><span>{fmtMoney(s.amount_minor)}</span><Status value={s.state}/><ArrowRight size={15}/></a>)}</div>}
    {id?<SelectedCheckout id={id} key={id}/>:<Blueprint/>}
  </>
}
