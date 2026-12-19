from geometry_math import elem, atom, Outcome

def axiom_overbar(glyphs, strokes):
    import re
    from xml.etree import ElementTree as ET
    glyphs=sorted(glyphs,key=lambda g:g.x)
    if not 3<=len(glyphs)<=80 or not strokes:
        return None
    if max(g.y for g in glyphs)-min(g.y for g in glyphs)>1.2:
        return None
    syms={0xf022:'∀',0xf028:'(',0xf029:')',0xf02b:'+',0xf03d:'=',0xf061:'α',0xf062:'β',0xf06c:'λ',0xf07b:'{',0xf07d:'}',0xf0a2:'′',0xf0c4:'⊗',0xf0c5:'⊕',0xf0ce:'∈'}
    symbols=[syms.get(ord(g.char),g.char) if 'symbol' in g.font.lower() else g.char for g in glyphs]
    text=''.join(symbols)
    if not re.fullmatch(r'[A-Za-z0-9αβλ∀⊗⊕∈′+−=(),.{}]+',text) or not any(c in text for c in '⊗⊕∈'):
        return None
    if re.search(r'[A-Za-z]{3,}',text):
        return None
    pairs={')':'(','}':'{'}; stack=[]
    for c in text:
        if c in '({': stack.append(c)
        elif c in pairs and (not stack or stack.pop()!=pairs[c]): return None
    if stack: return None
    bars=set()
    for left,y,right in strokes:
        options=[i for i,(g,c) in enumerate(zip(glyphs,symbols)) if c in 'xyzuv0' and
            abs((left+right-g.bbox[0]-g.bbox[2])/2)<=1.4 and
            .63*(g.bbox[2]-g.bbox[0])<=right-left<=1.4*(g.bbox[2]-g.bbox[0]) and
            .44*g.size<=g.y-y<=1.15*g.size]
        if len(options)!=1 or options[0] in bars:
            return None
        bars.add(options[0])
    om=elem(None,'oMath')
    for i,c in enumerate(symbols):
        if i in bars:
            b=elem(om,'bar')
            elem(elem(b,'barPr'),'pos',val='top')
            atom(elem(b,'e'),c)
        else:
            atom(om,c)
    return ET.tostring(om,encoding='unicode')

def propose_bar_rows(glyphs, strokes):
    """Return (crop, OMML, claimed_rules); original tile stays if any uncertainty."""
    import re
    from bisect import bisect_left,bisect_right
    codes={0xf022,0xf028,0xf029,0xf02b,0xf03d,0xf061,0xf062,0xf06c,0xf07b,0xf07d,0xf0a2,0xf0c4,0xf0c5,0xf0ce}
    strong={'⊗','⊕','∈',chr(0xf0c4),chr(0xf0c5),chr(0xf0ce)}
    def allowed(g):
        return bool(re.fullmatch(r'[A-Za-z0-9αβλ∀⊗⊕∈′+−=(),.{}]',g.char)) or (
            len(g.char)==1 and ord(g.char) in codes and 'symbol' in g.font.lower())
    if not strokes: return []
    ordered=sorted((g for g in glyphs if g.char.strip()),key=lambda g:g.y)
    ys=[g.y for g in ordered]
    baselines=[]
    for g in ordered:
        if not baselines or g.y-baselines[-1][0].y>1.18: baselines.append([])
        baselines[-1].append(g)
    results=[]
    for y0row in baselines:
        row=sorted(y0row,key=lambda g:g.x)
        if not any(g.char in strong for g in row): continue
        chunks=[[]]
        for g in row:
            if not allowed(g):
                if chunks[-1]: chunks.append([])
                continue
            if chunks[-1]:
                last=chunks[-1][-1]
                if g.bbox[0]-last.bbox[2] > max(3.0,.95*min(g.size,last.size)):
                    chunks.append([])
            chunks[-1].append(g)
        for part in chunks:
            while part and part[-1].char in '.,': part.pop()
            if len(part)<3 or not any(g.char in strong for g in part): continue
            if part[0].char in '=+,' or part[-1].char in '=+,': continue
            lo,hi=min(g.bbox[0] for g in part),max(g.bbox[2] for g in part)
            y=sum(g.y for g in part)/len(part)
            rs=[r for r in strokes if lo-.7<=(r[0]+r[2])/2<=hi+.7 and y-15<=r[1]<=y-4]
            if not rs: continue
            # A second baseline within the actual math ink neighborhood may be
            # a fraction, script or matrix. Never flatten it into this line.
            own={id(g) for g in part}
            near=ordered[bisect_left(ys,y-13):bisect_right(ys,y+10)]
            if any(id(g) not in own and lo+.3<(g.bbox[0]+g.bbox[2])/2<hi-.3 for g in near):
                continue
            omml=axiom_overbar(part,rs)
            if not omml: continue
            crop=(min(lo,min(r[0] for r in rs)),min(min(g.bbox[1] for g in part),min(r[1] for r in rs)),
                  max(hi,max(r[2] for r in rs)),max(g.bbox[3] for g in part))
            results.append((crop,Outcome('native','baseline-overbars',omml),max(g.size for g in part),tuple(rs)))
    return results