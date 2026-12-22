// Run with Node 22+ and local Chrome. No web server or npm packages required.
import {spawn} from 'node:child_process'
import {mkdtemp,readFile,writeFile,rm,mkdir} from 'node:fs/promises'
import {tmpdir} from 'node:os'
import {setTimeout as pause} from 'node:timers/promises'
import assert from 'node:assert/strict'
import {fileURLToPath} from 'node:url'
process.chdir(fileURLToPath(new URL('.',import.meta.url)))
const read=name=>readFile(name,'utf8')
let css=await read('style.css')
for(const path of css.matchAll(/url\((assets\/[^)]+)\)/g))css=css.replace(path[0],'url(data:font/woff2;base64,'+(await readFile(path[1])).toString('base64')+')')
const scripts=await Promise.all(['art.js','slides.js','show.js'].map(read))
await writeFile('index.html',(await read('template.html')).replace('<!--CSS-->',()=>'<style>'+css+'</style>').replace('<!--JS-->',()=>scripts.map(s=>'<script>'+s+'</script>').join('')))
const profile=await mkdtemp(tmpdir()+'/balagh-defense-')
const child=spawn(process.env.CHROME||'/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',['--headless','--disable-background-networking','--disable-gpu','--no-first-run','--remote-debugging-port=0','--user-data-dir='+profile,'about:blank'],{stdio:'ignore'})
let socket
try{
 let port
 for(let i=0;i<150&&!port;i++){try{port=(await readFile(profile+'/DevToolsActivePort','utf8')).split('\n')[0]}catch{await pause(100)}}
 assert.ok(port)
 const tabs=async()=>await(await fetch('http://127.0.0.1:'+port+'/json/list')).json()
 const tabsInitial=(await tabs()).find(t=>t.type==='page');socket=new WebSocket(tabsInitial.webSocketDebuggerUrl)
 await new Promise(res=>socket.addEventListener('open',res,{once:true}))
 let serial=0
 const pending=new Map(),errors=[]
 socket.onmessage=({data})=>{const m=JSON.parse(data);if(m.id){pending.get(m.id)?.(m);pending.delete(m.id)}else if(m.method==='Runtime.exceptionThrown')errors.push(m.params.exceptionDetails.exception?.description)}
 const call=(method,params={})=>new Promise((resolve,reject)=>{const id=++serial;pending.set(id,m=>m.error?reject(Error(m.error.message)):resolve(m.result));socket.send(JSON.stringify({method,params,id}))})
 await call('Runtime.enable')
 const val=async expression=>{const r=await call('Runtime.evaluate',{expression,returnByValue:true,awaitPromise:true,userGesture:true});if(r.exceptionDetails)throw Error(r.exceptionDetails.exception?.description);return r.result?.value}
 const screen=(width,height)=>call('Emulation.setDeviceMetricsOverride',{width,height,mobile:false,deviceScaleFactor:1})
 const key=async key=>{await call('Input.dispatchKeyEvent',{type:'keyDown',key});await call('Input.dispatchKeyEvent',{type:'keyUp',key})}
 await screen(1600,900)
 await call('Page.navigate',{url:new URL('index.html',import.meta.url).href})
 for(let i=0;i<75&&!(await val('document.readyState==="complete" && document.querySelectorAll("section").length===scenes.length'));i++)await pause(50)
 assert.deepEqual(errors,[])
 await val('document.fonts.ready.then(()=>true)')
 assert.equal(await val('current'),0)
 const total=await val('scenes.length')
 assert.equal(total,35)
 assert.ok(await val('scenes.every(s=>!(/two photos|2 photos|2 attached|صورتين/i.test(s.inside+s.notes))) && [2,13].every(i=>scenes[i].inside.includes("up to 3 photos"))'))
 assert.equal(await val('scenes.filter(s=>s.skin==="opening"||s.skin.startsWith("chapter")).map(s=>s.act).join(",")'),"1,2,3,4,5,6,7")
 assert.ok(await val('scenes.every(s=>s.skin.startsWith("chapter") ? s.inside.includes("?") && (s.inside.match(/build topic/g)||[]).length===3 : true)'))
 assert.ok(await val('scenes[1].skin==="opening" && (scenes[1].inside.match(/build scene/g)||[]).length===3'))
 assert.ok(await val('["Voice notes","Photo analysis","Report analysis","Duplicate detection","RAG","Analytics"].every(label=>scenes[33].inside.includes(label))'))
 assert.equal(await val('chapters.querySelectorAll(".chapterLink").length'),7)
 assert.ok(await val('scenes.every(s=>s.notes && s.source && !s.inside.includes(\"undefined\"))'))
 await key('ArrowRight');assert.equal(await val('current'),1)
 assert.ok(await val('document.getAnimations().length')>0)
 const snap=async name=>{await pause(130);await writeFile('previews/'+name+'.jpg',Buffer.from((await call('Page.captureScreenshot',{format:'jpeg',quality:87})).data,'base64'))}
 await mkdir('previews',{recursive:true})
 await pause(1000);await key('n');await snap('notes');assert.ok(await val('notes.open'));await key('Escape')
 await key('o');await snap('overview');await val('chapters.querySelector("[data-go=\\"5\\"]").click()')
 assert.equal(await val('current'),5)
 await key('End');await key('ArrowLeft');assert.equal(await val('current'),total-2)
 await key('Home');await key('p');await pause(250)
 await key('ArrowRight')
 assert.equal(await val('monitor?.document.querySelector("article h3").textContent.includes(scenes[1].title)'),true)
 await val('monitor.document.querySelectorAll("button")[2].click()')
 assert.ok(await val('started>0'))
 const tab=(await tabs()).find(t=>t.type==='page'&&t.id!==tabsInitial.id)
 const core=socket
 socket=new WebSocket(tab.webSocketDebuggerUrl)
 await new Promise(res=>socket.addEventListener('open',res,{once:true}))
 socket.onmessage=core.onmessage
 await snap('presenter')
 socket.close();socket=core
 await val('monitor.close()')
 await call('Page.bringToFront')
 await val('document.querySelector("[data-key=f]").click()');await pause(360);console.log('Fullscreen',await val('!!document.fullscreenElement'))
 if(await val('!!document.fullscreenElement'))await key('f')
 await pause(200)
 for(const [w,h] of [[1024,768],[390,844],[1920,1080],[1600,900]]){
  await screen(w,h);await pause(80)
  assert.ok(await val('(()=>{resize();const r=deck.getBoundingClientRect();return r.left>=-.1&&r.top>=-.1&&r.right<=innerWidth+.1&&r.bottom<=innerHeight+.1})()'))
 }
 await call('Emulation.setEmulatedMedia',{media:'screen',features:[{name:'prefers-reduced-motion',value:'reduce'}]})
 const data=await val('scenes.map((s,i)=>[s.title,cues[i],s.source,s.notes,seconds[i]])')
 assert.equal(data.reduce((s,r)=>s+r[4],0),1800)
 await writeFile('speaker-notes.md','# Balagh · 30:00 · ملاحظات المناقشة\n\n'+data.map(([t,c,src,n],i)=>'## '+(i+1)+' · '+t+'\n\n**'+c+'**\n\n'+n+'\n\n'+src+'\n').join('\n'))
 await mkdir('previews',{recursive:true})
 await val('window.rehearsalFrames=[]')
 for(let i=0;i<data.length;i++){
  await val('go('+i+');document.fonts.ready.then(()=>true)')
  const issues=await val('(()=>{const s=document.querySelector("section.active"),r=e=>e.getBoundingClientRect();return [...s.querySelectorAll("h1,.content>*,.content svg text,.lead,header,footer span")].filter(e=>r(e).left<2||r(e).right>1599||!e.matches("footer span")&&r(e).bottom>813||e.matches("h1")&&!s.classList.contains("cover")&&r(e).height>79||e.matches(".content>*")&&r(e).top<(s.classList.contains("chapter")?113:222)).map(e=>[e.textContent.slice(0,24),Math.round(r(e).top),Math.round(r(e).bottom)])})()')
  if(issues.length)throw Error(JSON.stringify([i+1,issues]))
  if(i%6===0)await val('window.sheet=document.createElement("canvas");sheet.width=1300;sheet.height=3*368;window.ctx=sheet.getContext("2d");ctx.fillStyle="#96aaa9";ctx.fillRect(0,0,1300,1104);ctx.imageSmoothingQuality="high"')
  const png=(await call('Page.captureScreenshot',{format:'png'})).data
  if(process.argv.includes('--powerpoint')){
   await mkdir('.frames',{recursive:true})
   await writeFile('.frames/'+(i+1)+'.png',Buffer.from(png,'base64'))
   if(i===0)await writeFile('.frames/text.json',JSON.stringify(data))
  }
  await val('window.previewImage=new Image();previewImage.src="data:image/png;base64,'+png+'";previewImage.decode().then(()=>{rehearsalFrames.push(previewImage.src.split(",")[1]);ctx.drawImage(previewImage,'+(5+i%2*648)+','+(4+Math.floor(i%6/2)*368)+',640,360)})')
  if(i%6===5||i===data.length-1){
   await writeFile('previews/'+(Math.floor(i/6)+1)+'.jpg',Buffer.from(await val('sheet.toDataURL("image/jpeg",.95).split(",")[1]'),'base64'))
  }
 }
 console.log('Fonts',await val('[...document.fonts].map(f=>f.status)'))
 await val('go(0)')
 await call('Emulation.setEmulatedMedia',{media:'print'})
 await val('document.fonts.ready.then(()=>true)')
 console.log('Print layout',await val('deck.offsetHeight'),await val('Array.from(deck.children).filter(e=>e.offsetHeight===900).length'))
 const file=await call('Page.printToPDF',{preferCSSPageSize:true,printBackground:true,marginTop:0,marginLeft:0,marginRight:0,marginBottom:0})
 await writeFile('Balagh.pdf',Buffer.from(file.data,'base64'))
 await val((await read('rehearsal.js'))+'\nrehearsal('+JSON.stringify(data)+',rehearsalFrames)')
 await val('Promise.all([...document.images].map(i=>i.decode())).then(()=>document.fonts.ready).then(()=>true)')
 assert.equal(await val('document.querySelectorAll("article").length'),total)
 const problems=await val('Array.from(document.querySelectorAll("main")).filter(p=>p.scrollHeight>p.clientHeight+1 || p.lastElementChild.getBoundingClientRect().bottom > p.getBoundingClientRect().bottom-24).map(p=>p.firstChild.textContent)')
 assert.deepEqual(problems,[])
 const guide=await call('Page.printToPDF',{preferCSSPageSize:true,printBackground:true,marginTop:0,marginLeft:0,marginRight:0,marginBottom:0})
 await writeFile('Speaker-guide-AR.pdf',Buffer.from(guide.data,'base64'))
 assert.deepEqual(errors,[])
 console.log(data.length,'screens · 30:00 · navigation, presenter, viewport and export OK')
}finally{
 socket?.close();child.kill();await pause(500)
 await rm(profile,{recursive:true,force:true,maxRetries:4})
}
