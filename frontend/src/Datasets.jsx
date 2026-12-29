import React,{useMemo,useRef,useState} from 'react';
import {Upload,FileSpreadsheet,Download,ArrowRight,ShieldCheck,Trash2,Link2,Check,Database,RefreshCw} from 'lucide-react';
import {Button,PageHeading,Panel,ErrorLine,Table,Pager,ExportButton,Empty} from './ui.jsx';
import {fmtNum,exportJson} from './api.js';
import {readFiles,parseData,profile,relation,suggestLinks,missing,catalogFor,compareBackup,recoveredRows} from './datasets.js';
import {RelationMap} from './Schema.jsx';
import {neighborhood} from './schema.js';
import {GuidedImpact} from './GuidedImpact.jsx';
import {asCsv} from './guided.js';
import {quote} from './sqlParser.js';
import './datasets.css';
import weatherUrl from '../../datasets/file-examples/Weather.xlsx?url&inline';
import libraryText from '../../datasets/file-examples/Library.json?raw';
import studentsText from '../../datasets/file-examples/Students.csv?raw';
import backupText from '../../datasets/file-examples/Students_backup.csv?raw';

async function exampleFile(name){
  if(name!=='Weather.xlsx')return new File([name==='Students.csv'?studentsText:libraryText],name);
  const bytes=weatherUrl.startsWith('data:')?
    Uint8Array.from(atob(weatherUrl.split(',')[1]),c=>c.charCodeAt(0)):
    await (await fetch(weatherUrl)).arrayBuffer();
  return new File([bytes],name);
}

