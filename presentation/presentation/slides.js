// The opening story introduces part one. The next six parts start with a question.
const scenes=[],seconds=[]
const chaptersList=['Meet Balagh','Citizen reporting','AI analysis and human review','Repair and follow-up','Answers and sources','Service management','Inside Balagh']
function page(act,duration,skin,title,caption,inside,source,notes){
 scenes.push({act,skin,title,caption,inside,source,notes})
 seconds.push(duration)
}
const div=(c,h,style='')=>'<div class="'+c+'" style="'+style+'">'+h+'</div>'
const tag=t=>div('label',t), ar=t=>div('ar',t), pic=t=>div('pic',t),paper=t=>div('paper',t)
const h=t=>'<h3>'+t+'</h3>',big=t=>'<h2>'+t+'</h2>',p=t=>'<p>'+t+'</p>',quote=t=>div('bigquote',t)
const stack=(...a)=>div('stack',a.join('')),tip=t=>div('take',t)
const build=(n,s,c='')=>div('build '+c,s,'--n:'+n)
const pair=(a,b,w='1fr 1fr')=>div('duo',div('',a)+div('',b),'grid-template-columns:'+w)
const symbol=n=>div('icon',icon(n))
const points=(...a)=>a.map(([k,t,b],i)=>build(i,symbol(k)+div('',h(t)+p(b)),'point')).join('')
const flow=(...a)=>div('flow',a.map(([k,t,b],i)=>build(i,symbol(k)+h(t)+p(b),'stop')).join(''))
const frame=(t,b,k='desk')=>div('frame',div('kicker',symbol(k)+t)+div('body',b))
const bar=(l,r)=>div('bar',l+'<span>'+r+'</span>')
const rows=(...a)=>a.map(([k,t],i)=>build(i,'<span>'+k+'</span><b>'+t+'</b>','readout')).join('')
const phone=(...a)=>div('phone',div('kicker',symbol('msg')+'Balagh　 /　 Telegram')+a.map((b,i)=>build(i,b[0]==='>'?b.slice(1):b,b[0]==='>'?'bubble mine':'bubble')).join(''))
const grid=(w,...a)=>div('matrix',a.map((row,i)=>build(i,row.map(c=>div('',c)).join(''),row[0]==='…7A2'?'focus':'')).join(''),'--cols:'+w)
const team='frontend/src/staff/', app='backend/src/balagh/', intake=app+'processing/intake.py', workflow=app+'staff/workflow.py',portal=team+'StaffPortal.tsx'
const ref='BLG-…7A2'

// Each chapter opens with a question and the three ideas that answer it.
const sourceLabels=['The service and its users','Telegram and private tracking','The staff portal','Field work and citizen feedback','The two assistants','Administration and analytics','Architecture and verification']
function chapter(act,question,topics,source,notes){
 const sequence=topics.map(([iconKey,label],i)=>build(i,symbol(iconKey)+h(label),'topic')).join('')
 const number=String(act).padStart(2,'0')
 const outline=div('routeLine',chaptersList.map((_,i)=>div(i<act?'lit':'','')).join(''))
 page(act,15,'chapter part'+act,chaptersList[act-1],'Balagh　 /　 '+sourceLabels[act-1],
  div('intro',div('introCopy',tag(chaptersList[act-1])+big(question)+outline)+div('topics',sequence)),source,notes)
}

page(1,30,'cover','Balagh','Jenin, Palestine　 /　 Graduation project　 /　 Illustrative case',
div('hero',market())+div('lead',tag('Municipal reporting in Jenin')+'<h1>Balagh <span class="ar">بلاغ</span></h1>'+big('Report a problem. Follow the repair.')+p('Balagh connects citizens on Telegram with municipal teams who review reports, assign repairs and share updates.')),
'README.md · SRS §§1–2',
'بلاغ منصّة بتربط المواطن بالبلدية. المواطن ببلّغ على تيليغرام، والبلدية بتستلم البلاغ وبتوزّع الشغل وبتتابع الإصلاح من لوحة على الموقع. بعدها المواطن بقدر يشوف النتيجة. تخيّلوا في حفرة جنب ممر المشاة عند سوق جنين. كيف بتوصل للشخص الصح وكيف منعرف إنها تصلّحت؟')

const said=t=>'<span class="voiceLine" lang="ar">'+t+'</span>'
page(1,60,'opening','How does a message lead to a repair?','Jenin　 /　 A pothole beside a pedestrian crossing　 /　 Illustrative case',
div('story',[
 ['The problem','The location is unclear','The market has several gates. Staff need a location, and the citizen wants an update.'],
 ['How AI helps','The photo shows a risk','AI spots the crossing in a photo and flags a similar report. Staff check both before sending a crew.'],
 ['The solution','One report to follow','Balagh asks for the location, tracks who fixes the road and sends the verified result.']
].map(([label,title,copy],i)=>build(i,tag(label)+openingScene(i)+h(title)+p(copy),'scene')).join(''))+
tip('One report number lets the citizen follow the repair and the department check who did the work.'),
'docs/PROJECT_CONTEXT.md · docs/ARCHITECTURE.md · SRS §§1–5, 8',
'تخيّلوا إنكم بعتوا «في حفرة بالشارع عند السوق». البلدية بتسأل عند أي مدخل، وإنتوا بتسألوا مين تابعها. بلاغ بطلب الموقع وبجمع الصور والوصف برقم واحد. بالصورة في تفصيل مهم، الحفرة جنب ممر مشاة. الذكاء الاصطناعي بلفت نظر القسم للخطر وبلاقي بلاغ قديم قريب، عشان يتأكدوا إذا نفس الشغل. رئيس القسم بعيّن موظف وبتحقق من الإصلاح، وبوصل للمواطن تحديث على تيليغرام. خلّينا نشوف شو بيوصل للقسم بالضبط.')

