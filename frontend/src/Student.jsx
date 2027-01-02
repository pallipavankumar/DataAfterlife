import React,{useEffect,useState} from 'react';
import {Activity,ArrowRight,ArrowUpRight,BookOpen,ChevronDown,ClipboardCheck,Database,FileSpreadsheet,GitBranch,Home,KeyRound,LogOut,Menu,Network,ScanSearch,ShieldCheck,ShoppingCart,TriangleAlert,X,BrainCircuit,FlaskConical,BarChart3} from 'lucide-react';
import {Button,Status} from './ui.jsx';
import './student.css';

const mainNav=[
  ['home','Home',Home],['datasets','My data',FileSpreadsheet],['lab','Recovery lab',ShieldCheck]
];
const liveNav=[['overview','Live database',Database]];
const advanced=[
  ['faculty','Practice demo',BookOpen],
  ['incidents','Recovery incidents',TriangleAlert],['approvals','Approvals',ClipboardCheck],
  ['sagas','Checkouts',ShoppingCart],['dependencies','Live dependencies',Network],
  ['schema','Schema explorer',Database],['sql','SQL impact example',ScanSearch],
  ['faults','Fault lab',FlaskConical],['predictions','Predictions',BrainCircuit],
  ['audit','Audit and policy',ShieldCheck],['research','Experiments',BarChart3]
];
const offlineNav=[['faculty','Practice demo',BookOpen],['sql','SQL impact example',ScanSearch],['schema','Schema explorer',Database]];
const titleFor=page=>[...mainNav,...liveNav,...advanced].find(x=>x[0]===page)?.[1]||'Home';
export function StudentShell({page,live=false,health,server,allowed=()=>true,actor,onConnect,onSignOut,children}){
  const [menu,setMenu]=useState(false),[more,setMore]=useState(()=>advanced.some(a=>a[0]===page));
  const [mobile,setMobile]=useState(()=>window.matchMedia('(max-width:820px)').matches);
  useEffect(()=>{const media=window.matchMedia('(max-width:820px)');const update=()=>{setMobile(media.matches);if(!media.matches)setMenu(false)};media.addEventListener('change',update);return()=>media.removeEventListener('change',update)},[]);
  const protectedView=live&&!['home','datasets','faculty','lab'].includes(page);
  const closeMenu=()=>{setMenu(false);document.getElementById('student-menu-toggle')?.focus()};
  const extra=(live?advanced:offlineNav).filter(a=>allowed(a[0]));
  useEffect(()=>{setMenu(false);if(extra.some(a=>a[0]===page))setMore(true)},[page]);
  useEffect(()=>{if(!menu)return;document.querySelector('#student-nav a[aria-current="page"]')?.focus();const key=e=>{if(e.key==='Escape')closeMenu()};window.addEventListener('keydown',key);return()=>window.removeEventListener('keydown',key)},[menu]);
  const ready=health?.data?.ready;
  const link=([id,label,Icon])=><a key={id} href={'#'+id} className={'nav-link '+(page===id?'active':'')} aria-current={page===id?'page':undefined} onClick={()=>setMenu(false)}><Icon size={19}/><span>{label}</span>{page===id&&<i/>}</a>;
  return <div className="app-shell student-shell">
    <a className="student-skip" href="#student-content" onClick={e=>{e.preventDefault();document.getElementById('student-content')?.focus()}}>Skip to content</a>
    <aside className={'sidebar '+(menu?'mobile-open':'')} aria-label="Workspace navigation" inert={mobile&&!menu}>
      <a className="brand" href="#home"><div className="brand-mark"><GitBranch size={25}/></div><div><strong>Data<span>Afterlife</span></strong><small>DATABASE RECOVERY</small></div></a>
      <nav id="student-nav" aria-label="Main navigation">
        {mainNav.map(link)}
        {live?liveNav.map(link):<a className="nav-link" href="http://127.0.0.1:8000/dashboard/#overview" target="_blank" rel="noreferrer"><Database size={19}/><span>Live database</span><ArrowUpRight size={14}/></a>}
        <div className="student-advanced">
          <button type="button" aria-expanded={more} aria-controls="advanced-nav" onClick={()=>setMore(v=>!v)} className="student-advanced-toggle"><span>Advanced tools</span><ChevronDown size={16} className={more?'turned':''}/></button>
          <div id="advanced-nav" hidden={!more}>{extra.map(link)}</div>
        </div>
      </nav>
      <div className="sidebar-bottom">
        <div className="environment"><span className="env-icon"><Activity size={18}/></span><div><strong>{live?'Local server':'Offline workspace'}</strong><small>{live?(ready?'SQLite + 4 PostgreSQL stores':'Dataset recovery · SQLite'):'Files and local recovery lab'}</small></div></div>
        {live&&<a className="docs-link" href="/docs" target="_blank" rel="noreferrer">API documentation <ArrowUpRight size={15}/></a>}
      </div>
    </aside>
    {menu&&<button className="nav-backdrop" aria-label="Close navigation" onClick={closeMenu}/>}
    <div className="main-shell"><header className="topbar">
      <div className="inline"><button id="student-menu-toggle" className="icon-btn mobile-toggle" aria-label={menu?'Close navigation':'Open navigation'} aria-expanded={menu} onClick={()=>setMenu(v=>!v)}>{menu?<X/>:<Menu/>}</button><span className="topbar-title">{titleFor(page)}</span></div>
      <div className="topbar-actions">
        {live?<><div className="top-health">{protectedView?<Status value={health?.error?'UNAVAILABLE':health?.data?.status||'UNKNOWN'}>{health?.error?'Database check unavailable':health?.data?health.data.ready_count+'/'+health.data.total_stores+' PostgreSQL stores ready':'Checking PostgreSQL'}</Status>:<Status value={server?.error?'UNAVAILABLE':server?.data?.status==='alive'?'READY':'UNKNOWN'}>{server?.error?'Local server unavailable':server?.data?.status==='alive'?'Dataset recovery online':'Connecting to recovery server'}</Status>}</div>
          {(protectedView||actor)&& (actor?<Button icon={LogOut} onClick={onSignOut}>Sign out</Button>:<Button icon={KeyRound} onClick={onConnect}>Sign in (live)</Button>)}</>:<Status value="READY">Offline mode</Status>}
      </div>
    </header><main id="student-content" tabIndex={-1} className={'workspace page-'+page+' student-workspace'}>{children}</main></div>
  </div>
}
export function StudentHome({live,health}){
  const ready=health?.data?.ready;
  return <div className="student-home">
    <section className="student-intro">
      <div className="student-intro-copy"><h1>Understand and recover your data</h1><p>Find data problems, see which records depend on each other, create a controlled incident and recover an isolated database copy.</p><a className="btn da-btn primary" href="#datasets"><FileSpreadsheet size={18}/> Upload your dataset <ArrowRight size={16}/></a></div>
      <div className="student-illustration" aria-label="Dependency example: students are referenced by enrolments, which are referenced by results" role="img">
        <div className="student-illustration-title"><Network size={16}/> Dependency graph</div>
        <div className="student-tree"><div className="student-node root"><Database size={18}/><div><b>Students</b><small>Student ID</small></div></div><div className="student-connector"><i/><span/></div><div className="student-node"><Database size={18}/><div><b>Enrolments</b><small>Student ID</small></div></div><div className="student-connector"><i/><span/></div><div className="student-node"><Database size={18}/><div><b>Results</b><small>Enrolment ID</small></div></div></div>
        <small className="student-illustration-note">Illustration of linked records</small>
      </div>
    </section>
    <div className="student-options">
      <a className="student-option" href="#datasets"><span className="student-option-icon"><FileSpreadsheet size={22}/></span><div><h2>Analyze your own dataset</h2><p>Upload CSV, Excel or JSON. Check quality, map relationships, test a change and recover records from a backup.</p><span className="student-action">Open data workspace <ArrowRight size={16}/></span></div></a>
      <a className="student-option" href="#lab"><span className="student-option-icon blue"><ShieldCheck size={22}/></span><div><h2>Run a real recovery</h2><p>Create a database snapshot, delete or update records, restore them and verify the saved database.</p><span className="student-action">Open recovery lab <ArrowRight size={16}/></span></div></a>
    </div>
    <section className="student-live"><span className="student-option-icon neutral"><Database size={23}/></span><div><h2>Connected database lab</h2><p>{live?(ready?'All four databases are ready. Work with live orders, inventory, payments and recovery approvals.':'Optional: start Docker for cross-system PostgreSQL recovery. Your uploaded-data recovery runs independently using SQLite.'):'For real transactions and recovery approvals, open the running DataAfterlife server. This offline version uses local files and sample scenarios.'}</p></div>
      <a href={live?'#overview':'http://127.0.0.1:8000/dashboard/#overview'} {...(!live?{target:'_blank',rel:'noreferrer'}:{})} className="btn da-btn secondary">{live?'Open live database':'Open live dashboard'} <ArrowUpRight size={16}/></a>
    </section>
    <section className="student-how"><h2>How it works</h2><div className="student-steps">{[['Load','Select your files'],['Inspect','Find issues and links'],['Protect','Save a recovery snapshot'],['Recover','Restore and verify records']].map(([name,desc],i)=><div key={name}><span>{i+1}</span><div><b>{name}</b><small>{desc}</small></div>{i<3&&<ArrowRight size={15}/>}</div>)}</div></section>
  </div>
}

