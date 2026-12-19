"""Conservative page-level reconstruction of complete equation chains."""
from bisect import bisect_left
from statistics import median
from xml.etree import ElementTree as ET
import re
import pymupdf as fitz
from geometry_math import Glyph, Outcome, atom, elem, M
from geometry_fences import (scan_parentheses, virtualize_fences,
    original_fence_claim, omml_fence_nodes, wrap_omml_fences)
from geometry_scripts import scripts_geometry, _normalize, _balanced
from fraction_seeds import propose_fraction_rects
from geometry_partials import propose_partials

_REL=set("=<>≠≤≥≡≓≈≃∼⇒⇔∈⊂")
_STOP=set(",;.!?") # at a prose boundary, not inside brackets
_UNSUPPORTED=set("|^\\~∫∬∭∮∑∏√")
_BAD_EDGE=set("=<>≠≤≥≡≓≈≃∼⇒⇔∈⊂+−-±∓×÷*/·⋅⊗⊕∧∨:;,.")
_LATIN=re.compile(r"[A-Za-z]{4,}")

def ascii_prose(text):
    # These are operator spellings, not prose.
    return _LATIN.search(re.sub(r'\b(?:arcsin|arccos|arctan|sinh|cosh|tanh)\b',"",text))

_NARY=frozenset("\u2211\u220f\u222b")
_LARGE=frozenset("\u2211\u220f\u222b\u222c\u222d\u222e")
_LETTER=r"[A-Za-z\u0391-\u03a9\u03b1-\u03c9\u03d1\u03d5\u03d6\u03f1\u03f5]"
_LIMIT_ATOM=rf"(?:{_LETTER}|[0-9]{{1,3}}|\u221e)"

def _nary_row(row,em):
    if not row or len(row)>6:
        return None
    row=sorted(row,key=lambda g:g.x)
    if any(_normalize(g)!=g for g in row):
        return None
    if max(g.y for g in row)-min(g.y for g in row)>.065*em:
        return None
    if max(g.size for g in row)-min(g.size for g in row)>.08*em:
        return None
    if any(not -.09*em<=b.bbox[0]-a.bbox[2]<=.22*em or
           b.x-a.x<.08*em for a,b in zip(row,row[1:])):
        return None
    return "".join(g.char for g in row)

def _nary_bounds(op,small,y,em):
    upper=[g for g in small if g.y<y]
    lower=[g for g in small if g.y>y]
    if len(upper)+len(lower)!=len(small):
        return None
    if any(not .48*em<=g.size<=.82*em for g in small):
        return None
    sup=_nary_row(upper,em)
    sub=_nary_row(lower,em)
    if not sup or not sub or not re.fullmatch(_LIMIT_ATOM,sup):
        return None
    left,top,right,bottom=op.bbox
    if op.char=="\u222b":
        if not re.fullmatch(rf"(?:[-\u2212]?{_LIMIT_ATOM})",sub):
            return None
        if not all(.72*em<=y-g.y<=1.28*em for g in upper):
            return None
        if not all(.72*em<=g.y-y<=1.28*em for g in lower):
            return None
        if any(abs(min(g.bbox[0] for g in row)-left)>.16*em
               for row in (upper,lower)):
            return None
        return sub,sup,"undOvr"
    if not re.fullmatch(rf"{_LETTER}=(?:{_LETTER}|[0-9]{{1,3}})",sub):
        return None
    if not all(.82*em<=y-g.y<=1.90*em for g in upper):
        return None
    if not all(.43*em<=g.y-y<=1.35*em for g in lower):
        return None
    center=(left+right)*.5
    for row in (upper,lower):
        a=min(g.bbox[0] for g in row)
        b=max(g.bbox[2] for g in row)
        if abs((a+b)*.5-center)>.19*em:
            return None
        if a<left-.43*em or b>right+.43*em:
            return None
    return sub,sup,"undOvr"

