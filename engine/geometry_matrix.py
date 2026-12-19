"""Strict opt-in extensions for geometry_math.py; original tile is fallback."""
from geometry_math import Outcome, atom, elem, rows
from xml.etree import ElementTree as ET
import re
from statistics import median

LEFT="\uf0e6\uf0e7\uf0e8"
RIGHT="\uf0f6\uf0f7\uf0f8"
CELL=re.compile(r"(?:[−-]?\d{1,5}|[A-Za-z])\Z")

def result(kind,root):
    return Outcome("native",kind,ET.tostring(root,encoding="unicode"))

def parse_matrix(glyphs):
    fail=lambda reason:Outcome("review",reason)
    groups=[[g for g in glyphs if g.char in valid and "symbol" in g.font.lower()]
            for valid in (LEFT,RIGHT)]
    for group,triplet in zip(groups,(LEFT,RIGHT)):
        group.sort(key=lambda g:(g.bbox[1],g.y))
        chars="".join(g.char for g in group)
        if len(chars)<2 or chars[0]!=triplet[0] or chars[-1]!=triplet[2] or any(c!=triplet[1] for c in chars[1:-1]):
            return fail("matrix-incomplete-brackets")
        if max(g.x for g in group)-min(g.x for g in group)>1.1:
            return fail("matrix-skew-brackets")
    left,right=groups
    if len(left)!=len(right) or any(abs(l.bbox[1]-r.bbox[1])>1.3 or abs(l.bbox[3]-r.bbox[3])>1.3 for l,r in zip(left,right)):
        return fail("matrix-mismatched-brackets")
    body=[g for g in glyphs if g not in left and g not in right]
    if not body or any(g.x<=left[0].x or g.bbox[2]>=right[0].x+1 or
       (g.bbox[1]+g.bbox[3])/2<left[0].bbox[1]-1 or
       (g.bbox[1]+g.bbox[3])/2>left[-1].bbox[3]+1 for g in body):
        return fail("matrix-extra-glyphs")
    rs=rows(body)
    if not 2<=len(rs)<=10:
        return fail("matrix-row-count")
    size=median(g.size for g in body)
    ys=[median(g.y for g in row) for row in rs]
    steps=[b-a for a,b in zip(ys,ys[1:])]
    if any(not .65*size<=step<=2.3*size for step in steps) or max(steps)-min(steps)>max(1.4,.15*size):
        return fail("matrix-irregular-rows")
    cells=[]
    for row in rs:
        line=[]
        for g in row:
            if not line or g.bbox[0]-line[-1][-1].bbox[2]>.37*size:
                line.append([])
            line[-1].append(g)
        cells.append(line)
    count=len(cells[0])
    if not 2<=count<=10 or any(len(row)!=count for row in cells):
        return fail("matrix-not-rectangular")
    for col in zip(*cells):
        centers=[(cell[0].bbox[0]+cell[-1].bbox[2])/2 for cell in col]
        if max(centers)-min(centers)>max(1.0,.13*size):
            return fail("matrix-columns-misaligned")
    table=[["".join(g.char for g in c) for c in row] for row in cells]
    if any(not CELL.fullmatch(s) for row in table for s in row):
        return fail("matrix-ambiguous-cell")
    om=elem(None,"oMath")
    d=elem(om,"d")
    dp=elem(d,"dPr")
    elem(dp,"begChr",val="(")
    elem(dp,"endChr",val=")")
    m=elem(elem(d,"e"),"m")
    for row in table:
        mr=elem(m,"mr")
        for value in row:
            atom(elem(mr,"e"),value)
    return result("matrix",om)

def parse_subscript(glyphs):
    rs=rows(glyphs)
    fail=Outcome("review","ambiguous-subscript")
    if len(rs)!=2:
        return fail
    up,down=rs
    if len(up)!=1 or not 1<=len(down)<=3:
        return fail
    base=up[0]
    sub="".join(g.char for g in down)
    if not re.fullmatch(r"[A-Za-zα-ωΑ-Ω]",base.char) or not re.fullmatch(r"[ijkmn]+|[0-9]+",sub):
        return fail
    if not -.2*base.size<down[0].x-base.bbox[2]<.4*base.size:
        return fail
    if any(not .45*base.size<=g.size<=.82*base.size or not .16*base.size<=g.y-base.y<=.63*base.size for g in down):
        return fail
    if any(abs(a.bbox[2]-b.bbox[0])>.4*base.size for a,b in zip(down,down[1:])):
        return fail
    om=elem(None,"oMath")
    n=elem(om,"sSub")
    atom(elem(n,"e"),base.char)
    atom(elem(n,"sub"),sub)
    return result("subscript",om)
