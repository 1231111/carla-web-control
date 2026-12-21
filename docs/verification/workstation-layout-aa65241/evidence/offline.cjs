const {chromium}=require('C:/Users/abc/AppData/Local/npm-cache/_npx/e41f203b7505f1fb/node_modules/playwright'),assert=require('node:assert/strict'),fs=require('node:fs');
;(async()=>{
const b=await chromium.launch({executablePath:'C:/Users/abc/AppData/Local/ms-playwright/chromium_headless_shell-1217/chrome-headless-shell-win64/chrome-headless-shell.exe'});
try{const p=await b.newPage({viewport:{width:1280,height:800},reducedMotion:'reduce'});
await p.route('**/engine-api/**',r=>r.abort());
if(p.routeWebSocket)await p.routeWebSocket('**/engine-ws',w=>w.close());
await p.goto('http://127.0.0.1:5173/',{waitUntil:'domcontentloaded'});
await p.locator('.waiting').waitFor();
await p.locator('.console > .error').waitFor();
let out=[];
for(let [w,h] of [[1280,800],[390,844]]){
 await p.setViewportSize({width:w,height:h});
 await p.evaluate(()=>new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(r))));
 const o=await p.evaluate(()=>{
  const r=s=>document.querySelector(s).getBoundingClientRect(),st=e=>getComputedStyle(document.querySelector(e));
  return {width:innerWidth,errorHeight:r('.console > .error').height,viewportHeight:r('.viewport').height,
   errorAbove:r('.console > .error').bottom<=r('.viewport').top+1,
   retryAbove:r('.waiting button').bottom<=r('.deck').top+1,
   retryInside:r('.waiting button').left>=r('.viewport').left&&r('.waiting button').right<=r('.viewport').right,
   gridRow:st('.console-grid').gridRowStart}
 });
 console.log(o);await p.screenshot({path:__dirname+'/offline-'+w+'.png'});
 assert.ok(o.errorHeight<120);assert.ok(o.viewportHeight>=400);assert.ok(o.errorAbove);assert.ok(o.retryAbove);assert.ok(o.retryInside);assert.equal(o.gridRow,'2');
 out.push(o);await p.screenshot({path:__dirname+'/offline-'+w+'.png'});
}
fs.writeFileSync(__dirname+'/offline-results.json',JSON.stringify(out,null,2));console.log('offline layout PASS',out)
}finally{await b.close()}
})().catch(e=>{console.error(e);process.exitCode=1})