def _nary_body(body,rules,y,em,integral,scripts):
    # Accept atoms, verified radicals and flat single-argument function factors.
    # An integral additionally requires an explicit terminal differential.
    if integral:
        if len(body)<3 or body[-2].char!="d" or not re.fullmatch(_LETTER,body[-1].char):
            return None
        if not -.13*em<=body[-1].bbox[0]-body[-2].bbox[2]<=.16*em:
            return None
        if not -.12*em<=body[-2].bbox[0]-body[-3].bbox[2]<=.42*em:
            return None
        tail=body[-2:]
        body=body[:-2]
    else:
        tail=[]
    if not body or any(_normalize(g)!=g for g in tail):
        return None
    if scripts:
        if integral or any(_normalize(g)!=g for g in body+scripts):
            return None
        text="".join(g.char for g in body)
        term=rf"(?:{_LETTER}|[0-9]{{1,3}})"
        group=rf"\({term}(?:[+\-−]{term})+\)"
        if not re.fullmatch(rf"(?:{term}|{group})",text):
            return None
        if any(not re.fullmatch(rf"(?:{_LETTER}|[0-9])",g.char) for g in scripts):
            return None
        result=scripts_geometry(body+scripts,nary_body=True)
        if result.status!="native" or result.reason!="scripts-inline":
            return None
        parsed=ET.fromstring(result.omml)
        if sum(len(t.text or "") for t in parsed.iterfind(".//{*}t"))!=len(body)+len(scripts):
            return None
        e=elem(None,"e")
        e.extend(parsed)
        return e,None
    if integral and len(body)>=4:
        text="".join(g.char for g in body)
        term=rf"(?:{_LETTER}|[0-9]{{1,3}})"
        group=rf"\({term}(?:[+\-−]{term})+\)"
        if not _balanced(text) or not re.fullmatch(
                rf"(?:{group})?(?:{_LETTER}\({_LETTER}\))+",text):
            return None
        if any(_normalize(g)!=g for g in body):
            return None
        if any(not -.15*em<=b.bbox[0]-a.bbox[2]<=.30*em
               for a,b in zip(body,body[1:])):
            return None
        e=elem(None,"e")
        for g in body+tail:
            atom(e,g.char)
        return e,None
    root=body[0].char=="\u221a"
    if len(body)!=(2 if root else 1):
        return None
    arg=body[-1]
    if not re.fullmatch(rf"(?:{_LETTER}|[0-9])",arg.char) or _normalize(arg)!=arg:
        return None
    e=elem(None,"e")
    stroke=None
    if root:
        sign=body[0]
        if not -.15*em<=arg.bbox[0]-sign.bbox[2]<=.14*em:
            return None
        hits=[(l,h,r) for l,h,r in rules
              if .62*em<=y-h<=1.10*em and
              abs(l-sign.bbox[2])<=.16*em and
              arg.bbox[0]-.20*em<=l<=arg.bbox[0]+.08*em and
              arg.bbox[2]-.04*em<=r<=arg.bbox[2]+.16*em]
        if len(hits)!=1:
            return None
        stroke=hits[0]
        rad=elem(e,"rad")
        elem(elem(rad,"radPr"),"degHide",val="1")
        elem(rad,"deg")
        atom(elem(rad,"e"),arg.char)
    else:
        atom(e,arg.char)
    for g in tail:
        atom(e,g.char)
    return e,stroke

