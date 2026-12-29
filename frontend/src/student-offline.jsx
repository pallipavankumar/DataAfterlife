import React,{useEffect,useState} from 'react';
import {createRoot} from 'react-dom/client';
import 'bootstrap/dist/css/bootstrap.min.css';
import './styles.css';
import './console.css';
import './insights.css';
import './schema.css';
import {Datasets} from './Datasets.jsx';
import {StudentShell,StudentHome} from './Student.jsx';
import {StudentDemo} from './StudentDemo.jsx';
import {SqlImpact} from './SqlImpact.jsx';
import {SchemaExplorer} from './Schema.jsx';
import {routeHash} from './api.js';
import {RecoveryLab} from './RecoveryLab.jsx';
const pages=['home','datasets','faculty','sql','schema','lab'];
const getPage=()=>{const route=routeHash(location.hash);return pages.includes(route.page)?route:{page:'home',id:null}};
function Offline(){
 const [route,setRoute]=useState(getPage);const {page,id}=route;
 useEffect(()=>{const handler=()=>{setRoute(getPage());window.scrollTo({top:0})};window.addEventListener('hashchange',handler);return()=>window.removeEventListener('hashchange',handler)},[]);
 return <StudentShell page={page}>
   <div hidden={page!=='datasets'}><Datasets/></div>
   {page==='home'&&<StudentHome/>}
   {page==='faculty'&&<StudentDemo/>}
   {page==='lab'&&<RecoveryLab key={id||'list'} id={id}/>}
   {page==='sql'&&<SqlImpact offline/>}
   {page==='schema'&&<SchemaExplorer offline/>}
 </StudentShell>
}
createRoot(document.getElementById('root')).render(<Offline/>);

