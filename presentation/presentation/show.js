const deck=document.querySelector('main'), chapters=document.querySelector('#chapters'), notes=document.querySelector('#notes')
let current=-1, monitor, started=0
const two=n=>String(n).padStart(2,'0'), time=n=>two(Math.floor(n/60))+':'+two(n%60)
const cues=seconds.map((d,i)=>{const v=seconds.slice(0,i).reduce((a,b)=>a+b,0);return time(v)+' – '+time(v+d)})
const close='<button data-key="Escape">Close ×</button>'
function header(s){
 const mark=div('mark',svg(46,46,L('M4 4H42V33H21L6 44V4Z','none',0,'var(--accent)')+L('M14 19l6 6 12-13','var(--bg)',4))+'Balagh')
 return '<header>'+mark+(s.skin==='cover'?'':s.skin.startsWith('chapter')?tag('Part '+two(s.act)+' / 07'):div('tag','<b>'+two(s.act)+'</b>'+chaptersList[s.act-1]))+'</header>'
}
deck.innerHTML=scenes.map((s,i)=>'<section class="'+s.skin+'" aria-label="'+two(i+1)+' '+s.title+'" style="--progress:'+100*(i+1)/scenes.length+'%">'+header(s)+(s.skin==='cover'?s.inside:s.skin.startsWith('chapter')?div('content',s.inside):'<h1>'+s.title+'</h1>'+div('content',s.inside))+'<footer><span>'+s.caption+'</span><span>'+two(i+1)+'　/　'+scenes.length+'</span></footer></section>').join('')
chapters.innerHTML=close+scenes.map((s,i)=>'<button class="'+(s.skin.startsWith('chapter')||s.skin==='opening'?'chapterLink':'')+'" data-go="'+i+'">'+two(i+1)+'　'+cues[i].slice(0,5)+'　'+s.title+'</button>').join('')
function resize(){deck.style.setProperty('--ratio',Math.min(innerWidth/1600,innerHeight/900))}
function sync(){
 const s=scenes[current]
 const content=tag(two(current+1)+'   /   '+cues[current])+'<h3>'+s.title+'</h3><p lang="ar">'+s.notes+'</p><small>'+s.source+'</small>'
 notes.innerHTML=close+content
 if(monitor&&!monitor.closed){
   const d=monitor.document
   d.querySelector('article').innerHTML=content+'<hr>'+tag('Next')+'<h3>'+(scenes[current+1]?.title||'Telegram and website walkthrough')+'</h3>'
   monitor.scrollTo(0,0)
 }
}
function go(n){
 const i=Math.max(0,Math.min(n,scenes.length-1))
 if(i===current)return
 deck.children[current]?.classList.remove('active')
 current=i
 deck.children[i].classList.add('active')
 if(location.hash!=='#'+(i+1))location.replace('#'+(i+1))
 sync()
}
function presenter(){
 if(monitor&&!monitor.closed)return monitor.focus()
 monitor=window.open('','_blank','popup,width=910,height=810')
 if(!monitor){alert('Allow a presenter pop-up or read speaker-notes.md on a second device.');return}
 const d=monitor.document
 d.title='Balagh • Presenter'
 d.head.innerHTML+='<style>'+document.querySelector('style').textContent+'</style><style>body{background:#f6f5ef;color:#111935;overflow:auto;padding:28px;--accent:#006e67;--sub:#293253}article{margin-top:23px}article h3{font-size:28px;margin:12px 0}p[lang=ar]{font-size:23px;line-height:1.76}small{font-size:15px}hr{border:1px solid #dce2eb;margin:21px 0}time{font:700 24px Inter}</style>'
 d.body.innerHTML='<div class="between"><button>← Previous</button><button>Next →</button><time>00:00</time><button>Start timer</button></div><article></article>'
 const [back,next,timer]=d.querySelectorAll('button')
 back.onclick=()=>go(current-1);next.onclick=()=>go(current+1)
 timer.onclick=()=>{started=Date.now();timer.textContent='Reset timer';tick()}
 function tick(){if(started&&!monitor.closed)d.querySelector('time').textContent=time(Math.floor((Date.now()-started)/1000))}
 monitor.setInterval(tick,500)
 monitor.addEventListener('keydown',press)
 sync()
}
function command(k){
 if(k==='Escape'){notes.close();chapters.close();return}
 if(notes.open||chapters.open){if(k==='n'||k==='o')command('Escape');return}
 if(k==='o'){chapters.showModal();chapters.querySelectorAll('[data-go]')[current].focus()}
 if(k==='n')notes.showModal()
 if(k==='p')presenter()
 if(k==='f'){if(document.fullscreenElement)document.exitFullscreen();else document.documentElement.requestFullscreen?.().catch(()=>{})}
 if(k==='Home')go(0)
 if(k==='End')go(scenes.length-1)
 if([' ','ArrowRight','PageDown','ArrowDown'].includes(k))go(current+1)
 if(['ArrowLeft','Backspace','PageUp','ArrowUp'].includes(k))go(current-1)
}
function press(e){
 if(['KeyP','KeyO','KeyN','KeyF'].includes(e.code)&&!e.altKey&&!e.ctrlKey&&!e.metaKey&&!e.repeat){
  command(e.code.slice(3).toLowerCase())
  return
 }
 if(e.altKey||e.ctrlKey||e.metaKey||e.repeat)return
 if(e.key===' '&&e.target.tagName==='BUTTON')return
 if((notes.open||chapters.open)&&!['Escape','o','n'].includes(e.key))return
 if([' ','PageUp','PageDown','Home','End','Backspace','ArrowUp','ArrowDown'].includes(e.key))e.preventDefault()
 command(e.key.length===1?e.key.toLowerCase():e.key)
}
document.addEventListener('click',e=>{
 const b=e.target.closest('button')
 if(b){b.blur();if(b.dataset.go){chapters.close();go(+b.dataset.go)}else if(b.dataset.key)command(b.dataset.key)}
 else if(deck.contains(e.target))go(current+(e.clientX<innerWidth*.25?-1:1))
})
function route(){go((Number.parseInt(location.hash.slice(1),10)||1)-1)}
addEventListener('resize',resize)
addEventListener('hashchange',route)
addEventListener('keydown',press)
resize();route()