def _nary_component(anchor,base,around,rules):
    # Only a complete, isolated RHS following an equality is eligible.
    if anchor.char!="=":
        return None
    y,em=anchor.y,anchor.size
    left=anchor.bbox[2]
    nearby=around(y-1.92*em,y+1.53*em)
    ops=[g for g in nearby if g.char in _LARGE and
         left-.08*em<=g.bbox[0]<=left+.78*em]
    if len(ops)!=1 or ops[0].char not in _NARY:
        return None
    op=ops[0]
    a,t,b,d=op.bbox
    min_width=.25 if op.char=="\u222b" else .34
    if not 1.10*em<=op.size<=2.65*em or not min_width*em<=b-a<=2.1*em:
        return None
    if not t<y-.42*em<d or not y-.54*em<=op.y<=y+.65*em:
        return None
    if not .03*em<=a-left<=.72*em:
        return None
    rightward=sorted((g for g in base if g!=op and g.x>anchor.x),key=lambda g:g.x)
    if not rightward:
        return None
    body=[]
    edge=b
    punctuation=None
    for i,g in enumerate(rightward):
        if g.char in ".," and body:
            has_prose=(i+1<len(rightward) and rightward[i+1].bbox[0]-g.bbox[2]>.23*em and
                       '\u0400'<=rightward[i+1].char<='\u052f')
            if (i!=len(rightward)-1 and not has_prose) or g.bbox[0]<=edge or abs(g.y-y)>.075*em:
                return None
            punctuation=g
            break
        if g.bbox[0]-edge>(1.28 if not body else .55)*em:
            if not body or op.char=="\u222b" or g.bbox[0]-edge>1.03*em:
                return None
            if not any(.48*em<=q.size<=.82*em and
                       (-.64*em<=q.y-y<=-.17*em or .11*em<=q.y-y<=.42*em) and
                       edge-.30*em<=q.x<=edge+.37*em and
                       g.bbox[0]-.30*em<=q.bbox[2]<=g.x+.10*em
                       for q in nearby):
                return None
        if g.bbox[0]<edge-.15*em or abs(g.y-y)>.075*em:
            return None
        body.append(g)
        edge=g.bbox[2]
    if not body:
        return None
    first=body[0].bbox[0]
    if first<b+.02*em:
        return None
    members=[op]+body
    small=[g for g in nearby if g not in members and g!=anchor and
           left+.01*em<=g.bbox[0] and g.bbox[2]<=first-.01*em]
    bounds=_nary_bounds(op,small,y,em)
    if bounds is None:
        return None
    sub,sup,location=bounds
    members.extend(small)
    start=min(g.bbox[0] for g in members)
    if start<left+.01*em or first-max([b]+[g.bbox[2] for g in small])>.52*em:
        return None
    scripts=[]
    if op.char!="\u222b":
        end=punctuation.bbox[0] if punctuation is not None else edge+1.70*em
        scripts=[g for g in nearby if g not in members and g!=punctuation and
                 first<=g.x and g.bbox[2]<=end and
                 .48*em<=g.size<=.82*em and
                 (-.64*em<=g.y-y<=-.17*em or .11*em<=g.y-y<=.42*em)]
        if scripts:
            members.extend(scripts)
            edge=max(g.bbox[2] for g in body+scripts)
            if punctuation is not None and edge>=punctuation.bbox[0]:
                return None
    if any(g not in members and g!=anchor and g!=punctuation and
           g.bbox[2]>left+.01*em and
           (g.bbox[0]<edge+.75*em or (abs(g.y-y)<=.12*em and (punctuation is None or g.x<=punctuation.x)))
           for g in nearby):
        return None
    parsed=_nary_body(body,rules,y,em,op.char=="\u222b",scripts)
    if parsed is None:
        return None
    expression,stroke=parsed
    m=elem(None,"oMath")
    n=elem(m,"nary")
    props=elem(n,"naryPr")
    elem(props,"chr",val=op.char)
    elem(props,"limLoc",val=location)
    elem(props,"grow",val="1")
    elem(props,"subHide",val="0")
    elem(props,"supHide",val="0")
    atom(elem(n,"sub"),sub)
    atom(elem(n,"sup"),sup)
    n.append(expression)
    box=fitz.Rect(start,min(g.bbox[1] for g in members),
                  edge,max(g.bbox[3] for g in members))
    if stroke is not None:
        box.y0=min(box.y0,stroke[1])
        box.x1=max(box.x1,stroke[2])
    return box,stroke,ET.tostring(m,encoding="unicode"),members

