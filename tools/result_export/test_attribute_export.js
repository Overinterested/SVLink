const assert=require('node:assert/strict');
const {project,token,validSeparator,tsvRow}=require('./attribute-export.js');
const records=[
  {recordKey:'c',resourceId:'g',sourceEccRow:3,recordId:'third',parsedAttributes:{AF:'0.3'}},
  {recordKey:'a',resourceId:'g',sourceEccRow:1,recordId:'first',parsedAttributes:{AF:'0.1'}},
  {recordKey:'b',resourceId:'g',sourceEccRow:2,recordId:'second',parsedAttributes:{AF:'0.3'}},
  {recordKey:'d',resourceId:'g',sourceEccRow:4,recordId:'fourth',parsedAttributes:{AF:null}},
  {recordKey:'e',resourceId:'g',sourceEccRow:5,recordId:'fifth',parsedAttributes:{AF:0}},
];
const columns=[{resourceId:'g',attribute:'AF'},{resourceId:'g',attribute:'ID'},{resourceId:'other',attribute:'AF'}];
assert.deepEqual(project([...records,records[0]],columns,','),['0.1,0.3,0.3,.,0','first,second,third,fourth,fifth','.']);
assert.equal(token('0.1,0.2',','),'0.1\\,0.2');
assert.equal(token('a|b\\c\tq\nr','|'),'a\\|b\\\\c\\tq\\nr');
assert.equal(token(false,','),'false');
assert.ok(validSeparator('|'));assert.ok(!validSeparator('\t'));assert.ok(!validSeparator('\\'));
assert.equal(tsvRow(['normal','a"b','=SUM(1)']),'normal\t"a""b"\t\'=SUM(1)\n');
console.log('Attribute projection, full match order, duplicates, missing, zero, separators and TSV quoting passed');
