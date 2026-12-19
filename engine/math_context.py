"""Page-scoped glyph geometry, validation and native OMML placement."""
from bisect import bisect_left
from dataclasses import dataclass
import math
import unicodedata
import pymupdf as fitz
from docx.oxml import OxmlElement, parse_xml
from docx.oxml.ns import qn
from docx.shared import Pt
from geometry_math import Glyph, Outcome, convert_geometry
from symbol_map import map_symbol
from geometry_matrix import parse_subscript
from fraction_seeds import propose_fraction_rects
from bar_rows import propose_bar_rows
from geometry_partials import propose_partials
from geometry_scripts import scripts_geometry
from geometry_math import atom
from xml.etree import ElementTree as ET

@dataclass(frozen=True)
class Region:
    outcome: Outcome
    size: float = 0

def _overlap(a, b):
    return min(a[2],b[2]) > max(a[0],b[0]) and min(a[3],b[3]) > max(a[1],b[1])

class PageMath:
    def __init__(self,page):
        self.rotated=bool(page.rotation)
        self.bounds=page.rect
        raw=page.get_text("rawdict",flags=fitz.TEXTFLAGS_RAWDICT & ~fitz.TEXT_PRESERVE_IMAGES)
        self.raw=raw
        glyphs=[]
        for block in raw["blocks"]:
            for line in block.get("lines",()):
                for span in line["spans"]:
                    f, sz = span["font"], span["size"]
                    for c in span["chars"]:
                        if not c["c"].strip():
                            continue
                        b=tuple(c["bbox"])
                        ox,oy=c["origin"]
                        glyphs.append(((b[0]+b[2])*.5,(b[1]+b[3])*.5,line["dir"][0],
                                       Glyph(map_symbol(f,c["c"]),ox,oy,sz,b,f)))
        self.chars=sorted(glyphs,key=lambda g:g[1])
        self.ys=[g[1] for g in self.chars]
        self.paths=[(tuple(d["rect"]+(-.12,-.12,.12,.12)),d["items"]) for d in page.get_drawings()]

    def _glyphs(self, bounds):
        a,b,c,d=bounds
        for k in range(bisect_left(self.ys,b),bisect_left(self.ys,d)):
            x,y,direction,g=self.chars[k]
            if a <= x <= c:
                yield direction,g

    def classify(self, rect):
        if self.rotated:
            return Region(Outcome("review","rotated-source"))
        picked=list(self._glyphs(rect))
        if not picked or any(d<.995 for d,g in picked):
            return Region(Outcome("review","no-horizontal-glyphs"))
        glyphs=[g for d,g in picked]
        limits=rect+(-1,-.8,1,.8)
        strokes=[]
        for path,items in self.paths:
            if not _overlap(path,limits):
                continue
            for item in items:
                if item[0]=="l":
                    _,p,q=item
                    if abs(p.y-q.y)<.2 and abs(p.x-q.x)>2 and p in limits and q in limits:
                        strokes.append((min(p.x,q.x),(p.y+q.y)/2,max(p.x,q.x)))
                        continue
                return Region(Outcome("review","nontrivial-drawing"))
        result=convert_geometry(glyphs,strokes)
        if result.reason=="rule-does-not-span-region" and len(strokes)==1:
            left,y,right=strokes[0]
            outside=[g for g in glyphs if (g.bbox[0]+g.bbox[2])*.5>right+2]
            if len(outside)==1:
                g=outside[0]
                if g.char in ".,;" and right<=g.x<=right+6 and 1<=g.y-y<=6:
                    candidate=convert_geometry([other for other in glyphs if other is not g], strokes)
                    if candidate.status=="native" and candidate.reason=="fraction":
                        node=ET.fromstring(candidate.omml)
                        atom(node,g.char)
                        result=Outcome("native","fraction",ET.tostring(node,encoding="unicode"))
        if result.status == 'review' and not strokes:
            candidate = parse_subscript(glyphs)
            if candidate.status == 'native': result=candidate
        if result.status=="review" and not strokes:
            # Script and relation parsing is allowed only for a complete tile.
            # Refuse a neighboring mathematical continuation on this baseline.
            left,right=rect.x0,rect.x1
            base=max(glyphs,key=lambda g:g.size).y
            adjacent=any(not left<=xx<=right and abs(g.y-base)<=1.2 and
                         (g.char.isalnum() or g.char in "=≡≠≤≥+−-*/→") and
                         min(abs(xx-left),abs(xx-right))<4.2
                         for xx,yy,_,g in self.chars[bisect_left(self.ys,rect.y0-2):bisect_left(self.ys,rect.y1+2)]
                         if "CYRILLIC" not in unicodedata.name(g.char,""))
            if not adjacent:
                candidate=scripts_geometry(glyphs)
                if candidate.status=="native":
                    result=candidate
        return Region(result,max(g.size for g in glyphs))

    def horizontal(self):
        for path,items in self.paths:
            for item in items:
                if item[0]=="l":
                    _,p,q=item
                    if abs(p.y-q.y)<.2 and abs(p.x-q.x)>2:
                        yield (min(p.x,q.x),(p.y+q.y)/2,max(p.x,q.x))

    def visual_math_rows(self):
        if self.rotated:
            return []
        glyphs=[it[3] for it in self.chars if it[2]>=.995]
        strokes=list(self.horizontal())
        out=propose_bar_rows(glyphs,strokes)
        for coords,omml,rule in propose_partials(glyphs,strokes):
            inside=list(self._glyphs(coords))
            if inside:
                size=max(g.size for _,g in inside)
                out.append((coords,Outcome("native","partial-derivative",omml),size,[rule]))
        return out

    def promote_fractions(self, lines, tiles):
        if self.rotated:
            return lines,tiles
        strokes=[]
        for path,items in self.paths:
            for item in items:
                if item[0]=="l":
                    _,p,q=item
                    if abs(p.y-q.y)<.2 and abs(p.x-q.x)>2:
                        strokes.append((min(p.x,q.x),(p.y+q.y)/2,max(p.x,q.x)))
        if not strokes:
            return lines,tiles
        prospects=propose_fraction_rects([row[3] for row in self.chars if row[2]>=.995],strokes,[tuple(t) for t in tiles])
        for coords,_ in prospects:
            box=fitz.Rect(coords)&self.bounds
            if not box or self.classify(box).outcome.reason!="fraction":
                continue
            padded=box+(-1,-1,1,1)
            neighbors=[item for item in lines if (box & item[0]).get_area()>max(1.0,item[0].get_area()*.10)]
            if not neighbors or any((padded & item[0]).get_area()<item[0].get_area()*.94 or
                    any("CYRILLIC" in unicodedata.name(ch,"") for span in item[1] for ch in span["text"])
                    for item in neighbors):
                continue
            lines=[item for item in lines if item not in neighbors]
            tiles.append(box)
        return lines,tiles

    def promote_overbars(self, lines, tiles):
        if self.rotated:
            return lines, tiles
        native=[]
        for box,spans,orig,direction in lines:
            token="".join(s["text"] for s in spans).strip()
            if len(token)!=1 or not token.isalpha() or "CYRILLIC" in unicodedata.name(token,""):
                native.append((box,spans,orig,direction)); continue
            if any(_overlap(tile,box) for tile in tiles):
                native.append((box,spans,orig,direction)); continue
            matches=[p for p,items in self.paths if len(items)==1 and items[0][0]=="l" and _overlap(p,box+(-1,-2,1,-1))]
            if matches and self.classify(box+(-.2,-1,.2,.3)).outcome.reason=="overbar":
                tiles.append(box+(-.2,-1,.2,.3))
            else:
                native.append((box,spans,orig,direction))
        return native,tiles

