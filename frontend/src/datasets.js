// Imported files never go through the checkout API. Keep the source values immutable.
export const MAX_BYTES=12_000_000, MAX_CELLS=600000, MAX_ROWS=100000, MAX_COLS=250, MAX_TABLES=16;
const check=(ok,message)=>{if(!ok)throw Error(message)};
const object=v=>v!==null&&typeof v==='object'&&!Array.isArray(v);
export const missing=v=>v==null||typeof v==='string'&&!v.trim();
const numeric=/^[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:e[+-]?\d+)?$/i;
const numberLike=v=>typeof v==='number'||typeof v==='string'&&numeric.test(v.trim())&&Number.isFinite(+v);
const idLike=s=>/(?:^|[\s_-])(?:id|uuid|key|code)$/i.test(s)||/(?:Id|ID|Key|Code)$/.test(s);
const normalize=s=>s.toLowerCase().replace(/[\s_-]/g,'');
const token=v=>missing(v)?null:String(v);
const limits='Use up to 16 tables, 100,000 rows and 600,000 cells in total, with 250 columns per table.';
export function validateSize(tables){
  check(tables.length>0,'No tables were found.');
  check(tables.length<=MAX_TABLES&&tables.reduce((n,t)=>n+t.rows.length,0)<=MAX_ROWS&&
    tables.reduce((n,t)=>n+t.rows.length*t.names.length,0)<=MAX_CELLS,limits);
  check(new Set(tables.map(t=>t.name)).size===tables.length,'Duplicate table names. Rename a file or sheet before loading them together.');
  return tables;
}
function splitRows(text,sep,headerOnly=false){
  const rows=[];
  let row=[],value='',quoted=false,closed=false,fields=0;
  function field(){
    row.push(value);value='';closed=false;
    check(row.length<=MAX_COLS&&++fields<=MAX_CELLS+MAX_COLS,limits);
  }
  for(let i=0;i<text.length;i++){
    const c=text[i];
    if(quoted){
      if(c!=='"')value+=c;
      else if(text[i+1]==='"'){value+='"';i++}
      else{closed=true;quoted=false}
    }else if(c===sep)field();
    else if(c==='\n'||c==='\r'){
      if(c==='\r'&&text[i+1]==='\n')i++;
      if(row.length||value.length||closed){field();rows.push(row);row=[];if(headerOnly)return rows}
      check(rows.length<=MAX_ROWS+1,limits);
    }else if(c==='"'&&value===''&&!closed)quoted=true;
    else{
      if(closed&&/[ \t]/.test(c))continue;
      check(!closed&&c!=='"','Unexpected quote or trailing text in record '+(rows.length+1)+'.');
      value+=c;
    }
  }
  check(!quoted,'Unclosed quote in record '+(rows.length+1)+'.');
  if(row.length||value.length||closed){field();rows.push(row)}
  return rows;
}
function headers(names){
  check(names.length>0&&names.length<=MAX_COLS,limits);
  check(names.every(n=>n.trim()&&n.length<=512),'Every column needs a name of up to 512 characters.');
  check(new Set(names).size===names.length,'Duplicate column names. Give each column a unique header.');
  return names;
}
export function fromMatrix(name,matrix,source){
  check(matrix.length>=2,'Include a header and at least one data row in '+name+'.');
  const names=headers(Array.from(matrix[0],v=>String(v??'').trim()));
  check((matrix.length-1)*names.length<=MAX_CELLS&&matrix.length<=MAX_ROWS+1,limits);
  const rows=matrix.slice(1).map((r,i)=>{
    check(r.length<=names.length&&(!source.startsWith('CSV')||r.length===names.length),
      name+' record '+(i+2)+' has '+r.length+' fields. Expected '+names.length+'. Check the delimiter or quotes.');
    return Object.fromEntries(names.map((k,j)=>[k,r[j]??null]));
  });
  return {name,names,rows,source};
}
function records(name,input){
  check(input.length>0&&input.every(object),'Use an array of JSON records with named fields.');
  const keys=new Set();
  for(const r of input){
    for(const k of Object.keys(r))keys.add(k);
    check(keys.size<=MAX_COLS&&keys.size*input.length<=MAX_CELLS,limits);
  }
  const names=headers([...keys]);
  return {name,names,source:'JSON',rows:input.map(r=>Object.fromEntries(names.map(k=>
    [k,Object.hasOwn(r,k)?r[k]:null])))};
}
function readJson(text){
  return JSON.parse(text,(k,v)=>{
    check(typeof v!=='number'||Number.isFinite(v)&&(!Number.isInteger(v)||Number.isSafeInteger(v)),
      'Quote very large numbers and identifiers in JSON to keep all digits.');
    return v;
  });
}
export function parseData(filename,input,delimiter='auto'){
  const text=input.replace(/^\uFEFF/,'');
  const name=filename.replace(/\.[^.]+$/,'')||'data';
  check(text.trim()&&!text.includes('\0'),'Choose a nonempty UTF-8 text file.');
  if(/\.(jsonl|ndjson)$/i.test(filename)){
    const data=text.split(/\r?\n/).filter(l=>l.trim()).map((l,i)=>{
      try{return readJson(l)}catch(e){throw Error('JSON record '+(i+1)+': '+e.message)}
    });
    return validateSize([records(name,data)]);
  }
  if(/\.json$/i.test(filename)){
    const data=readJson(text);
    if(object(data)&&Object.values(data).length&&Object.values(data).every(v=>Array.isArray(v)&&v.every(object))){
      const entries=Object.entries(data);
      check(entries.length<=MAX_TABLES,limits);
      return validateSize(entries.map(([n,rows])=>{check(n.trim()&&n.length<=512,'A table name is empty or too long.');return records(n,rows)}));
    }
    return validateSize([records(name,Array.isArray(data)?data:[data])]);
  }
  check(/\.(csv|tsv|txt)$/i.test(filename),'Choose CSV, TSV, JSON, JSONL or an Excel .xlsx workbook.');
  let sep=delimiter;
  if(sep==='auto'){
    const choices=['\t',',',';','|'].map(d=>{
      try{return [d,splitRows(text,d,true)[0]?.length||0]}catch{return [d,0]}
    }).sort((a,b)=>b[1]-a[1]);
    sep=/\.tsv$/i.test(filename)?'\t':choices[0][1]>1?choices[0][0]:',';
  }
  return validateSize([fromMatrix(name,splitRows(text,sep),'CSV / TSV')]);
}
export async function readFiles(files,delimiter='auto'){
  check(files.length>0&&files.length<=MAX_TABLES&&files.reduce((n,f)=>n+f.size,0)<=MAX_BYTES,'Select up to 16 files totalling 12 MB or less.');
  const result=[];
  for(const file of files){
    try{
      const bytes=await file.arrayBuffer();
      if(/\.xlsx$/i.test(file.name)){
        const {readWorkbook}=await import('./workbook.js');
        result.push(...await readWorkbook(bytes));
      }else{
        check(!/\.xls[m b]?$/i.test(file.name),'Save this workbook as .xlsx first.');
        const b=new Uint8Array(bytes);
        const encoding=b[0]===255&&b[1]===254?'utf-16le':b[0]===254&&b[1]===255?'utf-16be':'utf-8';
        result.push(...parseData(file.name,new TextDecoder(encoding,{fatal:true}).decode(b),delimiter));
      }
      validateSize(result);
    }catch(err){throw Error(file.name+' — '+err.message)}
  }
  return result;
}

