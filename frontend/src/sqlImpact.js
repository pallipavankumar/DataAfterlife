import {parseChange,matches} from './sqlParser.js';
import {impact} from './schema.js';

const joins=(parent,child,key)=>key.columns.length>0&&key.columns.every((c,i)=>
  child[c]!=null&&child[c]===parent[key.target_columns[i]]);
const total=rows=>rows.reduce((s,r)=>s+r.amount_minor,0);

function validateTypes(stmt,table){
  for(const {name,value} of [...stmt.filters,...stmt.assignments]){
    if(value===null)continue;
    const type=table.columns.find(c=>c.name===name).type;
    if((type==='INTEGER')!==(typeof value==='number'))throw new Error('Expected '+type+' for '+name+'. Check literal quotes.');
    if(typeof value==='number'&&Math.abs(value)>1e12)throw new Error('Sample integers must be within ±1 trillion.');
  }
}

// Follow only sets of actually related rows. Revisit a table if a new path adds more rows.
function trace(data,rows,target,selected){
  const hit=new Map(data.tables.map(t=>[t.name,new Set()]));
  hit.set(target,new Set(selected));
  const queue=[target];
  for(let i=0;i<queue.length;i++){
    const at=queue[i];
    for(const fk of data.edges.filter(e=>!e.external&&e.target===at)){
      const dest=hit.get(fk.source),n=dest.size;
      for(const row of rows[fk.source]){
        if([...hit.get(at)].some(p=>joins(p,row,fk)))dest.add(row);
      }
      if(dest.size>n)queue.push(fk.source);
    }
  }
  return hit;
}

function constraints(data,copy){
  const issues=new Set();
  for(const table of data.tables){
    const keys=new Set();
    for(const row of copy[table.name]){
      for(const col of table.columns){
        if(!col.nullable&&row[col.name]==null)issues.add(table.name+'.'+col.name+' requires a value.');
      }
      const pk=JSON.stringify(table.primary_key.map(key=>row[key]));
      if(keys.has(pk))issues.add('Duplicate primary key in '+table.name+'.');
      keys.add(pk);
    }
  }
  for(const fk of data.edges){
    const invalid=copy[fk.source].filter(r=>fk.columns.every(c=>r[c]!=null)&&!copy[fk.target].some(p=>joins(p,r,fk)));
    if(invalid.length)issues.add(invalid.length+(invalid.length===1?' row in ':' rows in ')+fk.source+' would reference a missing key in '+fk.target+' ('+fk.columns.join(', ')+').');
  }
  return [...issues];
}

// The monetary measure is context for the selected shop rows, never a prediction of loss.
function businessContext(rows,hit){
  const orders=new Set();
  for(const name of ['orders','payments','order_items','shipments','returns']){
    for(const row of hit.get(name))orders.add(row.order_id);
  }
  for(const refund of hit.get('refunds')){
    const pay=rows.payments.find(p=>p.payment_id===refund.payment_id);
    if(pay)orders.add(pay.order_id);
  }
  const matched=rows.orders.filter(o=>orders.has(o.order_id));
  const payments=rows.payments.filter(p=>orders.has(p.order_id));
  const refunds=rows.refunds.filter(r=>payments.some(p=>p.payment_id===r.payment_id));
  return {orders:matched.length,customers:new Set(matched.map(o=>o.customer_id)).size,
    gross:total(payments),refunded:total(refunds),net:total(payments)-total(refunds)};
}

function businessWarnings(rows){
  const alerts=new Set();
  for(const order of rows.orders){
    const pays=rows.payments.filter(p=>p.order_id===order.order_id);
    const refunded=total(rows.refunds.filter(r=>pays.some(p=>p.payment_id===r.payment_id)));
    if(order.status==='CANCELLED'&&total(pays)>refunded)alerts.add('Order '+order.order_id+' would be cancelled with payment outstanding. Review the refund first.');
    if(order.status==='CANCELLED'&&rows.shipments.some(s=>s.order_id===order.order_id))alerts.add('Order '+order.order_id+' has a shipment. Check fulfilment before cancellation.');
    if(pays.length&&order.amount_minor!==total(pays))alerts.add('Order '+order.order_id+' would disagree with its captured payment total.');
    if(['CONFIRMED','DELIVERED'].includes(order.status)&&!pays.length)alerts.add('Order '+order.order_id+' would have no payment evidence.');
  }
  for(const pay of rows.payments){
    const refunds=total(rows.refunds.filter(r=>r.payment_id===pay.payment_id));
    if(refunds>pay.amount_minor||pay.status!==(refunds===0?'CAPTURED':refunds===pay.amount_minor?'REFUNDED':'PARTIALLY_REFUNDED')){
      alerts.add('Payment '+pay.payment_id+' would disagree with refund history.');
    }
  }
  if([...rows.orders,...rows.payments,...rows.refunds].some(r=>r.amount_minor<0)||rows.products.some(r=>r.price_minor<0))alerts.add('A monetary amount would be negative.');
  if(rows.order_items.some(r=>r.quantity<1))alerts.add('Order item quantities must be positive.');
  return [...alerts];
}

