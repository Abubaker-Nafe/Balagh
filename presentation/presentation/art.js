// Geometry for the deck. All examples are drawn locally, including the maps.
const ink='#112a37',teal='#007d77',mint='#66e3c2',coral='#ff7354',yellow='#ffc95c',sky='#4388d4',white='#ffffff',cloud='#e7f3ef',slate='#506570'
const many=(n,f)=>Array.from({length:n},(_,i)=>f(i)).join('')
const svg=(w,h,b)=>'<svg class="chart" aria-hidden="true" viewBox="0 0 '+w+' '+h+'">'+b+'</svg>'
const G=(x,y,html,s=1)=>'<g transform="translate('+x+' '+y+') scale('+s+')">'+html+'</g>'
const step=(i,b)=>'<g class="build" style="--n:'+i+'">'+b+'</g>'
const R=(x,y,w,h,c,r=0)=>'<rect x="'+x+'" y="'+y+'" width="'+w+'" height="'+h+'" fill="'+c+'" rx="'+r+'"/>'
const C=(x,y,r,c)=>'<circle cx="'+x+'" cy="'+y+'" r="'+r+'" fill="'+c+'"/>'
const L=(d,c=ink,w=3,f='none',k='')=>'<path d="'+d+'" fill="'+f+'" stroke="'+c+'" stroke-width="'+w+'" stroke-linejoin="round" stroke-linecap="round" class="'+k+'"/>'
const T=(x,y,a,z=26,c=ink,w=630,align='middle')=>'<text x="'+x+'" y="'+y+'" font-size="'+z+'" font-weight="'+w+'" fill="'+c+'" text-anchor="'+align+'">'+a+'</text>'
const glyphs={
 warning:'M24 7V29M24 38v2',
 plane:'M3 22L44 5 36 42 20 31 12 39V26L3 22ZM12 26L34 14 20 31',
 pencil:'M6 42l3-11 25-25 8 8-25 25-11 3ZM29 11l8 8M9 31l8 8',
 hall:'M3 19L24 6l21 13H3M7 39h34M4 44h40M10 23v12m9-12v12m10-12v12m9-12v12',
 road:'M14 6L5 43m29-37l9 37M24 6v7m0 10v6m0 9v5',
 water:'M24 4C20 13 9 22 9 30a15 15 0 0030 0C39 22 28 13 24 4ZM16 29q0 7 7 8',
 trash:'M5 13h38M17 12V6h14v6M10 14l3 29h22l3-29M20 21v14m8-14v14',
 bulb:'M17 33C17 25 10 25 10 17a14 14 0 0128 0c0 8-7 8-7 16H17M18 38h12m-9 5h6M24 32V21m-5-4 5 5 5-5',
 person:'M33 15a9 9 0 11-18 0 9 9 0 0118 0M6 42c0-20 36-20 36 0',
 mic:'M17 12a7 7 0 0114 0v11a7 7 0 01-14 0ZM10 22a14 14 0 0028 0M24 36v7m-7 0h14',
 pic:'M5 8h38v32H5ZM5 34l11-11 9 9 6-7 12 11M35 17a4 4 0 11-8 0 4 4 0 018 0',
 pin:'M24 44Q8 27 8 20a16 16 0 1132 0q0 7-16 24ZM30 20a6 6 0 11-12 0 6 6 0 0112 0',
 msg:'M6 7h36v28H21L10 43v-8H6ZM14 17h20M14 25h13',
 paper:'M10 4h19l10 10v30H10ZM29 4v11h10M17 23h15m-15 7h15m-15 7h9',
 ok:'M6 25l12 12L42 11',
 link:'M18 31l13-14M21 14l5-5a10 10 0 0114 14l-6 6M27 34l-5 5A10 10 0 018 25l6-6',
 chart:'M6 5v38h37M15 34V23m11 11V10m11 24V17',
 book:'M24 13Q17 6 4 8v30q11-3 20 4 9-7 20-4V8q-13-2-20 5v29',
 shield:'M24 4L7 11v11q0 15 17 22 17-7 17-22V11ZM16 23l6 6 11-12',
 clock:'M43 24a19 19 0 11-38 0 19 19 0 0138 0M24 12v13l8 5',
 arrow:'M5 24h37m-13-13 13 13-13 13',
 db:'M6 12a18 7 0 1036 0 18 7 0 10-36 0M6 12v24a18 7 0 0036 0V12M6 24a18 7 0 0036 0',
 desk:'M4 6h40v28H4ZM24 34v8m-10 0h20M13 16h14M13 23h21',
 gear:'M8 14h32M8 34h32M23 14a6 6 0 11-12 0 6 6 0 0112 0M37 34a6 6 0 11-12 0 6 6 0 0112 0',
 search:'M34 21a14 14 0 11-28 0 14 14 0 0128 0M31 31l12 12',
 bolt:'M26 4L9 28h13l-1 16 18-25H26Z'
}
const glyph=(x,y,k,c=ink,size=44)=>G(x-size/2,y-size/2,L(glyphs[k],c,3.2),size/48)
const icon=(k,c='currentColor')=>svg(48,48,glyph(24,24,k,c,47))
const badge=(x,y,k,c=teal,bg=white,r=42)=>C(x,y,r,c)+glyph(x,y,k,bg,r*1.15)
const arrow=(x,y,x2,c=teal)=>L('M'+x+' '+y+'H'+x2+'m-12 -11l12 11-12 11',c,4)
const wire=(d,c=teal)=>L(d,c,3,'none','trace')
const pin=(x,y,k,c)=>G(x,y,L('M0 0Q-52 -55-52 -85a52 52 0 01104 0Q52 -55 0 0Z',c,2,c)+glyph(0,-86,k,ink,53))
function streetGrid(heat=false){
 const roads=many(6,i=>L('M'+(i*142-21)+' -2l-99 446','#ffffff',20))+many(4,i=>L('M-4 '+(i*126+51)+'l705 -52','#fff',19))
 const road=L('M-15 390L691 106','#bdcdcd',56)+L('M-15 390L691 106',white,46)+L('M-15 390L691 106','#c0cecd',3,'none','dotted')
 return svg(680,425,R(0,0,680,425,'#dce8e9')+roads+road+
 (heat?[[138,144,4],[315,264,9],[496,134,6],[540,312,3]].map(([x,y,n],i)=>step(i,R(x-63,y-63,126,126,['#89d6c9df','#04776cf0','#33ac9dda','#a2e4d8ed'][i],6)+T(x,y+12,n,40,n>5?white:ink,720))).join('')+R(218,330,194,53,night,10)+T(315,366,'Market',26,white,680):
 wire('M234 298L454 210',teal)+step(1,C(234,298,14,ink)+pin(234,280,'road',mint)+T(234,114,'Earlier',24,ink,720))+step(2,C(454,210,14,ink)+pin(454,192,'road',coral)+T(454,34,'Today',24,ink,720))+
 R(265,307,350,70,ink,13)+T(440,351,'Market · South entrance',24,white)))
}
function hardware(){
 const b=(x,y,w,k,t,n,f=white)=>G(x,y,R(0,0,w,125,f,17)+glyph(57,62,k,ink,51)+T(107,53,t,30,ink,725,'start')+T(107,91,n,23,ink,515,'start'))
 return svg(1440,490,wire('M311 90H461M311 395H382V132H461M870 90H1048M1244 152V334M1048 395H870M665 152V334',mint)+
 step(0,b(0,28,311,'msg','Telegram','Bot API')+b(0,333,311,'desk','Website','React + Vite'))+
 step(1,b(461,28,409,'hall','Render','Python · FastAPI',mint))+
 step(2,b(1048,28,392,'db','Supabase','Postgres + Storage'))+
 step(3,b(1048,333,392,'gear','Worker','Python + local E5',mint))+
 step(4,b(461,333,409,'bolt','Groq','Hosted models',yellow))+
 wire('M1110 331V293H788V202H109V156', '#adc7cb')+L('M97 168l12-12 12 12', '#adc7cb',3)+R(166,180,203,42,ink)+T(267,207,'Replies + alerts',22,white)+T(385,61,'Webhook',21,mint)+T(957,61,'Read / write',21,mint)+T(660,250,'',24,mint)+T(527,258,'Voice · analytics',22,mint)+T(1342,250,'Jobs',23,mint)+T(958,369,'AI calls',22,mint))
}