page(1,50,'mint brief','What does the department receive?','Jenin pilot　 /　 One report number　 /　 Four municipal services',
pair(points(['mic','A description','The citizen types or confirms the text of a voice note.'],
 ['pic','Optional photos','The citizen can add up to 3 photos or skip this step.'],
 ['pin','A location','A map pin marks the south gate of the market.']),
 frame('Roads　 /　 '+ref,tag('AI summary')+ar('حفرة بجانب ممر المشاة عند مدخل السوق الجنوبي.')+
 rows(['Suggested team','Roads Department'],['Suggested priority','High · Near pedestrians'],['Possible duplicate','30 m away · Check first']),'paper'),'0.9fr 1.1fr')+
 div('services',[['road','Roads'],['water','Water'],['trash','Waste'],['bulb','Street lighting']].map(([k,t],i)=>build(i,symbol(k)+t,'row')).join('')),
app+'analysis/service.py · '+app+'duplicates.py · SRS §§8.3–8.5, 8.11',
'على اليسار مدخلات المواطن. كتب الوصف أو أكّد نص التسجيل، وحدّد المكان. الصور اختيارية، بقدر يرفق لحد ثلاث صور أو يكمّل بدون صور. بعد ما أكّد البلاغ انحفظ وأخذ رقم. على اليمين بنشوف شو أضاف التحليل. ملخص قصير جمع المعلومات، واقتراح لقسم الطرق وأولوية مرتفعة بسبب المشاة. وكمان ظهر بلاغ قديم على بعد ثلاثين متر. هيك رئيس القسم بعرف من وين يبدأ، وبقدر يرجع للأصل قبل القرار. نفس الفكرة بتخدم الطرق والمياه والنفايات والإنارة.')

page(1,75,'navy','Balagh at a glance','Service map　 /　 Arabic and English　 /　 Municipal staff make the final decisions',
serviceMap(),
'docs/ARCHITECTURE.md · SRS §§3–6, 8',
'من اليسار، المواطن على تيليغرام بكتب أو بسجّل صوت. الذكاء الاصطناعي بحوّل الصوت لنص والمواطن بصحّحه. بقدر يضيف صور وبحدّد الموقع. بعد التأكيد بنحفظ البلاغ. النموذج بوصف الصور، والتحليل بجمع الأوصاف مع النص والمكان بملخّص وبقترح الفئة والقسم والأولوية. وبنفحص إذا في بلاغ مشابه. في مسارين كمان، إجابات بمصادر من الأدلة، ومساعدة الإدارة تختار شو تقيس. على اليمين الفريق براجع وبنفّذ وبتحقق، والسهم تحت برجّع النتيجة للمواطن.')

page(1,45,'','Who is responsible for what?','Four roles　 /　 The same report looks different to each person',
div('people',[
 ['Citizen','Telegram + My reports','Reports a problem, adds details and follows its progress.'],
 ['Department head','Staff portal · Reports','Reviews reports for the department, assigns work and verifies repairs.'],
 ['Employee','Staff portal · Assigned reports','Opens assigned reports, records the repair and adds evidence.'],
 ['Admin','Staff portal · Administration','Manages staff access, service rules and municipal performance.']
].map(([t,l,b],i)=>build(i,portrait(i)+div('',tag(l)+h(t)+p(b)),'person')).join(''))+
 tip('The Roads Department takes responsibility for the pothole. Its head assigns the repair.'),
'SRS Table 3.1 · '+portal+' · '+workflow,
'المواطن بقدّم البلاغ وبتابع بلاغاته. القسم هو الجهة اللي بتتولى العمل، ورئيس القسم براجع وبوزع المهام وبتحقق من النتيجة. الموظف بتظهرله البلاغات المسندة إله وبوثّق التنفيذ. الأدمن مسؤول عن إعدادات البلدية والحسابات والصلاحيات ومراقبة الخدمة. رح يضل معنا نفس رقم البلاغ، واللي بتغيّر هو شو بشوف كل دور وشو بقدر يعمل.')

chapter(2,'How can a citizen report a pothole?',
 [['msg','Choose New report and Roads'],['mic','Type or record a voice note'],['pic','Add photos, locate and confirm']],
 intake+' · SRS §§4.1, 6',
 'رح نمشي من جهة المواطن. أولاً بنختار الطرق، بعدين بنكتب أو بنسجّل صوت. وبالحالتين بنقدر نضيف صور ونحدّد موقع الحفرة قبل التأكيد.')

page(2,50,'mint','Which Telegram option should a citizen use?','Citizen　 /　 Telegram › Main menu　 /　 Selected actions',
pair(div('phone',div('kicker',symbol('msg')+'Balagh　 /　 Telegram')+[['New report','تقديم بلاغ'],['Ask the Municipality','اسأل البلدية'],['My reports','بلاغاتي'],['Open website','فتح الموقع']].map(([e,a],i)=>build(i,e+ar(a),'menu')).join('')),points(
 ['road',said('في حفرة عند ممر المشاة.'),'New report starts a draft for the team.'],
 ['book',said('كيف ببلّغ عن حفرة؟'),'Ask the Municipality searches public guides.'],
 ['clock',said('حدا إجا يصلّحها؟'),'My reports opens a private view of saved cases.']
),'.98fr 1.09fr')+tip('To get the pothole fixed, choose New report and select Roads.'),
intake+' · SRS §4.1',
'أول إشي بنختار اللغة. من القائمة في مساعدة وفتح الموقع وثلاث خدمات ممكن تختلط علينا. «كيف أبلغ؟» سؤال عام. «وين وصل بلاغي؟» بدّه وصول لسجلي الخاص. «في حفرة بالشارع» هون بدنا البلدية تتحرك. عشان هيك المواطن بختار تقديم بلاغ، ثم فئة الطرق. المسودة محفوظة، وبتقدر ترجع تكملها وهي فعّالة. شو لو كان بالشارع وصعب عليه يكتب؟')

