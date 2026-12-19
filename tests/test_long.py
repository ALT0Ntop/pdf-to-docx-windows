"""Exercise the streaming path with a real, multi-page PDF and a real DOCX."""
from pathlib import Path
from tempfile import TemporaryDirectory
import json
import subprocess
import sys
from time import monotonic
from zipfile import ZipFile
from xml.etree import ElementTree as ET
import pymupdf

root = Path(__file__).resolve().parents[1]
n = int(sys.argv[1]) if len(sys.argv)>1 else 1205
with TemporaryDirectory() as work:
    src = Path(work)/"Большая книга.pdf"
    dst = src.with_suffix(".docx")
    with pymupdf.open() as pdf:
        for i in range(n):
            page = pdf.new_page(width=595, height=842)
            page.insert_text((32,42), f"Chapter marker {i:05d}")
            if '--dense' in sys.argv:
                page.insert_text((32,175), ('Sample body text for a long technical handbook with multiple lines of editable content.'+chr(10))*38, fontsize=10)
            if i % 100 == 0:
                page.draw_rect((25,75,180,145), color=(1,0,0),fill=(0,0,1))
        pdf.save(src)
    if "--large" in sys.argv:
        # Use uncompressed metadata to cross the old input-size threshold.
        with pymupdf.open(src) as pdf:
            pdf.set_xml_metadata("<book>"+"x"*(65*1024*1024)+"</book>")
            pdf.saveIncr()
        assert src.stat().st_size>64*1024*1024
    start = monotonic()
    p = subprocess.run([sys.executable, "-I", "-B", str(root/"digital_preview.py"),
                        str(src), "--output", str(dst)], capture_output=True, timeout=600)
    assert p.returncode==0, p.stderr[-1500:]
    info=json.loads(p.stdout)
    assert info["pages"]==n and info["editable_pages"]==n, info
    with ZipFile(dst) as z:
        assert z.testzip() is None
        doc=ET.fromstring(z.read("word/document.xml"))
        ns="{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
        assert len(list(doc.iter(ns+"sectPr")))==n
        labels=[t.text for t in doc.iter(ns+"t") if (t.text or "").startswith("Chapter marker")]
        assert labels==[f"Chapter marker {i:05d}" for i in range(n)], labels[:3]
        rels={r.get("Id"):r.get("Target") for r in ET.fromstring(z.read("word/_rels/document.xml.rels"))}
        images=[e.get("{http://schemas.openxmlformats.org/officeDocument/2006/relationships}embed") for e in doc.iter() if e.tag.endswith(("}blip","}svgBlip"))]
        assert len(images)>=(n+99)//100
        assert all("word/"+rels[rid] in z.namelist() for rid in images)
    print(f"PASS {n} pages, {src.stat().st_size} input bytes, {len(images)} image references, {monotonic()-start:.1f} seconds")

