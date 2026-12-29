// Edges, never the display order, determine reachability.
export function reachable(edges, id, reverse=false) {
  const seen = new Set(), pending = [id];
  const [from,to] = reverse ? ['target','source'] : ['source','target'];
  while(pending.length) {
    const at = pending.pop();
    for(const edge of edges) {
      if(edge[from] !== at || seen.has(edge[to]) || edge[to] === id) continue;
      seen.add(edge[to]);
      pending.push(edge[to]);
    }
  }
  return [...seen];
}

export function preview(definition, failed) {
  const impacted = new Set(failed ? [failed, ...reachable(definition.edges,failed)] : []);
  return {...definition, preview:true, failed_step:failed || null,
    nodes:definition.nodes.map(n=>({...n, affected:impacted.has(n.id), state:'PLANNED'})),
    affected_count:impacted.size, total_steps:definition.nodes.length};
}

export function recordGraph(graph) {
  const refs = new Map(), edges=[];
  for(const n of graph.nodes) {
    const record = n.record;
    if(!graph.preview && !record?.record_id) continue;
    const id = 'ref/'+n.service+'/'+(record?.record_id || 'definition');
    const previous=refs.get(id);
    refs.set(id,{id,service:n.service,kind:'record',record:record?.evidence==='step_acknowledged'?record:previous?.record||record,
      affected:!!(previous?.affected||n.affected)});
    edges.push({source:n.id,target:id});
  }
  // Arrange operations by shared record in this bipartite view. Workflow order stays unchanged.
  const grouped=[...refs.keys()].flatMap(key=>edges.filter(e=>e.target===key).map(e=>graph.nodes.find(n=>n.id===e.source)));
  const remaining=graph.nodes.filter(n=>!grouped.includes(n));
  return {nodes:[...grouped,...remaining,...refs.values()],edges};
}

export function nodeTone(n, graph) {
  if(n.id===graph.failed_step)return 'fault';
  if(n.affected)return 'impact';
  if(n.kind==='record')return 'store';
  if(graph.preview)return 'design';
  if(n.state==='SUCCEEDED')return 'ok';
  if(['FAILED','UNKNOWN','REJECTED'].includes(n.state))return 'attention';
  return 'pending';
}

export function positions(nodes, records, narrow=false) {
  const steps=nodes.filter(n=>!n.kind), refs=nodes.filter(n=>n.kind);
  const pos={};
  const layout=(group,isRef)=>group.forEach((n,i)=>{
    const fraction=(i+.5)/group.length;
    if(narrow) pos[n.id]={x:records?(isRef?75:25):(i%2?65:35),y:100*fraction};
    else pos[n.id]={x:100*fraction,y:records?(isRef?76:24):[61,30,61,30,61][i]??50};
  });
  layout(steps,false);
  layout(refs,true);
  return pos;
}

export function network(graph) {
  const records=recordGraph(graph);
  return {nodes:[...graph.nodes,...records.nodes.filter(n=>n.kind)],
    edges:[...graph.edges,...records.edges.map(e=>({...e,reference:true}))]};
}

export function networkLayout(nodes,narrow) {
  const steps=nodes.filter(n=>!n.kind), pos={};
  steps.forEach((n,i)=>{
    const t=100*(i+.5)/steps.length;
    pos[n.id]=narrow?{x:25,y:t}:{x:t,y:41};
  });
  const records=nodes.filter(n=>n.kind);
  const order=['order','payment','inventory'];
  records.sort((a,b)=>order.indexOf(a.service)-order.indexOf(b.service));
  records.forEach((n,i)=>{
    pos[n.id]=narrow?{x:74,y:100*(i+.5)/records.length}:
      records.length===3?[{x:40,y:11},{x:28,y:77},{x:72,y:77}][i]:
        {x:100*(i+.5)/records.length,y:77};
  });
  return pos;
}
export function pointAfterDrag(point,dx,dy,width,height,zoom){
  const fit=(n,margin)=>Math.max(margin,Math.min(100-margin,n));
  return {x:fit(point.x+dx*100/(width*zoom),Math.min(30,70*100/width)),
          y:Math.min(100-82*100/height,Math.max(34*100/height,point.y+dy*100/(height*zoom)))};
}