page(2,60,'ai','Type a message or send a voice note','Citizen　 /　 Telegram › New report › Description and optional photos',
div('methods',
 build(0,div('row',symbol('pencil')+h('Type the description'))+
 div('exampleText',ar('في حفرة عند ممر المشاة بمدخل السوق الجنوبي.'))+
 p('Send the description as a text message.'),'method')+
 div('either','OR')+
 build(1,div('row',symbol('mic')+h('Speak in Arabic'))+div('sound',wave())+
 div('transcript',ar('<em>الشمالي</em>')+' → '+ar('<strong>الجنوبي</strong>'))+
 p('AI turns up to one minute of speech into text. Check the transcript and correct any mistakes.'),'method'))+
build(2,symbol('pic')+div('',h('Either way, add up to three photos or skip this step.')+p('A photo can show how close the pothole is to the crossing.'))+div('samplePhoto',market()),'photoStep'),
intake+' · '+app+'processing/groq.py · FR-6–9',
'في طريقتين لوصف الحفرة. المواطن بقدر يكتب الجملة ويبعتها مباشرة، أو يسجّل صوت بالعربي لحد دقيقة. بالمسار الثاني الذكاء الاصطناعي بحوّل التسجيل لنص، وبنراجع قبل الاعتماد. في المثال طلعت كلمة الشمالي والمقصود الجنوبي. تصحيحها ممكن يوفّر مشوار على مدخل غلط. لو تعذّر التفريغ بنقدر نعيد أو نكتب. بعد أي من الخيارين، المواطن بقدر يرفق لحد ثلاث صور أو يتخطّى الخطوة. تأكيد نص التسجيل لحاله ما برسل البلاغ.')

page(2,45,'','Where is the pothole? Check before sending.','Citizen　 /　 Telegram › Photos › Location › Review　 /　 Shortened example reference',
pair(pic(market()),stack(frame('Draft summary',rows(['Service','Roads'],['Description',ar('حفرة عند ممر المشاة')],['Photos','Optional · Up to 3'],['Location',ar('مدخل السوق الجنوبي')]),'paper'),
p('Share a map pin or describe the location. Review the draft, then edit, cancel or confirm.')))+
tip('After the citizen confirms, Balagh saves the report and returns <strong>'+ref+'</strong>.'),
intake+' · FR-9–12',
'المواطن بقدر يكمّل بدون صور أو يرفق لحد ثلاث صور. هون مثال لصورة بتبيّن ممر المشاة ومدخل السوق. الصورة بتساعد الفريق يتعرّف على المكان، والموقع بدلّه كيف يوصل. بنرسل نقطة على الخريطة أو بنكتب وصف للمكان. قبل الإرسال بنراجع الفئة والوصف وعدد الصور والموقع. بس بعد تأكيد البلاغ وحفظه بنحصل على المرجع، واختصرناه هون لآخر ثلاث خانات.')

page(2,45,'','What if the location is unclear?','Citizen + staff　 /　 Telegram reply and report history　 /　 Alternative path',
pair(phone(ar('أي مدخل؟ ابعت موقع أو معلم قريب.'),'>'+ar('عند ممر المشاة بباب السوق الجنوبي.'),ar('شكرًا، أضفنا ردّك للبلاغ.')),
points(['pin','Ask once for a clearer location','If it stays unclear, the confirmed case waits for information.'],['msg','Keep the same reference','Staff can request details. The citizen replies in Telegram.'],['ok','Resume the work','The team sees the reply in the report history.']))+
tip('A written location stays as text. Balagh draws a map marker only when it has coordinates.'),
intake+' · '+workflow+' · docs/DECISIONS.md · FR-10, FR-15',
'لو المواطن اكتفى بعبارة «عند السوق»، البوت بطلب توضيح مرة. إذا الموقع ضل غامض، بنحفظ البلاغ بعد التأكيد بانتظار معلومات. رئيس القسم أو الموظف المكلّف بقدر يطلب تفاصيل من المواطن. الرد بنص أو نقطة بكمّل الطلب على نفس المرجع. قبل الإسناد برجع البلاغ للاستلام، وبعد الإسناد برجع لمرحلة العمل السابقة. في مثالنا المواطن أرسل نقطة واضحة.')

chapter(3,'What should the department check before sending a crew?',
 [['search','Read the AI summary'],['bolt','Check the evidence and urgency'],['link','Compare possible duplicates']],
 'SRS §§4.5, 8.3–8.4, 8.11 · '+portal,
 'وصل البلاغ للقسم. هون بدنا نفهم شو بيوفّر التحليل، وليش بعدها بنحتاج مراجعة بشرية. وأهم سؤال قبل تحريك الفريق، هل حدا بلّغ عن نفس المشكلة؟')

page(3,45,'navy','Where does the department find new reports?','Department head　 /　 Staff portal › Overview › Reports　 /　 Sample queue',
pair(frame('Roads Department　 /　 Reports',div('rail',grid('.84fr 1.33fr 1fr',['Ref.','Status','Priority'],['…8B1','In progress','High'],['…7A2','Submitted','Medium'],['…3C4','Accepted','Low']))+p('South market gate　·　Roads')) ,
points(['clock','Check what needs attention','See overdue work, critical cases and repairs waiting for verification.'],['search','Narrow the list','Search, filter or sort reports. Map the locations on the current page.'],['paper','Open '+ref,'The department head starts the review and opens the description, photos and pin.']),'1.02fr 1fr')+
tip('The department head can review the report before an employee takes the job.'),
portal+' · SRS §§3.3, 4.5',
'ننتقل للوحة رئيس القسم. بالنظرة العامة بشوف المتأخر والحالات الحرجة واللي بتستنى تحقق. من قائمة البلاغات بقدر يفلتر ويرتّب ويعرض مواقع الصفحة الحالية. السطر الملوّن هو بلاغنا، حالته جديد وأولويته في المثال متوسطة. رئيس القسم بفتح البلاغ وببدأ المراجعة. هسا بصير قيد المراجعة، ولسّه ما في موظف مكلّف بالإصلاح.')

