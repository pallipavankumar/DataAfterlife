// Rebuild a single, network-free rehearsal for machines without a running API.
import {build} from 'vite';
import {writeFile, mkdir} from 'node:fs/promises';
const student=process.argv.includes('--student');
const working=process.argv.includes('--recovery-workspace');
const datasets=process.argv.includes('--datasets');
const approvals=process.argv.includes('--approvals');
const sql=process.argv.includes('--sql');
const schema=process.argv.includes('--schema');
const output=(await build({configFile:false,esbuild:{jsx:'automatic'},build:{
  write:false,cssCodeSplit:false,rollupOptions:{input:student||working?'src/student-offline.jsx':datasets?'src/datasets-offline.jsx':approvals?'src/approvals-offline.jsx':sql?'src/sql-offline.jsx':schema?'src/schema-offline.jsx':'src/offline.jsx',output:{format:'iife',inlineDynamicImports:true}}
}})).output;
const js=output.find(f=>f.type==='chunk').code.replaceAll(/<\/script/gi,'<\\/script');
const css=output.find(f=>f.fileName.endsWith('.css')).source;
const html=`<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; img-src data:">
<title>DataAfterlife | ${student||working?'Student workspace':datasets?'Analyze data':approvals?'Recovery approvals':sql?'SQL impact analyzer':schema?'Schema explorer':'Checkout recovery'}</title><style>${css}</style></head>
<body><div id="root"></div><script>${js}</script></body></html>`;
await mkdir('../artifacts',{recursive:true});
await writeFile(working?'../artifacts/DataAfterlife_Recovery_Workspace.html':student?'../artifacts/DataAfterlife_Student.html':datasets?'../artifacts/DataAfterlife_Analyze_Data.html':approvals?'../artifacts/DataAfterlife_Approvals.html':sql?'../artifacts/DataAfterlife_SQL_Impact.html':schema?'../artifacts/DataAfterlife_Schema_Explorer.html':'../artifacts/DataAfterlife_Rehearsal.html',html);
