"""Native sums of one or two independently indexed factors; reject other ink."""
import re
import pymupdf as fitz
from double_norm_proof import prove_double_norm
from xml.etree import ElementTree as E
from geometry_math import elem,atom,Outcome
from symbol_font_proof import embedded,postscript,EXPECTED

OP=chr(0x2211)
COEF={"c",chr(0x0441),"x","y","a","b"}
SECOND={chr(0x03c6),chr(0x03d5),"x","y","a","b"}
SCRIPT=re.compile(r"[ijkn0-9]")
STOP={',','.',';',':'}

def key(g):
    return g.x,g.y,g.bbox,g.font,g.char

def word(g):
    return ("\u0400"<=g.char<="\u052f" and "Italic" not in g.font)

def native_factor(e,base,idx,exponent):
    if base.char not in "cfabxy\u0441\u03c6\u03d5":
        raise ValueError(base.char)
    t=elem(e,"sSubSup" if exponent else "sSub")
    atom(elem(t,"e"),base.char)
    atom(elem(t,"sub"),idx.char)
    if exponent:
        atom(elem(t,"sup"),exponent.char)

def parse_series(page,model,prior,font_cache,draw_tiles):
    if model.rotated:
        return prior
    glyphs=[g for _,_,d,g in model.chars if d>=.995]
    ops=[g for g in glyphs if g.char==OP]
    if not ops:
        return prior
    symbols={}
    for x in page.get_fonts(full=True):
        symbols.setdefault(postscript(x[3]),set()).add(x[0])
    proofs=set()
    for tr in page.get_texttrace():
        name=postscript(tr["font"])
        ids=symbols.get(name,set())
        if len(ids)!=1 or "symbol" not in name.lower():
            continue
        x=next(iter(ids));ref=(page.parent,x)
        if ref not in font_cache:font_cache[ref]=embedded(page.parent,x)
        for cp,gid,o,_ in tr["chars"]:
            if cp==0xf0e5 and font_cache[ref].get(cp)==(gid,EXPECTED[cp]):
                proofs.add((round(o[0],2),round(o[1],2),name))
    winners=[]
    vectors=page.get_drawings()
    for op in ops:
        if (round(op.x,2),round(op.y,2),postscript(op.font)) not in proofs:
            continue
        m=op.size
        left=op.x
        small=[g for g in glyphs if left-.34*m<=g.x<=left+.87*m and .42*m<=g.size<=.72*m]
        top=sorted((g for g in small if -.98*m<=g.y-op.y<=-.67*m),key=lambda g:g.x)
        bot=sorted((g for g in small if .52*m<=g.y-op.y<=.78*m),key=lambda g:g.x)
        if len(top)!=1 or top[0].char not in ("n","m","N","\u221e") or len(bot)!=3:
            continue
        name=bot[0].char; low=bot[2].char
        if name not in ("i","j","k") or bot[1].char!="=" or low not in "01":
            continue
        if len({round(g.y,1) for g in bot})!=1 or abs(top[0].x-(left+.14*m))>.13*m:
            continue
        cands=[g for g in glyphs if op.bbox[2]-.03*m<=g.x<=op.bbox[2]+.35*m
               and -.20*m<=g.y-op.y<=-.065*m and .63*m<=g.size<=.98*m and g.char in COEF]
        if len(cands)!=1:
            continue
        g0=cands[0];y=g0.y;em=g0.size
        baseline=sorted((g for g in glyphs if abs(g.y-y)<.10*em and .83*em<=g.size<=1.17*em),key=lambda g:g.x)
        before=[g for g in baseline if left-1.6*em<=g.x<left and g is not op]
        if before and not (word(before[-1]) or before[-1].char in STOP):
            continue
        following=[g for g in baseline if g.x>g0.x]
        first=following[0] if following else None
        factors=[g0]; call=[]
        if first is not None and first.char in SECOND and not word(first) and first.x-g0.x<1.6*em:
            factors.append(first);following=following[1:]
        if len(factors)==2 and following and following[0].char=="(":
            if len(following)<3 or following[1].char not in ("x","y","t") or following[2].char!=")":
                continue
            call=following[:3];following=following[3:]
        owner=[op]+top+bot+factors+call
        parsed=[]
        for i,b in enumerate(factors):
            lim=(factors[i+1].x if i+1<len(factors) else (call[0].x if call else b.x+1.6*em))
            cand=[g for g in glyphs if g not in owner and b.x+.10*em<=g.x<lim and .50*em<=g.size<=.81*em]
            sub=[g for g in cand if .135*em<=g.y-y<=.34*em and g.x<=b.bbox[2]+.32*em]
            sup=[g for g in cand if -.75*em<=g.y-y<=-.33*em and g.x<=b.bbox[2]+.47*em]
            if len(sub)!=1 or sub[0].char!=name or len(sup)>1 or (sup and sup[0].char!="2"):
                break
            owner+=sub+sup
            parsed.append((b,sub[0],sup[0] if sup else None))
        if len(parsed)!=len(factors):
            continue
        norms=[]
        relation=None
        if following and following[0].char in ("=","\u2264"):
            if len(following)<2 or following[1].char!="f" or call:
                continue
            relation=following[0]; g=following[1]
            proof=prove_double_norm(vectors,model.chars,(g.bbox[0]+g.bbox[2])*.5,g.y,power=True)
            if proof is None:
                continue
            norms.append(proof)
            rhs=[h for _,h in model._glyphs(fitz.Rect(proof.box))]
            if len(rhs)!=2 or g not in rhs or sorted(q.char for q in rhs)!=["2","f"]:
                continue
            owner.extend([relation,*rhs])
            following=following[2:]
            if len(factors)==2:
                phi=factors[1]
                if not parsed[1][2]:
                    continue
                proof=prove_double_norm(vectors,model.chars,(phi.bbox[0]+phi.bbox[2])*.5,phi.y,power=True)
                if (proof is None or
                    set(h for _,h in model._glyphs(fitz.Rect(proof.box)))!=set(parsed[1])):
                    continue
                norms.append(proof)
        bx=fitz.Rect(min(g.bbox[0] for g in owner),min(g.bbox[1] for g in owner),
                     max(g.bbox[2] for g in owner),max(g.bbox[3] for g in owner))
        for proof in norms:bx=bx | fitz.Rect(proof.box)
        if not norms and (not call or len(parsed)!=2 or any(q[2] for q in parsed)):
            continue
        if following and (not (word(following[0]) or following[0].char in STOP) or following[0].x<bx.x1-.12*em):
            continue
        if any((bx&r[0]).get_area()>0 for r in prior+winners):
            continue
        keys={key(g) for g in owner}
        from_src=list(model._glyphs(bx))
        if len(from_src)!=len(keys) or {key(g) for _,g in from_src}!=keys or any(d<.995 for d,_ in from_src):
            continue
        allowed={tuple(round(k,4) for k in (x,t,x,b)) for n in norms for x,t,b in n.strokes}
        touched=[q for q in vectors if bx.x0<=q["rect"].x1 and q["rect"].x0<=bx.x1
                 and bx.y0<=q["rect"].y1 and q["rect"].y0<=bx.y1]
        if {tuple(round(k,4) for k in q["rect"]) for q in touched}!=allowed or len(touched)!=len(allowed):
            continue
        consumed_tiles=[]
        for t in draw_tiles:
            close=[q for q in vectors if t.x0<=q["rect"].x1 and q["rect"].x0<=t.x1
                   and t.y0<=q["rect"].y1 and q["rect"].y0<=t.y1]
            if any(tuple(round(k,4) for k in q["rect"]) in allowed for q in close):
                if (not all(tuple(round(k,4) for k in q["rect"]) in allowed for q in close)
                    or any((t&fitz.Rect(o["bbox"])).get_area()>0 for o in page.get_image_info())):
                    break
                consumed_tiles.append(t)
        else:
            close=None
        if close is not None:
            continue
        if any((bx&fitz.Rect(o["bbox"])).get_area()>0 for o in page.get_image_info()):
            continue
        root=elem(None,"oMath"); n=elem(root,"nary");props=elem(n,"naryPr")
        elem(props,"chr",val=OP);elem(props,"limLoc",val="undOvr");elem(props,"grow",val="1")
        elem(props,"subHide",val="0");elem(props,"supHide",val="0")
        atom(elem(n,"sub"),name+"="+low);atom(elem(n,"sup"),top[0].char)
        b=elem(n,"e")
        for i,t in enumerate(parsed):
            if i==1 and len(norms)==2:
                b.extend(E.fromstring(norms[1].omml))
            else:
                native_factor(b,*t)
        if call:atom(b,"".join(g.char for g in call))
        if norms:
            atom(root,relation.char)
            root.extend(E.fromstring(norms[0].omml))
            draw_tiles[:]=[t for t in draw_tiles if t not in consumed_tiles]
        winners.append((bx,Outcome("native","complete-chain-sum-norm" if norms else "complete-chain-sum",E.tostring(root,encoding="unicode")),em,set(),keys,y))
    return prior+winners
