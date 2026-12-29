import {quote} from './sqlParser.js';

const numeric=/^-?\d+(?:\.\d+)?(?:e[+-]?\d+)?$/i;
const literal=value=>"'"+String(value).replaceAll("'","''")+"'";
export function guidedChange(table,{operation,field,condition,value,updateField,newValue,blank}){
  const scalar=name=>table.columns.some(c=>c.name===name&&!['Nested'].includes(c.type));
  if(!['DELETE','UPDATE'].includes(operation)||!scalar(field))throw Error('Choose a valid action and matching column.');
  let where;
  if(condition==='blank')where=quote(field)+' IS NULL';
  else if(condition==='equals'){
    if(!String(value).trim())throw Error('Enter a matching value, or choose Is missing.');
    where=quote(field)+' = '+literal(value);
  }else throw Error('Choose a matching condition.');
  let sql=operation==='DELETE'?'DELETE FROM '+quote(table.name):
    'UPDATE '+quote(table.name);
  if(operation==='UPDATE'){
    if(!scalar(updateField))throw Error('Choose a column to update.');
    const type=table.columns.find(c=>c.name===updateField).type;
    let result;
    if(blank)result='NULL';
    else if(['Integer','Decimal'].includes(type)){
      const text=String(newValue).trim();
      if(!numeric.test(text)||!Number.isFinite(+text)||Number.isInteger(+text)&&!Number.isSafeInteger(+text))throw Error('Enter a valid number or choose Set to missing.');
      if(type==='Integer'&&!Number.isInteger(+text))throw Error('This column contains whole numbers. Enter an integer.');
      result=text;
    }else{
      if(!String(newValue).trim())throw Error('Enter a new value or choose Set to missing.');
      result=literal(newValue);
    }
    sql+=' SET '+quote(updateField)+' = '+result;
  }
  return sql+' WHERE '+where+';';
}
export function asCsv(names,rows){
  const escape=v=>{
    if(v!==null&&typeof v==='object')throw Error('Nested values require JSON export.');
    let s=String(v??'');
    // Neutralize text that spreadsheet programs could interpret as a formula.
    // Keep actual numeric values and numeric strings intact.
    if(typeof v==='string'&&(/^\s*[=+\-@]/.test(s)||/^[\t\r\n]/.test(s))&&!numeric.test(s))s="'"+s;
    return '"'+s.replaceAll('"','""')+'"';
  };
  return '\uFEFF'+[names.map(escape).join(','),...rows.map(r=>names.map(k=>escape(r[k])).join(','))].join('\r\n')+'\r\n';
}

