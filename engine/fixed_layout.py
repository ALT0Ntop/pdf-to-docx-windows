"""Local PDF → positioned editable DOCX. Does not change the PDF on disk."""
import argparse
import hashlib
import io
import os
import re
import sys
import tempfile
from zipfile import ZipFile
from xml.etree import ElementTree
from pathlib import Path
from collections import Counter
# Python runs in isolated mode; only permit local, installed application modules.
sys.path.insert(0,str(Path(__file__).resolve().parent))
import raster_guard
class UnsupportedRasterOverlay(ValueError):
    pass
def has_near_full_page_raster(page):
    try:
        clipped=raster_guard.clipped([rotate_bbox(page,i["bbox"]) for i in page.get_image_info(xrefs=False)],page.rect)
        return raster_guard.near_full(clipped,page.rect)
    except raster_guard.UnsafeRasterGeometry:
        return True
from math_context import PageMath, Region, add_equation
from whole_equations import solve as whole_equations
from wrap_trial import propose_wraps
from fence_narrow import select as narrow_fences
from series_bulk import parse_series
from vector_tiles import VectorPage, VectorPictures
from cyrillic_mask import NativeCyrillicMask
from symbol_map import map_symbol

import pymupdf as fitz
from docx import Document
from docx.enum.section import WD_ORIENT, WD_SECTION
from docx.image.image import Image
from docx.opc.constants import RELATIONSHIP_TYPE
from docx.opc.packuri import PackURI
from docx.oxml.shape import CT_Inline
from docx.parts.image import ImagePart
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Pt, RGBColor
from docx.text.paragraph import Paragraph

WATERMARK_NAMES = frozenset(("watermark", "watermarks", "водяной знак", "водяные знаки"))
MATH_FONT = re.compile(r"symbol|euclid|mathtype|cmsy|cmex|math", re.I)
BODY_LETTER = re.compile(r"[А-Яа-яЁё]")
MAX_PAGES = 400
MAX_ASSET_PIXELS = 5_000_000
MAX_ASSET_BYTES = 128 * 1024 * 1024
MAX_LINE_COUNT = 3000


class NoRealText(ValueError):
    pass


def xml(parent, tag, **attrs):
    child = OxmlElement("w:" + tag)
    for key, value in attrs.items():
        child.set(qn("w:" + key), str(value))
    parent.append(child)
    return child


def twips(pt):
    return int(round(pt * 20))


def frame(doc, rect, picture=False):
    body = doc.element.body
    node = OxmlElement('w:p')
    body[-1].addprevious(node)
    p = Paragraph(node, doc._body)
    props = node.get_or_add_pPr()
    xml(props, "framePr", w=max(1, twips(rect.width)),
        x=twips(rect.x0), y=twips(rect.y0),
        hAnchor="page", vAnchor="page", wrap="none",
        hSpace=0, vSpace=0)
    xml(props, "widowControl", val=0)
    xml(props, "snapToGrid", val=0)
    xml(props, "spacing", before=0, after=0,
        line=20 if picture else max(20, twips(rect.height)), lineRule="atLeast")
    return p


def set_page(section, rect):
    if not (10 <= rect.width <= 1584 and 10 <= rect.height <= 1584):
        raise ValueError("Размер страницы PDF выходит за пределы Word (до 55,9 см).")
    section.orientation = WD_ORIENT.LANDSCAPE if rect.width > rect.height else WD_ORIENT.PORTRAIT
    section.page_width = Pt(rect.width)
    section.page_height = Pt(rect.height)
    section.top_margin = section.bottom_margin = Pt(0)
    section.left_margin = section.right_margin = Pt(0)
    section.header_distance = section.footer_distance = Pt(0)


def font_name(raw):
    name = re.sub(r"^[A-Z]{6}\+", "", raw)
    family = re.split(r"[-,](?:Bold|Italic|Regular|Roman|PS|Oblique)", name, flags=re.I)[0]
    for needle, replacement in (("timesnewroman", "Times New Roman"), ("arial", "Arial"),
                                ("calibri", "Calibri"), ("cambria", "Cambria"),
                                ("couriernew", "Courier New"), ("liberationserif", "Times New Roman")):
        if needle in family.lower().replace(" ", ""):
            return replacement
    if MATH_FONT.search(family):
        return "Cambria Math"
    return family or "Times New Roman"


