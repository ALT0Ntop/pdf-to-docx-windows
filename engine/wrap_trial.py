"""A narrowly proved two-row continuation of one displayed function identity."""
import re
import xml.etree.ElementTree as E
import pymupdf as fitz
from geometry_math import Outcome, atom, elem

F=r"[A-Za-z]\(([A-Za-z])\)"
HEAD=re.compile(F+r"=([A-Za-z]\(\1\)(?:[+\u2212-][A-Za-z]\(\1\)){2,8})")
TAIL=re.compile(r"(?:[+\u2212-][A-Za-z]\([A-Za-z]\)){2,8}")

def owner(g):
    return (g.x,g.y,g.bbox,g.font,g.char)

def propose_wraps(page, page_math, rows, stats=None):
    if page_math.rotated or not rows:
        return rows
    if len(rows)>2000:
        return rows
    gs=None
    out=list(rows)
    all_claimed=set().union(*(row[4] for row in rows))
    for i,row in enumerate(rows):
        box,res,em,rules,own,y=row
        if res.reason!="complete-chain" or rules or box.width<5*em:
            continue
        root=E.fromstring(res.omml)
        if any(not c.tag.endswith("}r") for c in root):
            continue
        ht="".join(q.text or "" for q in root.findall(".//{*}t"))
        m=HEAD.fullmatch(ht)
        if not m:
            continue
        if gs is None:
            gs=[g for _,_,d,g in page_math.chars if d>=.995 and g.char.strip()]
        left=[g for g in gs if abs(g.y-y)<=.10*em]
        if {owner(g) for g in left}!=own or len(left)!=len(own):
            continue
        head_font={g.font for g in left}
        if len(head_font)!=1 or not re.search(r"(?i)italic|timesi|cambria.?math",next(iter(head_font))):
            continue
        xs=[g.x for g in left if g.char=="="]
        if len(xs)!=1:
            continue
        eqx=xs[0]
        next_row=sorted((g for g in gs if y+.9*em<=g.y<=y+1.67*em),key=lambda g:g.x)
        if not next_row or max(g.y for g in next_row)-min(g.y for g in next_row)>.10*em:
            continue
        if any(g.font not in head_font or abs(g.size-em)>.10*em for g in next_row):
            continue
        tail="".join(g.char for g in next_row)
        if TAIL.fullmatch(tail) is None or any(x!=m[1] for x in re.findall(r"\(([A-Za-z])\)",tail)):
            continue
        if not abs(next_row[0].x-eqx)<=.23*em:
            continue
        if abs(box.x1-max(g.bbox[2] for g in next_row))>2*em:
            continue
        if any(max(0,b.x-a.bbox[2])>.5*em for a,b in zip(next_row,next_row[1:])):
            continue
        tail_keys={owner(g) for g in next_row}
        if tail_keys & all_claimed:
            continue
        merged=box | fitz.Rect(min(g.bbox[0] for g in next_row),min(g.bbox[1] for g in next_row),
                              max(g.bbox[2] for g in next_row),max(g.bbox[3] for g in next_row))
        complete=own|tail_keys
        glyphs=list(page_math._glyphs(merged))
        visible=[(d,g) for d,g in glyphs if g.char.strip()]
        if len(visible)!=len(complete) or {owner(g) for _,g in visible}!=complete or any(d<.995 for d,_ in visible):
            continue
        b=merged+(-.35,-.35,.35,.35)
        if not page.rect.contains(b):
            continue
        if any(b.x0<=d.x1 and d.x0<=b.x1 and b.y0<=d.y1 and d.y0<=b.y1
               for d in map(lambda k:fitz.Rect(k[0]),page_math.paths)):
            continue
        if any((merged&fitz.Rect(p["bbox"])).get_area()>0 for p in page.get_image_info()):
            continue
        if any(next_row[-1].y + .75*em <= g.y <= next_row[-1].y + 1.7*em
               and eqx-.2*em<=g.x<=eqx+1.5*em and g.char in "+-\u2212" for g in gs):
            continue
        top=elem(None,"oMath")
        array=elem(top,"eqArr")
        props=elem(array,"eqArrPr")
        # Word consumes the exact row spacing below in twips, verified by rendering.
        elem(props,"rSpRule",val="3")
        elem(props,"rSp",val=str(round(20*(next_row[0].y-y))))
        first=elem(array,"e")
        lr=elem(array,"e")
        for child in list(root):
            q=child.find("{*}t")
            if q is not None and q.text=="=":
                atom(first,"&")
            first.append(child)
        atom(lr,"&")
        for g in next_row:
            atom(lr,g.char)
        all_claimed|=tail_keys
        out[i]=(merged,Outcome("native","complete-chain-wrap",E.tostring(top,encoding="unicode")),em,rules,complete,y)
    return out
