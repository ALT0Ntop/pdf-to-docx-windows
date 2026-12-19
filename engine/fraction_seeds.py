"""Promote standalone horizontal math rules from plain-font PDF pages."""
import re
from geometry_math import rows, simple, convert_geometry

SHORT_EXPR = re.compile(r"[A-Za-z0-9α-ωΑ-Ω()+\-−×±.,]{1,14}\Z")
PROSE = re.compile(r"[A-Za-zα-ωΑ-Ω]{3,}")

def propose_fraction_rects(glyphs, strokes, exclude=()):
    """Glyphs from a page, strokes as (x0,y,x1), exclusions as rect tuples.
    Each result is ((x0,y0,x1,y1), verified_outcome); use only as a reviewable seed
    and validate region against all PDF drawings before committing it.
    """
    import pymupdf as fitz
    excluded=[fitz.Rect(e) for e in exclude]
    results=[]
    for left,y,right in strokes:
        width=right-left
        if not 6<=width<=55:
            continue
        band=[g for g in glyphs if left-2< (g.bbox[0]+g.bbox[2])/2 <right+2
              and y-16<=g.y<=y+21]
        if len(band)<2 or len(band)>20:
            continue
        bands=rows(band)
        if len(bands)!=2:
            continue
        a,b=bands
        if not (y-15<=a[0].y<=y-1 and y+4<=b[0].y<=y+19):
            continue
        if not all(g.size<=16 and g.size>=6 for g in band):
            continue
        if not all((SHORT_EXPR.fullmatch(t) and not PROSE.search(t))
                   for t in (simple(a) or "",simple(b) or "")):
            continue
        for line in bands:
            x0,x1=line[0].bbox[0],line[-1].bbox[2]
            if abs((x0+x1-left-right)/2)>max(1.7,.15*width) or x1-x0>width+2:
                break
        else:
            rect=fitz.Rect(min([left]+[g.bbox[0] for g in band])-.4,
                           min(g.bbox[1] for g in band)-.4,
                           max([right]+[g.bbox[2] for g in band])+.4,
                           max(g.bbox[3] for g in band)+.4)
            if any(rect.intersects(o) for o in excluded):
                continue
            # Reject neighboring horizontal rules (grids or multi-line math).
            art=rect+(-3,-3,3,3)
            if any((l,k,r)!=(left,y,right) and art.y0<=k<=art.y1
                   and l<art.x1 and r>art.x0 for l,k,r in strokes):
                continue
            # Reject other glyph centers inside the exact crop.
            if any(g not in band and fitz.Point((g.bbox[0]+g.bbox[2])/2,
                   (g.bbox[1]+g.bbox[3])/2) in rect for g in glyphs):
                continue
            out=convert_geometry(band,[(left,y,right)])
            if out.status=="native" and out.reason=="fraction":
                results.append((tuple(rect),out))
                excluded.append(rect)
    return results
