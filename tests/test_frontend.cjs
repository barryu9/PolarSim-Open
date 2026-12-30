'use strict';
// Run with Node from the repository root. These tests use the browser rules
// directly, without a network, package install or a running simulator.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const ui = vm.createContext({document:{documentElement:{}},fmt:String,esc:String});
for (const asset of ['locale','design','monitor'])
    vm.runInContext(fs.readFileSync('polar_sim/static/'+asset+'.js','utf8'),ui);
const check = overrides => ui.designLimits({
    family:'polar',n:64,payload:16,method:'pw',beta:1.19,crc:false,poly:'0x107',
    taps:'1,0,1',width:8,d:6,polynomial:'',expressions:'',...overrides
});
const errors = fields => Object.keys(check(fields).errors);
assert.deepEqual(errors({}),[]);
for (const n of [0,1,3,31,100,32768,NaN,Infinity]) assert(errors({n}).includes('N'));
for (let exp=1;exp<=14;exp++) {
    const n=2**exp;
    assert.deepEqual(errors({n,payload:1}),[]);
    assert.equal(errors({method:'5g',n,payload:1}).includes('N'),n<32||n>1024);
}
for (const [method,key,lo,hi] of [['pw','beta',1,4],['rm_pw','beta',1,4],
    ['ga','snr',-20,40],['rm_ga','snr',-20,40],['bec','erasure',0,1]]) {
    for (const value of [lo-1,hi+1,NaN,Infinity]) assert(errors({method,[key]:value}).includes(
        key==='snr'?'design_snr_db':key==='erasure'?'erasure_probability':key));
    for (const v of [lo,hi]) assert.equal(errors({method,[key]:v}).length,method==='bec'?1:0);
}
assert.deepEqual(errors({method:'bec',erasure:1e-12,beta:NaN}),[]);
assert.deepEqual(errors({crc:true,payload:56}),[]);
assert.deepEqual(errors({crc:true,payload:57}),['payload']);
assert.equal(check({crc:true}).k,24);
for(const poly of ['0x107','263','X^8 + x^2 + x + 1','x^8+x^2+x^2+1'])
    assert(ui.crcPolynomialOK(8,poly),poly);
for(const poly of ['0x7','0x106','0x207','x^33 + 1','0x1 07','x^8+x+','x^8','1+1',''])
    assert(!ui.crcPolynomialOK(8,poly),poly);
assert(ui.crcPolynomialOK(32,'0x104c11db7'));
assert(ui.crcPolynomialOK(32,'x^32+1'));
assert(!ui.crcPolynomialOK(32,'0x304c11db7'));
assert(!ui.crcPolynomialOK(33,'0x200000001'));
for(const taps of ['','1,,1','0,1','1,2','1,','1 1 0 1']) assert.equal(ui.binaryTaps(taps,3),null);
assert.deepEqual([...ui.binaryTaps(' 1, 0 1 ',3)],[1,0,1]);
assert.deepEqual(errors({family:'pac',taps:'0,1'}),['pac_generator']);
assert.deepEqual(errors({family:'polar',taps:'0,1',d:1,expressions:'bad'}),[]);
assert.deepEqual(errors({profile:[1,2,3],payload:3}),[]);
for(const profile of [[1,1,2],[1,2,64],[-1,2,3],[0,1,1.1],[1,2]])
    assert.deepEqual(errors({profile,payload:3}),['profile']);
assert.equal(ui.constraintError('u[0] = 0\nu[4] = u[3] ^ u[0]',8,[3]),'');
for(const text of ['u[1] = u[4]','u[1] = u[1]','u[8] = 0','u[3] = 0','u[1] = 1','u[2] = 0\nu[2] = 0'])
    assert(ui.constraintError(text,8,[3]));
// Expected parent dimensions are from polar_sim.ebch.parameters.
for(const [n,d,dim] of [[2,2,1],[16,6,7],[16,8,5],[32,4,26],[128,10,99],
    [1024,28,893],[16384,8,16341],[16384,16384,1]]) {
    assert.equal(ui.parentDimension(n,d),dim);
    assert.deepEqual(errors({family:'ebch',n,d,payload:dim}),[]);
    assert.deepEqual(errors({family:'ebch',n,d,payload:dim+1}),['payload']);
}
assert.deepEqual(errors({family:'ebch',d:3}),['ebch_distance']);
assert.deepEqual(errors({family:'ebch',n:16,d:6,polynomial:'0x18',payload:6}),['ebch_polynomial']);
const code={N:16,code_hash:'before',metadata:{construction:{
    method:'bec',template:'ebch_polar_subcode',parent_dimension:7,erasure_probability:.5,
    distance_certificate:{valid_for_code_hash:'before',distance_lower_bound:6}}}};
assert(ui.constructionInfo(code).caption.includes('d ≥ 6'));
assert.equal(ui.constructionInfo({...code,code_hash:'after'}).method,'');
assert(!ui.constructionInfo({...code,code_hash:'after'}).caption.includes('d ≥'));
assert(!ui.constructionInfo({metadata:{construction:{method:'constructor'}}}).method);
const sample={N:8,profile:[1,3,5,7],support:{4:[1,3]}};
assert.equal(ui.bitDescription(sample,4),'u[4] = u[1] ⊕ u[3]');
assert.match(ui.bitDescription(sample,2),/零冻结/);
assert.match(ui.bitDescription(sample,3),/信息位 2/);
assert.equal(ui.tr('码生成器'),'码生成器');
vm.runInContext("uiLocale='en'",ui);
assert.equal(ui.tr('码生成器'),'Generator');
assert.equal(ui.tr('Example user value'),'Example user value');
assert(ui.serverText('所填多项式不是以 x 为本原元的 GF(2^m) 本原多项式').includes('primitive'));
assert(ui.scheduleDescription({status:'running',schedule_progress:{inflight_frames:101}}).includes('101'));
assert.equal(ui.scheduleDescription({status:'completed',config:{adaptive:false},points:[{}]}),'Fixed budget reached');
assert.equal(ui.scheduleDescription({status:'completed',config:{adaptive:true},points:[{precision_met:true}]}),'Converged');
assert.equal(ui.scheduleDescription({status:'completed',config:{adaptive:true},points:[{precision_met:false}]}),'Limit reached');
console.log('Bilingual interface, generator validation, provenance and status tests passed.');
