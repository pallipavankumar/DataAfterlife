export class ApiError extends Error {
  constructor(message,status,code){super(message);this.status=status;this.code=code}
}
export const API='/api/v1';
export async function call(path,{method='GET',body,token,signal,allow503=false}={}){
  const headers={'Accept':'application/json'};
  if(body!==undefined)headers['Content-Type']='application/json';
  if(token)headers['X-Admin-Token']=token;
  let response;
  try{response=await fetch(path,{method,headers,body:body===undefined?undefined:JSON.stringify(body),signal,cache:'no-store'})}
  catch(e){if(e.name==='AbortError')throw e;throw new ApiError('Cannot reach the local API. Check that DataAfterlife is running.',0,'NETWORK')}
  let data;
  try{data=await response.json()}catch{throw new ApiError('Unexpected API response.',response.status,'INVALID_RESPONSE')}
  if(!response.ok && !(allow503&&response.status===503&&Array.isArray(data.stores))){
    const detail=data.detail;
    throw new ApiError(typeof detail==='string'?detail:detail?.message||detail?.[0]?.msg||'Request failed.',response.status,detail?.code);
  }
  return data;
}
export function routeHash(hash){const [page,id]=hash.replace(/^#/,'').split('/');return {page:['home','overview','sagas','incidents','faults','predictions','research','audit','faculty','dependencies','schema','sql','approvals','datasets','lab'].includes(page)?page:'home',id:id||null}}
export function go(page,id){location.hash=page+(id?'/'+encodeURIComponent(id):'')}
export const fmtNum=v=>v==null?'—':Number(v).toLocaleString('en-IN',{maximumFractionDigits:2});
export const fmtMoney=v=>v==null?'—':new Intl.NumberFormat('en-IN',{style:'currency',currency:'INR',maximumFractionDigits:2}).format(Number(v)/100);
export const fmtTime=v=>v?new Date(v).toLocaleString('en-IN',{dateStyle:'medium',timeStyle:'short'}):'—';
export const fmtMs=v=>v==null?'—':Number(v)>=1000?(Number(v)/1000).toFixed(2)+' s':Number(v).toFixed(0)+' ms';
export const pct=v=>v==null?'—':(Number(v)*100).toFixed(1)+'%';
export const short=v=>v?String(v).slice(0,8):'—';
export const words=v=>v?String(v).replaceAll('_',' ').toLowerCase().replace(/\b\w/g,c=>c.toUpperCase()):'—';
export const newKey=()=> 'ui-'+crypto.randomUUID();
export function canExecute(batch,candidate,incident,token,busy=false){return Boolean(token&&!busy&&batch?.fresh&&batch?.snapshot_stable&&batch?.snapshot_hash&&incident?.incident_id===batch?.incident_id&&['OPEN','WAITING','MANUAL_REQUIRED'].includes(incident?.status)&&['ELIGIBLE','SELECTED'].includes(candidate?.status)&&!candidate?.execution_run_id)}
export function exportJson(data,name){const url=URL.createObjectURL(new Blob([JSON.stringify(data,null,2)],{type:'application/json'}));const a=document.createElement('a');a.href=url;a.download=name;a.click();setTimeout(()=>URL.revokeObjectURL(url),1000)}
export const terminal=s=>['COMPLETED','COMPENSATED','MANUAL_REQUIRED','VERIFIED','STALE','DEFERRED'].includes(s);

