"""After export.mjs --powerpoint, package identical snapshots with real RTL notes."""
import json
from pathlib import Path
from zipfile import ZipFile
from xml.etree import ElementTree
from pptx import Presentation
from pptx.util import Inches, Pt
from pptx.enum.text import PP_ALIGN

base = Path(__file__).resolve().parent
frames = base / ".frames"
text = json.loads((frames / "text.json").read_text(encoding="utf-8"))
assert len(text) == 35 and sum(row[4] for row in text) == 1800
talk = Presentation()
talk.slide_width, talk.slide_height = Inches(13 + 1/3), Inches(7.5)
talk.core_properties.title = "Balagh | Municipal reporting and service management"
talk.core_properties.author = "Balagh"
talk.core_properties.subject = "Graduation defense"
for n, (title, clock, sources, arabic, seconds) in enumerate(text, 1):
    slide = talk.slides.add_slide(talk.slide_layouts[6])
    picture = slide.shapes.add_picture(str(frames / f"{n}.png"), 0, 0,
                                       width=talk.slide_width, height=talk.slide_height)
    picture.name = title
    picture._element.nvPicPr.cNvPr.set("descr", title + " — " + arabic)
    notes = slide.notes_slide.notes_text_frame
    notes.clear()
    head = notes.paragraphs[0]
    head.text = f"{n:02}   /   {clock}    {title}"
    head.font.size = Pt(12)
    head.font.bold = True
    body = notes.add_paragraph()
    body.text = arabic
    body.font.size = Pt(15)
    body.font.name = "Arial"
    body.alignment = PP_ALIGN.RIGHT
    body._p.get_or_add_pPr().set("rtl", "1")
    body.space_before = Pt(8)
    foot = notes.add_paragraph()
    foot.text = sources
    foot.font.size = Pt(10)
    foot.space_before = Pt(8)
out = base / "Balagh.pptx"
talk.save(out)
copy = Presentation(out)
assert len(copy.slides) == len(text)
for n, s in enumerate(copy.slides, 1):
    assert s.shapes[0].image.blob == (frames / f"{n}.png").read_bytes()
    assert text[n-1][3] in s.notes_slide.notes_text_frame.text
    assert s.shapes[0].image.size == (1600, 900)
with ZipFile(out) as z:
    assert z.testzip() is None
    for entry in z.namelist():
        if entry.endswith((".xml", ".rels")):
            ElementTree.fromstring(z.read(entry))
print(f"{len(text)} slides and Arabic notes verified, image data matches browser output")