export function profile(table){
  const {names,rows}=table;
  const seen=new Set(),duplicates=[];
  rows.forEach((r,i)=>{
    const key=JSON.stringify(names.map(k=>r[k]));
    if(seen.has(key))duplicates.push(i);else seen.add(key);
  });
  const columns=names.map(name=>{
    const values=rows.map(r=>r[name]).filter(v=>!missing(v));
    const nested=values.some(v=>typeof v==='object');
    const distinct=new Set(values.map(v=>nested?JSON.stringify(v):token(v))).size;
    const blanks=rows.length-values.length;
    const unique=!nested&&!blanks&&distinct===rows.length;
    let type='Text',stats=null;
    const unusual=[];
    if(!values.length)type='Empty';
    else if(nested)type='Nested';
    else if(values.every(v=>/^(true|false)$/i.test(String(v))))type='Boolean';
    else if(values.every(v=>/^\d{4}-\d\d-\d\d(?:[T ].*)?$/.test(String(v))&&Number.isFinite(Date.parse(v))))type='Date';
    else if(values.every(numberLike)){
      if(idLike(name)||values.some(v=>/^[-+]?0\d/.test(String(v))||Number.isInteger(+v)&&!Number.isSafeInteger(+v)))type='Identifier';
      else{
        const numbers=values.map(Number).sort((a,b)=>a-b);
        const n=numbers.length,mid=Math.floor(n/2);
        type=numbers.every(Number.isInteger)?'Integer':'Decimal';
        const quantile=p=>numbers[Math.floor((n-1)*p)];
        const q1=quantile(.25),q3=quantile(.75),spread=q3-q1;
        const evaluated=n>=8&&spread>0;
        if(evaluated)rows.forEach((row,i)=>{
          const x=row[name];
          if(!missing(x)&&(+x<q1-1.5*spread||+x>q3+1.5*spread))unusual.push(i);
        });
        const extremes=evaluated?unusual.length:null;
        stats={min:numbers[0],max:numbers[n-1],median:n%2?numbers[mid]:numbers[mid-1]/2+numbers[mid]/2,
          mean:numbers.reduce((s,v)=>s+v/n,0),extremes};
      }
    }
    return {name,type,blanks,distinct,unique,stats,unusual};
  });
  const blanks=columns.reduce((n,c)=>n+c.blanks,0);
  const suggestion=columns.find(c=>c.unique&&normalize(c.name)==='id')||
    columns.find(c=>c.unique&&normalize(c.name)===normalize(table.name).replace(/s$/,'')+'id')||
    columns.find(c=>c.unique&&idLike(c.name));
  return {columns,blanks,duplicates,suggestion:suggestion?.name||'',completeness:100*(1-blanks/(names.length*rows.length))};
}

