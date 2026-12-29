import React,{useState} from 'react';
import {ScanSearch,Database} from 'lucide-react';
import {Button,Panel,ErrorLine,Empty} from './ui.jsx';
import {Workpad,Report} from './SqlImpact.jsx';
import {analyzeChange} from './sqlImpact.js';
import {guidedChange} from './guided.js';
import {missing} from './datasets.js';
import {createLab,planLab} from './recoveryLab.js';
import {go} from './api.js';

export function GuidedImpact({catalog,rows,name,initial}){
  const table=catalog.tables.find(t=>t.name===name);
  const fields=table.columns.filter(c=>c.type!=='Nested');
  const first=table.primary_key[0]||fields[0]?.name||'';
  const nextField=field=>{const v=rows[name].find(r=>!missing(r[field]))?.[field];return v==null||String(v).length>1024?'':String(v)};
  const [mode,setMode]=useState('guided'),[form,setForm]=useState({operation:'DELETE',field:first,condition:'equals',value:nextField(first),updateField:fields.find(c=>!table.primary_key.includes(c.name))?.name||first,newValue:'',blank:false});
  const [out,setOut]=useState(null),[error,setError]=useState(null),[creating,setCreating]=useState(false),[labError,setLabError]=useState(null);
  function change(patch){setForm(f=>({...f,...patch}));setOut(null);setError(null);setLabError(null)}
  async function openLab(){setCreating(true);setLabError(null);try{const id=await createLab(planLab(catalog,rows,out.sql,'Imported data · '+name));go('lab',id)}catch(e){setLabError(e)}finally{setCreating(false)}}
  function run(e){e.preventDefault();setOut(null);setError(null);try{const sql=guidedChange(table,form);setOut({sql,result:analyzeChange(sql,catalog,rows)})}catch(e){setError(e)}}
  const picker=(label,key,options,onChange)=><label className="ds-field"><span>{label}</span><select className="form-select" value={form[key]} onChange={e=>onChange?onChange(e.target.value):change({[key]:e.target.value})}>{options.map(([v,l])=><option key={v} value={v}>{l}</option>)}</select></label>;
  const names=fields.map(c=>[c.name,c.name]);
  return <div className="guided-impact">
    <div className="switcher" role="group" aria-label="Change editor"><button type="button" aria-pressed={mode==='guided'} onClick={()=>setMode('guided')}>Guided change</button><button type="button" aria-pressed={mode==='sql'} onClick={()=>setMode('sql')}>SQL editor</button></div>
    {mode==='sql'?<Workpad catalog={catalog} source={name} initial={initial} uploaded={rows}/>:<>
      {fields.length?<Panel title="What would happen if you changed a record?" subtitle="Choose an action and matching value. The preview uses a temporary copy and does not change your data.">
        <form className="guided-form" onSubmit={run}>
          {picker('Action','operation',[['DELETE','Delete matching records'],['UPDATE','Update matching records']])}
          {picker('Find records using','field',names,v=>change({field:v,value:nextField(v)}))}
          {picker('Condition','condition',[['equals','Equals'],['blank','Is missing']])}
          {form.condition==='equals'&&<label className="ds-field"><span>Matching value (exact text)</span><input className="form-control" value={form.value} maxLength={1024} onChange={e=>change({value:e.target.value})} required/></label>}
          {form.operation==='UPDATE'&&<>{picker('Column to update','updateField',names)}<label className="ds-field"><span>New value</span><input className="form-control" maxLength={1024} disabled={form.blank} required={!form.blank} value={form.newValue} onChange={e=>change({newValue:e.target.value})}/></label><label className="ds-check"><input type="checkbox" checked={form.blank} onChange={e=>change({blank:e.target.checked})}/>Set to missing</label></>}
          <div className="guided-submit"><Button kind="primary" icon={ScanSearch} type="submit">Preview impact</Button></div>
        </form><ErrorLine error={error}/>
      </Panel>:<Panel><Empty title="No scalar columns to compare" message="Open a table with a text or numeric column."/></Panel>}
      {out&&<><details className="panel guided-query"><summary>View generated SQL</summary><pre>{out.sql}</pre></details><Report key={out.sql} result={out.result} source={name} catalog={catalog}/>{out.result.changes?.length>0&&<Panel title="Perform real recovery" className="lab-launch" subtitle="Save a separate database copy and snapshot, create the incident, then recover the records. Your original files stay unchanged."><Button kind="primary" disabled={creating} icon={Database} onClick={openLab}>{creating?'Creating isolated database…':'Open recovery lab'}</Button><ErrorLine error={labError}/></Panel>}</>}
    </>}
  </div>
}