def add_equation(paragraph, region):
    node=parse_xml(region.outcome.omml)
    # The converter uses a 1 pt global Normal style to isolate fixed frames.
    # Size actual equation runs independently so OMML does not inherit 1 pt.
    nominal=region.size*(1.15 if region.outcome.reason=="fraction" else 1.0)
    half=str(max(6,min(200,round(nominal*2))))
    spacing=paragraph._p.get_or_add_pPr()
    rpr=OxmlElement("w:rPr")
    fontsize=OxmlElement("w:sz")
    fontsize.set(qn("w:val"),half)
    rpr.append(fontsize);spacing.append(rpr)
    for run in node.iter(qn("m:r")):
        styles=OxmlElement("w:rPr")
        for name,value in (("sz",half),("szCs",half)):
            el=OxmlElement("w:"+name);el.set(qn("w:val"),value);styles.append(el)
        run.insert(0,styles)
    if region.outcome.reason.startswith("complete-chain"):
        pjc=OxmlElement("w:jc")
        pjc.set(qn("w:val"),"left")
        spacing.insert_element_before(pjc,"w:textDirection","w:rPr")
        # A zero-width text run forces Word to keep the equation inline,
        # instead of centering a standalone equation and consuming frame width.
        marker=paragraph.add_run("\u200B")
        marker.font.size=Pt(1)
    paragraph._p.append(node)