def clean(text):
    return "".join(c if c in "\t\n\r" or 32 <= ord(c) <= 0xD7FF or
                   0xE000 <= ord(c) <= 0xFFFD or 0x10000 <= ord(c) <= 0x10FFFF
                   else "\uFFFD" for c in text)


def bounds(spans):
    box = fitz.Rect(spans[0]["bbox"])
    for span in spans[1:]:
        box.include_rect(span["bbox"])
    return box


def split_math(spans):
    math = [bool(MATH_FONT.search(s["font"]) or any(
        0xE000 <= ord(c) <= 0xF8FF for c in s["text"])) for s in spans]
    if not any(math):
        return [(False, spans)]

    text = "".join(s["text"] for s in spans)
    if not BODY_LETTER.search(text) and (
            re.search(r"[=∑∫√∞≠≤≥+−±≈]", text) or len(text.strip()) <= 24):
        return [(True, spans)]

    original = list(math)
    for i, span in enumerate(spans):
        if math[i] or BODY_LETTER.search(span["text"]):
            continue
        token = span["text"].strip()
        if not token or len(token) > 16 or re.search(r"[A-Za-z]{4}", token):
            continue
        lo = span["bbox"][0]
        hi = span["bbox"][2]
        for j in (i - 1, i + 1):
            if j < 0 or j >= len(spans) or not original[j]:
                continue
            other = spans[j]
            gap = lo - other["bbox"][2] if j < i else other["bbox"][0] - hi
            if gap <= max(span["size"], other["size"]) * .35:
                math[i] = True
                break

    groups = []
    for kind, span in zip(math, spans):
        if groups and groups[-1][0] == kind:
            groups[-1][1].append(span)
        else:
            groups.append((kind, [span]))
    return groups


def rotate_bbox(page, bbox):
    return fitz.Rect(bbox) * page.rotation_matrix & page.rect


def add_text(doc, page, spans, box, direction):
    rect = rotate_bbox(page, box)
    if rect.is_empty:
        return
    if abs(direction[1]) > 0.075 or direction[0] < 0:
        return  # kept as a visual crop by caller
    natural = max(s["size"] for s in spans)
    if natural < 1:
        return
    # Allow slightly wider editable frames so Word's font substitution does not
    # prematurely wrap text. Anchors remain at the PDF's line position.
    rect.x1 = min(page.rect.x1, rect.x1 + max(8, rect.width * 0.08))
    if font_name(max(spans,key=lambda t:t["size"])["font"])=="Times New Roman":
        # The installed Word's frame baseline was measured ~2 pt below the PDF.
        corr=min(1.8,natural*.16,rect.y0)
        rect.y0-=corr
        rect.y1-=corr
    p = frame(doc, rect)
    last_end = None
    main_span = max(spans, key=lambda span: span["size"])
    baseline = main_span.get("origin", (0, 0))[1]
    for s in spans:
        text = clean(s["text"])
        if not text:
            continue
        x0, _, x1, _ = s["bbox"]
        if (last_end is not None and x0 - last_end > s["size"] * .23 and
                p.runs and not p.runs[-1].text.endswith(" ") and not text.startswith(" ")):
            p.add_run(" ").font.size = Pt(max(1, s["size"]))
        last_end = x1
        run = p.add_run(text)
        flags = s.get("flags", 0)
        run.font.name = font_name(s["font"])
        run.font.size = Pt(max(1, min(500, s["size"])))
        run.font.bold = bool(flags & 16)
        run.font.italic = bool(flags & 2)
        run.font.color.rgb = RGBColor.from_string(f"{s.get('color', 0) & 0xFFFFFF:06X}")
        if s["size"] < natural * .82:
            delta = baseline - s.get("origin", (0, baseline))[1]
            if abs(delta) >= natural * .18:
                xml(run._r.get_or_add_rPr(), "position", val=round(delta * 2))


