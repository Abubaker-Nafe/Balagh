// Print three slides per page with the Arabic script alongside each thumbnail.
function rehearsal(data, frames) {
  const css = document.querySelector('style').textContent.match(/@font-face\{[^}]+\}/g).join('\n')
  document.documentElement.lang = 'ar'
  document.title = 'بلاغ | دليل الإلقاء'
  document.head.innerHTML = '<meta charset="utf-8"><style>' + css + `
    @page {size:A4 portrait;margin:0}
    *{box-sizing:border-box}
    body{margin:0;color:#102950;font:500 16px/1.58 Plex;print-color-adjust:exact;-webkit-print-color-adjust:exact}
    main{width:210mm;height:296mm;padding:8mm;break-after:page;display:grid;grid-template-rows:13mm repeat(3,1fr) 8mm}
    main:last-child{break-after:auto}
    header,footer,aside{display:flex;align-items:center;justify-content:space-between;color:#0a5f6d;font-weight:700}
    header{border-bottom:2px solid #0a5f6d;font-size:21px}
    footer{font-size:13px;grid-row:5}
    article{border-bottom:1px solid #acc5d6;display:grid;grid-template-columns:42% 1fr;gap:20px;align-items:center}
    figure{margin:0}
    img{width:100%;display:block;border:1px solid #d9e2e9}
    aside{margin-bottom:10px;font:700 14px Inter;letter-spacing:.2px}
    h2{font:700 17px/1.2 Inter;margin:10px 0 0}
    p{margin:0;direction:rtl;text-align:right}
  </style>`
  document.body.innerHTML=''
  for(let i=0;i<data.length;i+=3){
    const page=document.createElement('main')
    page.innerHTML='<header dir="rtl"><span>بلاغ　|　دليل الإلقاء</span><span>الشرائح　<bdi>'+(i+1)+' – '+Math.min(i+3,data.length)+'</bdi></span></header>'+
    data.slice(i,i+3).map(([title,clock,,notes],j)=>
      '<article><figure><aside><b>SLIDE '+(i+j+1)+'</b><span>'+clock+'</span></aside>'+
      '<img src="data:image/png;base64,'+frames[i+j]+'"><h2>'+title+'</h2></figure><p>'+notes+'</p></article>'
    ).join('')+'<footer dir="rtl"><span>تدريب على العرض　 · 　٣٠ دقيقة</span><bdi>'+(i/3+1)+' / '+Math.ceil(data.length/3)+'</bdi></footer>'
    document.body.append(page)
  }
}
