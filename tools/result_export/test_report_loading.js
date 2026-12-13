const assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');
const vm=require('node:vm');

async function test(){
  const requests=[];
  const context=vm.createContext({document:{createElement:()=>({remove(){this.removed=true;}}),head:{append(el){requests.push(el);}}}});
  const source=fs.readFileSync(path.join(__dirname,'report.js'),'utf8').split('\n').find(line=>line.startsWith('function loadScript('));
  vm.runInContext('const scripts=new Map();'+source,context);
  const first=vm.runInContext('loadScript("missing.js")',context);
  const concurrent=vm.runInContext('loadScript("missing.js")',context);
  assert.equal(first,concurrent);
  assert.equal(requests.length,1);
  const failure=assert.rejects(first,/Could not load local asset: missing.js/);
  requests[0].onerror();
  await failure;
  assert.equal(requests[0].removed,true);
  const retry=vm.runInContext('loadScript("missing.js")',context);
  assert.equal(requests.length,2);
  requests[1].onload();
  await retry;
  assert.equal(vm.runInContext('loadScript("missing.js")',context),retry);
  assert.equal(requests.length,2);
  console.log('Concurrent asset cache, missing-file errors and retry checks passed');
}
test().catch(error=>{console.error(error);process.exitCode=1;});