page(3,75,'navy','What does report analysis tell the team?','Department head　 /　 Report › Analysis and recommendations　 /　 Illustrative results',
svg(1440,439,
 many(3,i=>{const y=65+154*i;return wire('M294 220C370 220 330 '+y+' 410 '+y+'M1030 '+y+'C1110 '+y+' 1070 220 1150 220',mint)})+
 step(0,R(0,116,294,208,'#234977',18)+glyph(147,165,'paper',mint,54)+T(147,226,'Saved report',30,white)+T(147,271,'Text, photo caption',24,white,480)+T(147,299,'and location',24,white,480))+
 [['AI · Which team?','Roads → Roads Department'],['AI · How urgent?','Suggest High · Near a crosswalk'],['Location check · Local rules','The citizen supplied a map pin']].map(([t,b],i)=>step(i+1,G(410,i*154,R(0,0,620,130,i===2?yellow:mint,16)+T(310,53,t,30,night,720)+T(310,98,b,26,night,530)))).join('')+
 step(4,R(1150,116,290,208,'#234977',18)+glyph(1295,165,'desk',mint,54)+T(1295,226,'Staff review',30,white)+T(1295,271,'Summary, reasons',24,white,480)+T(1295,299,'and evidence',24,white,480)))+
tip('AI summary　 /　 '+said('حفرة بجانب ممر المشاة عند مدخل السوق الجنوبي.')),
app+'analysis/service.py · '+portal+' · SRS §§8.3–8.5',
'شو فائدة التحليل لو الموظف بقدر يقرأ البلاغ؟ تخيّلوا قائمة طويلة من بلاغات الطرق. هون في تفصيل بستاهل انتباه، الحفرة جنب ممر مشاة. النظام بلخّص البلاغ وبقارن الوصف وأوصاف الصور مع التصنيف، وبقترح قسم الطرق وأولوية مرتفعة مع السبب. بالأصفر فحص محلي ببيّن إن في نقطة موقع. المراجع بقدر يشوف أي نقص ويراجع الأدلة. كل هاد قبل ما يغيّر أي حدا الأولوية الرسمية.')

page(3,50,'ai','How does AI help staff review a photo?','Department head　 /　 Report › Attachments　 /　 Example photo and AI caption',
pair(pic(market()),points(
 ['pic','AI describes the photo',said('حفرة بجانب ممر المشاة عند السوق.')],
 ['search','The reviewer checks the risk','The caption draws attention to the crossing. Staff check the original photo before raising the priority.'],
 ['road','The crew inspects the road','The crew measures the depth on site and decides how to repair the damage.']))+
tip('Photos are optional. Citizens can attach up to 3 photos or submit the report without any.'),
team+'Gallery.tsx · '+app+'processing/groq.py · SRS §8.2',
'المواطن بقدر يقدّم البلاغ بدون صور أو يرفق لحد ثلاث صور. لو أرفق صورة زي هاي، الذكاء الاصطناعي بوصف اللي ظاهر فيها بعد حفظ البلاغ. هون الوصف لفت نظر رئيس القسم لقرب الحفرة من ممر المشاة. برجع للصورة الأصلية عشان يتأكد قبل ما يرفع الأولوية. أمّا عمق الحفرة وطريقة تصليحها فبدهم معاينة بالموقع.')

page(3,60,'ai','Should the reviewer raise the priority?','Department head or admin　 /　 Reports › Review priority flags › Report',
pair(frame('Priority review　 /　 '+ref,rows(['Official priority','Medium'],['AI suggestion','<span class="purple">High</span>'],['Reason','Pothole beside a crossing'])+div('rail',p('The department head checks the claim against the original photo and text.')),'bolt'),
points(['ok','If the evidence agrees','Apply High if the location puts pedestrians at risk.'],['gear','If the evidence is weak','Dismiss to keep Medium, or set a different level with a reason.'],['clock','If new evidence arrives','Request a new analysis. Earlier decisions stay on record.']))+
tip('The department head checks the crossing in the photo and raises priority to High.'),
portal+' · '+workflow+' · FR-42, FR-44, FR-62',
'قبل المراجعة الأولوية الرسمية متوسطة، والاقتراح مرتفعة. رئيس القسم بفتح الصورة الأصلية وبقارنها مع كلام المواطن ونقطة الموقع. لو الحفرة بعيدة عن الممر، ممكن يستبعد الاقتراح وتظل الأولوية متوسطة. في مثالنا تأكّد من قربها من الممر واعتمد رفع الأولوية. بقدر كمان يحدّدها يدوي مع سبب أو يطلب تحليل جديد لو وصل دليل إضافي. استبعاد الاقتراح ما برفض البلاغ.')

page(3,45,'','Could these reports describe the same pothole?','Department head or admin　 /　 Report › Links and possible duplicates　 /　 Example',
pair(pic(streetGrid()),stack(div('',tag('Earlier report　 /　 18 days ago')+ar('الإسفلت مكسّر عند البوابة الجنوبية.')),
div('',tag('Current report　 /　 Today')+ar('حفرة عند ممر السوق.')),
div('',h('Why compare them?')+p('The pins are 30 metres apart. Both reports concern roads. AI spots similar descriptions even when the words differ.'))))+
tip('Finding the earlier report can prevent a second visit for the same job.'),
app+'duplicates.py · '+portal+' · SRS §8.11',
'قبل الإسناد، خلّينا نسأل هل في بلاغ سابق عن الحفرة؟ واحد كتب «الإسفلت مكسّر عند البوابة الجنوبية»، والثاني كتب «حفرة عند ممر السوق». البحث عن كلمة حفرة لحالها ممكن يضيّع البلاغ الأول. نموذج إي فايف بقارن المعنى حتى لو الكلمات مختلفة. النقطتين بينهم ثلاثين متر بالتمثيل، والفئة طرق، وبين البلاغين ثمانطعش يوم. خلّينا نشوف كيف طلع البلاغ السابق ضمن المرشحين.')

