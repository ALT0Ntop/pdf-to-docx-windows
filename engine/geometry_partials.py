from geometry_math import elem, atom

def propose_partials(glyphs, strokes):
    import re
    from xml.etree import ElementTree as ET
    cmap={0xf0b6:'∂',0xf078:'ξ',0xf068:'η',0xf071:'θ',0xf06a:'ϕ',0xf074:'τ'}
    dec=lambda g:cmap.get(ord(g.char),g.char) if 'symbol' in g.font.lower() else g.char
    def side(gs):
        main=sorted([g for g in gs if dec(g)=='∂' or re.fullmatch(r'[A-Za-zξηθϕτ]',dec(g))],key=lambda g:g.x)
        exps=[g for g in gs if dec(g) in ('2','3')]
        if len(main)+len(exps)!=len(gs) or not main or not re.fullmatch(r'(?:∂[A-Za-zξηθϕτ]){1,3}',''.join(map(dec,main))):return None
        if max(g.y for g in main)-min(g.y for g in main)>.85 or any(g.size<6 or g.size>20 for g in main):return None
        if any(b.bbox[0]-a.bbox[2]>.5*min(a.size,b.size) for a,b in zip(main,main[1:])):return None
        anchors={}
        for g in exps:
            c=[i for i,b in enumerate(main) if -.24*b.size<=g.bbox[0]-b.bbox[2]<=.42*b.size and
               .15*b.size<=b.y-g.y<=.65*b.size and .44*b.size<=g.size<=.85*b.size]
            if len(c)!=1 or c[0] in anchors:return None
            anchors[c[0]]=dec(g)
        return [(dec(g),anchors.get(i)) for i,g in enumerate(main)]
    out=[]
    for left,y,right in strokes:
        if not 8<right-left<55:continue
        gs=[g for g in glyphs if left-.65<(g.bbox[0]+g.bbox[2])/2<right+.65 and y-23<=g.y<=y+18]
        a=[g for g in gs if g.y<y-1];b=[g for g in gs if g.y>y+1]
        if len(a)+len(b)!=len(gs):continue
        sa,sb=side(a),side(b)
        if not sa or not sb or len(sa)!=2:continue
        if sa[1][1] is not None or any(x[1] for x in sb if x[0]=='∂'):continue
        if int(sa[0][1] or 1)!=sum(int(e or 1) for c,e in sb if c!='∂'):continue
        if any(abs((min(g.bbox[0] for g in sideg)+max(g.bbox[2] for g in sideg)-left-right)/2)>max(1.7,(right-left)*.13) for sideg in (a,b)):continue
        x0=min(left,min(g.bbox[0] for g in gs)); x1=max(right,max(g.bbox[2] for g in gs))
        y0=min(g.bbox[1] for g in gs);y1=max(g.bbox[3] for g in gs)
        if any((l,k,r)!=(left,y,right) and y0<k<y1 and l<x1 and r>x0 for l,k,r in strokes):continue
        om=elem(None,'oMath');f=elem(om,'f')
        for tag,seq in [('num',sa),('den',sb)]:
            p=elem(f,tag)
            for c,e in seq:
                if e:
                    s=elem(p,'sSup');atom(elem(s,'e'),c);atom(elem(s,'sup'),e)
                else:atom(p,c)
        out.append(((x0,y0,x1,y1),ET.tostring(om,encoding='unicode'),(left,y,right)))
    return out