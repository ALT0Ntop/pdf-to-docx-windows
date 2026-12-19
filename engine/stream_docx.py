"""Write a Word package a page at a time, keeping only media IDs in RAM."""
import io
import shutil
import tempfile
from zipfile import ZipFile, ZIP_DEFLATED
from lxml import etree as ET

RELS = "word/_rels/document.xml.rels"
TYPES = "[Content_Types].xml"
DOC = "word/document.xml"
IMAGE = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/image"


class PageWriter:
    def __init__(self, path, doc):
        self.doc = doc
        self.media = {}
        self.xml = tempfile.TemporaryFile(dir=path.parent)
        self.zip = ZipFile(path, "w", ZIP_DEFLATED, compresslevel=4)
        buf = io.BytesIO()
        doc.save(buf)
        with ZipFile(buf) as template:
            self.rels = ET.fromstring(template.read(RELS))
            self.types = ET.fromstring(template.read(TYPES))
            for name in template.namelist():
                if name not in {RELS, TYPES, DOC}:
                    self.zip.writestr(name, template.read(name))
        self.xml.write(doc.part.blob.split(b"<w:body>", 1)[0] + b"<w:body>")

    def picture(self, rid, blob, suffix):
        target = "media/" + rid + "." + suffix
        self.zip.writestr("word/" + target, blob)
        ET.SubElement(self.rels, self.rels.tag.replace("}Relationships", "}Relationship"),
                      Id=rid, Type=IMAGE, Target=target)
        self.media[suffix] = "image/png" if suffix == "png" else "image/svg+xml"

    def flush_page(self, last):
        # The docx template has exactly one terminal sectPr. Earlier sections
        # belong in an empty paragraph; only the final one stays under body.
        body = self.doc.part.blob.split(b"<w:body>", 1)[1].split(b"</w:body>", 1)[0]
        content, tag, tail = body.rpartition(b"<w:sectPr")
        if not tag:
            raise RuntimeError("Word section missing")
        self.xml.write(content)
        if not last:
            self.xml.write(b"<w:p><w:pPr>")
        self.xml.write(tag + tail)
        if not last:
            self.xml.write(b"</w:pPr></w:p>")
        self.doc.element.body.clear_content()

    def finish(self):
        for ext, mime in self.media.items():
            if not any(n.get("Extension") == ext for n in self.types):
                self.types.insert(0, ET.Element(self.types.tag.replace("}Types", "}Default"),
                                                Extension=ext, ContentType=mime))
        self.zip.writestr(RELS, ET.tostring(self.rels, encoding="utf-8", xml_declaration=True))
        self.zip.writestr(TYPES, ET.tostring(self.types, encoding="utf-8", xml_declaration=True))
        self.xml.write(b"</w:body></w:document>")
        size = self.xml.tell()
        self.xml.seek(0)
        with self.zip.open(DOC, "w", force_zip64=size >= 2**31 - 1) as dest:
            shutil.copyfileobj(self.xml, dest, 1024 * 1024)

    def close(self):
        self.xml.close()
        self.zip.close()