class Pictures:
    """Insert image parts efficiently without rescanning all Word shapes."""
    def __init__(self, doc):
        self.doc = doc
        self.next_shape = doc.part.next_id
        self.image_ids = {}

    def add(self, paragraph, blob, width, height, background=None):
        digest = hashlib.sha256(blob).digest()
        rid = self.image_ids.get(digest)
        if rid is None:
            number = len(self.image_ids) + 1
            rid = f"rIdDotPdfImage{number}"
            image = Image.from_file(io.BytesIO(blob))
            uri = PackURI(f"/word/media/dotpdf-{number}.png")
            part = ImagePart.from_image(image, uri)
            self.doc.part.rels.add_relationship(RELATIONSHIP_TYPE.IMAGE, part, rid)
            self.image_ids[digest] = rid
        node = CT_Inline.new_pic_inline(self.next_shape, rid, "PDF graphic", Pt(width), Pt(height))
        if background is not None:
            anchor = OxmlElement("wp:anchor")
            for key, value in {"distT":0, "distB":0, "distL":0, "distR":0,
                    "simplePos":0, "relativeHeight":1, "behindDoc":1, "locked":0,
                    "layoutInCell":0, "allowOverlap":1}.items():
                anchor.set(key,str(value))
            simple = OxmlElement("wp:simplePos")
            simple.set("x","0"); simple.set("y","0")
            anchor.append(simple)
            for tag, coord in (("positionH", background.x0), ("positionV", background.y0)):
                pos=OxmlElement("wp:"+tag)
                pos.set("relativeFrom","page")
                off=OxmlElement("wp:posOffset")
                off.text=str(round(coord*12700))
                pos.append(off)
                anchor.append(pos)
            extent=node.find(qn("wp:extent"))
            anchor.append(extent)
            effect=OxmlElement("wp:effectExtent")
            for key in ("l","t","r","b"):
                effect.set(key,"0")
            anchor.append(effect)
            anchor.append(OxmlElement("wp:wrapNone"))
            for key in ("wp:docPr","wp:cNvGraphicFramePr","a:graphic"):
                child=node.find(qn(key))
                if child is not None:
                    anchor.append(child)
            node=anchor
        paragraph.add_run()._r.add_drawing(node)
        self.next_shape += 1
        return node


def clip_image(doc, pictures, page_rect, display, rect, background=None, svg=None, vector_parts=None, review_page=None):
    if rect.is_empty or rect.get_area() < 4:
        return 0, False
    scale = min(3.0, (MAX_ASSET_PIXELS / rect.get_area()) ** 0.5)
    pix = display.get_pixmap(matrix=fitz.Matrix(scale, scale), clip=rect, alpha=True)
    payload = pix.tobytes("png")
    if background is None:
        p = frame(doc, fitz.Rect(rect.x0, rect.y0, min(page_rect.x1, rect.x1 + 2), rect.y1), picture=True)
        node=pictures.add(p, payload, rect.width, rect.height)
    else:
        node=pictures.add(background, payload, rect.width, rect.height, background=rect)
    if review_page is not None:
        node.find(qn("wp:docPr")).set("descr", f"Фрагмент PDF для проверки: страница {review_page}, x={rect.x0:.0f}, y={rect.y0:.0f}")
    is_vector = bool(svg is not None and vector_parts is not None and vector_parts.add(node, svg))
    return len(payload), is_vector


def merge_rects(rects, gap):
    groups = []
    for rect in rects:
        if rect.is_empty or rect.is_infinite:
            continue
        rect = fitz.Rect(rect)
        i = 0
        while i < len(groups):
            box = groups[i]
            if (box + (-gap, -gap, gap, gap)).intersects(rect):
                rect.include_rect(groups.pop(i))
                i = 0
            else:
                i += 1
        groups.append(rect)
    return groups


_FRAGMENT_CHARS = frozenset("+-−–=.,:;()[]{}|/×÷·±∞∂∑√<>≤≥^_' ")

def math_fragment(spans):
    """Match compact mathematical operands, never Cyrillic or actual prose."""
    s = "".join(span["text"] for span in spans).strip()
    if not s or len(s) > 48:
        return False
    if not all(c.isdigit() or "a" <= c.lower() <= "z" or c in _FRAGMENT_CHARS or c.isspace()
               for c in s):
        return False
    return all(len(word) <= 3 for word in re.findall("[A-Za-z]+", s))