page(3,85,'ai','How does Balagh find possible duplicates?','Duplicate detection　 /　 Example using the default settings　 /　 The score ranks matches',
pair(div('scorecard',bar('Example match','77 / 100')+
 [['Meaning',24,30],['Shared words',10,20],['Distance',16,20],['Category',15,15],['Time',12,15]].map(([name,value,max],i)=>build(i,'<span>'+name+'</span><div><i style="width:'+value/max*100+'%"></i></div><b>'+value+' / '+max+'</b>','signal')).join('')),
points(['search','Find earlier reports','Look back 90 days for the same category or a shared department.'],
 ['link','Compare five clues','AI compares meaning when available. Balagh also checks words, distance, category and time.'],
 ['pin','Show the strongest matches','Nearby reports with similar wording come first. Staff see up to eight matches.']))+
tip('A score of 77 passes the default cutoff of 55. It tells staff which reports to compare.'),
app+'duplicates.py · SRS §8.11.2',
'بنبدأ ببلاغات سابقة ضمن الصلاحيات، من نفس الفئة أو قسم مشترك. افتراضياً بنرجع تسعين يوم. بنستبعد المرفوض والمغلق كتكرار. افترضنا تشابه معنى ٨٠٪ فأخذ ٢٤ من ٣٠، وتشابه كلمات ٥٠٪ فأخذ ١٠ من ٢٠. المسافة ٣٠ من نطاق ١٥٠ متر بتعطي ١٦ نقطة، نفس الفئة ١٥، وفرق ١٨ يوم بعطي ١٢. المجموع ٧٧، وعتبة العرض الافتراضية ٥٥. هاي درجة ترتيب، ما بتعني احتمال التكرار ٧٧٪. لو غاب تحليل المعنى بنحسب من الأوزان المتوفرة.')

page(3,60,'navy','Duplicate, related or separate?', 'Department head or admin　 /　 Under review › Links and possible duplicates › Record decision',
grid('1.15fr 1.05fr 1.65fr',['What the reviewer finds','Decision','What happens next'],
 ['Same pothole, still open','Confirm duplicate','Link the cases, close the newer report and notify the person who filed it.'],
 ['Road damaged again after a repair','Link without closing','Keep the new report open and show the earlier repair to the team.'],
 ['Different location or cause','Dismiss match','Keep both reports separate and set this suggestion aside.'])+
div('caseResult',tag('Market example')+h('The road was repaired here before. Staff link the reports and keep the new case open.')),
app+'staff/duplicates.py · '+portal+' · SRS §8.11.3',
'رئيس القسم أو الأدمن بقارن الموقع والصور والتاريخ وبسجّل السبب. لو نفس الحفرة ولسه في فريق شغّال عليها، بربط البلاغ الجديد بالأصلي وبغلق الجديد كمكرّر وبوصل إشعار لصاحبه. كل مواطن بحتفظ بسجله الخاص. لو حفرة ثانية ما إلها علاقة بنستبعد المطابقة. بمثالنا التصليح السابق انتهى، وفي ضرر جديد بنفس المنطقة. اخترنا ربط دون إغلاق عشان الفريق يعرف تاريخ المكان ويفحص الضرر الحالي.')

page(3,65,'mint','What does a report review decide?','Department head or admin　 /　 Report › Workflow and assignment',
div('choices',flow(['msg','Ask for details','If the location is unclear, request a new pin in Telegram.'],
 ['paper','Reject with a reason','If the issue falls outside municipal services, explain why to the citizen.'],
 ['ok','Accept the report','If the evidence is clear, select a department that handles this category.']))+
div('caseResult',tag('Market example　 /　 '+ref)+h('Accepted by the Roads Department　 →　 Assigned to an employee'))+
tip('Acceptance gives the department responsibility. Assignment puts the job in an employee’s queue.'),
workflow+' · FR-19–23 · '+portal,
'مراجعة البلاغ بتحدد إذا في شغل واضح ممكن نسلّمه للموظف. فحصنا التصنيف والمكان والدليل والأولوية والتكرار. لو نقص إشي بنطلبه، ولو ما بنقدر نقبل بنعطي المواطن سبب واضح. في مثالنا الموقع واضح والبلاغ جديد، فرئيس القسم بقبل البلاغ وبختار قسم الطرق من الأقسام المتاحة حسب الفئة. بخطوة منفصلة بسند الشغل لموظف. لو تغيّرت المناوبة بقدر يعيد الإسناد مع سبب، وتظل الحالة نفسها.')

chapter(4,'How do we know the repair worked?',
 [['pic','Document the repair'],['ok','Verify the result'],['msg','Follow up with the citizen']],
 workflow+' · SRS §5',
 'صار في موظف مسؤول. رح نشوف شو بوثّق في الموقع، ومين بتأكد من النتيجة، وشو بقدر يعمل المواطن إذا رجعت المشكلة.')

page(4,55,'','How does the employee document the repair?','Assigned employee　 /　 Reports › Report details › Work and evidence',
pair(div('splitpic',div('',tag('Before')+pic(market()))+div('',tag('After')+pic(market(true))))+div('rail',tag('Public repair summary')+ar('عبّينا الحفرة وسوّينا سطح الشارع جنب الممر.')),
points(['clock','Start work','The employee marks the assigned job In progress.'],['msg','Coordinate with the team','Use internal notes for staff. Request missing details from the citizen via Telegram.'],['pic','Record the repair','Write a resolution note, add required proof and mark the report Resolved.']),'1.13fr 1fr')+
tip('The citizen sees the public summary. The department head checks the repair evidence.'),
workflow+' · '+portal+' · FR-26–27',
'الموظف بفتح البلاغ المسند إله وببدأ التنفيذ. لو احتاج تنسيق داخلي بضيف ملاحظة للفريق. ولو احتاج توضيح من المواطن بطلب معلومات من خلال النظام. بعد المعاينة الفريق عبّى الحفرة وسوّى سطح الشارع، والموظف وثّق الشغل وسجّل النتيجة وكتب ملخص للمواطن. صور قبل وبعد بتصير إلزامية إذا الفئة بتطلبها. بعد تسجيل الحل بننتقل للتحقق.')