export function analyzeChange(sql,catalog,rows=null){
  const stmt=parseChange(sql,catalog);
  const local=catalog.engine==='local';
  const {target,operation,assignments,filters}=stmt;
  const table=catalog.tables.find(t=>t.name===target);
  const deps=impact(catalog,target);
  const names=[target,...deps],scope=new Set(names);
  const edges=catalog.edges.filter(e=>!e.external&&scope.has(e.source)&&scope.has(e.target));
  const editsKey=assignments.some(a=>table.primary_key.includes(a.name)||catalog.edges.some(e=>
    (e.source===target&&e.columns.includes(a.name))||(!e.external&&e.target===target&&e.target_columns.includes(a.name))));
  let descendants=0,changes=null,context=null,hit=null,blockers=[],warnings=[];
  if(rows){
    if(local){
      const parsed=simulateFiles(stmt,catalog,rows,table);
      ({hit,changes,blockers,descendants}=parsed);
    }else{
    validateTypes(stmt,table);
    const selected=rows[target].filter(r=>matches(r,filters));
    hit=trace(catalog,rows,target,selected);
    context=businessContext(rows,hit);
    const patch=Object.fromEntries(assignments.map(a=>[a.name,a.value]));
    changes=selected.map(before=>({before:{...before},after:operation==='DELETE'?null:{...before,...patch}}));
    const copy=structuredClone(rows);
    copy[target]=rows[target].flatMap(r=>!selected.includes(r)?[{...r}]:operation==='DELETE'?[]:[{...r,...patch}]);
    blockers=constraints(catalog,copy);
    if(!blockers.length)warnings=businessWarnings(copy);
    }
  }
  const counts=names.map(name=>({name,count:hit?hit.get(name).size:null,
    direct:edges.some(e=>e.target===target&&e.source===name)}));
  const related=rows?descendants+counts.slice(1).reduce((n,r)=>n+r.count,0):null;
  const factors=[],advice=[];
  function add(label,points){if(points)factors.push({label,points})}
  add(operation==='DELETE'?'Delete operation':'Update operation',operation==='DELETE'?25:10);
  if(!filters.length){
    add('No WHERE filter',35);
    advice.push('Add a WHERE condition using a verified primary key before considering a change.');
  }else if(!table.primary_key.length||!table.primary_key.every(k=>filters.some(f=>f.name===k&&f.op==='='))){
    add('Filter can match multiple keys',10);
    advice.push('Review the matching key list. Narrow the filter if you intend to change one record.');
  }
  if(editsKey){
    add('Key column reassignment',20);
    advice.push('Check both ends of the relationship before changing an identifier.');
  }
  if(rows){
    add('Multiple matches',Math.min(15,Math.max(0,changes.length-1)*5));
    add('Linked records',Math.min(15,related*3));
    if(!changes.length)advice.push('This input has no matches. Check the filter and the intended data source.');
    if(context?.net>0){
      add('Linked payment balance',10);
      advice.push('Reconcile the order, payment and refund records together before changing the checkout.');
    }
    if(blockers.length){
      add('Constraint violation',40);
      advice.push('Keep referenced records intact. Consider archiving through the application instead of removing history.');
    }
    if(warnings.length){
      add('Business rule conflict',30);
      advice.push('Use the approved recovery workflow to coordinate the required business actions.');
    }
  }else{
    add('Dependent tables',Math.min(20,deps.length*4));
    add('Row impact unknown',15);
    advice.push('Check row counts, triggers and foreign key actions on an isolated copy before approving any change.');
  }
  if(!advice.length)advice.push('Verify the proposed values and expected record count with the application owner.');
  const score=Math.min(100,factors.reduce((sum,f)=>sum+f.points,0));
  return {stmt,changes,context,counts,edges,related,blockers,warnings,advice,factors,score,
    level:score>=70?'High':score>=35?'Medium':'Low',
    verdict:!rows?'Schema only':blockers.length?'Blocked by constraints':warnings.length?'Business conflict':
      !changes.length?'No matches':local?'Modeled checks passed':'Sample checks passed'};
}


