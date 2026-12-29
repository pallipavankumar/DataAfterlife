// One directed edge per declared foreign key, including composite constraints.
export function validateCatalog(data) {
  const bad=()=>{throw new Error('Choose a valid DataAfterlife schema export.')};
  const str=s=>typeof s==='string'&&s.length>0&&s.length<=4096;
  const names=a=>Array.isArray(a)&&a.every(str);
  if(!data||data.format!=='dataafterlife-schema-v1'||!str(data.schema)||
    !['postgresql','mysql','sqlite'].includes(data.engine)||!Array.isArray(data.tables)||
    !Array.isArray(data.edges)||data.tables.length>200||data.edges.length>2000)bad();
  const seen=new Set();
  let size=0;
  for(const t of data.tables){
    if(!t||!str(t.name)||seen.has(t.name)||!names(t.primary_key)||!Array.isArray(t.columns))bad();
    size+=t.columns.length;
    if(size>5000||!t.columns.every(c=>c&&str(c.name)&&str(c.type)&&typeof c.nullable==='boolean'))bad();
    seen.add(t.name);
  }
  for(const e of data.edges){
    if(!e||!seen.has(e.source)||!str(e.target)||!str(e.target_schema)||!names(e.columns)||!e.columns.length||
      !names(e.target_columns)||typeof e.external!=='boolean'||
      e.external!==(e.target_schema!==data.schema||!seen.has(e.target)))bad();
  }
  if(data.captured_at!=null&&(!str(data.captured_at)||Number.isNaN(Date.parse(data.captured_at))))bad();
  return data;
}

export function impact(data,start){
  const visited=new Set([start]),queue=[start],found=[];
  for(let i=0;i<queue.length;i++){
    for(const e of data.edges){
      if(e.external||e.target!==queue[i]||visited.has(e.source))continue;
      visited.add(e.source);queue.push(e.source);found.push(e.source);
    }
  }
  return found;
}
export function neighborhood(data,name){
  const build=(edges,side)=>{
    const groups=new Map();
    for(const edge of edges){
      const external=side==='target'&&edge.external;
      const key=JSON.stringify([external?edge.target_schema:data.schema,edge[side]]);
      if(!groups.has(key))groups.set(key,{key,name:edge[side],external,schema:external?edge.target_schema:data.schema,keys:[]});
      groups.get(key).keys.push(edge);
    }
    return [...groups.values()];
  };
  const loop=e=>!e.external&&e.source===e.target&&e.source===name;
  return {
    parents:build(data.edges.filter(e=>e.source===name&&!loop(e)),'target'),
    children:build(data.edges.filter(e=>!e.external&&e.target===name&&!loop(e)),'source'),
    self:data.edges.filter(loop),affected:impact(data,name)
  };
}