def formula_neighbors(a, b):
    # Multi-row matrices split their brackets and operands into separate
    # spans. Close horizontal/vertical bands are stronger evidence than
    # a simple diagonal distance, which would absorb nearby prose.
    ox = min(a.x1, b.x1) - max(a.x0, b.x0)
    oy = min(a.y1, b.y1) - max(a.y0, b.y0)
    if ox > 0 and oy > 0:
        return True
    h = max(1.0, min(a.height, b.height))
    return ((oy > .33 * h and ox >= -min(5.5, .45 * h)) or
            (ox > .28 * min(a.width, b.width) and oy >= -min(9.0, .8 * h)))


def consolidate_formulas(tiles, text_lines, page_rect):
    if not tiles:
        return tiles, text_lines
    # All actual prose, especially Cyrillic and Latin words, stays in
    # native Word runs. Protect its bounds when extending a visual tile.
    protected = [(p.x0, p.y0, p.x1, p.y1, max(1.0, p.get_area() * .045))
                 for p, spans, _, _ in text_lines if not math_fragment(spans)]

    def area(x0, y0, x1, y1, px0, py0, px1, py1):
        return max(0., min(x1, px1)-max(x0, px0))*max(0., min(y1, py1)-max(y0, py0))
    asset_limit = page_rect.get_area() * .82

    def join(a, b):
        if not formula_neighbors(a, b):
            return None
        merged = a | b
        if merged.get_area() >= asset_limit:
            return None
        x0,y0,x1,y1=merged
        ax0,ay0,ax1,ay1=a
        bx0,by0,bx1,by1=b
        for px0,py0,px1,py1,limit in protected:
            if x1 <= px0 or x0 >= px1 or y1 <= py0 or y0 >= py1:
                continue
            overlap = area(x0,y0,x1,y1,px0,py0,px1,py1)
            if overlap > limit + area(ax0,ay0,ax1,ay1,px0,py0,px1,py1) + area(bx0,by0,bx1,by1,px0,py0,px1,py1):
                return None
        return merged

    pending = list(tiles)
    candidates = [(i, item[0]) for i, item in enumerate(text_lines) if math_fragment(item[1])]
    absorbed = set()
    merged = []
    while pending:
        rect = pending.pop()
        changed = True
        while changed:
            changed = False
            for i in range(len(pending) - 1, -1, -1):
                joined = join(rect, pending[i])
                if joined is not None:
                    rect = joined
                    pending.pop(i)
                    changed = True
            for i, operand in candidates:
                if i in absorbed:
                    continue
                joined = join(rect, operand)
                if joined is not None:
                    rect = joined
                    absorbed.add(i)
                    changed = True
        merged.append(rect)
    return merged, [item for i, item in enumerate(text_lines) if i not in absorbed]


def graphics(page):
    candidates=[rotate_bbox(page,item["bbox"]) for item in page.get_image_info(xrefs=False)]
    visible = raster_guard.clipped(candidates,page.rect)
    if raster_guard.near_full(visible,page.rect):
        raise UnsupportedRasterOverlay("Near-full-page raster coverage in the digital graphics path.")
    drawings = page.get_drawings()
    for cluster in page.cluster_drawings(drawings=drawings, x_tolerance=4, y_tolerance=4):
        candidates.append(rotate_bbox(page, cluster + (-.5, -.5, .5, .5)))
    # cluster_drawings drops zero-area paths, including standalone PDF rules
    # such as fraction bars and most table strokes. Expand before clipping.
    for drawing in drawings:
        rect = drawing["rect"]
        if rect.width == 0 or rect.height == 0:
            padding = max(.5, (drawing.get("width") or 0) * .5)
            candidates.append(rotate_bbox(page, rect + (-padding, -padding, padding, padding)))
    # Avoid a page border or an opaque background swallowing the body.
    groups=merge_rects(candidates,2)
    try:
        raster_guard.assert_groups_retain_raster(visible,groups,page.rect)
    except raster_guard.UnsafeRasterGeometry as e:
        raise UnsupportedRasterOverlay(str(e)) from e
    return [r for r in groups if raster_guard.MIN_GRAPHIC <= r.get_area() < page.rect.get_area()*raster_guard.MAX_GRAPHIC]



