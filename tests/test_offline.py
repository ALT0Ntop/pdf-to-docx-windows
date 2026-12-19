"""Black-box test against a built Setup.exe without registering anything."""
from pathlib import Path
import os
import subprocess
import sys
import tempfile
from zipfile import ZipFile
from xml.etree import ElementTree as XML
import pymupdf

def main(setup):
    system = Path(os.environ["SystemRoot"])
    env = dict(os.environ, PATH=str(system/"System32"), PYTHONHOME="X:/missing",
               PYTHONPATH="X:/missing", PYTHONNOUSERSITE="1")
    def run(*args, expected=0):
        r = subprocess.run(list(map(str,args)), env=env, capture_output=True, timeout=160)
        if r.returncode != expected:
            raise RuntimeError((r.returncode,r.stdout[-500:],r.stderr[-1000:]))
        return r.stdout
    with tempfile.TemporaryDirectory() as tmp:
        folder=Path(tmp)/"Программа ALTON"
        msix=Path(tmp)/"Windows11.msix"
        run(setup,"--export-msix",msix)
        with ZipFile(msix) as package:
            assert package.testzip() is None
            manifest=XML.fromstring(package.read("AppxManifest.xml"))
            assert "PdfCommand.dll" in package.namelist()
            assert any(n.get("Type")==".pdf" for n in manifest.iter())
            cls=next(n for n in manifest.iter() if n.tag.endswith("}Class"))
            verb=next(n for n in manifest.iter() if n.tag.endswith("}Verb"))
            assert cls.get("Id")==verb.get("Clsid") and cls.get("Path")=="PdfCommand.dll"
        run(setup,"--extract",folder)
        run(setup,"--extract",folder,expected=1)
        py=folder/"runtime/python.exe"
        run(py,"-I","-B","-c","import sys,pathlib; assert all(pathlib.Path(p).is_relative_to(pathlib.Path(sys.executable).parent) for p in sys.path)")
        run(py,"-I","-B",folder/"digital_preview.py","--check")
        assert (folder/"Uninstall.exe").exists()
        with ZipFile(folder/"Source.zip") as src:
            assert {"engine/fixed_layout.py","Setup.cs","launcher/PdfDocxLauncher.cs","build.py"} <= set(src.namelist())
        pdf = Path(tmp)/"Лекция № 1 & 2.pdf"
        with pymupdf.open() as doc:
            page=doc.new_page()
            page.insert_text((42,60),"Тестовый документ",fontname="arial",fontfile=str(system/"Fonts/arial.ttf"))
            page.insert_text((42,95),"Web reference")
            page.insert_link({"kind":pymupdf.LINK_URI,"from":pymupdf.Rect(40,78,180,99),"uri":"https://example.org/"})
            doc.save(pdf)
        before = pdf.read_bytes()
        run(folder/"ALTON.exe","--quiet",pdf)
        first=pdf.with_suffix(".docx")
        previous=first.read_bytes()
        run(folder/"ALTON.exe","--quiet",pdf)
        assert before==pdf.read_bytes() and first.read_bytes()==previous
        for path in (first,pdf.with_name(pdf.stem+" (2).docx")):
            with ZipFile(path) as z:
                text="".join(XML.fromstring(z.read("word/document.xml")).itertext()).replace("\xa0"," ")
                assert "Тестовый документ" in text and "Web reference" in text, ascii(text)
                assert b"example.org" not in z.read("word/_rels/document.xml.rels")
        other=Path(tmp)/"next.pdf"
        other.write_bytes(before)
        broken=Path(tmp)/"broken.pdf"
        broken.write_bytes(b"not pdf")
        run(folder/"ALTON.exe","--quiet",broken,other,expected=1)
        assert not broken.with_suffix(".docx").exists()
        assert other.with_suffix(".docx").is_file()
        print("PASS: verified MSIX manifest and batch recovery")
        print("PASS: extract, existing folder, isolated runtime, source, Cyrillic, URI, repeat, original intact")

if __name__=="__main__":
    main(Path(sys.argv[1]).resolve())