export function graphLayout(counts,edges){
  const depth=new Map([[counts[0].name,0]]);
  const groups=[];
  for(const {name} of counts){
    const d=depth.get(name)??0;
    (groups[d]??=[]).push(name);
    for(const e of edges)if(e.target===name&&!depth.has(e.source))depth.set(e.source,d+1);
  }
  const height=Math.max(222,Math.max(...groups.map(g=>g.length))*86+50);
  const positions=new Map();
  groups.forEach((group,i)=>group.forEach((name,j)=>{
    positions.set(name,{x:112+i*245,y:height/2+(j-(group.length-1)/2)*86,level:i});
  }));
  return {positions,height,width:224+(groups.length-1)*245};
}


// Files have no declared database types. Quoted filters match literal text,
// while numeric comparisons require a consistently numeric column.
function simulateFiles(stmt,catalog,rows,table){
  const {target,filters,assignments,operation}=stmt;
  const col=name=>table.columns.find(c=>c.name===name);
  for(const {name,value} of [...filters,...assignments]){
    const type=col(name).type;
    if(type==='Nested')throw Error('Nested fields are available in preview only.');
    if(typeof value==='number'&&!['Integer','Decimal','Empty'].includes(type)){
      if(type!=='Identifier'||!rows[target].every(r=>blank(r[name])||/^-?(0|[1-9]\d*)$/.test(String(r[name]))&&Number.isSafeInteger(+r[name])))
        throw Error('Use a quoted text value for '+name+' to preserve identifiers and formatting.');
    }
  }
  const selected=rows[target].filter(r=>filters.every(f=>{
    const v=r[f.name];
    const actual=blank(v)?null:typeof f.value==='number'?Number(v):String(v);
    return matches({[f.name]:actual},[f]);
  }));
  const patch=Object.fromEntries(assignments.map(a=>[a.name,a.value]));
  const changes=selected.map(before=>({before,after:operation==='DELETE'?null:{...before,...patch}}));
  const hit=new Map(catalog.tables.map(t=>[t.name,new Set()]));
  const indexes=catalog.edges.map(e=>{
    const index=new Map();
    for(const row of rows[e.source]){
      const v=row[e.columns[0]];
      if(blank(v))continue;
      const k=String(v);
      if(!index.has(k))index.set(k,[]);
      index.get(k).push(row);
    }
    return {e,index};
  });
  const queue=[];
  function visit(name,row){
    if(hit.get(name).has(row))return;
    hit.get(name).add(row);queue.push({name,row});
  }
  selected.forEach(row=>visit(target,row));
  for(let at=0;at<queue.length;at++){
    const {name,row}=queue[at];
    for(const {e,index} of indexes){
      if(e.target!==name||blank(row[e.target_columns[0]]))continue;
      for(const child of index.get(String(row[e.target_columns[0]]))||[])visit(e.source,child);
    }
  }
  // Keep the direct match count separate from any self-referencing descendants.
  const descendants=hit.get(target).size-selected.length;
  hit.set(target,new Set(selected));
  const remaining=rows[target].filter(r=>!hit.get(target).has(r));
  const after={...rows,[target]:remaining.concat(changes.flatMap(c=>c.after?[c.after]:[]))};
  const blockers=[];
  if(changes.length){
    const keys=new Set([...table.primary_key,...catalog.edges.filter(e=>e.target===target).map(e=>e.target_columns[0])]);
    for(const key of keys){
      const ids=after[target].map(r=>r[key]);
      if(ids.some(blank)||new Set(ids.map(String)).size!==ids.length)blockers.push('The change leaves missing or duplicate keys in '+target+'.'+key+'.');
    }
    for(const edge of catalog.edges){
      if(edge.target!==target&&edge.source!==target)continue;
      const from=edge.columns[0],to=edge.target_columns[0];
      const parents=new Set(after[edge.target].map(r=>String(r[to])));
      const broken=after[edge.source].filter(r=>!blank(r[from])&&!parents.has(String(r[from]))).length;
      if(broken)blockers.push(edge.source+'.'+from+' would have '+broken+' unmatched references to '+edge.target+'.'+to+' after the change ('+edge.orphans+' before).');
    }
  }
  return {hit,changes,blockers,descendants};
}
function blank(x){return x==null||typeof x==='string'&&!x.trim()}