def drawing_display(page):
    # MuPDF SVG preserves vector lines/images while keeping native PDF text as
    # SVG text elements. Drop only these text elements in this graphics-only
    # intermediate so table cells and diagram labels stay editable in Word.
    svg_ns = "http://www.w3.org/2000/svg"
    ElementTree.register_namespace("", svg_ns)
    ElementTree.register_namespace("xlink", "http://www.w3.org/1999/xlink")
    root = ElementTree.fromstring(page.get_svg_image(text_as_path=False))
    for node in root.iter():
        for child in list(node):
            if child.tag == f"{{{svg_ns}}}text":
                node.remove(child)
    return fitz.open(stream=ElementTree.tostring(root, encoding="utf-8"), filetype="svg")


def _exclude_rect(a, b):
    q=a & b
    if q.is_empty:
        return [a]
    parts=[fitz.Rect(a.x0,a.y0,a.x1,q.y0),fitz.Rect(a.x0,q.y1,a.x1,a.y1),
           fitz.Rect(a.x0,q.y0,q.x0,q.y1),fitz.Rect(q.x1,q.y0,a.x1,q.y1)]
    return [t for t in parts if t.get_area()>=4 and t.width>=.65 and t.height>=.65]

def place_math_rows(doc, page, math, text_lines, formula_tiles, drawing_tiles, placed):
    for coords,result,size,rules in math.visual_math_rows():
        box = fitz.Rect(coords) & page.rect
        if box.is_empty or not any((t & box).get_area()>2.5 for t in formula_tiles):
            continue
        claim=(box+(-.9,-.9,.9,.9))&page.rect
        # A previous image may span two independently numbered formula rows.
        # Only remove the exact claimed row, retaining all other image regions.
        nearby=[entry for entry in text_lines if (entry[0]&box).get_area()>max(2.0,entry[0].get_area()*.15)]
        if any(BODY_LETTER.search("".join(g["text"] for g in entry[1])) or
               (entry[0]&claim).get_area()<entry[0].get_area()*.78 for entry in nearby):
            continue
        text_lines=[entry for entry in text_lines if entry not in nearby]
        formula_tiles=[sub for tile in formula_tiles for sub in _exclude_rect(tile,claim)]
        bars=[fitz.Rect(l-2,y-2,r+2,y+2) for l,y,r in rules]
        drawing_tiles=[tile for tile in drawing_tiles if not any((r&tile).get_area()>tile.get_area()*.96 for r in bars)]
        fr=fitz.Rect(box.x0,max(0,box.y0-.65),min(page.rect.x1,box.x1+max(8,box.width*.26)),box.y1)
        add_equation(frame(doc,fr),Region(result,size))
        placed[result.reason]+=1
    return text_lines,formula_tiles,drawing_tiles

def native_remainder(rawspans, removed):
    # Rebuild spans at PDF glyph boundaries so inline equations don't swallow
    # their prose labels, punctuation, or neighbor expressions.
    for raw in rawspans:
        group=[]
        def emit(group):
            span={k:v for k,v in raw.items() if k!="chars"}
            span["text"]="".join(ch["c"] for ch in group)
            span["origin"]=group[0]["origin"]
            span["bbox"]=tuple(fitz.Rect(
                min(c["bbox"][0] for c in group),min(c["bbox"][1] for c in group),
                max(c["bbox"][2] for c in group),max(c["bbox"][3] for c in group)))
            return span
        for ch in raw["chars"]:
            key=(*ch["origin"],tuple(ch["bbox"]),raw["font"],map_symbol(raw["font"],ch["c"]))
            if key in removed and ch["c"].strip():
                if group:
                    yield emit(group)
                    group=[]
                yield None
            else:
                group.append(ch)
        if group:
            yield emit(group)

def keep_span_groups(rawspans, removed):
    group=[]
    for span in native_remainder(rawspans,removed):
        if span is None:
            if group:
                yield group
                group=[]
        elif clean(span["text"]).strip():
            group.append(span)
    if group:
        yield group