page(4,45,'navy','Why does “Resolved” still need a review?','Department head or admin　 /　 Overview › Verification › Report',
svg(1440,386,
 wire('M323 193H486M884 193H986V87H1079M986 193V299H1079',mint)+L('M468 179l16 14-16 14M1062 74l15 13-15 13M1062 286l15 13-15 13',mint,4)+
 [[0,115,323,'Resolved','Employee reports a fix','#25507e'],[486,115,398,'Department head','Checks notes and evidence',yellow],[1080,9,360,'Closed','Repair verified',mint],[1080,221,360,'In progress','More work needed','#ffc2a3']].map(([x,y,w,a,b,c],i)=>step(i,G(x,y,R(0,0,w,156,c,21)+T(w/2,66,a,35,i?night:white,730)+T(w/2,112,b,26,i?night:white,515)))).join('')+
 T(982,59,'Pass',23,mint)+T(977,347,'Return',23,yellow))+
tip('If the patch is uneven, the reviewer explains the problem and returns the job to the employee.'),
workflow+' · FR-27 · SRS Table 5.2',
'تم الحل معناها إن الموظف وثّق انتهاء الشغل. هسا رئيس القسم أو الأدمن بقارن الملخص مع الدليل. لو الترقيعة مش مستوية برجع البلاغ لقيد التنفيذ وبوضّح السبب. إذا تأكد إن سطح الشارع صار مستوي بسجّل التحقق وبغلقه. هيك صار في شخص مسؤول عن تنفيذ الشغل وشخص مسؤول عن قبول النتيجة.')

page(4,60,'mint','How can the citizen check the result?','Citizen　 /　 Telegram › My reports › Private tracking website',
pair(frame('My reports　 /　 '+ref,rows(['Report received','Submitted'],['Work started','In progress'],['Repair recorded','Resolved'],['Municipality verified','<span class="green">Closed</span>'])+p('Selected updates from the citizen’s timeline.'),'clock'),
points(['msg','Get updates','Telegram sends updates. A one-time link opens a private timeline and map.'],['ok','Rate the service','After verified closure, rate the service out of five and leave a comment.'],['link','Request reopening','If the pothole returns, ask for a new visit. A department head or admin decides.']))+
tip('The report number identifies the case. A private session protects the citizen’s history.'),
'frontend/src/tracking.tsx · '+app+'citizen.py · FR-28, FR-32–39',
'المواطن بوصله إشعار على تيليغرام. من بلاغاتي بفتح رابط مؤقت لمرة واحدة وبشوف على الموقع حالته والخريطة والتاريخ وملخّص الحل. الملاحظات الداخلية والاقتراحات بتضل للفريق. بعد الإغلاق المتحقق بقدر يقيّم ويعلّق. لو رجعت المشكلة بعد الحل أو الإغلاق المتحقق، بقدر يطلب إعادة الفتح. رئيس القسم أو الأدمن براجع الطلب، وإذا وافق برجع للتنفيذ.')

page(4,50,'','How the eight report statuses fit together','Workflow　 /　 Eight statuses　 /　 Assignment is tracked separately',
svg(1440,391,
 wire('M340 153V66H500M340 236V320H233M1100 239V319H845V239',blue)+L('M483 53l15 13-15 13M248 306l-15 14 15 14M831 252l14-14 14 14',blue,4)+
 step(2,R(500,22,343,88,'#ffdc89',14)+T(671,77,'Needs information',28,night)+T(872,74,'Citizen replies in Telegram',26,night,540,'start'))+
 step(3,R(0,276,232,88,'#ffc3a9',14)+T(116,330,'Rejected',27,night)+T(372,330,'Give a reason',26,night,540,'start')+T(972,363,'Return for work or approve reopening',24,blue))+
 ['Submitted','Under review','Accepted','In progress','Resolved','Closed'].map((a,i)=>step(i*.5,G(i*246,153,(i?arrow(-32,43,-9,blue):'')+R(0,0,209,86,i===5?teal:night,15)+T(104,53,a,25,white)))).join(''))+
tip('The market report followed the middle line. The history records who changed each status and when.'),
'SRS §5 · '+workflow+' · docs/DECISIONS.md',
'اقرؤوا الخط بالنص أولاً. جديد، قيد المراجعة، مقبول، قيد التنفيذ، تم الحل، مغلق. وعنا حالتين إضافيات، انتظار معلومات والرفض مع السبب. الرسم بيوضّح أهم المسارات. طلب التفاصيل متاح كمان أثناء التنفيذ. لو انرفض البلاغ، مسؤول البلدية وحده بقدر يرجعه للمراجعة مع سبب. الإغلاق إله أسباب مختلفة، منها التحقق والتكرار والإغلاق الإداري. الإغلاق التلقائي لعدم الرد خيار منفصل وما بنفترض إنه مفعّل. بعد ما فهمنا البلاغ، شو لو المواطن بده يسأل عن خدمة بس؟')

chapter(5,'Where do the answers come from?',
 [['book','Public and staff questions'],['search','Search by words and meaning'],['shield','Check sources and permissions']],
 'SRS §8.10 · '+team+'Library.tsx',
 'هسا ننتقل من بلاغ بدّه إصلاح لسؤال بدّه معلومة. كيف بنلاقي الجواب رغم اختلاف صياغة السؤال؟ وليش ما بتظهر تعليمات الموظفين للمواطن؟')

