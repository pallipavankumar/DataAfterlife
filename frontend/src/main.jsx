import React,{useEffect,useState} from 'react';
import {createRoot} from 'react-dom/client';
import {KeyRound} from 'lucide-react';
import 'bootstrap/dist/css/bootstrap.min.css';
import './styles.css';
import './console.css';
import './insights.css';
import './schema.css';
import {Datasets} from './Datasets.jsx';
import {SqlImpact} from './SqlImpact.jsx';
import {SchemaExplorer} from './Schema.jsx';
import {Explorer} from './Graph.jsx';
import {API,call,routeHash,go} from './api.js';
import {Button,ErrorLine,Modal,useApi} from './ui.jsx';
import {Overview,Sagas,CheckoutModal} from './operations.jsx';
import {Incidents,FaultLab} from './recovery.jsx';
import {Predictions,Audit} from './intelligence.jsx';
import {Research} from './research.jsx';
import {Approvals} from './approvals.jsx';
import {Faculty} from './faculty.jsx';
import {StudentHome,StudentShell} from './Student.jsx';
import {StudentDemo} from './StudentDemo.jsx';
import {RecoveryLab} from './RecoveryLab.jsx';
import {enableServerRecovery} from './recoveryLab.js';
enableServerRecovery();

function Connect({close,onToken}){
 const [value,setValue]=useState(''),[busy,setBusy]=useState(false),[error,setError]=useState(null);
 async function submit(e){e.preventDefault();setError(null);setBusy(true);try{const identity=await call(API+'/admin/session',{token:value.trim()});onToken({...identity,token:value.trim()});close()}catch(e){setError(e)}finally{setBusy(false)}}
 return <Modal title="Sign in to the database lab" onClose={close}><form onSubmit={submit}><p className="muted">Sign-in is needed only for protected live database operations. Use the role token from your local .env file. No sign-in is required for files or the practice demo.</p><ErrorLine error={error}/><label className="field-label" htmlFor="token">Role token</label><input id="token" type="password" className="form-control" autoComplete="off" value={value} onChange={e=>setValue(e.target.value)} required/><div className="modal-actions"><Button type="button" onClick={close}>Cancel</Button><Button kind="primary" type="submit" icon={KeyRound} disabled={busy||!value}>{busy?'Connecting...':'Connect'}</Button></div></form></Modal>
}
function App(){
 const [route,setRoute]=useState(()=>routeHash(location.hash)),[session,setSession]=useState({}),[connect,setConnect]=useState(false),[checkout,setCheckout]=useState(false);
 const [demoDone,setDemoDone]=useState({}),[demoTab,setDemoTab]=useState('walk');
 const health=useApi('/health/ready',{interval:15000,allow503:true});
 const server=useApi('/health/live',{interval:10000});
 useEffect(()=>{const handler=()=>{setRoute(routeHash(location.hash));window.scrollTo({top:0})};window.addEventListener('hashchange',handler);return()=>window.removeEventListener('hashchange',handler)},[]);
 const onConnect=()=>setConnect(true),onCheckout=()=>setCheckout(true);
 const {actor,role,token=''}=session;
 const allowed=page=>!token || (page==='faults'?role==='admin':page==='audit'?role!=='operator':true);
 const props={id:route.id,role,actor,token,onConnect,onCheckout,health,demoDone,setDemoDone,demoTab,setDemoTab};
 const View={overview:Overview,approvals:Approvals,schema:SchemaExplorer,sql:SqlImpact,dependencies:Explorer,sagas:Sagas,incidents:Incidents,faults:FaultLab,predictions:Predictions,research:Research,audit:Audit,faculty:route.id==='live'?Faculty:StudentDemo,home:StudentHome,lab:RecoveryLab}[route.page]||StudentHome;
 return <>
   <StudentShell page={route.page} live health={health} server={server} allowed={allowed} actor={token?actor:null} onConnect={onConnect} onSignOut={()=>{setSession({});setCheckout(false)}}>
     <div hidden={route.page!=='datasets'}><Datasets/></div>
     {route.page!=='datasets'&&(allowed(route.page)?<View key={route.page+'-'+(route.id||'')+'-'+actor} live {...props}/>:<div className="notice warn">This workspace requires a different role. <a href="#approvals">Open approvals</a></div>)}
   </StudentShell>
   {connect&&<Connect close={()=>setConnect(false)} onToken={setSession}/>}
   {checkout&&<CheckoutModal close={()=>setCheckout(false)} onCreated={id=>go('sagas',id)}/>}
 </>
}
createRoot(document.getElementById('root')).render(<App/>);