def write_doc(src, temp, remove_watermark):
    doc = Document()
    pictures = Pictures(doc)
    vectors = VectorPictures(doc)
    native_math=Counter()
    review_math=Counter()
    review_by_page=Counter()
    artwork=Counter()
    n = doc.styles["Normal"]
    n.font.name = "Times New Roman"
    n.font.size = Pt(1)
    n.paragraph_format.space_before = n.paragraph_format.space_after = Pt(0)
    mask=NativeCyrillicMask()
    source = fitz.open(str(src))
    active = source
    try:
        if source.needs_pass or source.is_encrypted:
            raise ValueError("Для открытия PDF требуется пароль.")
        if not 1 <= source.page_count <= MAX_PAGES:
            raise ValueError(f"Допустимо от 1 до {MAX_PAGES} страниц.")
        if remove_watermark:
            ocgs = source.get_ocgs()
            marks = {xref for xref, obj in ocgs.items()
                     if obj.get("name", "").strip().casefold() in WATERMARK_NAMES}
            if marks:
                layer = source.get_layer()
                off = set(layer.get("off", [])) | marks
                on = (set(layer.get("on", [])) | {n for n, o in ocgs.items() if o.get("on")}) - off
                # A base OFF keeps even the first OCG disabled on readers whose
                # default ON configuration mishandles an OFF entry.
                source.set_layer(-1, basestate=("OFF" if not on else layer.get("basestate")),
                                 off=sorted(off), on=sorted(on))
                active = fitz.open(stream=source.tobytes(encryption=fitz.PDF_ENCRYPT_KEEP), filetype="pdf")
                if active.needs_pass or active.is_encrypted:
                    raise ValueError("Не удалось прочитать PDF без пароля.")
        # Do not build dozens of raster assets before telling the wrapper to
        # use its separate OCR route for image-only input.
        if not any(any(c.isalpha() for c in page.get_text("text")) for page in active):
            raise NoRealText("В PDF не найден текстовый слой.")
        byte_count = total_native = total_tiles = 0
        font_proof_cache={}
        for index, page in enumerate(active):
            sec = doc.sections[0] if not index else doc.add_section(WD_SECTION.NEW_PAGE)
            set_page(sec, page.rect)
            math=PageMath(page)
            content=math.raw
            text_lines = []
            drawing_tiles = graphics(page)
            formula_tiles = []
            proposals=narrow_fences(page,math,propose_wraps(page,math,whole_equations(math)),font_proof_cache)
            proposals=parse_series(page,math,proposals,font_proof_cache,drawing_tiles)
            removed=set().union(*(row[4] for row in proposals))
            for block in content["blocks"]:
                for line in block.get("lines", ()):
                    box = rotate_bbox(page, line["bbox"])
                    if box.is_empty:
                        continue
                    if not page.rotation and line["dir"][0] > .995:
                        for spans in keep_span_groups(line["spans"],removed):
                            groups = split_math(spans)
                            for is_math, segment in groups:
                                region = bounds(segment)
                                visual_box = rotate_bbox(page, region)
                                if visual_box.is_empty:
                                    continue
                                if is_math:
                                    formula_tiles.append(visual_box)
                                else:
                                    text_lines.append((visual_box, segment, region, line["dir"]))
                    else:
                        formula_tiles.append(box)
            for box,result,size,rules,_,baseline in proposals:
                # The row and every verified structure belong to one OMML object.
                # Position from its baseline instead of float-anchoring to the top
                # of the highest script; fractions have different Word metrics.
                y0=max(0,min(box.y0,baseline-size))
                if result.reason=='complete-chain-nary':
                    y0=max(0,y0-.53*size)
                fr=fitz.Rect(box.x0,y0,min(page.rect.x1,box.x1+max(8,box.width*.26)),box.y1)
                # Word can consume disproportionately more width around a
                # relation in short inline chains. Larger rows already have
                # sufficient relative room and keep their original scale.
                fit = (.82 if box.width < 100 else .97) if not rules else 1.0
                if result.reason=='complete-chain-nary': fit=.875
                if result.reason=='complete-chain-nary':
                    dy=min(fr.y0,.80*size)
                    fr=fitz.Rect(fr.x0,fr.y0-dy,fr.x1,fr.y1-dy)
                if result.reason=='complete-chain-fence':
                    dy=min(fr.y0,.65*size)
                    fr=fitz.Rect(fr.x0,fr.y0-dy,fr.x1,fr.y1-dy)
                if result.reason in ('complete-chain-sum','complete-chain-sum-norm'):
                    fit=.875
                    dy=min(fr.y0,.55*size)
                    fr=fitz.Rect(fr.x0,fr.y0-dy,fr.x1,fr.y1-dy)
                add_equation(frame(doc,fr),Region(result,size*fit))
                native_math[result.reason]+=1
                total_native+=1
                # Adjacent original PUA crops can intrude into the same box
                # solely from font ascenders/descenders. Do not copy their
                # pixels back into the recognized equation frame.
                cut=(box+(-.37,-.35,.37,.35))&page.rect
                formula_tiles=[sub for tile in formula_tiles for sub in _exclude_rect(tile,cut)]
                masks=[fitz.Rect(l-1,y-.9,r+1,y+.9) for l,y,r in rules]
                drawing_tiles=[d for d in drawing_tiles if not any((d&m).get_area()>d.get_area()*.94 for m in masks)]
            if len(text_lines) + len(drawing_tiles) + len(formula_tiles) > MAX_LINE_COUNT:
                raise ValueError(f"Слишком много объектов на странице {index+1}.")
            # Separate drawing-only and formula layers. Only the latter should
            # copy native PDF glyphs into images.
            formula_tiles, text_lines = consolidate_formulas(
                formula_tiles, text_lines, page.rect)
            if formula_tiles or drawing_tiles:
                text_lines,formula_tiles,drawing_tiles=place_math_rows(doc,page,math,text_lines,formula_tiles,drawing_tiles,native_math)
                text_lines,formula_tiles=math.promote_overbars(text_lines,formula_tiles)
                text_lines,formula_tiles=math.promote_fractions(text_lines,formula_tiles)
                unresolved=[]
                for i,box in enumerate(formula_tiles):
                    # An editable replacement may not share glyphs with adjacent
                    # native text or another exact visual equation tile.
                    def excessive(other):
                        hit=(box & other).get_area()
                        return hit>max(1.5,min(box.get_area(),other.get_area())*.155)
                    shared_text=any(excessive(b) for b,_,_,_ in text_lines)
                    shared_formula=any(excessive(other) for j,other in enumerate(formula_tiles) if i!=j)
                    result=math.classify(box)
                    flat=result.outcome.reason=="flat"
                    if flat and result.outcome.status=="native":
                        # Give Word's equation spacing 2–6 pts of extra room.
                        spill=fitz.Rect(box.x1,box.y0,box.x1+min(6,max(2,box.width*.08)),box.y1)
                        shared_text=shared_text or any((spill & b).get_area()>2.2 for b,_,_,_ in text_lines)
                        shared_formula=shared_formula or any((spill & other).get_area()>2.2 for j,other in enumerate(formula_tiles) if i!=j)
                    if result.outcome.status!="native" or shared_text or shared_formula:
                        unresolved.append(box)
                        review_math["shared-content" if shared_text or shared_formula else result.outcome.reason]+=1
                        review_by_page[index+1]+=1
                        continue
                    math_frame=fitz.Rect(box.x0,max(0,box.y0-.65),min(page.rect.x1,box.x1+max(8,box.width*.30)),box.y1)
                    add_equation(frame(doc,math_frame), result)
                    native_math[result.outcome.reason]+=1
                    # A separate raster copy of the exact mathematical rule would double it.
                    drawing_tiles=[d for d in drawing_tiles if ((d & (box+(-1.5,-1.5,1.5,1.5))).get_area() < d.get_area()*.96)]
                    total_native+=1
                formula_tiles=unresolved
            for box, spans, region, direction in text_lines:
                add_text(doc, page, spans, region, direction)
                total_native += 1
            mixed_art = any((box & tile).get_area() > 0
                            for box in ([item[0] for item in text_lines] + formula_tiles)
                            for tile in drawing_tiles)
            svg_page=None
            if drawing_tiles and not page.get_image_info():
                try: svg_page=VectorPage(page)
                except (ValueError,RuntimeError,TypeError): pass
            with drawing_display(page) if mixed_art else fitz.open() as vector:
                vector_view = vector[0].get_displaylist() if mixed_art else None
                display = page.get_displaylist(annots=True) if drawing_tiles or formula_tiles else None
                background = None
                if mixed_art:
                    background = doc.add_paragraph()
                    spacing = background._p.get_or_add_pPr()
                    xml(spacing, "spacing", before=0, after=0, line=20, lineRule="exact")
                formula_view=mask.display(page,text_lines,formula_tiles) or display
                for tiles, view, host, drawings in ((drawing_tiles, vector_view or display, background, True), (formula_tiles, formula_view, None, False)):
                    for tile in tiles:
                        tile = (tile + (-.5, -.5, .5, .5)) & page.rect
                        svg=svg_page.crop(tile) if drawings and svg_page is not None else None
                        size,is_vector=clip_image(doc,pictures,page.rect,view,tile,host,svg=svg,vector_parts=vectors,review_page=None if drawings else index+1)
                        if drawings:
                            artwork["vector" if is_vector else "pixel"]+=1
                        byte_count += size
                        total_tiles += 1
                        if byte_count > MAX_ASSET_BYTES:
                            raise ValueError("Изображения в документе превышают допустимый объём.")
            if not text_lines and not drawing_tiles and not formula_tiles and not proposals:
                # A physically blank PDF page still needs a Word section.
                if page.get_image_info() or content["blocks"]:
                    raise ValueError(f"Не удалось перенести страницу {index+1}.")
                doc.add_paragraph()
        if not total_native:
            raise ValueError("Не удалось получить редактируемый текст из PDF.")
        doc.save(temp)
        print(f"pages={active.page_count} native_lines={total_native} visual_assets={total_tiles} equations={dict(native_math)} review={dict(review_math)} drawings={dict(artwork)}")
        return {"pages": active.page_count, "native_math":sum(native_math.values()), "review":review_by_page,
                "review_count":sum(review_math.values()), "vector":artwork["vector"], "pixel":artwork["pixel"]}
    finally:
        mask.close()
        if active is not source:
            active.close()
        source.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--keep-watermark-layer", action="store_true")
    args = parser.parse_args()
    src, dst = args.input.resolve(), args.output.resolve()
    if src == dst or dst.suffix.casefold() != ".docx" or dst.exists():
        parser.error("Нужно новое имя выходного файла с расширением DOCX.")
    fd, temp = tempfile.mkstemp(suffix=".docx", dir=dst.parent)
    os.close(fd)
    try:
        audit=write_doc(src, temp, not args.keep_watermark_layer)
        with ZipFile(temp) as package:
            package.getinfo("word/document.xml")
            package.getinfo("[Content_Types].xml")
        os.link(temp, dst)  # Atomic, never overwrite a DOCX created meanwhile.
        if audit["review_count"]:
            report=Path(str(dst)+".audit.txt")
            rows=[
                "ПРОВЕРКА ПЕРЕНОСА ИЗ PDF",
                f"Страниц: {audit['pages']}. Редактируемых уравнений Word: {audit['native_math']}.",
                f"Неоднозначных фрагментов, сохранённых визуально: {audit['review_count']}.",
                f"Элементов схем в SVG: {audit['vector']}; в растровом виде: {audit['pixel']}.",
                "Числа относятся к фрагментам макета, а не к количеству всех формул и рисунков PDF.",
                "Проверка 100% совпадения не проводилась. Для отмеченных фрагментов сверяйте исходный PDF.",
                "",
                "Страницы с неоднозначными фрагментами:"
            ]
            rows.extend(f"Стр. {p}: {n}" for p,n in sorted(audit["review"].items()))
            with report.open("x", encoding="utf-8-sig", newline="") as out:
                out.write("\r\n".join(rows)+"\r\n")
    finally:
        os.unlink(temp)


if __name__ == "__main__":
    try:
        main()
    except NoRealText as e:
        print(str(e), file=sys.stderr)
        sys.exit(10)
    except Exception as e:
        print(str(e), file=sys.stderr)
        sys.exit(1)