page(5,55,'ai','Which sources can each assistant use?','Citizen　 /　 Telegram › Ask the Municipality　　　 Staff　 /　 Staff portal › Staff assistant',
pair(stack(tag('Citizen　 /　 Public guides only'),frame('Telegram · Ask the Municipality',div('rail',ar('كيف بعرف وين وصل بلاغي؟')+ar('افتح «بلاغاتي» على تيليغرام، واضغط على رابط المتابعة الخاص فيك.'))+div('citation','Example · Citizen guide, v1 · Tracking'),'msg'),p('The citizen can resume a draft after asking.')),
stack(tag('Employee　 /　 Staff guidance'),frame('Staff assistant',div('rail',ar('شو أوثّق بموقع الحفرة؟')+ar('وثّق حالة الشارع قبل الإصلاح وبعده، واكتب شو تغيّر بالموقع.'))+div('citation','Example · Field guide, v2 · Evidence'),'book'),p('Staff see only guides they can access.')))+
tip('The assistants help people find the right instructions. Neither can change a report.'),
team+'Library.tsx · '+app+'knowledge/service.py · FR-55–58',
'لما المواطن يسأل كيف أتابع الطلب، المساعد بشرح الخطوات من دليل عام وبرفق المصدر. ولو كان بنص مسودة بقدر يرجع يكمّلها. إذا السؤال عن الحالة الفعلية بنرجع لبلاغاتي. الموظف بالمقابل بسأل عن توثيق المعاينة من مساعد الموظفين، وبشوف المقاطع المسموحة إله. الأمثلة والمراجع اللي عالشاشة للتوضيح. ما في داعي يفتّش الشخص بملف كامل حتى يلاقي فقرة، وبقدر يراجعها بنفسه.')

page(5,65,'navy','How does AI find an answer people can check?','Both assistants　 /　 Retrieval-augmented generation (RAG)　 /　 Illustrative search',
paper(pair(div('',tag('Citizen question')+ar('كيف بعرف وين وصل بلاغي؟')),div('',tag('Guide heading')+ar('متابعة حالة الطلب'))))+
flow(['shield','Limit access','Search only active guides this person can read.'],['search','Find the passage','Match exact words and similar meanings, even across different phrasing.'],['book','Cite the source','AI drafts an answer. Balagh checks its sources and withholds unsupported answers.'])+
tip('The citizen can ask in everyday Arabic and still find the formal instructions.'),
app+'knowledge/service.py · docs/ARCHITECTURE.md · SRS §8.10',
'المواطن سأل «كيف بعرف وين وصل بلاغي؟» والعنوان الرسمي ممكن يكون «متابعة حالة الطلب». بنحدد أولاً أي وثائق بتخص السائل. بنستخدم بحث بالكلمات، ومعه نموذج إي فايف محلي بقارن المعنى، وبندمج الترتيب. بنمرّر المقاطع المناسبة المسموح فيها للنموذج عشان يصيغ جواب ويختار معرّفات الأدلة. التطبيق برجع للنص الأصلي وبفحص المصدر قبل العرض. هاي طريقة الاسترجاع مع التوليد، أو راغ. إذا ما في سند كافي بنحكي إنه ما عنا معلومة موثوقة. طيب مين بضمن إنه الدليل اللي بنبحث فيه محدث؟')

page(5,50,'','Who keeps the answers up to date?','Admin　 /　 Staff assistant › Manage editions　 /　 Approved sources only',
flow(['paper','Prepare','The admin imports text, Markdown or text from a PDF.'],['person','Review','Check the title, audience, sections and expiry date.'],['ok','Approve','The system indexes the new edition and makes it searchable when ready.'],['book','Retire','Withdraw an outdated edition to stop using it in new answers.'])+
div('panel',pair(div('',h('Public guide')+p('Citizens can find published service instructions.')),div('',h('Internal guide')+p('Staff see permitted excerpts. Only approved guidance can go to the hosted model.')))),
team+'Library.tsx · docs/DECISIONS.md · SRS §8.10.5',
'هون دور الأدمن في إدارة الإصدارات. بيفتح مساعد الموظفين، وبختار إدارة الإصدارات. بقدر يدخل نص أو يستخرج نص ملف بي دي إف على جهازه. براجع ترتيب الصفحات والجهة اللي رح تشوف الدليل وتاريخ الصلاحية، وبعد الاعتماد بتبدأ الفهرسة. لما النسخة الجديدة تصير جاهزة بتحل مكان السابقة. سحب النسخة بوقف استخدامها. بنميّز بين الإرشادات الداخلية اللي مسموح بتوليد جواب منها وبين مستندات القسم اللي بنعرض مقتطفاتها محلياً. نفس الأدمن كمان بضبط طريقة توزيع البلاغات.')

chapter(6,'How does the admin help the team?',
 [['gear','Assign roles and departments'],['clock','Set service deadlines'],['chart','Find clusters of road reports']],
 'SRS §§4.6–4.7, 8.12 · '+team+'Analytics.tsx',
 'شفنا بلاغ واحد. هسا بنطلع على مستوى القسم والبلدية. مين بحدّد وقت المراجعة؟ وين بتتجمّع بلاغات الطرق؟ وكيف بنحدد مسؤولية كل قسم؟')

page(6,70,'mint','How does a report reach the right team?','Admin　 /　 Municipality administration › Departments, staff and categories',
pair(frame('Service settings　 /　 Example',rows(['Category','Roads'],['Responsible team','Roads Department'],['Review target','4 hours'],['Resolution target','24 hours']),'gear'),
points(['person','Manage access','The admin creates accounts, assigns roles and departments, and disables old accounts.'],['hall','Connect services to teams','Each category has a list of departments that can accept it.'],['clock','Set time targets','Each category has targets for review and resolution. Overdue work appears in the queue.']))+
tip('The admin sets the targets. The department head can see which reports need attention.'),
team+'Admin.tsx · FR-43, FR-45–50',
'ليش ظهر بلاغ الحفرة بقائمة قسم الطرق؟ الأدمن بربط الفئة بالقسم وبحدد صلاحيات الحسابات. وفي هدف للمراجعة وهدف للحل. الأرقام هون مثال افتراضي، أربع ساعات للمراجعة وأربع وعشرين ساعة للحل. لو تجاوز البلاغ الموعد المناسب بظهر ضمن المتأخر. بس لو في بلاغات كثيرة عن نفس الشارع، كيف بنعرف وين نركّز؟')

