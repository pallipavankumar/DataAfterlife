import React from 'react';
import {ArrowRight,BookOpen,Database} from 'lucide-react';
import {PageHeading} from './ui.jsx';
import {Rehearsal} from './faculty.jsx';
export function StudentDemo({live=false}){
  return <>
    <PageHeading title="Recovery demo" description="Walk through a realistic order failure using a safe, repeatable example." actions={live?<a className="btn da-btn secondary" href="#faculty/live"><BookOpen size={16}/> Faculty walkthrough <ArrowRight size={15}/></a>:null}/>
    <div className="student-demo-note"><div><strong>Practice with sample data</strong><p>Choose a failure, inspect the nodes and edges, compare plans, then replay the outcome. No real orders, payments or databases are changed.</p></div></div>
    <Rehearsal/>
    <div className="student-demo-footer"><a href="#datasets" className="btn da-btn primary">Analyze my data <ArrowRight size={16}/></a>{live&&<a className="btn da-btn secondary" href="#overview"><Database size={16}/> Open live database</a>}</div>
  </>
}

