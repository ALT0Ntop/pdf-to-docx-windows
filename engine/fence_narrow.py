"""Trial: only a strictly sized family of proved five-fraction fences."""
from xml.etree import ElementTree as E
from geometry_fences import scan_parentheses
from fence_engine import solve
from symbol_font_proof import embedded, postscript, EXPECTED
M="{http://schemas.openxmlformats.org/officeDocument/2006/math}"
PARTS=frozenset((0xf0e6,0xf0e7,0xf0e8,0xf0f6,0xf0f7,0xf0f8))

def select(page, model, prior, cache):
    if model.rotated:
        return prior
    pairs=scan_parentheses([g for _,_,d,g in model.chars if d>=.995])
    if not pairs:
        return prior
    selected=[]
    for row in solve(model):
        box,result,size,rules,keys,baseline=row
        if result.reason!="complete-chain-fence" or not 16<=box.width/size<=23 or not 2.8<=box.height/size<=3.25:
            continue
        tree=E.fromstring(result.omml)
        if sum(1 for _ in tree.iter(M+"f"))!=5 or sum(1 for _ in tree.iter(M+"sSup"))!=5 or sum(1 for _ in tree.iter(M+"d"))!=1:
            continue
        # A new claim may not replace an earlier whole-chain owner.
        if any(keys&r[4] or (box&r[0]).get_area()>0 for r in prior+selected):
            continue
        consumed=[k for k in keys if len(k[-1])==1 and ord(k[-1]) in PARTS]
        if len(consumed)<4:
            continue
        fonts={}
        for it in page.get_fonts(full=True):
            fonts.setdefault(postscript(it[3]),set()).add(it[0])
        tr={}
        for span in page.get_texttrace():
            name=postscript(span["font"]); xrefs=fonts.get(name,set())
            if len(xrefs)!=1 or "symbol" not in name.lower():
                continue
            x=next(iter(xrefs))
            k=(page.parent,x)
            if k not in cache:cache[k]=embedded(page.parent,x)
            info=cache[k]
            for cp,gid,origin,_ in span["chars"]:
                if cp in PARTS and info.get(cp)==(gid,EXPECTED[cp]):
                    tr[(cp,round(origin[0],2),round(origin[1],2),name)]=True
        if any((ord(k[-1]),round(k[0],2),round(k[1],2),postscript(k[3])) not in tr for k in consumed):
            continue
        selected.append(row)
    return prior+selected