page(6,95,'','Where should the Roads Department look first?','Department head or admin　 /　 Analytics › Questions　 /　 Illustrative map, one week',
pair(stack(div('',tag('Department head　 /　 Roads')+ar('وين بتتركّز بلاغات الطرق هالأسبوع؟')),pic(streetGrid(true))),
points(['chart','Ask in everyday Arabic','AI suggests grouping reports by area. Staff check the dates and category.'],
 ['pin','Read the map','Balagh counts reports with map pins. The darkest area has nine.'],
 ['link','Check before sending a crew','Compare the pins and photos. Several reports may describe one pothole.']),'0.88fr 1.12fr')+
tip('Start with the nine reports near the market. Check how many separate repairs they need.'),
app+'staff/analytics.py · '+team+'Analytics.tsx · SRS §8.12',
'رئيس قسم الطرق بسأل «وين بتتركّز بلاغات الطرق هالأسبوع؟». النظام ممكن يقترح التجميع حسب الموقع، ورئيس القسم بأكّد المقياس والفترة والفئة. قاعدة البيانات بتحسب من البلاغات المسموحة اللي إلها إحداثيات، وبتظهر المنطقة من ثلاث بلاغات. بالمثال تسعة حول السوق. قبل ما نبعث فريق، بنقارن البلاغات لأن أكثر من مواطن ممكن يصوّر نفس الحفرة. ونقدر نقارن المدد والتأخير وعبء العمل والتقييمات ونصدّر النتائج. طيب لو خدمة الذكاء الاصطناعي توقفت، شو بصير بالبلاغ؟')

chapter(7,'How does Balagh keep working when AI is unavailable?',
 [['db','Save the report first'],['bolt','See how the AI tools work together'],['ok','Follow the repair back to the citizen']],
 'docs/ARCHITECTURE.md · SRS §§7, 12',
 'فصلنا حفظ البلاغ عن المهام اللي ممكن تتأخر. رح نشوف كيف النظام مبني، وشو دور كل نموذج، وبنرجع للمواطن اللي بلّغ عن الحفرة.')

page(7,80,'navy','What happens behind the screens?','Pilot architecture　 /　 The API checks access. PostgreSQL keeps the work queue.',
hardware()+tip('If AI is offline, staff can still review the saved text and photos. Queued work can resume later.'),
'docs/ARCHITECTURE.md · docs/DECISIONS.md · SRS §§7, 11–12',
'نقرأ من اليسار. تحديثات تيليغرام وواجهة رياكت بوصلوا لخادم فاست إيه بي آي على رندر. الخادم بيتحقق من مسار البوت أو جلسة المستخدم ومن صلاحية كل طلب. بنحفظ البلاغ وتاريخه ومهمة الإشعار مع بعض في بوستغرس، والملفات في تخزين خاص. العامل المستقل على الماك بيلتقط المهام المحفوظة وبيرجع يكمل بعد التوقف. خدمة تفريغ الصوت بتشتغل قبل التأكيد عشان المواطن يراجع، واختيار المقاييس الاختياري كمان من الخادم. بقية التحليل والأسئلة على العامل. لو تعذّر الإرسال ممكن نعيد المحاولة، وممكن إشعار يتكرر لو وصل قبل تسجيل نجاحه. شو دور كل نموذج في هاي البنية؟')

page(7,100,'ai modelRows','How do the AI tools work together?','AI features　 /　 E5 runs locally. Groq hosts the other models. Staff decide what to do.',
grid('.91fr 1.34fr 1.95fr',['Feature','Model or method','How it helps'],
 ['Voice notes','Whisper Large V3 Turbo','The citizen checks the Arabic transcript.'],
 ['Photo analysis','Qwen3.8-27B','A caption highlights the nearby crossing.'],
 ['Report analysis','GPT-OSS 20B','Summarizes the text, photo captions and location. Suggests a team and priority.'],
 ['Duplicate detection','Multilingual E5 Small + rules','Compares meaning, words, distance, category and time to find similar reports.'],
 ['Guide search and answers (RAG)','E5 + keyword search + GPT-OSS 120B','Finds approved passages and cites the source so readers can check the answer.'],
 ['Analytics','GPT-OSS 20B + database','AI suggests a measure. The database counts the reports.'] ),
app+'processing/groq.py · '+app+'knowledge/model.py · '+app+'analysis/service.py · '+app+'duplicates.py · '+app+'staff/analytics.py',
'كل صف هون بجاوب شو عملنا بالنموذج. ويسبر حوّل صوت المواطن لنص راجعه بنفسه. كيوين وصف الصورة وبيّن الممر. نموذج العشرين مليار لخّص النص والموقع وأوصاف الصور واقترح الفئة والقسم والأولوية. للتكرار استخدمنا إي فايف لمقارنة المعنى مع الكلمات والمسافة والوقت والفئة، والقرار للمراجع. وبمسار راغ استرجعنا مقاطع مسموحة بالكلمات والمعنى، ونموذج المئة وعشرين مليار صاغ جواب بمصدر بنفحصه. بالإحصاءات النموذج بقترح المقياس وقاعدة البيانات بتحسب. النماذج جاهزة، وإحنا ربطناها بالصلاحيات والمراجعة.')

page(7,40,'ocean','The pothole is fixed. Who can see the result?','Live walkthrough　 /　 Telegram → My reports → Department head → Employee → Admin',
pair(pic(market(true)),stack(tag('Report '+ref+'　 /　 Closed'),big(ar('حدا إجا يصلّحها؟')),p('The citizen sees the verified repair. The department can trace who did the work.'),p('AI flagged the crossing and found a similar report. The department checked the evidence and the crew repaired the road.')))+
tip('Let’s follow the same reference across the screens.'),
'website-walkthrough-ar.md · defense-ar.md',
'نرجع لنفس المكان. الحفرة اللي كانت جنب ممر المشاة صارت رقعة مستوية. المواطن قدّم بلاغ من تيليغرام، والتحليل لفت نظر القسم للممر ولبلاغ قديم قريب. المراجعة وضّحت إن في ضرر جديد. الموظف وثّق الإصلاح ورئيس القسم تحقّق، والمواطن قدر يشوف النتيجة. هسا خلّينا نفتح نفس الرقم ونشوف شو بظهر لكل دور.')
