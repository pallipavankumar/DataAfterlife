import test from 'node:test';
import assert from 'node:assert/strict';
import {guidedChange,asCsv} from '../src/guided.js';
import {parseData,profile,suggestLinks,catalogFor,compareBackup,recoveredRows} from '../src/datasets.js';
import {analyzeChange} from '../src/sqlImpact.js';
import {routeHash} from '../src/api.js';
const tables=parseData('lib.json',JSON.stringify({books:[{book_id:'001',title:"O'Reilly",price:25.5},{book_id:'002',title:'Intro',price:30}],loans:[{loan_id:'l1',book_id:'001'}],returns:[{return_id:'r1',loan_id:'l1'}]}));
const profiles=new Map(tables.map(t=>[t.name,profile(t)]));
const links=suggestLinks(tables,profiles);
const keys=new Map(tables.map(t=>[t.name,profiles.get(t.name).suggestion]));
const catalog=catalogFor(tables,profiles,links,keys);
const rows=Object.fromEntries(tables.map(t=>[t.name,t.rows]));
const table=catalog.tables.find(t=>t.name==='books');
test('default student home and existing deep links',()=>{
  assert.equal(routeHash('').page,'home');
  assert.deepEqual(routeHash('#faculty/live'),{page:'faculty',id:'live'});
  assert.deepEqual(routeHash('#incidents/i1'),{page:'incidents',id:'i1'});
});
test('guided deletion preserves leading zero keys and traces multihop impact',()=>{
 const sql=guidedChange(table,{operation:'DELETE',field:'book_id',condition:'equals',value:'001'});
 assert.equal(sql,'DELETE FROM "books" WHERE "book_id" = \'001\';');
 const result=analyzeChange(sql,catalog,rows);
 assert.deepEqual(result.counts.map(c=>c.count),[1,1,1]);
 assert.equal(result.blockers.length,1);
 assert.equal(rows.books.length,2);
});
test('guided update escapes text, validates numeric literals and simulates without writes',()=>{
 const options={operation:'UPDATE',field:'title',condition:'equals',value:"O'Reilly",updateField:'price',newValue:'29.75',blank:false};
 const sql=guidedChange(table,options);
 assert.equal(sql,'UPDATE "books" SET "price" = 29.75 WHERE "title" = \'O\'\'Reilly\';');
 const result=analyzeChange(sql,catalog,rows);
 assert.equal(result.changes.length,1);
 assert.equal(result.changes[0].after.price,29.75);
 assert.equal(rows.books[0].price,25.5);
 assert.throws(()=>guidedChange(table,{...options,newValue:'99; DROP TABLE books'}),/valid number/);
 assert.throws(()=>guidedChange(table,{...options,value:''}),/matching value/);
 assert.throws(()=>guidedChange(table,{...options,field:'unknown'}),/matching column/);
 const blank=guidedChange(table,{...options,condition:'blank',blank:true});
 assert.equal(blank,'UPDATE "books" SET "price" = NULL WHERE "title" IS NULL;');
});
test('formula-safe CSV represents recovered scalar records and quotes fields',()=>{
 const current=parseData('data.csv','id,comment\n001,hello\n003,new')[0];
 const backup=parseData('data.csv','id,comment\n001,hello\n002,"=SUM(1,2)"')[0];
 const diff=compareBackup(current,backup,'id');
 const output=asCsv(current.names,recoveredRows(current,diff,'id'));
 assert.equal(output,'\uFEFF"id","comment"\r\n"001","hello"\r\n"003","new"\r\n"002","\'=SUM(1,2)"\r\n');
 assert.equal(asCsv(['a','b'],[{a:'line\nbreak',b:-2}]),'\uFEFF"a","b"\r\n"line\nbreak","-2"\r\n');
 assert.throws(()=>asCsv(['a'],[{a:{x:1}}]),/Nested/);
});
