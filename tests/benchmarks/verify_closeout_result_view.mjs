/** Structural SSR of the existing generic ResultView/TRDataTable, no UI edits. */
import {build} from '../../web/app/node_modules/esbuild/lib/main.js';
import {mkdtemp,writeFile,rm} from 'node:fs/promises';
import {tmpdir} from 'node:os';
import {join} from 'node:path';
import {fileURLToPath} from 'node:url';
import {execFileSync} from 'node:child_process';
const temp=await mkdtemp(join(tmpdir(),'tr-closeout-ssr-'));
try {
 const result=await build({stdin:{resolveDir:fileURLToPath(new URL('../../web/app/',import.meta.url)),loader:'tsx',contents:`
 import React from 'react'; import {renderToStaticMarkup} from 'react-dom/server';
 import fs from 'node:fs'; import assert from 'node:assert/strict';
 import {ResultView} from './src/components/result-view.tsx';
 const input=JSON.parse(fs.readFileSync(process.argv[2],'utf8'));
 assert.equal(input.categories.length,8);assert.equal(input.current_rows.length,290);
 assert.equal(input.formal_predictive_acceptance,false);
 const classes=renderToStaticMarkup(<ResultView value={input.categories}/>);
 const candidates=renderToStaticMarkup(<ResultView value={input.current_rows}/>);
 for(const category of input.categories)assert(classes.includes(category.category));
 assert(classes.includes('ant-table'));assert(candidates.includes('ant-pagination'));
 assert(!classes.includes('full_snapshot_csv'));assert(!candidates.includes('full_snapshot_csv'));
 console.log(JSON.stringify({status:'passed',component:'existing-ResultView-TRDataTable',categories:8,candidates:290,paginated:true,structural_ssr:true,browser_interaction:false}));
 `},bundle:true,platform:'node',format:'cjs',write:false,loader:{'.css':'empty'},logLevel:'silent'});
 const output=join(temp,'render.cjs');await writeFile(output,result.outputFiles[0].contents);
 const stdout=execFileSync(process.execPath,[output,process.argv[2]],{stdio:'pipe'});
 process.stdout.write(stdout);
} finally {await rm(temp,{recursive:true,force:true});}
