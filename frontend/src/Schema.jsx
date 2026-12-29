import React,{useEffect,useId,useRef,useState} from 'react';
import {ArrowRight,ArrowLeft,Database,KeyRound,Search,Upload,Table2,RefreshCw,CornerDownRight,Link2} from 'lucide-react';
import {SqlImpact} from './SqlImpact.jsx';
import {API,fmtTime} from './api.js';
import {Button,Panel,Empty,Loading,PageHeading,ErrorLine,ExportButton,Table,useApi} from './ui.jsx';
import example from './schema-example.json';
import {neighborhood,validateCatalog} from './schema.js';

const engineName={postgresql:'PostgreSQL',mysql:'MySQL',sqlite:'SQLite'};
const endpoint=API+'/admin/schema-sources';
const rowHeight=84;
const mapping=e=>e.columns.join(', ')+' → '+(e.target_columns.join(', ')||'Primary key');
export function RelationMap({table,links,select}){
  const marker='fk'+useId().replace(/\W/g,'');
  const count=Math.max(links.parents.length,links.children.length,1);
  const pages=Math.ceil(count/5),[page,setPage]=useState(0);
  const left=links.parents.slice(page*5,page*5+5),right=links.children.slice(page*5,page*5+5);
  const h=Math.max(2,left.length,right.length)*rowHeight+54;
  const y=(items,i)=>h/2+rowHeight*(i-(items.length-1)/2)+12;
  const middle=h/2+12;
  const frame=useRef(null);
  useEffect(()=>{const el=frame.current;el.scrollLeft=(el.scrollWidth-el.clientWidth)/2},[]);
  const sides=[{items:left,label:'References',x:16,side:0},{items:right,label:'Referenced by',x:524,side:1}];
  return <>
    <div className="schema-scroll" ref={frame} tabIndex={0} aria-label="Table relationships. Scroll sideways on small screens.">
      <div className="schema-space" style={{height:h}}>
        <svg viewBox={'0 0 740 '+h} preserveAspectRatio="none" width="100%" height={h} aria-hidden="true">
          <defs><marker id={marker} markerWidth="7" markerHeight="7" refX="6" refY="3.5" orient="auto"><path d="M0 0 L7 3.5 L0 7Z" fill="#77c7df"/></marker></defs>
          {sides.flatMap(({items,side})=>items.map((item,i)=>{
            const ty=y(items,i);
            const path=side?'M524 '+ty+' C495 '+ty+' 500 '+middle+' 474 '+middle:
                'M270 '+middle+' C242 '+middle+' 247 '+ty+' 220 '+ty;
            return <path key={side+item.key} d={path} fill="none" stroke="#77c7df" strokeWidth="1.65" markerEnd={'url(#'+marker+')'}/>;
          }))}
          {!!links.self.length&&<path d={'M340 '+(middle-33)+' v-24 h60 v21'} fill="none" stroke="#77c7df" strokeWidth="1.65" markerEnd={'url(#'+marker+')'}/>}
        </svg>
        {sides.map(({items,x,label,side})=><React.Fragment key={label}>
          <small className="schema-axis" style={{left:x/7.4+'%'}}>{label}</small>
          {!items.length&&<span className="schema-none" style={{top:middle,left:x/7.4+'%'}}>{page?'No more links':'None declared'}</span>}
          {items.map((item,i)=><button type="button" key={item.key} disabled={item.external}
              className="schema-node" style={{top:y(items,i),left:x/7.4+'%'}}
              title={item.name+' / '+item.keys.map(mapping).join(' | ')}
              onClick={()=>select(item.name)}>
            <strong><Table2 size={14}/><span>{item.external?item.schema+'.':''}{item.name}</span></strong>
            <small>{item.external?'Outside schema':item.keys.length>1?item.keys.length+' foreign keys':item.keys[0].columns.join(', ')}</small>
          </button>)}
        </React.Fragment>)}
        <div className="schema-node current" style={{top:middle,left:270/7.4+'%'}}>
          <strong><Database size={15}/><span title={table.name}>{table.name}</span></strong>
          <small>{table.columns.length} columns · {links.self.length?links.self.length+' self links':table.primary_key.length?'Primary key':'No primary key'}</small>
        </div>
      </div>
    </div>
    <div className="schema-caption"><span><ArrowLeft size={15}/> Arrows point from a foreign key to its referenced table.</span>
      {pages>1&&<span><Button disabled={!page} onClick={()=>setPage(page-1)}>Previous</Button> {page+1} / {pages} <Button disabled={page+1===pages} onClick={()=>setPage(page+1)}>Next</Button></span>}
    </div>
  </>
}

