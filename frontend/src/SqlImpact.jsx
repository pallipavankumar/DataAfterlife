import React,{useId,useRef,useState} from 'react';
import {ArrowRight,ArrowLeft,ChevronRight,Database,Upload,ScanSearch,ShieldCheck,Table2,AlertTriangle,RotateCcw} from 'lucide-react';
import {fmtMoney} from './api.js';
import {Button,PageHeading,Table,ExportButton,ErrorLine} from './ui.jsx';
import {validateCatalog} from './schema.js';
import {quote} from './sqlParser.js';
import {analyzeChange,graphLayout} from './sqlImpact.js';
import sample from './schema-example.json';
import shop from './shop-rows.json';
import './sql-impact.css';

const examples=[
  ['Referenced order','DELETE FROM orders WHERE order_id = 1001;'],
  ['Paid cancellation',"UPDATE orders SET status = 'CANCELLED' WHERE order_id = 1002;"],
  ['Tracking update',"UPDATE shipments SET tracking_code = 'DEMO-802' WHERE shipment_id = 802;"],
  ['All orders','DELETE FROM orders;']
];
const stringify=x=>x==null?'NULL':String(x);
const cell=(key,x)=>key.endsWith('_minor')&&typeof x==='number'?fmtMoney(x):stringify(x);
const display=row=>Object.entries(row).map(([k,v])=>k+' = '+cell(k,v)).join(' · ');

export function ImpactMap({result}){
  const {counts,edges,stmt,changes}=result;
  const [chosen,setChosen]=useState(stmt.target);
  const uid='path'+useId().replace(/[^a-z0-9]/gi,'');
  const {positions,height,width}=graphLayout(counts,edges);
  const related=edges.filter(e=>e.target===chosen||e.source===chosen);
  const visible=counts.find(c=>c.name===chosen);
  const paths=new Map();
  for(const e of edges)paths.set(JSON.stringify([e.target,e.source]),e);
  const structural=changes===null;
  return <section className="sql-graph">
    <div className="sql-graph-head"><h3>Dependency impact</h3>
      <small>{counts.length-1} dependent tables · Arrows lead to referencing tables</small></div>
    <div className="sql-scroll" tabIndex={0} aria-label="Scrollable graph of dependent tables">
      <div className="sql-canvas" style={{width,height}}>
        <svg width={width} height={height} aria-hidden="true">
          {['#69b8da','#efae63','#587085'].map((fill,i)=><marker key={fill} id={uid+i} markerWidth="7" markerHeight="7" refX="6" refY="3.5" orient="auto"><path d="M0 0L7 3.5L0 7Z" fill={fill}/></marker>)}
          {[...paths].map(([key,e])=>{
            const a=positions.get(e.target),b=positions.get(e.source);
            const active=e.target===chosen||e.source===chosen;
            const kind=structural?0:counts.find(c=>c.name===e.source).count?1:2;
            const d=a===b?'M'+(a.x-30)+' '+(a.y-30)+' v-19 h60 v18':
              a.x>=b.x?'M'+a.x+' '+(a.y+30)+' C'+a.x+' '+(height-3)+' '+b.x+' '+(height-3)+' '+b.x+' '+(b.y+32):
              'M'+(a.x+88)+' '+a.y+' C'+(a.x+130)+' '+a.y+' '+(b.x-130)+' '+b.y+' '+(b.x-91)+' '+b.y;
            return <path key={key} d={d} fill="none" stroke={['#69b8da','#efae63','#587085'][kind]} strokeWidth={active?2:1.5} strokeDasharray={kind===2?'4 5':undefined} opacity={active?1:.72} markerEnd={'url(#'+uid+kind+')'}/>;
          })}
        </svg>
        {counts.map(({name,count})=>{
          const {x,y,level}=positions.get(name);
          return <button key={name} type="button" className={'sql-node '+(!level?'root':structural?'catalog':count?'linked':'quiet')} aria-pressed={chosen===name} onClick={()=>setChosen(name)} style={{left:x,top:y}} title={name}>
            <strong><Table2 size={14}/><span>{name}</span></strong><small>{structural?(!level?'SQL target':level===1?'Direct':'Indirect'):!level?count+' matched':count+' linked'}</small>
          </button>
        })}
      </div>
    </div>
    <div className="sql-evidence"><strong>{chosen}</strong><span>{structural?'Rows unknown':visible.count+(chosen===stmt.target?' matched':' linked')+' in input'}</span>
      {related.map((e,i)=><code key={i}>{e.source}.{e.columns.join(', ')} → {e.target}.{e.target_columns.join(', ')||'PK'}</code>)}
      {!related.length&&<small>No downstream foreign keys in this view.</small>}
    </div>
  </section>
}