const accept='.csv,.tsv,.txt,.xlsx,.json,.jsonl,.ndjson';
const sample=()=>parseData('campus.json',JSON.stringify({
  students:[{student_id:'S01',name:'Asha',department:'CSE',score:86},{student_id:'S02',name:'Vikram',department:'ECE',score:null},{student_id:'S03',name:'Meera',department:'CSE',score:92}],
  enrolments:[{enrolment_id:'E11',student_id:'S01',course:'Databases'},{enrolment_id:'E12',student_id:'S01',course:'Networks'},{enrolment_id:'E13',student_id:'S02',course:'Databases'},{enrolment_id:'E14',student_id:'S09',course:'Graphics'}],
  results:[{result_id:1,enrolment_id:'E11',grade:'A'},{result_id:2,enrolment_id:'E12',grade:'B'}]
}));
const backupSample=()=>parseData('students.json',JSON.stringify([...sample()[0].rows.map(r=>r.student_id==='S02'?{...r,score:78}:r),{student_id:'S04',name:'Kavya',department:'ECE',score:88}]))[0];
const display=v=>v==null?'∅':typeof v==='object'?JSON.stringify(v):String(v);
const rowText=(r,key)=>Object.entries(r).filter(([k])=>k!==key).map(([k,v])=>k+' = '+(missing(v)?'Missing':display(v))).join(' | ');
const edgeId=e=>JSON.stringify([e.source,e.columns[0],e.target,e.target_columns[0]]);
const amount=n=>Number(n).toLocaleString('en-IN',{maximumSignificantDigits:6});
function Picker({label,value,onChange,items,empty}){
  return <label className="ds-field"><span>{label}</span><select className="form-select" value={value} onChange={e=>onChange(e.target.value)}>
    {empty&&<option value="">{empty}</option>}
    {items.map(x=><option key={x} value={x}>{x}</option>)}
  </select></label>
}
function Tabs({items,value,set}){
  return <div className="switcher ds-tabs" role="group">{items.map(([key,label])=><button key={key} type="button" aria-pressed={value===key} onClick={()=>set(key)}>{label}</button>)}</div>
}
export function Datasets(){
  const [loaded,setLoaded]=useState(null),[error,setError]=useState(null),[busy,setBusy]=useState(false);
  const [delimiter,setDelimiter]=useState('auto'),[drag,setDrag]=useState(false);
  const input=useRef(null),version=useRef(0);
  async function load(files,example=''){
    if((!example&&!files.length)||busy)return;
    setBusy(true);setError(null);
    try{
      const tables=await readFiles(example?[await exampleFile(example)]:files,example?'auto':delimiter);
      setLoaded({tables,demo:example,version:++version.current})
    }
    catch(e){setError(e)}finally{setBusy(false)}
  }
  const choose=<Button icon={Upload} kind="primary" disabled={busy} onClick={()=>input.current.click()}>{busy?'Reading files…':loaded?'Replace files':'Choose files'}</Button>;
  return <div className="ds">
    <PageHeading title="My data" description="Upload a dataset, check its quality, explore dependencies and recover missing records." actions={loaded?<><Button disabled={busy} onClick={()=>{setLoaded(null);setError(null)}}>Clear</Button>{choose}</>:null}/>
    <input type="file" multiple hidden ref={input} accept={accept} onChange={e=>{const list=Array.from(e.target.files);e.target.value='';load(list)}}/>
    <ErrorLine error={error}/>
    {!loaded?<div className="ds-start">
      <section className={'ds-drop '+(drag?'over':'')} onDragOver={e=>{e.preventDefault();setDrag(true)}} onDragLeave={()=>setDrag(false)} onDrop={e=>{e.preventDefault();setDrag(false);load(Array.from(e.dataTransfer.files))}}>
        <div className="ds-file"><FileSpreadsheet size={36}/></div>
        <h2>Drop your files here</h2><p>CSV, Excel (.xlsx), JSON, JSONL or TSV</p>
        {choose}
        <small>Up to 12 MB, 16 tables and 100,000 rows</small>
        <details className="ds-import-settings"><summary>Import settings</summary><label className="ds-separator">Text delimiter<select aria-label="Text delimiter" className="form-select" value={delimiter} onChange={e=>setDelimiter(e.target.value)}>
          {[['auto','Auto detect'],[',','Comma'],[';','Semicolon'],['\t','Tab'],['|','Pipe']].map(([v,l])=><option key={v} value={v}>{l}</option>)}
        </select></label><small>Use the default for most files. First row must contain headers.</small></details>
      </section>
      <div className="ds-guide">
        <Panel title="Try a ready-made example"><div className="ds-flow">{['Students','Enrolments','Results'].map((name,i)=><React.Fragment key={name}>{i>0&&<ArrowRight size={15}/>}<span>{name}</span></React.Fragment>)}</div>
          <p>The campus example contains linked student, enrolment and result records, plus a backup. Start here to learn the workflow.</p>
          <Button icon={Database} disabled={busy} onClick={()=>{setError(null);setLoaded({tables:sample(),demo:'campus',version:++version.current})}}>Load campus example</Button>
          <div className="ds-examples"><small>Other examples</small>
            {['Students.csv','Weather.xlsx','Library.json'].map(file=><button className="ds-link" key={file} disabled={busy} onClick={()=>load([],file)}>{file}</button>)}
          </div>
        </Panel>
        <div className="ds-local"><ShieldCheck size={21}/><div><strong>Processed locally</strong><p>Files stay in your browser. Save an isolated copy in Recovery lab to perform and verify a real recovery. Your original files stay unchanged.</p></div></div>
      </div>
    </div>:<Analysis key={loaded.version} {...loaded} delimiter={delimiter}/>}
  </div>
}

