// Read cell values from ordinary OOXML workbooks. No formulas, macros or links are executed.
import {fromMatrix,validateSize,MAX_ROWS,MAX_TABLES,MAX_COLS,MAX_CELLS} from './datasets.js';
const requireValue=(ok,message='Invalid or unsupported .xlsx workbook. Save as a standard .xlsx or CSV.')=>{if(!ok)throw Error(message)};
export function workbookArchive(buffer){
  const view=new DataView(buffer);
  const u16=i=>view.getUint16(i,true),u32=i=>view.getUint32(i,true);
  const decode=bytes=>new TextDecoder('utf-8',{fatal:true}).decode(bytes);
  let end=buffer.byteLength-22;
  while(end>=Math.max(0,buffer.byteLength-65557)&&u32(end)!==0x06054b50)end--;
  requireValue(end>=0&&u32(end)===0x06054b50&&u16(end+10)<=2000);
  const files=new Map();
  let at=u32(end+16),remaining=40_000_000;
  for(let i=0;i<u16(end+10);i++){
    requireValue(u32(at)===0x02014b50);
    const n=u16(at+28),path=decode(new Uint8Array(buffer,at+46,n));
    requireValue(!files.has(path)&&!(u16(at+8)&1),'Encrypted or ambiguous workbook. Save a plain .xlsx copy.');
    files.set(path,{method:u16(at+10),size:u32(at+24),packed:u32(at+20),offset:u32(at+42)});
    at+=46+n+u16(at+30)+u16(at+32);
  }
  return async path=>{
    const meta=files.get(path);
    if(!meta)return null;
    const {offset,method,packed,size}=meta;
    requireValue(u32(offset)===0x04034b50&&[0,8].includes(method));
    requireValue(size<=remaining,'Workbook expands beyond the 40 MB reading limit. Export smaller sheets as CSV.');
    remaining-=size;
    const bytes=new Uint8Array(buffer,offset+30+u16(offset+26)+u16(offset+28),packed);
    if(method===0){requireValue(size===packed);return decode(bytes)}
    const reader=new Blob([bytes]).stream().pipeThrough(new DecompressionStream('deflate-raw')).getReader();
    const result=new Uint8Array(size);
    let pos=0;
    try{
      while(true){
        const {done,value}=await reader.read();
        if(done)break;
        requireValue(pos+value.length<=size);
        result.set(value,pos);pos+=value.length;
      }
    }finally{await reader.cancel()}
    requireValue(pos===size);
    return decode(result);
  };
}
const elements=(node,name)=>Array.from(node.getElementsByTagNameNS('*',name));
const content=node=>elements(node,'t').map(x=>x.textContent).join('');
function xml(text){
  requireValue(text&&!/<!DOCTYPE|<!ENTITY/i.test(text));
  const doc=new DOMParser().parseFromString(text,'application/xml');
  requireValue(!doc.getElementsByTagName('parsererror').length);
  return doc;
}
export function excelDate(value,epoch1904){
  if(!epoch1904&&Math.floor(value)===60)return String(value);
  const start=epoch1904?Date.UTC(1904,0,1):Date.UTC(1899,11,value<60?31:30);
  const iso=new Date(start+Math.round(value*86400000)).toISOString();
  return iso.endsWith('T00:00:00.000Z')?iso.slice(0,10):iso.slice(0,-1);
}

export async function readWorkbook(buffer){
  const read=workbookArchive(buffer);
  const book=xml(await read('xl/workbook.xml'));
  const rels=xml(await read('xl/_rels/workbook.xml.rels'));
  const dates1904=['1','true'].includes(elements(book,'workbookPr')[0]?.getAttribute('date1904'));
  const paths=new Map(elements(rels,'Relationship').filter(e=>e.getAttribute('TargetMode')!=='External')
    .map(e=>[e.getAttribute('Id'),e.getAttribute('Target')]));
  const strings=await read('xl/sharedStrings.xml');
  const shared=strings?elements(xml(strings),'si').map(content):[];
  const styleXml=await read('xl/styles.xml');
  const styles=styleXml?xml(styleXml):null;
  const formats=new Map(styles?elements(styles,'numFmt').map(e=>[+e.getAttribute('numFmtId'),e.getAttribute('formatCode')]):[]);
  const xf=styles&&elements(styles,'cellXfs')[0];
  const codes=xf?elements(xf,'xf').map(e=>+e.getAttribute('numFmtId')):[];
  const sheets=elements(book,'sheet').filter(s=>!['hidden','veryHidden'].includes(s.getAttribute('state')));
  requireValue(sheets.length<=MAX_TABLES,'Use at most 16 visible sheets.');
  const tables=[];
  let cells=0,characters=0;
  for(const sheet of sheets){
    const name=sheet.getAttribute('name');
    const id=sheet.getAttribute('r:id')||Array.from(sheet.attributes).find(a=>a.localName==='id')?.value;
    const raw=paths.get(id);
    requireValue(raw);
    const path=raw.startsWith('/')?raw.slice(1):'xl/'+raw.replace(/^\.\//,'');
    if(path.startsWith('xl/chartsheets/'))continue;
    requireValue(/^xl\/worksheets\/[^/]+\.xml$/i.test(path));
    const doc=xml(await read(path)),matrix=[];
    for(const row of elements(doc,'row')){
      const values=[];
      for(const cell of elements(row,'c')){
        const address=cell.getAttribute('r')||'';
        const letters=address.match(/^[A-Z]+/)?.[0];
        const idx=letters?[...letters].reduce((n,c)=>n*26+c.charCodeAt(0)-64,0)-1:values.length;
        const type=cell.getAttribute('t'),v=elements(cell,'v')[0]?.textContent;
        if(elements(cell,'f').length&&!v)throw Error(name+' '+address+' has no cached formula result. Recalculate and save or export values as CSV.');
        if(v==null&&type!=='inlineStr')continue;
        requireValue(idx>=0&&idx<MAX_COLS&&++cells<=MAX_CELLS+MAX_TABLES*MAX_COLS,'Workbook exceeds the cell or column limit.');
        let value=v;
        if(type==='s'){value=shared[+v];requireValue(value!==undefined)}
        else if(type==='inlineStr')value=content(cell);
        else if(type==='b')value=v==='1';
        else if(type==='e')throw Error(name+' '+address+' contains an Excel error. Correct the cell before analysis.');
        else if((!type||type==='n')&&v!==''){
          const code=codes[+cell.getAttribute('s')],format=formats.get(code)||'';
          const date=[14,15,16,17,22,45,46,47].includes(code)||/[yd]/i.test(format.replace(/"[^"]*"|\[[^\]]*\]/g,''));
          if(date)value=excelDate(+v,dates1904);
          else if(/^0{2,}$/.test(format)&&/^\d+$/.test(v))value=v.padStart(Math.min(format.length,512),'0');
          else if(Number.isFinite(+v)&&(!Number.isInteger(+v)||Number.isSafeInteger(+v)))value=+v;
        }
        if(typeof value==='string')characters+=value.length;
        requireValue(characters<=20_000_000,'Workbook text is too large. Export fewer records.');
        values[idx]=value;
      }
      if(values.length)matrix.push(values);
      requireValue(matrix.length<=MAX_ROWS+1,'Too many rows in '+name+'.');
    }
    if(matrix.length)tables.push(fromMatrix(name,matrix,'Excel'));
    if(tables.length)validateSize(tables);
  }
  return validateSize(tables);
}
