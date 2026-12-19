"""Word vector drawing tiles with unchanged PNG fallback layout."""
import hashlib
from lxml import etree

from docx.opc.constants import RELATIONSHIP_TYPE as RT
from docx.opc.packuri import PackURI
from docx.parts.image import ImagePart

SVG = "http://www.w3.org/2000/svg"
OFFICE_SVG = "http://schemas.microsoft.com/office/drawing/2016/SVG/main"
SVG_EXTENSION = "{96DAC541-7B7A-43D3-8B79-37D633B846F1}"
DML = "http://schemas.openxmlformats.org/drawingml/2006/main"
REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"


class VectorPage:
    def __init__(self, page):
        root = etree.fromstring(page.get_svg_image(text_as_path=False).encode("utf-8"),
                                parser=etree.XMLParser(resolve_entities=False, no_network=True))
        for node in root.iter(f"{{{SVG}}}text"):
            node.getparent().remove(node)
        self.root = root

    def crop(self, rect):
        if rect.is_empty:
            return None
        # The MuPDF SVG viewport is the page's rotated coordinate space.
        # Explicit rectangular viewBox scales nothing: intrinsic aspect matches.
        r = self.root
        r.set("width", f"{rect.width:.6f}pt")
        r.set("height", f"{rect.height:.6f}pt")
        r.set("viewBox", " ".join(f"{n:.6f}" for n in (rect.x0, rect.y0, rect.width, rect.height)))
        r.set("overflow", "hidden")
        return etree.tostring(r, encoding="utf-8")


class VectorPictures:
    def __init__(self, document, total_cap=32 * 1024 * 1024, tile_cap=512 * 1024):
        self.part = document.part
        self.total_cap = total_cap
        self.tile_cap = tile_cap
        self.total = 0
        self.ids = {}

    def add(self, inline, payload):
        """Attach the SVG to an already-created CT_Inline PNG picture."""
        if not payload or len(payload) > self.tile_cap:
            return False
        digest = hashlib.sha256(payload).digest()
        rid = self.ids.get(digest)
        if rid is None:
            if self.total + len(payload) > self.total_cap:
                return False
            ident = len(self.ids) + 1
            rid = f"rIdDotPdfVector{ident}"
            image = ImagePart(PackURI(f"/word/media/dotpdf-vector-{ident}.svg"),
                              "image/svg+xml", payload)
            self.part.rels.add_relationship(RT.IMAGE, image, rid)
            self.ids[digest] = rid
            self.total += len(payload)
        blip = next(inline.iter(f"{{{DML}}}blip"))
        extensions = blip.find(f"{{{DML}}}extLst")
        if extensions is None:
            extensions = etree.SubElement(blip, f"{{{DML}}}extLst")
        ext = etree.SubElement(extensions, f"{{{DML}}}ext", uri=SVG_EXTENSION)
        node = etree.SubElement(ext, f"{{{OFFICE_SVG}}}svgBlip", nsmap={"asvg": OFFICE_SVG})
        node.set(f"{{{REL}}}embed", rid)
        return True