export function Analysis({tables,demo,delimiter}){
  const profiles=useMemo(()=>new Map(tables.map(t=>[t.name,profile(t)])),[tables]);
  const suggestions=useMemo(()=>suggestLinks(tables,profiles),[tables,profiles]);
  const [links,setLinks]=useState(()=>demo?suggestions:[]),[keys,setKeys]=useState(()=>new Map(tables.map(t=>[t.name,profiles.get(t.name).suggestion])));
  const [name,setName]=useState(tables[0].name),[tab,setTab]=useState('quality');
  const [view,setView]=useState('all');
  const steps=[['quality','Check data'],['preview','View records'],['links','Dependencies'],['sql','Test a change'],['restore','Recover records']];
  const step=steps.findIndex(([id])=>id===tab);
  function openTab(page,filter='all'){setView(filter);setTab(page)}
  const table=tables.find(t=>t.name===name),p=profiles.get(name),key=keys.get(name);
  const catalog=useMemo(()=>catalogFor(tables,profiles,links,keys),[tables,profiles,links,keys]);
  const rows=useMemo(()=>Object.fromEntries(tables.map(t=>[t.name,t.rows])),[tables]);
  const remaining=suggestions.filter(s=>!links.some(e=>edgeId(e)===edgeId(s)));
  const summary={source:demo?'sample':'local files',tables:tables.map(t=>({table:t.name,rows:t.rows.length,key:keys.get(t.name),...profiles.get(t.name)})),relationships:links};
  const initial=()=>{const field=key||table.names.find(k=>!['Nested','Empty'].includes(p.columns.find(c=>c.name===k).type));
    if(!field)return 'DELETE FROM '+quote(name)+' WHERE ';
    const v=table.rows.find(r=>!missing(r[field]))?.[field];
    return 'DELETE FROM '+quote(name)+' WHERE '+quote(field)+" = '"+String(v).replaceAll("'","''")+"';"};
  const alertCount=links.filter(l=>l.source===name).reduce((n,l)=>n+l.orphans,0);
  return <>
    <div className="ds-loaded">
      <div><strong>{demo?'Example dataset':'Your dataset'}</strong><small>{tables.length} table{tables.length===1?'':'s'} / {fmtNum(tables.reduce((n,t)=>n+t.rows.length,0))} records loaded</small></div>
      <span className="ds-loaded-names">{tables.map(t=>t.name).join(', ')}</span>
    </div>
    <div className="ds-steps" role="group" aria-label="Data analysis steps">{steps.map(([id,label],i)=><button type="button" key={id} aria-pressed={tab===id} onClick={()=>openTab(id)}><span>{i+1}</span><b>{label}</b>{id==='links'&&(remaining.length>0?<small>{remaining.length} to review</small>:links.some(e=>e.orphans>0)?<small>{links.reduce((n,e)=>n+e.orphans,0)} unmatched</small>:null)}</button>)}</div>
    <div className="ds-controls">
      <Picker label="Select table" items={tables.map(t=>t.name)} value={name} onChange={setName}/>
      <Picker label={key===p.suggestion&&key?'Unique record ID (suggested)':'Unique record ID'} items={p.columns.filter(c=>c.unique).map(c=>c.name)} empty="Select a unique column" value={key} onChange={v=>setKeys(new Map(keys).set(name,v))}/>
      {tab==='quality'&&<Button icon={Download} onClick={()=>exportJson(summary,'data-quality.json')}>Export report</Button>}
    </div>
    {(tab==='quality'||tab==='preview')&&<div className="ds-stats">{[[fmtNum(table.rows.length),'Records',table.names.length+' columns'],[fmtNum(p.completeness)+'%','Completeness',fmtNum(p.blanks)+' blank cells'],[fmtNum(p.duplicates.length),'Duplicate rows','Copies after the first'],[links.some(l=>l.source===name)?fmtNum(alertCount): '—','Broken references',links.filter(l=>l.source===name).length+' links checked']].map(([v,label,sub])=>
      <div key={label}><span>{label}</span><strong>{v}</strong><small>{sub}</small></div>)}</div>}

    {tab==='quality'&&<Quality table={table} profile={p} setTab={openTab} remaining={remaining} links={links}/>}
    {tab==='preview'&&<Records key={name} table={table} profile={p} initial={view}/>}
    {tab==='links'&&<Relationships key={name} {...{table,tables,links,catalog,remaining,setLinks,setName,demo}}/>}
    <div hidden={tab!=='sql'}>{!!remaining.length&&<div className="notice warn">Only confirmed links are traced. <button className="ds-link" onClick={()=>openTab('links')}>Review suggested links</button></div>}<GuidedImpact key={JSON.stringify([name,key,links])} catalog={catalog} name={name} initial={initial()} rows={rows}/></div>
    <div hidden={tab!=='restore'}><Restore key={JSON.stringify([name,key])} table={table} rowKey={key} delimiter={delimiter} demo={demo==='Students.csv'||demo==='campus'&&name==='students'?demo:null}/></div>
    <div className="ds-next"><Button disabled={step===0} onClick={()=>openTab(steps[step-1][0])}>Previous step</Button>{step<steps.length-1?<Button icon={ArrowRight} kind="primary" onClick={()=>openTab(steps[step+1][0])}>Next: {steps[step+1][1]}</Button>:<Button onClick={()=>openTab('quality')}>Back to data quality</Button>}</div>
    <small className="muted">Files and the current analysis stay in this tab until you clear, replace or reload them.</small>
  </>
}
function Quality({table,profile:p,setTab,remaining,links}){
  const extremes=p.columns.reduce((n,c)=>n+(c.stats?.extremes||0),0);
  const notes=[
    p.blanks&&['Missing cells in this table ('+p.blanks+'). Check the original records before filling them.','preview','missing'],
    p.duplicates.length&&['Review duplicate records before exporting a deduplicated copy.','preview','duplicates'],
    remaining.length&&['Suggested relationships ('+remaining.length+'). Confirm the column mappings to check for missing references.','links'],
    links.some(l=>l.source===table.name&&l.orphans)&&['Some linked parent records could not be found. Review the affected rows.','links'],
    extremes&&['Unusual values ('+extremes+'). Inspect these records before correcting them.','preview','unusual']
  ].filter(Boolean);
  return <>
    {!notes.length&&<div className="ds-info">No missing values, exact duplicates or unusual numeric values were flagged in this table. Review relationships and source records before making changes.</div>}
    {notes.length>0&&<div className="ds-notes">{notes.map(([text,page,filter])=><button key={text} onClick={()=>setTab(page,filter)}><span>{text}</span><ArrowRight size={15}/></button>)}</div>}
    <Panel title="Column quality" subtitle="Missing cells are blank or null. Unique values exclude blanks.">
      <Table headers={['Column','Type','Unique values','Missing cells','Status']}>
        {p.columns.map(c=><tr key={c.name}><td><strong>{c.name}</strong></td><td>{c.type}</td><td>{fmtNum(c.distinct)}</td><td><div className="ds-meter"><i><b style={{width:100*c.blanks/table.rows.length+'%'}}/></i>{fmtNum(c.blanks)}</div></td><td><span className={c.blanks||c.stats?.extremes?'ds-warning-text':'ds-good-text'}>{c.blanks?'Review missing values':c.stats?.extremes?'Review unusual values':'No flagged cells'}</span></td></tr>)}
      </Table>
      {p.columns.some(c=>c.stats)&&<details className="ds-advanced-details"><summary>Numeric statistics</summary><p className="muted small-text">Unusual values use the 1.5 IQR rule. A dash indicates insufficient data or zero spread.</p><Table headers={['Column','Minimum','Maximum','Mean','Median','Unusual values']}>{p.columns.filter(c=>c.stats).map(c=><tr key={c.name}><td>{c.name}</td><td>{amount(c.stats.min)}</td><td>{amount(c.stats.max)}</td><td>{amount(c.stats.mean)}</td><td>{amount(c.stats.median)}</td><td>{c.stats.extremes??'-'}</td></tr>)}</Table></details>}
    </Panel>
  </>
}
function Records({table,profile:p,initial}){
  const [filter,setFilter]=useState(initial),[offset,setOffset]=useState(0),[query,setQuery]=useState('');
  const unusual=useMemo(()=>new Map(p.columns.map(c=>[c.name,new Set(c.unusual)])),[p]);
  const indices=useMemo(()=>(filter==='duplicates'?p.duplicates:
    filter==='unusual'?table.rows.flatMap((r,i)=>table.names.some(k=>unusual.get(k).has(i))?[i]:[]):table.rows.flatMap((r,i)=>filter==='all'||table.names.some(k=>missing(r[k]))?[i]:[])).filter(i=>!query.trim()||table.names.some(k=>display(table.rows[i][k]).toLowerCase().includes(query.trim().toLowerCase()))),[table,filter,p,unusual,query]);
  const dupe=new Set(p.duplicates);
  return <Panel title="Source records" action={!!dupe.size&&<Button icon={Download} onClick={()=>exportJson(table.rows.filter((r,i)=>!dupe.has(i)),'deduplicated.json')}>Export without exact duplicates</Button>}>
    <label className="ds-field ds-search"><span>Search records</span><input className="form-control" placeholder="Search any column" value={query} onChange={e=>{setQuery(e.target.value);setOffset(0)}}/></label><Tabs value={filter} set={f=>{setFilter(f);setOffset(0)}} items={[['all','All rows'],['missing','With blanks'],['duplicates','Duplicates'],['unusual','Unusual values']]}/>
    <Table empty={!indices.length} headers={['Row',...table.names]}>{indices.slice(offset,offset+20).map(i=><tr key={i}><td>{i+1}</td>{table.names.map(k=><td key={k} className={missing(table.rows[i][k])||unusual.get(k).has(i)?'ds-blank':''}><span className="ds-value">{missing(table.rows[i][k])?'Missing':display(table.rows[i][k])}</span></td>)}</tr>)}</Table>
    <Pager offset={offset} onChange={setOffset} limit={20} total={indices.length}/>
  </Panel>
}

