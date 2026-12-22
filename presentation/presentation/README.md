# بلاغ | عرض المشروع

[افتح العرض في المتصفح](index.html) أو اعرضه في [PowerPoint](Balagh.pptx). للعرض الثابت استخدم [PDF](Balagh.pdf). جميع النسخ تعمل دون اتصال. العرض فيه ٣٥ شريحة موزّعة على ٧ أجزاء. مدته المقترحة ٣٠ دقيقة، وبعدها جولة منفصلة مدتها ست دقائق.

## قبل العرض

- راجع [دليل الإلقاء المصوّر](Speaker-guide-AR.pdf). كل صفحة فيها ثلاث شرائح مع توقيت ونص مقترح باللهجة الفلسطينية. [الملاحظات النصية](speaker-notes.md) تتضمن مراجع الكود والمتطلبات أيضاً.
- جهّز [جولة تيليغرام والموقع](website-walkthrough-ar.md) وراجع [أسئلة المناقشة](defense-ar.md). الجولة الحية تتطلب جلسات تجريبية صالحة.
- في Chrome استخدم شاشتين بوضع التوسيع. اضغط **P** لفتح نافذة الشرح على جهازك ثم شغّل المؤقّت منها. انقل العرض للجمهور واضغط **F** لملء الشاشة. الأسهم والمسافة للتنقل، **O** للفهرس والتوقيت، **Esc** لإغلاقه، و**Home** للبدء. زر **N** يعرض الملاحظات أمام الجمهور، فاستخدمه في التدريب فقط.
- في PowerPoint استخدم Presenter View. صفحات العرض صور ثابتة بدقة 1600 × 900 للحفاظ على شكل الخطوط والرسومات. ملاحظات الإلقاء قابلة للتعديل. الحركة متاحة في نسخة المتصفح.

## خريطة العرض

| الوقت | الشرائح | الفكرة |
| --- | --- | --- |
| 00:00–04:20 | [1–5](index.html#1) | شو بلاغ؟ [المشكلة والحل ودور الذكاء الاصطناعي](index.html#2) و[مثال البلاغ](index.html#3) و[خريطة النظام](index.html#4) ومسؤوليات الأدوار الأربعة |
| 04:20–07:55 | [6–10](index.html#6) | كيف المواطن بقدّم بلاغ؟ الكتابة أو تسجيل الصوت، وإضافة الصور والموقع والتأكيد |
| 07:55–16:15 | [11–19](index.html#11) | شو بيضيف التحليل؟ كيف يراجع رئيس القسم الأولوية والتكرار قبل قبول البلاغ وإسناده؟ |
| 16:15–20:00 | [20–24](index.html#20) | كيف الموظف بوثّق الإصلاح؟ التحقق والمتابعة والتقييم وإعادة الفتح |
| 20:00–23:05 | [25–28](index.html#25) | من وين بيجي الجواب؟ أسئلة الجمهور والموظفين والبحث بالمصادر وإدارة الإصدارات |
| 23:05–26:05 | [29–31](index.html#29) | شو بيعمل الأدمن؟ ربط الفئات بالأقسام، مواعيد الخدمة وتجمّع البلاغات حول السوق |
| 26:05–30:00 | [32–35](index.html#32) | شو بصير لو توقفت خدمة؟ البنية التقنية وأدوار النماذج والعودة للمواطن |

## أسئلة سريعة أثناء النقاش

| إذا سألوك | انتقل إلى |
| --- | --- |
| من يشاهد البلاغ ومتى؟ | [الأدوار](index.html#5) و[قائمة القسم](index.html#12) و[متابعة المواطن](index.html#23) |
| كيف يصف المواطن الحفرة؟ | [كتابة أو صوت ثم صور اختيارية](index.html#8) و[تأكيد البلاغ](index.html#9) |
| شو الفرق بين التحليل والمراجعة؟ | [ملخص واقتراحات](index.html#13) ثم [الصورة](index.html#14) و[قرار الأولوية](index.html#15) و[قرار قبول البلاغ](index.html#19) |
| كيف نعرف إذا البلاغ مكرر؟ | [بلاغان عن نفس المكان](index.html#16) و[حساب الدرجة](index.html#17) و[قرارات الربط الثلاثة](index.html#18) |
| ما الفرق بين تم الحل ومغلق؟ | [التحقق](index.html#22) و[مسار الحالات](index.html#24) |
| كيف يفهم المساعد اللهجة؟ | [البحث بالكلمات والمعنى](index.html#27) |
| هل تسعة بلاغات تعني تسع حفر؟ | [سؤال رئيس القسم وخريطة السوق](index.html#31) |
| ماذا لو توقّفت خدمة خارجية؟ | [البنية التقنية](index.html#33) و[دور كل نموذج](index.html#34) |

## Local presentation record · 21 December 2026

The 35-slide edition follows a fictional pothole by a pedestrian crossing at the south market gate. The opening links each reporting problem to a solution and maps the Telegram bot, AI support, staff portal and private tracking. The first chapter opens with a three-scene story. Six short introductions frame the remaining chapters. The examples and questions are in Arabic. Citizens may attach up to three photos or skip them. Slide 14 illustrates image analysis using a single example. Slide 34 connects voice, vision, report analysis, duplicate detection, RAG and analytics to their models. The screens, sample citations, match inputs, map counts and times are illustrations. The worked duplicate example uses the default settings from backend/src/balagh/duplicates.py. The deck describes features where enabled. Project evidence comes from local source at `25c324d`, SRS v3.5 §§3–8, 11–12 and 15, and the dated 16–20 December entries in `docs/PROGRESS.md`. Live services were not exercised for this presentation. Earlier versions are kept in [the local archive](archive/pothole-39.zip).

Edit `slides.js` for script, timing and content, `art.js` for diagrams, `style.css` for layout, `show.js` and `template.html` for playback, and `rehearsal.js` for the printed Arabic guide. Local font files and licenses are in `assets/`. Regenerate from the repository root with Node 22+, Chrome and uv. Set `CHROME` if the browser is outside the standard macOS location.

```sh
node presentation/export.mjs --powerpoint
uv run --no-project --with python-pptx==1.0.2 python presentation/powerpoint.py
```

The exporter checks navigation, presenter controls, timing, viewport fit and slide bounds. It writes the standalone browser deck, both PDFs, speaker notes, preview sheets and temporary frames. The PowerPoint exporter compares every frame and Arabic note with the packaged slides. Rehearse the talk with the intended projector before the live walkthrough.