export function relation(tables,source,column,target,key){
  const from=tables.find(t=>t.name===source),to=tables.find(t=>t.name===target);
  check(from?.names.includes(column)&&to?.names.includes(key),'Select both columns.');
  check(source!==target||column!==key,'Choose two different columns.');
  const ids=new Set(to.rows.map(r=>token(r[key])));
  check(!ids.has(null)&&ids.size===to.rows.length&&to.rows.every(r=>typeof r[key]!=='object'),'The referenced key must be unique and complete.');
  let linked=0,orphans=0;
  const sample=[];
  from.rows.forEach((r,i)=>{
    if(missing(r[column]))return;
    check(typeof r[column]!=='object','Select a scalar column for linking.');
    if(ids.has(token(r[column])))linked++;
    else{orphans++;if(sample.length<5)sample.push(i+1)}
  });
  return {source,columns:[column],target,target_columns:[key],target_schema:'uploaded',external:false,linked,orphans,sample};
}
export function suggestLinks(tables,profiles){
  const links=[];
  for(const target of tables){
    const key=profiles.get(target.name).suggestion;
    if(!key)continue;
    const alias=normalize(key)==='id'?normalize(target.name).replace(/s$/,'')+'id':normalize(key);
    for(const source of tables){
      if(source===target)continue;
      const column=source.names.find(c=>normalize(c)===alias);
      if(!column||profiles.get(source.name).columns.find(c=>c.name===column).type==='Nested')continue;
      const edge=relation(tables,source.name,column,target.name,key);
      if(edge.linked&&edge.linked>=edge.orphans)links.push(edge);
    }
  }
  return links;
}
export function catalogFor(tables,profiles,links,keys){
  return {schema:'uploaded',engine:'local',tables:tables.map(t=>({
    name:t.name,primary_key:keys.get(t.name)?[keys.get(t.name)]:[],
    columns:profiles.get(t.name).columns.map(c=>({name:c.name,type:c.type,nullable:true}))
  })),edges:links};
}

export function compareBackup(current,backup,key){
  check(current.names.includes(key)&&backup.names.length===current.names.length&&current.names.every(k=>backup.names.includes(k)),
    'Use the same column names in both snapshots and select a shared key.');
  function index(t){
    const map=new Map();
    for(const r of t.rows){
      const v=token(r[key]);
      check(v!==null&&typeof r[key]!=='object'&&!map.has(v),'The key must be complete and unique in both snapshots.');
      map.set(v,r);
    }
    return map;
  }
  const before=index(backup),now=index(current),lost=[],added=[],changed=[];
  for(const [id,row] of before){
    const live=now.get(id);
    if(!live){lost.push(row);continue}
    const fields=current.names.filter(k=>k!==key&&JSON.stringify(row[k])!==JSON.stringify(live[k]));
    if(fields.length)changed.push({id,fields,before:row,current:live});
  }
  for(const [id,row] of now)if(!before.has(id))added.push(row);
  return {lost,added,changed};
}
export function recoveredRows(current,diff,key,restoreChanges=false){
  const edits=new Map(diff.changed.map(d=>[d.id,d.before]));
  return [...current.rows.map(r=>restoreChanges&&edits.has(token(r[key]))?edits.get(token(r[key])):r),...diff.lost];
}
