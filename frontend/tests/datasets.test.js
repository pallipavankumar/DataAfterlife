import test from 'node:test';
import assert from 'node:assert/strict';
import {parseData,profile,relation,suggestLinks,catalogFor,compareBackup,recoveredRows,readFiles,fromMatrix} from '../src/datasets.js';
import {analyzeChange} from '../src/sqlImpact.js';
import {routeHash} from '../src/api.js';
import {excelDate,workbookArchive} from '../src/workbook.js';
const csv=s=>parseData('data.csv',s)[0];
const students=csv('student_id,name,marks\n001,Alice,80.5\n002,Bob,\n003,Carol,79.5');
const school=parseData('classes.json',JSON.stringify({
  students:students.rows,
  registrations:[{registration_id:'r1',student_id:'001'},{registration_id:'r2',student_id:'001'},{registration_id:'r3',student_id:'003'}],
  grades:[{grade_id:'g1',registration_id:'r2'}]
}));
const profiles=new Map(school.map(t=>[t.name,profile(t)]));
const links=suggestLinks(school,profiles);
const keys=new Map(school.map(t=>[t.name,profiles.get(t.name).suggestion]));
const catalog=catalogFor(school,profiles,links,keys);
const rows=Object.fromEntries(school.map(t=>[t.name,t.rows]));
test('routing, CSV quoting, Unicode, blank values, delimiters and numeric summaries',()=>{
  assert.equal(routeHash('#datasets').page,'datasets');
  const t=csv('\uFEFFstation;temp;notes\r\n001;19.8;"rain;\nwind"\r\n002;20.2;"city ""A"""\r\n003;;😀');
  assert.deepEqual(t.rows[0],{station:'001',temp:'19.8',notes:'rain;\nwind'});
  assert.equal(t.rows[1].notes,'city "A"');
  assert.equal(t.rows[2].notes,'😀');
  const p=profile(t);
  assert.equal(p.blanks,1);
  assert.equal(p.columns[0].type,'Identifier');
  assert.deepEqual(p.columns[1].stats,{mean:20,median:20,min:19.8,max:20.2,extremes:null});
  assert.equal(parseData('wind.tsv','sensor\tspeed\nA\t7')[0].rows[0].speed,'7');
  assert.equal(csv('reading\n0\n0\n1').rows.length,3);
  assert.equal(csv('a|b\nab|cd').rows[0].b,'cd');
});
test('JSON lines, nested metadata, nulls, zero, booleans and exact duplicates',()=>{
  const [t]=parseData('logs.jsonl','{"ok":false,"count":0,"meta":{"x":2}}\n{"ok":true}\n{"ok":true}');
  const p=profile(t);
  assert.equal(p.columns[0].type,'Boolean');
  assert.equal(p.columns[2].type,'Nested');
  assert.equal(p.blanks,4);
  assert.deepEqual(p.duplicates,[2]);
  assert.equal(p.columns[1].stats.mean,0);
  assert.equal(parseData('x.json','{"items":[{"a":1}]}')[0].name,'items');
});
test('reject malformed input and avoid guessing missing cells',async()=>{
  for(const v of ['a,b\n1','a,b\n1,2,3','a,a\n1,2','a,b\n"unclosed,3','a,\n1,2','empty',''])assert.throws(()=>csv(v));
  assert.throws(()=>parseData('id.json','[{"id":9007199254740993}]'),/Quote/);
  assert.throws(()=>parseData('empty.json','[]'));
  assert.throws(()=>parseData('x.json','[{"x":1},3]'));
  await assert.rejects(readFiles([{size:12000001}]),/12 MB/);
  await assert.rejects(readFiles([new File(['a\n1'],'a.csv'),new File(['a\n2'],'a.csv')]),/Duplicate table/);
});
test('two linked domains and unmatched references use explicit row evidence',()=>{
  assert.equal(links.length,2);
  const patients=parseData('hospital.json','{"patients":[{"id":"p1"}],"visits":[{"patient_id":"p1"},{"patient_id":"orphan"},{"patient_id":null}]}');
  const edge=relation(patients,'visits','patient_id','patients','id');
  assert.deepEqual([edge.linked,edge.orphans,edge.sample],[1,1,[2]]);
  assert.throws(()=>relation(school,'students','student_id','registrations','student_id'),/unique/);
});
test('file simulations trace confirmed dependencies only and never invoke payment rules',()=>{
  const orig=structuredClone(rows);
  const r=analyzeChange("DELETE FROM students WHERE student_id='001'",catalog,rows);
  assert.deepEqual(r.counts.map(c=>c.count),[1,2,1]);
  assert.equal(r.related,3);
  assert.equal(r.context,null);
  assert.equal(r.blockers.length,1);
  assert.equal(analyzeChange('UPDATE students SET marks=81.5 WHERE marks > 80.1',catalog,rows).changes[0].after.marks,81.5);
  assert.equal(analyzeChange('DELETE FROM students WHERE marks IS NULL',catalog,rows).changes.length,1);
  assert.throws(()=>analyzeChange('DELETE FROM students WHERE student_id=1',catalog,rows),/quoted/);
  assert.equal(analyzeChange("UPDATE students SET student_id='001' WHERE student_id='002'",catalog,rows).blockers.length,1);
  assert.deepEqual(rows,orig);
});
test('handles special table and column names without relying on object prototypes',()=>{
  const [t]=parseData('__proto__.csv','__proto__,constructor,a b\nX,test,3');
  const c=catalogFor([t],new Map([[t.name,profile(t)]]),[],new Map());
  const r=analyzeChange('DELETE FROM "__proto__" WHERE "__proto__" = \'X\'',c,Object.fromEntries([[t.name,t.rows]]));
  assert.equal(r.changes.length,1);
  assert.equal(r.changes[0].before.constructor,'test');
});
test('compare versions by ID regardless of row order, preserve additions and edits by default',()=>{
  const backup=csv('marks,name,student_id\n99,Bob,002\n50,Dee,004\n80.5,Alice,001');
  const diff=compareBackup(students,backup,'student_id');
  assert.deepEqual([diff.changed.length,diff.lost.length,diff.added.length],[1,1,1]);
  assert.deepEqual(diff.changed[0].fields,['marks']);
  assert.equal(recoveredRows(students,diff,'student_id')[1].marks,'');
  assert.equal(recoveredRows(students,diff,'student_id',true)[1].marks,'99');
  assert.deepEqual(recoveredRows(students,diff,'student_id').map(r=>r.student_id),['001','002','003','004']);
  assert.throws(()=>compareBackup(students,csv('marks,name,student_id\n99,Bob,002\n50,Dee,002'),'student_id'),/unique/);
  assert.throws(()=>compareBackup(students,csv('student_id\n001'),'student_id'),/same column/);
});
test('Excel date conversions, sparse rows, bad archives',()=>{
  assert.equal(excelDate(1,false),'1900-01-01');
  assert.equal(excelDate(0,true),'1904-01-01');
  assert.equal(excelDate(45292.5,false),'2024-01-01T12:00:00.000');
  assert.throws(()=>workbookArchive(new ArrayBuffer(8)));
  assert.equal(fromMatrix('Sales',[['id','region','cost'],[1,,123]],'Excel').rows[0].region,null);
});