// The market gate, crosswalk and road are fixed landmarks in both views.
const blue='#1951bb',night='#102950',cream='#fff6dd'
function surface(repaired){
 const asphalt='#515e73'
 const crossing=many(5,i=>{
  const y=337+i*36+1.7*i*i,x=211-21*i-2*i*i,w=141+10*i*i/2
  return L('M'+x+' '+y+'h'+w+'l-5 '+(18+i*2)+'h-'+(w+10)+'Z','none',0,'#fff8dd')
 })
 const road=R(0,321,820,259,asphalt)+crossing+
  L('M0 321H820','#303f51',9)+L('M0 555H35M415 555H567M688 555H820','#f9cf60',9)
 const patch=L('M395 381H654L733 513H344Z','#293747',3,'#35465b')+
 many(45,i=>C(400+(i*103)%250,393+(i*71)%110,1+i%2,'#4e6076'))
 const cracks=L('M415 421l-39-18-20 5-31-14m53 9-6-22-18-10M457 400l-22-21 12-16-22-11M590 409l31-26 39-7 20-23m-26 23 43 9 24-6M628 457l64 10 25 23 54 9m-73-26 37-15 42 9M530 490l17 18 50 9 8 29 22 4M408 470l-18 26-53 6-15 31-36 9m97-47-21 23-1 16','#263644',5)
 const cut=L('M327 440L357 410 402 403 431 390 476 396 502 378 560 387 584 398 620 392 656 415 682 423 699 452 659 466 647 484 576 489 531 506 472 501 425 488 394 490 376 469 343 462Z','#818b98',8,'#253041')
 const edge=L('M327 440L357 410 402 403 431 390 476 396 502 378 560 387 584 398 620 392 656 415 682 423 699 452 641 431 609 438 585 424 532 430 501 416 466 431 422 420 394 444 355 453Z','none',0,'#131d30')+
 L('M361 456L396 442 429 429 467 437 503 425 556 442 606 434 656 452 619 477 558 483 522 490 428 476Z','none',0,'#805849')+
 L('M354 411l18 24 32-28 27-13-32 11Z M480 399l22-18 31 4-29 6-12 17Z M619 398l-9 20 37-8Z','none',0,'#465062')
 const stones=[[400,465,13],[431,453,9],[459,474,17],[525,468,10],[554,451,15],[584,468,11],[621,453,10],[380,512,9],[325,477,12],[685,482,8],[373,385,6],[607,516,8],[294,440,7],[694,403,11],[473,519,6]].map(([x,y,r],i)=>G(x,y,L('M-1 0L-.5-.7 .45-.85 1 0 .12.42Z','none',0,i%2?'#a5a09a':'#657083')+L('M-1 0L.12.42 1 0 .5.65-.6.69Z','none',0,'#1b263a'),r)).join('')
 return road+(repaired?patch:cracks+cut+edge+stones)
}
function market(repaired=false,close=false){
 const windows=(x,y,n,m)=>G(x,y,many(n,i=>many(m,j=>R(i*46,j*55,25,34,'#8db8bd',2))))
 const sky=R(0,0,820,580,'#b9e3fd')+C(690,84,52,yellow)+
 L('M0 122Q140 33 302 133T625 123Q717 60 820 130V317H0Z','none',0,'#77bfb5')+
 R(0,65,153,232,'#f5deac')+windows(14,84,3,3)+R(0,57,159,12,cream)+R(438,34,139,261,'#f6e4be')+windows(449,49,3,4)+R(431,29,154,10,cream)+R(644,151,176,137,'#fef2d3')+windows(656,163,4,2)
 const shop=(x,y)=>G(x,y,R(0,0,228,136,'#edb86e')+R(14,48,200,88,'#173954')+many(10,i=>R(i*22.8,0,23,51,i%2?cream:'#f5734a')+C(i*22.8+11.4,51,11.4,i%2?cream:'#f5734a'))+many(3,i=>G(24+i*62,96,many(4,j=>C(6+13*j,0,7,['#ffc135','#ed6444','#77bb76'][i]))+R(-3,6,58,34,'#bc6d3b',2)+R(-3,13,58,4,'#eab66b'))))
 const arch=R(132,74,285,211,'#d69e62')+R(142,63,265,225,'#f2cf95')+R(122,51,305,18,cream)+
 L('M180 289V217a95 95 0 01190 0V289Z','#fff2cd',14,'#193652')+
 L('M200 287l46-66h58l46 66Z','none',0,'#718790')+
 R(152,77,244,51,night,6)+'<text x="274" y="111" fill="white" text-anchor="middle" style="font:700 23px Plex">السوق • باب الجنوب</text>'+
 many(2,i=>G(135+i*237,181,R(0,0,42,101,'#fdedcb')+R(-4,-6,50,13,'#d5a567')+R(-3,92,48,12,'#d5a567')))
 const tree=G(770,289,C(0,-75,52,'#007869')+C(-6,-105,43,'#009678')+L('M0 0v-111m0 81-26-27m26 2 22-21',night,7))
 const sidewalk=R(0,281,820,43,'#e5ceb0')+R(0,304,820,17,'#fff1d3')+many(10,i=>R(87*i,305,4,15,'#b09d89'))
 const sign=G(98,221,R(-4,0,8,70,night)+R(-38,-38,76,76,blue,8)+glyph(0,0,'road',white,52))
 const marker=repaired?badge(522,292,'ok','#007963',white,57):G(522,369,pin(0,0,'warning',yellow),.94)
 const drawing=sky+shop(-82,151)+shop(413,151)+arch+sidewalk+tree+sign+surface(repaired)
 if(close)return svg(490,346,drawing).replace('0 0 490 346','265 234 490 346')
 return svg(820,580,drawing+step(1,marker))
}
function portrait(n){
 const shirts=[blue,'#087769','#feac27','#644dc4'], face=['#c97c4d','#edaa78','#b96842','#d89768'][n]
 const suit=n===2?L('M36 111l17 68M124 111l-17 68',cream,11)+R(17,152,126,8,cream):L('M57 102L80 134 103 102',cream,5)
 const hair=[L('M47 61Q28 15 70 11Q110 2 120 30L109 61 99 35Q64 52 52 39Z',night,2,night),L('M45 65Q41 12 80 10T116 64L101 38Q75 39 60 29Z',night,3,night),R(42,19,76,36,'#ffba27',15)+R(34,45,92,11,'#ffe184',5)+R(74,13,12,31,'#ffe184',4),L('M43 65Q21 21 73 15T119 65L103 43 91 34Q71 49 53 42Z',night,3,night)]
 return svg(160,180,R(0,0,160,180,['#c4e3ff','#b4ece0','#ffe5b3','#e3dcff'][n])+ (n===1?R(41,13,78,116,night,38):'')+L('M9 180Q10 102 66 102H94Q150 102 151 180Z','none',0,shirts[n])+suit+R(67,78,26,37,face,10)+C(49,63,9,face)+C(111,63,9,face)+R(48,19,64,80,face,32)+hair[n]+C(66,62,3,night)+C(94,62,3,night)+L('M73 81q7 6 15 0',night,3)+(n===3?L('M53 57h22v7a11 11 0 01-22 0ZM85 57h22v7a11 11 0 01-22 0ZM75 61h10',night,3):''))
}
function wave(){
 return svg(555,78,glyph(35,39,'mic',blue,47)+many(64,i=>{const h=8+Math.abs(Math.cos(i*.22)*Math.sin(i*2.59))*60;return R(80+i*7.2,39-h/2,4.6,h,i>42?coral:blue,3)}))
}

