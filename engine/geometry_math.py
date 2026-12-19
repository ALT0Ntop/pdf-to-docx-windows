"""Conservative PDF geometry -> native OMML. Rejections stay visual."""
from dataclasses import dataclass
import re
from xml.etree import ElementTree as ET

M = "http://schemas.openxmlformats.org/officeDocument/2006/math"
ET.register_namespace("m", M)
ALLOWED = re.compile(r"[A-Za-z0-9α-ωΑ-Ωϑϕϵϱ+−\-×÷=<>≤≥≠±∞.(),\[\]']+")
OPERATORS = frozenset("+=×÷<>≤≥≠±−")
UNSAFE = frozenset("∑∫√∏∂|{}")
# Avoid interpreting PUA by Unicode value alone: font-specific cmap is required.

@dataclass(frozen=True)
class Glyph:
    char: str
    x: float
    y: float
    size: float
    bbox: tuple
    font: str = ""

@dataclass(frozen=True)
class Outcome:
    status: str
    reason: str
    omml: str = ""

def elem(parent, name, text=None, **attrs):
    q = lambda key: "{%s}%s" % (M, key)
    node = ET.Element(q(name), {q(k):str(v) for k,v in attrs.items()}) if parent is None else ET.SubElement(parent,q(name),{q(k):str(v) for k,v in attrs.items()})
    node.text = text
    return node

def atom(parent, text):
    elem(elem(parent,"r"),"t",text)

def rows(glyphs):
    result=[]
    for g in sorted(glyphs,key=lambda x:(x.y,x.x)):
        if not result or abs(g.y-result[-1][0].y)>1.05:
            result.append([])
        result[-1].append(g)
    return [sorted(row,key=lambda g:g.x) for row in result]

def simple(row):
    if not row:
        return None
    s="".join(g.char for g in row)
    if not ALLOWED.fullmatch(s) or UNSAFE.intersection(s):
        return None
    stack=[]
    for c in s:
        if c in "([":
            stack.append(c)
        elif c in ")]":
            if not stack or stack.pop()!={")":"(","]":"["}[c]:
                return None
    for a,b in zip(row,row[1:]):
        if b.x-a.x>2.2*max(a.size,b.size) or a.bbox[2]-b.bbox[0]>.43*min(a.size,b.size):
            return None
    return None if stack else s

def convert_geometry(glyphs, strokes):
    reject=lambda reason:Outcome("review",reason)
    if not glyphs or len(glyphs)>96:
        return reject("no-glyphs-or-complex")
    if any(not ALLOWED.fullmatch(g.char) for g in glyphs):
        return reject("unknown-symbol-or-nonmath-text")
    r=rows(glyphs)
    root=elem(None,"oMath")
    kind=None
    if len(strokes)==1:
        left,y,right=strokes[0]
        if right-left<3:
            return reject("weak-horizontal-rule")
        if any(not left-2< (g.bbox[0]+g.bbox[2])/2 <right+2 for g in glyphs):
            return reject("rule-does-not-span-region")
        if len(r)==1 and len(r[0])==1:
            g=r[0][0]
            if g.char.isalpha() and .26*g.size<g.y-y<1.1*g.size and .45*g.size<right-left<1.35*g.size:
                bar=elem(root,"bar")
                elem(elem(bar,"barPr"),"pos",val="top")
                atom(elem(bar,"e"),g.char)
                kind="overbar"
        if len(r)==2 and r[0][0].y<y-1 and r[1][0].y>y+2:
            a,b=map(simple,r)
            if a and b and all(x[0].y>y-20 and x[-1].y<y+20 for x in r):
                f=elem(root,"f")
                atom(elem(f,"num"),a)
                atom(elem(f,"den"),b)
                kind="fraction"
    elif not strokes:
        if len(r)==1:
            s=simple(r[0])
            if s and len(s)>2 and OPERATORS.intersection(s):
                atom(root,s)
                kind="flat"
        if len(r)==2:
            a,b=r
            if len(b)==1 and b[0].char.isalpha() and 1<=len(a)<=3 and all(g.char.isdigit() for g in a):
                base=b[0]
                dx=a[0].x-base.bbox[2]
                if -.2*base.size<dx<.4*base.size and all(.48*base.size<=g.size<=.85*base.size and .22*base.size<=base.y-g.y<=.8*base.size for g in a):
                    sup=elem(root,"sSup")
                    atom(elem(sup,"e"),base.char)
                    atom(elem(sup,"sup"),"".join(g.char for g in a))
                    kind="numeric-exponent"
    return Outcome("native",kind,ET.tostring(root,encoding="unicode")) if kind else reject("ambiguous-geometry")

def convert_region(page, rect, text_page=None, drawings=None):
    """page/rect are unrotated PyMuPDF objects; cache text_page and drawings per page."""
    import pymupdf as fitz
    if page.rotation:
        return Outcome("review","rotated-source")
    rect=fitz.Rect(rect)
    if rect.is_empty:
        return Outcome("review","empty-region")
    data=text_page if text_page is not None else page.get_text("rawdict",flags=fitz.TEXTFLAGS_RAWDICT & ~fitz.TEXT_PRESERVE_IMAGES)
    glyphs=[]
    for block in data["blocks"]:
        for line in block.get("lines",()):
            for span in line["spans"]:
                for c in span["chars"]:
                    b=c["bbox"]; x,y=c["origin"]
                    center=fitz.Point((b[0]+b[2])/2,(b[1]+b[3])/2)
                    if c["c"].strip() and center in rect:
                        if line["dir"][0]<.995:
                            return Outcome("review","nonhorizontal-glyph")
                        glyphs.append(Glyph(c["c"],x,y,span["size"],b,span["font"]))
    limits=rect+(-1,-.8,1,.8)
    strokes=[]
    for path in (drawings if drawings is not None else page.get_drawings()):
        path_rect=path["rect"]+(-.1,-.1,.1,.1)
        if not path_rect.intersects(limits):
            continue
        for item in path["items"]:
            if item[0]=="l":
                _,p,q=item
                if abs(p.y-q.y)<.2 and abs(p.x-q.x)>2 and p in limits and q in limits:
                    strokes.append((min(p.x,q.x),(p.y+q.y)/2,max(p.x,q.x)))
                    continue
            return Outcome("review","nontrivial-drawing")
    return convert_geometry(glyphs,strokes)