import {readFileSync} from 'node:fs';
const fixture=name=>new File([readFileSync(new URL('../../datasets/file-examples/'+name,import.meta.url))],name);
test('real CSV snapshots and multi-table library JSON use the browser file interface',async()=>{
  const [current,old,...library]=await readFiles(['Students.csv','Students_backup.csv','Library.json'].map(fixture));
  const diff=compareBackup(current,old,'student_id');
  assert.deepEqual([diff.lost[0].student_id,diff.added[0].student_id,diff.changed[0].id],['104','103','102']);
  assert.equal(recoveredRows(current,diff,'student_id').length,4);
  const profiles=new Map(library.map(t=>[t.name,profile(t)]));
  const links=suggestLinks(library,profiles);
  assert.deepEqual(links.map(l=>[l.source,l.target,l.linked]),[['loans','books',2],['returns','loans',1]]);
});
test('real Excel ZIP reader expands workbook sheets and styles',async()=>{
  const read=workbookArchive(await fixture('Weather.xlsx').arrayBuffer());
  assert.match(await read('xl/workbook.xml'),/Stations.*Readings/s);
  assert.match(await read('xl/styles.xml'),/formatCode="0000"/);
  assert.match(await read('xl/worksheets/sheet1.xml'),/commissioned/);
  assert.match(await read('xl/worksheets/sheet2.xml'),/0007/);
});
test('outliers retain the original record index, skipping blanks and codes',()=>{
  const table=csv('Student Id,value\n101,1\n102,\n103,2\n104,3\n105,4\n106,5\n107,6\n108,7\n109,100');
  const p=profile(table);
  assert.equal(p.suggestion,'Student Id');
  assert.equal(p.columns[0].type,'Identifier');
  assert.equal(p.columns[1].stats.extremes,1);
  assert.deepEqual(p.columns[1].unusual,[8]);
});