// Three scenes for the opening, from the citizen’s question to a verified repair.
function openingScene(i){
 if(i===0)return div('storyChat',div('row',symbol('plane')+'Telegram')+ar('في حفرة بالشارع عند السوق.')+ar('حدا إجا يصلّحها؟'))
 const image=market(i===2).replace('0 0 820 580','0 146 820 434')
 const focus=svg(820,434,L('M376 208h-67v58m0 34v69h67m274 0h68v-69m0-34v-58h-68',yellow,8)+
  L('M309 212L210 112',yellow,5)+R(28,37,383,81,night,14)+glyph(77,76,'bolt',yellow,48)+T(248,91,'Near a crossing',36,white,680))
 return div('storyArt',image+(i===1?div('focusBox',focus):ar('تمّ إصلاح الحفرة.')))
}

// The centre column keeps the report separate from suggestions and guide search.
function serviceMap(){
 const label=(x,y,text,size=25,color=night,weight=600)=>T(x,y,text,size,color,weight,'start')
 const phone=R(3,0,323,435,'#6994bb',36)+R(10,7,309,421,'#d4ecfb',30)+R(10,7,309,75,'#1085bf',30)+R(10,48,309,38,'#1085bf')+
  glyph(52,47,'plane',white,43)+label(89,56,'Telegram bot',29,white,725)+
  R(27,106,274,175,white,15)+label(45,145,'Citizen',27,blue,720)+label(45,183,'Type or speak.',25)+label(45,220,'Add photos and',25)+label(45,255,'share a location.',25)+
  R(27,298,274,109,'#bfeccf',15)+label(45,340,'Service question?',24,night,700)+label(45,378,'Ask the Municipality',23,night,530)
 const hub=R(396,0,609,83,mint,18)+glyph(438,41,'paper',night,47)+label(481,52,'Balagh saves the confirmed report',28,night,730)
 const tasks=[
  ['mic','Turn Arabic voice notes into text.'],
  ['pic','Describe what each photo shows.'],
  ['paper','Summarize the text, photos and location.'],
  ['bolt','Suggest a category, team and priority.'],
  ['link','Find possible duplicates for review.'],
  ['book','Answer questions using approved guides.'],
  ['chart','Suggest what to measure in analytics.']
 ]
 const helper=R(396,102,609,333,'#293873',19)+label(425,142,'AI support',29,yellow,720)+
   tasks.map(([k,line],i)=>glyph(440,177+38*i,k,mint,28)+label(474,186+38*i,line,24,white,530)).join('')
 const desk=R(1075,0,362,435,white,20)+R(1075,0,362,83,'#d6e8ff',20)+R(1075,45,362,38,'#d6e8ff')+
  glyph(1118,43,'desk',blue,42)+label(1155,52,'Staff portal',30,night,730)+
  [['Department head','Review, assign and verify'],['Employee','Repair and attach proof'],['Admin','Set rules and track delays']].map(([a,b],i)=>G(1098,i*111,(i?R(0,93,314,2,'#d6e1ed'):'')+label(0,135,a,27,blue,710)+label(0,173,b,23,night,500))).join('')
 return svg(1440,560,
  step(0,phone)+step(1,arrow(337,42,384,mint)+hub)+
  step(2,L('M700 102V83',yellow,4)+helper)+
  step(3,arrow(1016,42,1063,mint)+desk)+
  step(4,wire('M1256 445V503H165V449',mint)+L('M152 464l13-15 13 15',mint,5)+
   R(227,462,966,89,night,16)+T(710,494,'Telegram updates and a private tracking link',32,mint,710)+
   T(710,540,'Citizens can check the result, rate the service or request reopening.',25,white,490)))
}