function Diagram({data,source}){
  const [analyze,setAnalyze]=useState(false);
  const [name,setName]=useState(()=>data.tables.find(t=>t.name==='orders')?.name??data.tables[0]?.name);
  const [filter,setFilter]=useState(''),[tab,setTab]=useState('columns');
  const table=data.tables.find(t=>t.name===name);
  if(!table)return <Empty title="No visible tables" message="Check the selected schema and the read privileges of the configured user."/>;
  if(analyze)return <SqlImpact key={name} catalog={data} selected={name} source={source} onClose={()=>setAnalyze(false)}/>;
  const links=neighborhood(data,name);
  const relations=data.edges.filter(e=>e.source===name||(!e.external&&e.target===name));
  const matches=data.tables.filter(t=>[t.name,...t.columns.map(c=>c.name)].some(v=>v.toLowerCase().includes(filter.trim().toLowerCase())));
  const select=n=>{setName(n);setTab('columns');setFilter('')};
  const dependent=new Set(links.children.map(g=>g.name));
  const columnCount=data.tables.reduce((n,t)=>n+t.columns.length,0);
  return <div className="schema-inspector">
    <div className="schema-summary"><div><strong>{source}</strong><small>{engineName[data.engine]} / {data.schema} {data.captured_at&&' · '+fmtTime(data.captured_at)}</small></div>
      <div className="inline">{[[data.tables.length,'tables'],[columnCount,'columns'],[data.edges.length,'foreign keys']].map(([num,label])=><span key={label}><b>{num}</b> {label}</span>)}</div>
      <div className="inline"><Button kind="primary" onClick={()=>setAnalyze(true)}>Analyze SQL</Button><ExportButton name="schema-map.json" data={data}/></div>
    </div>
    <div className="schema-board">
      <aside className="schema-nav"><div className="search-box"><Search size={15}/><input className="form-control" placeholder="Table or column" aria-label="Find a table or column" value={filter} onChange={e=>setFilter(e.target.value)}/></div>
        <div className="table-choices">{matches.map(t=><button type="button" key={t.name} aria-pressed={name===t.name} onClick={()=>select(t.name)} title={t.name}><Table2 size={15}/><span>{t.name}</span><small>{t.columns.length}</small></button>)}
          {!matches.length&&<p className="muted">No matching tables</p>}</div>
      </aside>
      <div className="schema-main"><div className="schema-title"><span><Database size={17}/><b>{name}</b></span><small>{links.parents.length} referenced · {links.children.length} direct dependents</small></div>
        <RelationMap key={name} table={table} links={links} select={select}/>
        <div className="schema-tabs" role="group" aria-label="Table details">{[['columns','Columns',table.columns.length],['keys','Key mappings',relations.length],['impact','Impact',links.affected.length]].map(([v,l,n])=>
           <button key={v} type="button" aria-pressed={v===tab} onClick={()=>setTab(v)}>{l} <small>{n}</small></button>)}</div>
        {tab==='columns'&&<Table headers={['Column','Type','Key','Nullable']}>{table.columns.map(c=>{
          const pk=table.primary_key.includes(c.name),fk=relations.some(e=>e.source===name&&e.columns.includes(c.name));
          return <tr key={c.name}><td>{c.name}</td><td><code>{c.type}</code></td><td>{pk&&<span className="pk"><KeyRound size={12}/> PK </span>}{fk&&<span className="fk"><Link2 size={12}/> FK</span>}{!pk&&!fk&&'–'}</td><td>{c.nullable?'Yes':'No'}</td></tr>
        })}</Table>}
        {tab==='keys'&&(relations.length?<Table headers={['From','To','Column mapping']}>{relations.map((e,i)=><tr key={i}><td>{e.source}</td><td>{e.external?e.target_schema+'.':''}{e.target}</td><td>{mapping(e)}</td></tr>)}</Table>:<Empty title="No declared relationships"/>)}
        {tab==='impact'&&<div className="schema-impact"><p>Tables that reference <strong>{name}</strong> directly or through another table. Review these before a schema change. Actual row changes and delete rules are outside this analysis.</p>
          {links.affected.map(t=><button type="button" key={t} onClick={()=>select(t)}><CornerDownRight size={14}/>{t}<small>{dependent.has(t)?'Direct':'Indirect'}</small></button>)}
          {!links.affected.length&&<strong>No dependents in this schema.</strong>}</div>}
      </div>
    </div>
  </div>
}

