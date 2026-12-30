// Pure hit testing and displayed-snapshot rules. No browser automation or DOM injection.
const fs=require('node:fs'),vm=require('node:vm'),assert=require('node:assert/strict');
const elements={};
const context={Math,Number,app:{plot:{hidden:['hidden'],yscale:'log'},view:'plots',chartXTicks:[0,1],chartYTicks:[.01,1]},
  palette:['#078375'],names:{frame_cap_unconverged:'到上限 · 未收敛'},
  esc:s=>String(s).replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c])),
  fmt:n=>String(n),sci:n=>n===0?'0':n.toExponential(3),
  $:id=>elements[id]??={value:'title',hidden:true,innerHTML:'',style:{},offsetWidth:300,offsetHeight:200},
  window:{innerWidth:1200,innerHeight:800},document:{documentElement:{},activeElement:null},bounds:()=>({xmin:0,xmax:1,ymin:.01,ymax:1})};
vm.createContext(context);vm.runInContext(fs.readFileSync('polar_sim/static/locale.js','utf8'),context);vm.runInContext(fs.readFileSync('polar_sim/static/plotting.js','utf8'),context);
const zero={EbN0_dB:0,FER:0,confidence_sequence:[0,.1],frames:100,errors:0,seed:'9223372036854775807',task_id:'task_1'};
const unknown={EbN0_dB:1,FER:.12,confidence_sequence:[.12,.12],frames:null,errors:null,ci_known:false};
assert.equal(context.pointPlotY(zero),.1);assert.equal(context.pointPlotY(unknown),.12);
assert.equal(context.pointCanPlot(zero),true);assert.equal(context.pointCanPlot({...zero,frames:0}),false);
assert.equal(context.pointCanPlot({...unknown,FER:0}),false);
const curve={id:'visible',label:'<script>label</script>',color:'#078375',points:[zero,unknown,{...zero,frames:0}]};
context.series=()=>[curve,{...curve,id:'hidden'}];
let snap=context.currentPlotSnapshot();assert.equal(snap.curves.length,1);assert.equal(snap.curves[0].points.length,2);
assert.equal(snap.curves[0].points[0].seed,'9223372036854775807');assert.equal(snap.curves[0].points[1].errors,null);
const points=[{x:200,y:100,curve,point:zero},{x:200,y:100,curve:{...curve,label:'overlap'},point:unknown},{x:600,y:100,curve,point:zero}];
assert.equal(context.nearestPlotPoints(points,200,100).length,2);assert.equal(context.nearestPlotPoints(points,200,112).length,0);
context.app.geometry={width:800,height:680,pad:{left:20,top:20},w:760,h:640};context.app.chartPoints=points;
elements['fer-chart']={getBoundingClientRect:()=>({left:0,top:0,width:400,height:340})};
context.hoverPlotPoint(100,50);assert.equal(elements['chart-point-info'].hidden,false);
assert.ok(elements['chart-point-info'].innerHTML.includes('9223372036854775807'));
assert.ok(elements['chart-point-info'].innerHTML.includes('零错误点的置信上界'));
assert.ok(elements['chart-point-info'].innerHTML.includes('未知 / 未知'));
assert.ok(elements['chart-point-info'].innerHTML.includes('&lt;script&gt;'));assert.ok(!elements['chart-point-info'].innerHTML.includes('<script>'));
context.hoverPlotPoint(399,339);assert.equal(elements['chart-point-info'].hidden,true);
context.app.plot.yscale='linear';assert.equal(context.pointCanPlot({...unknown,FER:0}),true);
context.app.plot={hidden:[],yscale:'linear'};
assert.equal(context.chartBounds().ymin,0);assert.equal(context.chartBounds().ymax,1);
context.app.plot={hidden:[],yscale:'log'};
assert.ok(context.chartBounds().ymin>0);assert.equal(context.chartBounds().ymax,1);
context.app.plot={hidden:[],yscale:'log',ymin:.002,ymax:.25};
assert.equal(context.chartBounds().ymin,.002);assert.equal(context.chartBounds().ymax,.25);
context.app.plot={hidden:[],yscale:'linear',ymin:-.05,ymax:1.2};
assert.equal(context.chartBounds().ymin,-.05);assert.equal(context.chartBounds().ymax,1.2);
// Exercise the production zoom entry point, including repeated wheel gestures
// anchored at both plot edges, without changing the remembered allowed domain.
const appSource=fs.readFileSync('polar_sim/static/app.js','utf8');
vm.runInContext(appSource.slice(appSource.indexOf('function zoom('),appSource.indexOf('function openBatch(')),context);
context.syncPlotControls=()=>{};context.persistPlot=()=>{};
context.drawChart=()=>{const g=context.app.geometry,p=context.app.plot;Object.assign(g,{xmin:p.xmin,xmax:p.xmax,lo:g.log?Math.log10(p.ymin):p.ymin,hi:g.log?Math.log10(p.ymax):p.ymax});};
for(const log of [false,true])for(const cursor of [0,.25,.75,1])for(const custom of [false,true]){
  const low=custom?(log?.001:.2):0,high=custom?.7:1,min=log&&low===0?1e-16:low;
  context.app.plot={hidden:[],yscale:log?'log':'linear',...(custom?{ymin:low,ymax:high}:{})};
  context.app.geometry={xmin:0,xmax:1,log,lo:log?Math.log10(custom?low:1e-5):(custom?low:0),hi:log?Math.log10(high):high};
  for(const factor of [...Array(80).fill(1.2),...Array(400).fill(1/1.2),...Array(400).fill(1.2)]){
    context.zoom(factor,.5,cursor);
    assert.ok(context.app.plot.ymin>=min);assert.ok(context.app.plot.ymax<=high);
    assert.ok(context.app.plot.ymin<context.app.plot.ymax);
    assert.equal(context.app.plot.zoomYLimits.ymin,low);assert.equal(context.app.plot.zoomYLimits.ymax,high);
  }
  assert.ok(Math.abs(context.app.plot.ymin-min)<1e-12);
  assert.ok(Math.abs(context.app.plot.ymax-high)<1e-12);
}
// A box selection changes the viewport, while its original allowed domain stays intact.
vm.runInContext(appSource.slice(appSource.indexOf("$('fer-chart').onpointerdown="),appSource.indexOf("$('fer-chart').onpointercancel=")),context);
elements['fer-chart'].setPointerCapture=()=>{};
for(const log of [false,true]){
  context.app.plot={hidden:[],yscale:log?'log':'linear'};
  context.app.geometry={xmin:0,xmax:1,log,lo:log?-5:0,hi:1,pad:{left:20,top:20},w:360,h:280};
  const event={target:elements['fer-chart'],clientX:90,clientY:90,pointerId:1};
  elements['fer-chart'].onpointerdown(event);
  elements['fer-chart'].onpointerup({...event,clientX:270,clientY:230});
  assert.equal(context.app.plot.zoomYLimits.ymin,0);assert.equal(context.app.plot.zoomYLimits.ymax,1);
  for(let i=0;i<30;i++)context.zoom(2);
  assert.equal(context.app.plot.ymin,log?1e-16:0);assert.equal(context.app.plot.ymax,1);
}
console.log('Bounded Y zoom: default/custom domains, log/linear, edge anchors, box selection and repeated wheel gestures passed');
console.log('Point hit testing, coordinate scaling, overlap, escaping and visible-snapshot assertions passed');