function Relationships({table,tables,links,catalog,remaining,setLinks,setName,demo}){
  const [column,setColumn]=useState(table.names[0]),[target,setTarget]=useState((tables.find(t=>t!==table)||table).name);
  const parent=tables.find(t=>t.name===target);
  const [key,setKey]=useState(parent.names[0]),[error,setError]=useState(null);
  function add(edge){
    if(links.length>=64)throw Error('Use at most 64 confirmed relationships.');
    if(links.some(e=>edgeId(edge)===edgeId(e)))throw Error('This link already exists.');
    setLinks([...links,edge]);setError(null);
  }
  const describe=e=><div><b>{e.source}.{e.columns[0]} → {e.target}.{e.target_columns[0]}</b>
    <small>{e.linked} matched · {e.orphans} unmatched {e.orphans?' · First unmatched records in '+e.source+' — '+e.sample.join(', '):''}</small></div>;
  const selected=catalog.tables.find(t=>t.name===table.name);
  return <>
    {demo&&<div className="ds-info">The known relationships in this example are already connected. For your own files, review the suggested links before confirming them.</div>}
    {remaining.length>0&&<Panel title="Suggested relationships" subtitle="Based on matching names and overlapping values. Confirm only genuine dependencies.">
      {remaining.map(e=><div className="ds-pair" key={edgeId(e)}>{describe(e)}<Button icon={Check} onClick={()=>{try{add(e);setName(e.target)}catch(err){setError(err)}}}>Confirm</Button></div>)}
    </Panel>}
    <Panel title={'Dependencies of '+table.name} subtitle="Select a table node to explore its links. Arrows show which table references another.">
      {links.some(l=>l.source===table.name||l.target===table.name)?
        <RelationMap key={name+links.length} table={selected} links={neighborhood(catalog,table.name)} select={setName}/>:
        <p className="muted">No confirmed relationships for this table. Load related files together, or map two columns within this table.</p>}
      {links.map(e=><div className="ds-pair" key={edgeId(e)}>{describe(e)}<Button icon={Trash2} onClick={()=>setLinks(links.filter(l=>l!==e))}>Remove</Button></div>)}
    </Panel>
    <details className="panel ds-advanced-details"><summary>Add a relationship manually</summary><p className="muted small-text">Choose a column and the unique record ID in the table it refers to.</p>
      <div className="ds-controls">
        <Picker label={table.name+' column'} items={table.names} value={column} onChange={setColumn}/>
        <Picker label="Referenced table" items={tables.map(t=>t.name)} value={target} onChange={n=>{setTarget(n);setKey(tables.find(t=>t.name===n).names[0])}}/>
        <Picker label="Referenced key" items={parent.names} value={key} onChange={setKey}/>
        <Button kind="primary" icon={Link2} onClick={()=>{try{add(relation(tables,table.name,column,target,key))}catch(e){setError(e)}}}>Add link</Button>
      </div><ErrorLine error={error}/>
    </details>
  </>
}
function downloadCsv(names,rows){
  const url=URL.createObjectURL(new Blob([asCsv(names,rows)],{type:'text/csv;charset=utf-8'}));
  const a=document.createElement('a');a.href=url;a.download='recovered.csv';a.click();setTimeout(()=>URL.revokeObjectURL(url),1000);
}
function Restore({table,rowKey,delimiter,demo}){
  const [backups,setBackups]=useState([]),[selected,setSelected]=useState(''),[err,setError]=useState(null);
  const [restoreEdits,setRestoreEdits]=useState(false),[busy,setBusy]=useState(false);
  const input=useRef(null);
  const backup=backups.find(b=>b.name===selected);
  function choose(list){setBackups(list);setSelected((list.find(b=>b.name===table.name)||list[0]).name);setRestoreEdits(false);setError(null)}
  async function load(file){
    if(!file)return;
    setBusy(true);setBackups([]);setError(null);
    try{choose(await readFiles([file],delimiter))}catch(e){setError(e)}finally{setBusy(false)}
  }
  const diff=useMemo(()=>{
    if(!backup||!rowKey)return null;
    try{return compareBackup(table,backup,rowKey)}catch(error){return {error}}
  },[table,backup,rowKey]);
  const canCsv=useMemo(()=>!!backup&&[...table.rows,...backup.rows].every(r=>table.names.every(k=>r[k]==null||typeof r[k]!=='object')),[table,backup]);
  if(!rowKey)return <Panel><Empty title="Choose a row key above" message="Comparison requires one column with unique, nonblank values in both files. Use a stable identifier. If necessary, remove accidental duplicates in Records and reload the clean copy."/></Panel>;
  return <Panel title="Compare with a backup" subtitle={'Matching '+table.name+' using '+rowKey+'. Choose an older copy of the same table.'}>
    <div className="inline wrap">
      <input ref={input} type="file" hidden accept={accept} onChange={e=>{load(e.target.files[0]);e.target.value=''}}/>
      <Button icon={Upload} disabled={busy} onClick={()=>input.current.click()}>{busy?'Reading backup…':'Choose backup'}</Button>
      {demo&&<Button disabled={busy} icon={RefreshCw} onClick={()=>choose([demo==='Students.csv'?parseData('Students_backup.csv',backupText)[0]:backupSample()])}>Use sample backup</Button>}
      {backup&&<Picker label="Backup table" value={selected} items={backups.map(t=>t.name)} onChange={v=>{setSelected(v);setRestoreEdits(false)}}/>}
    </div>
    <ErrorLine error={err||diff?.error}/>
    {diff&&!diff.error&&<>
      <div className="ds-stats">{[[diff.lost.length,'Missing now'],[diff.changed.length,'Modified'],[diff.added.length,'New since backup'],[table.rows.length-diff.added.length-diff.changed.length,'Unchanged']].map(([n,l])=><div key={l}><span>{l}</span><strong>{fmtNum(n)}</strong></div>)}</div>
      <p className="muted">First 20 records per category. Blanks and value types are compared exactly. Confirm that missing records were deleted accidentally before using a recovered copy.</p>
      <Table headers={['Status',rowKey,'Backup','Current']}>
        {diff.lost.slice(0,20).map((r,i)=><tr key={'l'+i}><td>Missing</td><td>{display(r[rowKey])}</td><td><span className="ds-value">{rowText(r,rowKey)}</span></td><td>—</td></tr>)}
        {diff.changed.slice(0,20).map(d=><tr key={'c'+d.id}><td>Modified</td><td>{d.id}</td>{[d.before,d.current].map((r,i)=><td key={i}><span className="ds-value">{d.fields.map(k=>k+' = '+display(r[k])).join(' · ')}</span></td>)}</tr>)}
        {diff.added.slice(0,20).map((r,i)=><tr key={'a'+i}><td>New</td><td>{display(r[rowKey])}</td><td>—</td><td><span className="ds-value">{rowText(r,rowKey)}</span></td></tr>)}
      </Table>
      {!!diff.changed.length&&<label className="ds-check"><input type="checkbox" checked={restoreEdits} onChange={e=>setRestoreEdits(e.target.checked)}/>Also revert modified records ({diff.changed.length}) to backup values</label>}
      <div className="ds-pair"><div><b>Recovered copy · {fmtNum(table.rows.length+diff.lost.length)} records</b><small>Restores missing records ({diff.lost.length}), preserves new records and {restoreEdits?'reverts':'keeps'} edits.</small></div>
        <div className="inline wrap"><ExportButton data={{table:table.name,key:rowKey,...diff}} name="changes.json"/><Button kind="primary" icon={Download} onClick={()=>exportJson(recoveredRows(table,diff,rowKey,restoreEdits),'recovered.json')}>Download recovered JSON</Button>
          {canCsv&&<Button icon={Download} onClick={()=>downloadCsv(table.names,recoveredRows(table,diff,rowKey,restoreEdits))}>Download CSV</Button>}</div>
      </div>
      <small className="muted">JSON preserves exact values and types. CSV neutralizes spreadsheet formulas; Excel may reformat identifiers on opening.</small>
    </>}
  </Panel>
}
