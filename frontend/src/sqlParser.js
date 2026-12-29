// Restrictive, non-executing grammar. No statement is passed to a database driver.
const fail=message=>{throw new Error(message)};
const lex=/\s+|'(?:''|[^'])*'|"(?:""|[^"])*"|\x60(?:\x60\x60|[^\x60])*\x60|[a-z_][a-z_0-9]*|-?\d+(?:\.\d+)?(?:e[+-]?\d+)?|<>|!=|<=|>=|[=><,.;]/iy;
const word=/^[a-z_][a-z_0-9]*$/i;
export const quote=name=>'"'+name.replaceAll('"','""')+'"';

export function parseChange(sql,catalog) {
  if(typeof sql!=='string'||sql.length>4096)fail('Use up to 4,096 characters.');
  const tokens=[];
  for(let i=0;i<sql.length;){
    lex.lastIndex=i;
    const token=lex.exec(sql)?.[0];
    if(!token)fail('Unsupported syntax at character '+(i+1)+'. Use a single simple UPDATE or DELETE.');
    if(!/^\s/.test(token))tokens.push(token);
    i=lex.lastIndex;
  }
  let pos=0;
  const peek=()=>tokens[pos]?.toUpperCase();
  const take=key=>{if(peek()!==key)return false;pos++;return true};
  const need=key=>{if(!take(key))fail('Expected '+key+' at token '+(pos+1)+'.')};
  function identifier(){
    const token=tokens[pos++];
    if(token?.startsWith('"')||token?.startsWith('\x60')){
      return {name:token.slice(1,-1).replaceAll(token[0].repeat(2),token[0]),quoted:true};
    }
    if(!token||!word.test(token))fail('Expected a table or column name.');
    return {name:token,quoted:false};
  }
  function resolve(names,id){
    const matches=names.filter(x=>id.quoted?x===id.name:x.toLowerCase()===id.name.toLowerCase());
    if(matches.length!==1)fail('Unknown or ambiguous identifier “'+id.name+'”. Check the selected schema.');
    return matches[0];
  }
  const operation=peek();
  if(take('DELETE'))need('FROM');
  else if(!take('UPDATE'))fail('Enter one UPDATE or DELETE FROM statement.');
  let id=identifier();
  if(take('.')){resolve([catalog.schema],id);id=identifier()}
  const target=resolve(catalog.tables.map(t=>t.name),id);
  const table=catalog.tables.find(t=>t.name===target);
  function column(){return resolve(table.columns.map(c=>c.name),identifier())}
  function literal(){
    const t=tokens[pos++];
    if(t?.startsWith("'"))return t.slice(1,-1).replaceAll("''","'");
    if(t?.toUpperCase()==='NULL')return null;
    if(t&&/^-?\d+$/.test(t)&&Number.isSafeInteger(Number(t)))return Number(t);
    if(catalog.engine==='local'&&/^-?\d+(?:\.\d+)?(?:e[+-]?\d+)?$/i.test(t)&&Number.isFinite(+t)&&(!Number.isInteger(+t)||Number.isSafeInteger(+t)))return +t;
    fail('Use a whole number, a single-quoted string or NULL as the value.');
  }
  const assignments=[],filters=[];
  if(operation==='UPDATE'){
    need('SET');
    do{
      const name=column();need('=');
      if(assignments.some(a=>a.name===name))fail('Assign each column once.');
      assignments.push({name,value:literal()});
    }while(take(','));
  }
  if(take('WHERE')){
    do{
      const name=column();
      if(take('IS')){
        const op=take('NOT')?'IS NOT':'IS';need('NULL');filters.push({name,op,value:null});
      }else{
        const op=tokens[pos++];
        if(!['=','<>','!=','<','>','<=','>='].includes(op))fail('Expected a comparison operator or IS NULL.');
        const value=literal();
        if(value===null)fail('Use IS NULL or IS NOT NULL to compare with NULL.');
        filters.push({name,op,value});
      }
    }while(take('AND'));
  }
  take(';');
  if(pos!==tokens.length)fail('Unexpected trailing syntax. Only one statement with optional AND conditions is supported.');
  return {operation,target,assignments,filters};
}

export function matches(row,filters){
  return filters.every(({name,op,value})=>{
    const current=row[name];
    if(op==='IS')return current===null;
    if(op==='IS NOT')return current!==null;
    if(current==null)return false;
    switch(op){
      case '=':return current===value;
      case '<>':case '!=':return current!==value;
      case '<':return current<value;
      case '<=':return current<=value;
      case '>':return current>value;
      case '>=':return current>=value;
      default:throw new Error('Unsupported operator');
    }
  });
}