function LiveSources({token}){
  const list=useApi(endpoint,{token});
  const [source,setSource]=useState(''),[run,setRun]=useState(0);
  const active=list.data?.items.find(i=>i.id===source);
  return <>
    <div className="schema-form">
      <select className="form-select" aria-label="Registered database" value={source} onChange={e=>{setRun(0);setSource(e.target.value)}}>
        <option value="">Choose a database</option>{list.data?.items.map(i=><option key={i.id} value={i.id}>{i.id} / {engineName[i.engine]} / {i.origin}</option>)}
      </select>
      <Button icon={ArrowRight} kind="primary" disabled={!active||list.error||list.loading} onClick={()=>setRun(n=>n+1)}>{run?'Scan again':'Discover schema'}</Button>
      <Button icon={RefreshCw} onClick={()=>{setRun(0);list.refresh()}}>Reload sources</Button>
    </div>
    <ErrorLine error={list.error}/>
    {list.loading&&<Loading/>}
    {active&&run>0&&<LiveCatalog key={source+run} token={token} source={source}/>}
    {!run&&<Panel title="Register an external database" subtitle="Use an existing read-only account or a trusted SQLite file on the API computer.">
      <ol className="schema-help"><li>Copy <code>schema-sources.example.json</code> to <code>schema-sources.json</code> in the project root.</li>
      <li>Keep the desired entries and update the connection details. Put passwords only in the named environment variable or local .env file.</li>
      <li>Reload sources, choose a profile and select Discover schema. See <code>docs/schema-explorer.md</code> for driver and TLS settings.</li></ol>
    </Panel>}
  </>
}
function LiveCatalog({source,token}){
  const read=useApi(endpoint+'/'+encodeURIComponent(source)+'/schema',{token});
  if(read.loading)return <Loading/>;
  return read.error?<ErrorLine error={read.error}/>:read.data?<Diagram data={read.data} source={source}/>:null;
}
export function SchemaExplorer({token,role,onConnect,offline=false}){
  const [revision,setRevision]=useState(0);
  const [mode,setMode]=useState('example'),[file,setFile]=useState(null),[error,setError]=useState(null);
  const input=useRef(null);
  async function load(e){
    const f=e.target.files[0];if(!f)return;
    e.target.value='';
    try{
      if(f.size>5000000)throw new Error('Choose a schema export smaller than 5 MB.');
      const catalog=validateCatalog(JSON.parse(await f.text()));
      setRevision(n=>n+1);setFile(catalog);setMode('file');setError(null);
    }catch(err){setError(new Error(err instanceof SyntaxError?'Invalid JSON. Choose an exported schema map.':err.message))}
  }
  return <>
    <PageHeading title="Schema explorer" description="Follow foreign keys and trace the impact of a table change." actions={<>
      <input type="file" accept=".json,application/json" ref={input} hidden onChange={load}/>
      <Button icon={Upload} onClick={()=>input.current.click()}>Open schema JSON</Button></>}/>
    <div className="section-nav"><div className="switcher" role="group" aria-label="Schema source">
      {[[ 'example','Shop example'],...(!offline&&(!token||role==='admin')?[['live','Live databases']]:[]),...(file?[['file','Imported map']]:[])].map(([v,l])=>
        <button key={v} type="button" aria-pressed={mode===v} onClick={()=>{setMode(v);setError(null)}}>{l}</button>)}
      </div><span className="muted small-text">{mode==='live'?'Read-only · Catalog metadata only':mode==='file'?'Local snapshot · No upload':'Sample schema · No customer rows'}</span></div>
    <ErrorLine error={error}/>
    {mode==='example'&&<Diagram data={example} source="Shop example"/>}
    {mode==='file'&&file&&<Diagram key={revision} data={file} source="Imported map"/>}
    {mode==='live'&&(token?<LiveSources token={token}/>:<Empty icon={KeyRound} title="Connect to inspect a database" message="The API reads only registered sources. Database passwords stay on the server." action={<Button kind="primary" onClick={onConnect}>Connect admin</Button>}/>)}
  </>
}

