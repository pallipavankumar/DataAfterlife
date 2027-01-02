import {readFileSync} from 'node:fs';
import {readFiles,profile,suggestLinks,catalogFor} from '../src/datasets.js';
import {planLab,campusPlan} from '../src/recoveryLab.js';
const file=name=>new File([readFileSync(new URL('../../datasets/file-examples/'+name,import.meta.url))],name);
const plans=[campusPlan()];
for(const [name,sql] of [['Students.csv',"DELETE FROM Students WHERE student_id='101'"],['Library.json',"DELETE FROM books WHERE book_id='B001'"]]){
  const tables=await readFiles([file(name)]);
  const profiles=new Map(tables.map(t=>[t.name,profile(t)]));
  const catalog=catalogFor(tables,profiles,suggestLinks(tables,profiles),new Map(tables.map(t=>[t.name,profiles.get(t.name).suggestion])));
  plans.push(planLab(catalog,Object.fromEntries(tables.map(t=>[t.name,t.rows])),sql,name));
}
console.log(JSON.stringify(plans));