function RowPreview({result,catalog}){
  const {changes,stmt}=result;
  if(changes===null)return <p className="muted">Only schema metadata is available. Record counts, payment exposure and execution outcomes are unknown.</p>;
  if(!changes.length)return <p className="muted">No rows matched the filter.</p>;
  const pk=catalog.tables.find(t=>t.name===stmt.target).primary_key;
  const keys=stmt.assignments.map(a=>a.name);
  const show=catalog.engine==='local'?row=>Object.entries(row).map(([k,v])=>k+' = '+JSON.stringify(v)).join(' / '):display;
  const subset=r=>Object.fromEntries(keys.map(k=>[k,r[k]]));
  return <><p className="muted">Preview of the first 100 matches. No records are written.</p>
    <Table headers={['Key','Before','Requested outcome']}>{changes.slice(0,100).map(({before,after},i)=><tr key={i}>
      <td>{pk.length?pk.map(k=>String(before[k])).join(' / '):'Match '+(i+1)}</td><td>{show(after?subset(before):before)}</td>
      <td>{after?show(subset(after)):'Remove row'}</td></tr>)}</Table></>
}
export function Report({result,catalog,source}){
  const [tab,setTab]=useState('graph');
  const {stmt,changes,context,score,level,blockers,warnings,related,factors,advice,verdict}=result;
  const problem=blockers.length||warnings.length;
  const metrics=changes===null?[[stmt.operation,'Operation'],[result.counts.length-1,'Dependent tables'],['Unknown','Matched rows']]:
    [[changes.length,'Matched rows'],[related,'Linked rows'],context?[fmtMoney(context.net),'Linked net payments']:[result.counts.length-1,'Dependent tables']];
  return <div className="sql-report">
    <div className="sql-metrics">
      <div className={'sql-score '+level.toLowerCase()}><div className="sql-ring" style={{'--degrees':score*3.6+'deg'}}><b>{score}</b></div><div><strong>{level} risk</strong><small>Review score / 100</small></div></div>
      {metrics.map(([v,label])=><div key={label}><small>{label}</small><strong>{v}</strong></div>)}
    </div>
    <div role="status" className={'sql-verdict '+(problem?'problem':'')}>
      {problem?<AlertTriangle size={18}/>:<ShieldCheck size={18}/>}
      <div><b>{verdict}</b><span>{blockers[0]||warnings[0]||(changes===null?'Only declared relationships are visible. No row-level simulation ran.':changes.length?'No conflicts found under the modeled checks.':'No row matches this WHERE clause.')}</span></div>
      {!!problem&&<button onClick={()=>setTab('review')}>Review all <ChevronRight size={14}/></button>}
    </div>
    <div className="section-nav">
      <div className="switcher" aria-label="Analysis details" role="group">{[['graph','Impact graph'],['rows','Row preview'],['review','Risk & advice']].map(([key,label])=><button type="button" key={key} aria-pressed={tab===key} onClick={()=>setTab(key)}>{label}</button>)}</div>
      <ExportButton name="sql-impact.json" data={{format:'dataafterlife-sql-impact-v1',source,schema:catalog.schema,captured_at:catalog.captured_at,scope:changes===null?'metadata only':context?'synthetic simulation':'imported simulation',...result}}/>
    </div>
    {tab==='graph'&&<ImpactMap result={result}/>}
    {tab==='rows'&&<section className="panel sql-rows"><RowPreview result={result} catalog={catalog}/></section>}
    {tab==='review'&&<div className="sql-review">
      <section className="panel"><h3>Risk calculation</h3><small>Rule-based review priority, capped at 100. This score is not a probability.</small>
        {factors.map(f=><div className="sql-factor" key={f.label}><span>{f.label}</span><b>+{f.points}</b></div>)}
        {context&&<p className="muted">{context.orders} linked orders · {context.customers} customers · {fmtMoney(context.gross)} captured · {fmtMoney(context.refunded)} refunded</p>}
      </section>
      <section className="panel"><h3>What to review</h3>
        {[...blockers,...warnings].map((msg,i)=><p className="sql-issue" key={i}>{msg}</p>)}
        {advice.map(msg=><p className="sql-tip" key={msg}><ArrowRight size={14}/>{msg}</p>)}
      </section>
    </div>}
    <small className="sql-foot">{changes===null?'Counts and business effects require rows. Imported and registered catalogs stay metadata-only.':!context?'Only selected keys and links are checked. The export includes matched row values.':'Linked rows are review context, not additional writes. Net payments are captured amounts less refunds on linked orders, not predicted losses.'} No SQL is executed.</small>
  </div>
}

