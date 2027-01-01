/* Executes the real application HTML/JS and real local API, without a visual browser renderer. */
const {JSDOM, VirtualConsole, requestInterceptor} = require('jsdom');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const [url,runid,output] = process.argv.slice(2);
const errors=[];
const virtualConsole=new VirtualConsole();
virtualConsole.on('jsdomError',error=>errors.push(String(error.cause || error.message)));
virtualConsole.on('warn',(...args)=>{ /* Existing optional visual enhancements may be unavailable in DOM-only mode. */ });
async function waitFor(test,description) {
  const end=Date.now()+20000;
  while (Date.now()<end) { if(test())return; await new Promise(resolve=>setTimeout(resolve,20)); }
  throw new Error(description+' timed out; '+errors.join('; '));
}
(async()=>{
 let dom;
 try {
  dom=await JSDOM.fromURL(url, {resources:{interceptors:[requestInterceptor(request => request.url.startsWith(url) ? undefined : new Response("",{status:200}))]},runScripts:'dangerously',pretendToBeVisual:true,virtualConsole,beforeParse(window){
    window.fetch=(target,options)=>fetch(new URL(target,window.location.href),options);
    window.matchMedia=()=>({matches:false,addEventListener(){},removeEventListener(){},addListener(){},removeListener(){}});
    window.ResizeObserver=class{observe(){} unobserve(){} disconnect(){}};
    window.HTMLElement.prototype.scrollIntoView=function(){};
    window.HTMLCanvasElement.prototype.getContext=function(){return new Proxy({canvas:this,createLinearGradient(){return {addColorStop(){}}},createRadialGradient(){return {addColorStop(){}}},measureText(text){return {width:String(text).length*6}}},{get(target,key){return key in target?target[key]:()=>{}}});};
  }});
  const w=dom.window;
  await waitFor(()=>typeof w.showRun==='function' && w.snFinalHoldout,'application scripts');
  await w.showRun(runid);
  const panel=()=>w.document.querySelector('#finalHoldoutPanel');
  await waitFor(()=>panel()?.querySelector('button'),'freeze panel');
  assert.match(panel().textContent,/IS · Validation · Final Holdout/);
  panel().querySelector('button').click();
  await waitFor(()=>panel()?.textContent.includes('Frozen Final Holdout result.'),'saved holdout rendering');
  assert.equal(panel().querySelectorAll('svg').length,1);
  await w.showRun(runid);
  assert.match(panel().textContent,/Frozen Final Holdout result\./);
  assert.equal(panel().querySelectorAll('button').length,0);
  // New split controls preserve >=10% Validation and reach the request payload.
  w.document.querySelector('#finalHoldoutSplit').value='30';
  w.document.querySelector('#isSplit').value='75';
  const request=w.runRequest();
  assert.equal(request.final_holdout_fraction,.30);
  assert.ok(request.is_fraction<=.60);
  assert.equal(w.document.querySelector('#validationSplitLabel').textContent,'Validation: 10%');
  assert.deepEqual(errors,[]);
  const report={status:'passed',engine:'jsdom DOM integration (no visual rendering)',checks:['real HTML and application scripts execute','three-window panel visible in DOM','explicit freeze invokes real local API/backtest','saved holdout metrics and chart appear','repeat report reuses result','split controls enforce a reserved Validation window'],script_errors:errors};
  fs.writeFileSync(output,JSON.stringify(report,null,2));
  console.log(JSON.stringify(report));
 } finally {dom?.window.close();}
})().catch(error=>{console.error(error);process.exitCode=1;});