def solve(page_math):
    if page_math.rotated:
        return []
    allg=[g for _,_,d,g in page_math.chars if d>=.995]
    glyph_order=sorted(allg,key=lambda g:g.y)
    fence_pairs=scan_parentheses(allg)
    ys=[g.y for g in glyph_order]
    def around(lo,hi):
        return glyph_order[bisect_left(ys,lo):bisect_left(ys,hi)]
    rules=list(page_math.horizontal())
    components=[]
    # Each structural operand is backed by a verified original rule and glyphs.
    for rect,om,stroke in propose_partials(allg,rules):
        box=fitz.Rect(rect)
        left,y,right=stroke
        members=[g for g in around(y-23,y+18.001) if left-.65<(g.bbox[0]+g.bbox[2])*.5<right+.65]
        components.append((box,y,stroke,om,members))
    used=[tuple(c[0]) for c in components]
    for rect,result in propose_fraction_rects(allg,rules,used):
        box=fitz.Rect(rect)
        hits=[(l,y,r) for l,y,r in rules if y>=box.y0 and y<=box.y1 and l>=box.x0 and r<=box.x1]
        if len(hits)!=1:
            continue
        members=[g for _,g in page_math._glyphs(box)]
        components.append((box,hits[0][1],hits[0],result.omml,members))
    output=[]
    claimed=set()
    for anchor in glyph_order:
        if anchor.char not in _REL or anchor.size<6 or anchor.size>42 or anchor in claimed:
            continue
        y,em=anchor.y,anchor.size
        base=[g for g in around(y-.085*em,y+.085*em+.001) if .82*em<=g.size<=1.19*em]
        comp={}
        symbols=iter(c for c in "αβγδεζηθικλμνξοπρστφχψω" if all(g.char!=c for g in allg))
        nary=None
        proposal=_nary_component(anchor,base,around,rules)
        if proposal is not None:
            box,stroke,om,members=proposal
            symbol=next(symbols,None)
            if symbol is None or any(g in claimed for g in members):
                continue
            nary=Glyph(symbol,box.x0,y,em,
                       (box.x0,y-em,box.x1,y+.23*em),"")
            base=[g for g in base if g not in members]
            base.append(nary)
            comp[nary]=proposal
        virtual_fences, fence_sides = {}, []
        if nary is None and fence_pairs:
            nearby_fences=(p for p in fence_pairs if p.left.x-4*em <= anchor.x <= p.right.x+4*em)
            base,virtual_fences,fence_sides=virtualize_fences(base,nearby_fences,y,em,Glyph)
        for box,bar,stroke,om,members in components:
            if not members or not .025*em<=y-bar<=.55*em:
                continue
            if any(box.x0+.45<g.x<box.x1-.45 for g in base):
                continue
            c=next(symbols,None)
            if c is None:
                break
            surrogate=Glyph(c,box.x0,y,em,(box.x0,y-em,box.x1,y+.23*em),"")
            comp[surrogate]=(box,stroke,om,members)
            base.append(surrogate)
        base.sort(key=lambda g:g.x)
        start=base.index(anchor)
        smaller=[g for g in around(y-.64*em,y+.43*em) if .46*em<=g.size<=.85*em and
                 g not in base and abs(g.y-y)>=.10*em and _normalize(g) is not None]
        if nary is not None:
            smaller=[g for g in smaller if g not in comp[nary][3]]
        def script_bridge(a,b):
            between=sorted([g for g in smaller if a.bbox[2]-.26*em<=g.x and g.bbox[2]<=b.x+.10*em],key=lambda g:g.x)
            return bool(between and len(between)<=8 and
                        between[0].x-a.bbox[2]<=.53*em and
                        b.x-between[-1].bbox[2]<=.40*em and
                        all(k.x-j.bbox[2]<=.42*em for j,k in zip(between,between[1:])))
        def walk(incr):
            at=start
            depth=0
            opens,closes=("([{",")]}") if incr>0 else (")]}","([{")
            while 0<=at+incr<len(base):
                prev,cand=base[at],base[at+incr]
                a,b=(prev,cand) if incr>0 else (cand,prev)
                gap=b.bbox[0]-a.bbox[2]
                if (gap>em*.94 and not script_bridge(a,b)) or gap<-.40*em or _normalize(cand) is None:
                    break
                # A word gap between two bare operands starts a separate
                # text/equation island, rather than implied multiplication.
                if gap>.29*em and a.char.isalnum() and b.char.isalnum() and a not in comp and b not in comp and (
                      a.char.isascii() and b.char.isascii()) and not script_bridge(a,b):
                    break
                if gap>.22*em and b.char=="(" and b not in comp and a.char.isdigit() and re.fullmatch(
                    r"\([0-9.]+\)", "".join(g.char for g in base[base.index(b):base.index(b)+8]).rstrip(".,;")):
                    break
                    break
                if depth==0 and cand.char in _STOP:
                    peer=at+2*incr
                    if not (cand.char in ".," and prev.char.isdigit() and 0<=peer<len(base) and
                            base[peer].char.isdigit() and gap<=.23*em and
                            min(abs(base[peer].bbox[0]-cand.bbox[2]),
                                abs(cand.bbox[0]-base[peer].bbox[2]))<=.23*em):
                        break
                if cand.char in opens: depth+=1
                if cand.char in closes: depth-=1
                at+=incr
            return at
        lo,hi=walk(-1),walk(1)
        line=base[lo:hi+1]
        s="".join(g.char for g in line)
        if nary is not None:
            if len(line)<3 or line[-2:]!=[anchor,nary]:
                continue
            if sum(g.char in _REL for g in line)!=1:
                continue
        if len(line)<3 or ascii_prose(s) or s[0] in _BAD_EDGE or s[-1] in _BAD_EDGE or not _balanced(s):
            continue
        # Reject equation numbers attached as prose or margin annotations.
        if re.search(r"(?:log|sin|cos|tan|cot|lim|exp|max|min|sh|ch|th|arcsin|arccos|arctan)$",s):
            continue
        if re.search(r"[0-9]\([0-9.]+\)$",s):
            continue
        # Check actual glyph gaps, not just the concatenated math string:
        # "x = 2 or x = 3" contains two formulas and a prose connector.
        prose_chunks=[]
        for i,k in enumerate(line):
            if i==0 or k.bbox[0]-line[i-1].bbox[2]>=.21*em:
                prose_chunks.append("")
            prose_chunks[-1]+=k.char
        if {"or","and","if","for","then","where","when","with"} & {t.lower() for t in prose_chunks}:
            continue
        label=re.search(r"\([0-9.]+\)$",s)
        if label and label.start()>0 and line[label.start()].bbox[0]-line[label.start()-1].bbox[2]>=.19*em:
            continue
        if re.search(r"\([0-9]+(?:\.[0-9]+)+\)$",s):
            continue
        cands=[g for g in line if g in comp]
        allowed_rules={comp[g][1] for g in cands if comp[g][1] is not None}
        consumed=original_fence_claim((g for g in line if g not in comp),virtual_fences,fence_sides)
        if consumed is None:
            continue
        for c in cands:
            if nary is not None and consumed.intersection(comp[c][3]):
                break
            consumed.update(comp[c][3])
        else:
            c=None
        if c is not None:
            continue
        xlo,xhi=line[0].bbox[0],line[-1].bbox[2]
        # Never clip off a not-yet-recognized continuation. Tall operators,
        # missing fences/carets and unknown font symbols are forensic evidence,
        # not whitespace. Ignore distant prose and a real punctuation boundary.
        for ix,edge,side in ((lo-1,line[0],-1),(hi+1,line[-1],1)):
            if not 0<=ix<len(base):
                continue
            nbr=base[ix]
            dist=(edge.bbox[0]-nbr.bbox[2]) if side<0 else (nbr.bbox[0]-edge.bbox[2])
            if dist<=1.2*em and (nbr.char in _UNSUPPORTED or nbr.char in _REL or nbr.char in "+−-±∓×÷*/·⋅⊗⊕∧∨"):
                bad_edge=True
                break
            if dist<=.98*em and (nbr.char in "([{" if side>0 else nbr.char in ")]}"):
                bad_edge=True
                break
            if side>0 and dist<=.22*em and nbr.char=="!":
                bad_edge=True
                break
            if (side>0 and nbr.char=="," and ix+1<len(base) and
                0<=base[ix+1].bbox[0]-nbr.bbox[2]<=.22*em and
                _normalize(base[ix+1]) is not None and base[ix+1].char.isalnum()):
                bad_edge=True
                break
        else:
            bad_edge=False
        if bad_edge:
            continue
        # A relation such as n=0 directly under a large Σ/∫ is a bound,
        # not a formula to turn into a separate on-page equation.
        if any(g not in consumed and g.char in "∫∬∭∮∑∏" and g.size>=1.15*em and .56*em<=abs(g.y-y)<=2.30*em and
               xlo-.58*em<=g.x<=xhi+.58*em for g in around(y-2.31*em,y+2.31*em)):
            continue
        for g in around(y-.82*em,y+.52*em):
            if (g not in consumed and (g.char in _UNSUPPORTED or any(0xE000<=ord(ch)<=0xF8FF for ch in g.char)) and
                    xlo-1.33*em<=g.x<=xhi+1.12*em and abs(g.y-y)<.74*em):
                # If prose separates the operator from this candidate, it is
                # independent. This also handles two equations on one prose line.
                if not any((g.x<q.x<xlo or xhi<q.x<g.x) and q.char not in "()[].,;+-"
                           for q in base if _normalize(q) is None and q.char not in _UNSUPPORTED):
                    bad_edge=True
                    break
        if bad_edge:
            continue
        picked=[]
        bad=False
        for g in around(y-.68*em,y+.46*em):
            if g in consumed or g in base or not xlo-.05*em <=g.x<=xhi+.56*em:
                continue
            if not .46*em<=g.size<=.85*em or not (-.64*em<=g.y-y<=-.15*em or .10*em<=g.y-y<=.42*em):
                # If on the writing baseline but excluded (e.g. unknown narrow symbol), do not skip it.
                if abs(g.y-y)<.12*em and xlo+.4<g.x<xhi-.4:
                    bad=True
                    break
                continue
            if any(comp[c][0].x0<g.x<comp[c][0].x1 for c in cands):
                bad=True
                break
            picked.append(g)
            consumed.add(g)
        if bad or consumed&claimed:
            continue
        if nary is not None and any(g.bbox[2]>anchor.bbox[0] for g in picked):
            continue
        if any(g not in consumed and g.x>xhi and any(abs(g.y-q.y)<.085*em and
               -.24*em<=g.x-q.bbox[2]<=.31*em for q in picked) for g in smaller):
            continue
        # The existing one-level script parser checks unique script ownership and balanced syntax.
        # Trim PDF trailing punctuation beforehand, not via a destructive textual operation.
        result=scripts_geometry(line+picked, wide_index=True)
        if result.status!="native":
            # Scripts parser intentionally uses a smaller operator set. For flat equations,
            # preserve the exact recognized glyphs after validating syntax and geometrical gaps.
            if nary is not None or picked or any(_normalize(g) is None for g in line):
                continue
            m=elem(None,"oMath")
            for g in line: atom(m,g.char)
        else:
            m=ET.fromstring(result.omml)
        fence_targets=omml_fence_nodes(m,line,fence_sides,'{'+M+'}')
        if fence_targets is None:
            continue
        if cands:
            sub={g.char:ET.fromstring(comp[g][2])[0] for g in cands}
            n=0
            for i,run in enumerate(list(m)):
                val=run.find("{*}t")
                if val is not None and val.text in sub:
                    m.remove(run)
                    m.insert(i,sub[val.text])
                    n+=1
            if n!=len(cands):
                continue
        if fence_targets and not wrap_omml_fences(m,fence_targets,elem):
            continue
        rect=fitz.Rect(min([xlo]+[g.bbox[0] for g in consumed]),min(g.bbox[1] for g in consumed),
                       max([xhi]+[g.bbox[2] for g in consumed]),max(g.bbox[3] for g in consumed))
        if nary is not None:
            rect=rect | comp[nary][0]
        if nary is not None or fence_targets:
            source=list(page_math._glyphs(rect))
            if len(source)!=len(consumed) or any(d<.995 for d,g in source):
                continue
            if {g for _,g in source}!=consumed:
                continue
        if any(other not in consumed for other in [g for _,g in page_math._glyphs(rect)]):
            continue
        original_art=rect+(-.18,-.18,.18,.18)
        bad_stroke=False
        for path,items in page_math.paths:
            if not original_art.intersects(fitz.Rect(path)):
                continue
            for item in items:
                if item[0]=="l":
                    a,b=item[1:]
                    t=(min(a.x,b.x),(a.y+b.y)*.5,max(a.x,b.x))
                    if abs(a.y-b.y)<.2 and t in allowed_rules:
                        continue
                bad_stroke=True
                break
            if bad_stroke:
                break
        if bad_stroke:
            continue
        reason=("complete-chain-nary" if nary is not None else
                "complete-chain-fence" if fence_targets else
                "complete-chain-fraction" if cands else "complete-chain")
        out=Outcome("native",reason,ET.tostring(m,encoding="unicode"))
        output.append((rect,out,em,allowed_rules,{(g.x,g.y,g.bbox,g.font,g.char) for g in consumed},y))
        claimed.update(consumed)
    return output