export function Workpad({catalog,source,simulation,initial,uploaded}){
  const [sql,setSql]=useState(initial);
  const run=q=>analyzeChange(q,catalog,uploaded||(simulation?shop:null));
  const [result,setResult]=useState(()=>simulation?run(initial):null);
  const [error,setError]=useState(null);
  const change=s=>{setSql(s);setResult(null);setError(null)};
  function submit(value){
    setSql(value);setError(null);
    try{setResult(run(value))}catch(err){setResult(null);setError(err)}
  }
  return <div className="sql-body">
    <div className="sql-editor">
      <div className="sql-editor-head"><span><Database size={16}/><b>{source}</b> / {catalog.schema}</span>
        <small>{uploaded?'Imported rows':simulation?'Isolated sample rows':'Schema only'} · Browser only</small></div>
      {simulation&&<div className="sql-presets">{examples.map(([label,statement])=>
        <button type="button" key={label} aria-pressed={sql===statement} onClick={()=>submit(statement)}>{label}</button>)}</div>}
      <textarea aria-label="Proposed SQL" placeholder="Enter one UPDATE or DELETE statement" spellCheck={false} value={sql} maxLength={4096}
        onChange={e=>change(e.target.value)} onKeyDown={e=>{if(e.key==='Enter'&&(e.ctrlKey||e.metaKey)){e.preventDefault();submit(sql)}}}/>
      <div className="sql-editor-foot"><details><summary>Supported SQL</summary>
        <p>Use one DELETE FROM or UPDATE … SET statement. Optional WHERE filters support AND, comparisons and IS [NOT] NULL. Use integers, single-quoted strings or NULL. Imported numeric columns also accept decimals. Names can use double quotes or backticks. No expressions, functions, comments or joins.</p>
        <p>Imported data uses your selected keys and relationships. The shop example also checks required columns and checkout rules. They omit triggers, cascading changes and database-specific conversions.</p>
        <details><summary>Tables and columns</summary>{catalog.tables.map(t=><p key={t.name}><strong>{t.name}</strong> {t.columns.map(c=>c.name).join(', ')}</p>)}</details>
      </details>
        <div className="inline"><Button icon={RotateCcw} onClick={()=>change(initial)}>Reset</Button><Button icon={ScanSearch} kind="primary" disabled={!sql.trim()} onClick={()=>submit(sql)}>Analyze impact</Button></div>
      </div>
    </div>
    <ErrorLine error={error}/>
    {result&&<Report key={sql} result={result} source={source} catalog={catalog}/>}
  </div>
}

export function SqlImpact({catalog,source,selected,onClose,offline=false}){
  const [version,setVersion]=useState(0),[imported,setImported]=useState(null),[error,setError]=useState(null);
  const input=useRef(null);
  const current=catalog||imported||sample;
  const simulation=(!catalog&&!imported)||(catalog===sample&&source==='Shop example');
  const target=selected||current.tables[0]?.name;
  const sampleTarget=selected&&selected!=='orders'&&simulation;
  const predicate=sampleTarget?current.tables.find(t=>t.name===selected).primary_key.map(k=>{
    const v=shop[selected][0][k];return quote(k)+' = '+(typeof v==='string'?"'"+v.replaceAll("'","''")+"'":v);
  }).join(' AND '):'';
  const first=sampleTarget?'DELETE FROM '+quote(selected)+' WHERE '+predicate+';':simulation?examples[0][1]:target?'DELETE FROM '+quote(target)+' WHERE ':'';
  async function load(e){
    const f=e.target.files[0];e.target.value='';if(!f)return;
    try{
      if(f.size>5000000)throw new Error('Choose a schema map under 5 MB.');
      const data=validateCatalog(JSON.parse(await f.text()));
      if(!data.tables.length)throw new Error('No tables in this schema.');
      setVersion(n=>n+1);setImported(data);setError(null);
    }catch(err){setError(err instanceof SyntaxError?new Error('Open a DataAfterlife schema JSON export.'):err)}
  }
  return <div className="sql-body">
    <PageHeading title="SQL impact analyzer" description="Preview a proposed change before it reaches a database." actions={onClose?<Button icon={ArrowLeft} onClick={onClose}>Back to schema</Button>:<>
      {!offline&&<a href="#datasets" className="btn da-btn secondary">Analyze files</a>}
      {!offline&&<a href="#schema" className="btn da-btn secondary">Schema explorer</a>}
      {imported&&<Button onClick={()=>{setImported(null);setError(null)}}>Shop example</Button>}
      <input type="file" hidden accept=".json,application/json" ref={input} onChange={load}/>
      <Button icon={Upload} onClick={()=>input.current.click()}>Open schema JSON</Button></>}/>
    <ErrorLine error={error}/>
    <Workpad key={version+'-'+simulation}
      catalog={current} source={source||(imported?'Imported schema':'Shop example')} simulation={simulation} initial={first}/>
  </div>
}

