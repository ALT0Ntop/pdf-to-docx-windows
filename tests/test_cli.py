"""Synthetic tests for the public entry point. PDF fixtures are never stored in git."""
from pathlib import Path
from hashlib import sha256
from zipfile import ZipFile
from struct import pack
from xml.etree import ElementTree as XML
import subprocess
import json
import uuid
import sys
import tempfile
import unittest
import zlib
import pymupdf

CLI = Path(__file__).resolve().parents[1] / "digital_preview.py"

def png(width, height, rgb):
    def chunk(name, data):
        return pack("!I", len(data)) + name + data + pack("!I", zlib.crc32(name + data))
    header = pack("!2I5B", width, height, 8, 2, 0, 0, 0)
    rows = (b"\0" + bytes(rgb) * width) * height
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) + chunk(b"IDAT", zlib.compress(rows)) + chunk(b"IEND", b"")

def coverage(page):
    area = page.rect.get_area()
    boxes = [(pymupdf.Rect(block["bbox"]) & page.rect) for block in page.get_image_info(xrefs=False)]
    assert len(boxes) == 2 and not boxes[0].intersects(boxes[1])
    return [b.get_area() / area for b in boxes]

class DigitalPreviewTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.pdf = self.root / "sample input.pdf"
        self.docx = self.root / "result.docx"

    def run_cli(self):
        return subprocess.run(
            [sys.executable, "-I", "-B", str(CLI), str(self.pdf), "--output", str(self.docx)],
            capture_output=True, timeout=30,
        )

    def assert_no_stage(self):
        self.assertFalse(list(self.root.glob(".alton-*")))

    def test_native_text_and_small_raster(self):
        with pymupdf.open() as pdf:
            page = pdf.new_page(width=400, height=240)
            page.insert_text((32,42), "Editable text with small artwork.", fontsize=12)
            page.insert_image(pymupdf.Rect(34,75,118,129), stream=png(84, 54, (20, 40, 100)))
            pdf.save(self.pdf)
        source = sha256(self.pdf.read_bytes()).digest()
        done = self.run_cli()
        self.assertEqual(done.returncode, 0, done.stderr)
        with ZipFile(self.docx) as z:
            xml = XML.fromstring(z.read("word/document.xml"))
            w = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
            self.assertIn("Editable text with small artwork.", [p.text for p in xml.iter(w+"t")])
            self.assertTrue(any(f.startswith("word/media/") for f in z.namelist()))
        previous = sha256(self.docx.read_bytes()).digest()
        self.assertEqual(self.run_cli().returncode, 1)
        self.assertEqual(sha256(self.docx.read_bytes()).digest(), previous)
        self.assertEqual(sha256(self.pdf.read_bytes()).digest(), source)
        self.assert_no_stage()

    def test_visible_link_is_plain_text(self):
        self.pdf = self.root / "Лекция № 1 & 2.pdf"
        with pymupdf.open() as pdf:
            page = pdf.new_page()
            page.insert_text((32,42), "Link caption")
            page.insert_link(dict(kind=pymupdf.LINK_URI, uri="https://example.org/",
                                  **{"from": pymupdf.Rect(30,26,130,45)}))
            pdf.save(self.pdf)
        done = self.run_cli()
        self.assertEqual(done.returncode, 0, done.stderr)
        with ZipFile(self.docx) as z:
            self.assertIn(b"Link caption", z.read("word/document.xml"))
            self.assertNotIn(b"example.org", z.read("word/_rels/document.xml.rels"))

    def test_mixed_pages_survive(self):
        with pymupdf.open() as pdf:
            pdf.new_page().insert_text((15,35),"Before")
            pdf.new_page()
            page=pdf.new_page()
            page.insert_text((32,42),"Rotated")
            page.set_rotation(90)
            page=pdf.new_page()
            page.insert_text((32,42),"Note")
            page.add_text_annot((140,45),"Marker")
            pdf.new_page().insert_text((15,35),"After")
            pdf.save(self.pdf)
        result=self.run_cli()
        self.assertEqual(result.returncode,0,result.stderr)
        self.assertEqual(json.loads(result.stdout)["visual_pages"],[3,4])
        from docx import Document
        doc=Document(self.docx)
        self.assertEqual(len(doc.sections),5)
        self.assertGreater(doc.sections[2].page_width,doc.sections[2].page_height)
        self.assertIn("Before",[p.text for p in doc.paragraphs])
        self.assertIn("After",[p.text for p in doc.paragraphs])
        with ZipFile(self.docx) as z:
            self.assertEqual(len([s for s in z.namelist() if s.startswith("word/media/")]),2)
        self.assert_no_stage()

    def test_cancel_no_partial_output(self):
        with pymupdf.open() as pdf:
            pdf.new_page().insert_text((15,35),"Sample")
            pdf.save(self.pdf)
        token=uuid.uuid4().hex
        name=Path(tempfile.gettempdir())/("ALTON-"+token)
        stop,log=name.with_suffix(".stop"),name.with_suffix(".log")
        stop.touch(exist_ok=False)
        try:
            result=subprocess.run([sys.executable,"-I","-B",str(CLI),str(self.pdf),"--output",str(self.docx),
                                   "--job",token],capture_output=True,timeout=30)
            self.assertEqual(result.returncode,3,result.stderr)
            self.assertIn("CANCEL",log.read_text("utf8"))
            self.assertFalse(self.docx.exists())
            self.assert_no_stage()
        finally:
            stop.unlink(missing_ok=True)
            log.unlink(missing_ok=True)

    def test_empty_page_rejected(self):
        with pymupdf.open() as pdf:
            pdf.new_page()
            pdf.save(self.pdf)
        self.assertNotEqual(self.run_cli().returncode, 0)
        self.assertFalse(self.docx.exists())

    def test_nearfull_raster_union_is_rejected(self):
        with pymupdf.open() as pdf:
            page = pdf.new_page(width=450, height=600)
            page.insert_image(pymupdf.Rect(3,8,224.5,592), stream=png(32,32,(220,65,75)), keep_proportion=False)
            page.insert_image(pymupdf.Rect(225.5,8,447,592), stream=png(32,32,(55,100,230)), keep_proportion=False)
            page.insert_text((36,65), "A tiny selectable header", fontsize=12)
            areas = coverage(page)
            self.assertTrue(all(x<.65 for x in areas))
            self.assertGreater(sum(areas), .95)  # real painted bounds, not requested placement rectangles
            pdf.save(self.pdf)
        source = sha256(self.pdf.read_bytes()).digest()
        rejected = self.run_cli()
        self.assertEqual(rejected.returncode, 1)
        self.assertIn(b"near-full-page raster coverage", rejected.stderr)
        self.assertFalse(self.docx.exists())
        self.assertEqual(sha256(self.pdf.read_bytes()).digest(), source)
        self.assert_no_stage()

if __name__ == "__main__":
    unittest.main()
