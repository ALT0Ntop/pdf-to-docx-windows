"""Verify actual embedded Windows Symbol cmap and glyph identities; never transcribe."""
from collections import Counter
import io
import re
import sys
import pymupdf as fitz
from fontTools.ttLib import TTFont,TTLibError

EXPECTED={
  0xF0E5:"summation",0xF0D5:"product",0xF0D6:"radical",
  0xF0E6:"parenlefttp",0xF0E7:"parenleftex",0xF0E8:"parenleftbt",
  0xF0F6:"parenrighttp",0xF0F7:"parenrightex",0xF0F8:"parenrightbt",
  0xF0F2:"integral",0xF0F3:"integraltp",0xF0F4:"integralex",0xF0F5:"integralbt",
}

def postscript(n):return re.sub(r"^[A-Z]{6}\+","",n)

def embedded(doc,xref,expected=EXPECTED):
    try:
        name,ext,kind,blob=doc.extract_font(xref)
        if ext not in {"otf","ttf"} or not 1<=len(blob)<=8_000_000:
            return {}
        with TTFont(io.BytesIO(blob),lazy=True) as f:
            tables=[t for t in f["cmap"].tables if t.platformID==3 and t.platEncID==0 and t.isSymbol()]
            if len(tables)!=1:
                return {}
            cmap=tables[0].cmap
            remap={}
            for cp,n in expected.items():
                if cmap.get(cp)!=n:
                    continue
                gid=f.getGlyphID(n)
                aliases={k for k,g in cmap.items() if f.getGlyphID(g)==gid}
                if gid and aliases=={cp}:
                    remap[cp]=(gid,n)
            return remap
    except (RuntimeError,TTLibError,KeyError,ValueError,TypeError):
        return {}

def inventory(doc):
    cache={}; verdict=Counter(); forms=set(); actual=0
    for p in doc:
        byname={}
        for x,*others in p.get_fonts(full=True):
            name=postscript(others[2])
            if "symbol" in name.lower():
                byname.setdefault(name,set()).add(x)
        for span in p.get_texttrace():
            name=postscript(span["font"])
            for cp,gid,*_ in span["chars"]:
                if cp not in EXPECTED or "symbol" not in name.lower():
                    continue
                xrefs=byname.get(name,set())
                match=False
                if len(xrefs)==1:
                    x=next(iter(xrefs))
                    if x not in cache:cache[x]=embedded(doc,x)
                    match=cache[x].get(cp)==(gid,EXPECTED[cp])
                verdict[(EXPECTED[cp],"verified" if match else "uncertain")]+=1
        actual+=b"/ActualText" in p.read_contents()
        forms.update(x[0] for x in p.get_xobjects())
    alt_form=0
    for x in forms:
        if doc.xref_is_stream(x):
            alt_form+=b"/ActualText" in doc.xref_stream(x)
    return verdict,actual,alt_form,len(forms)

if __name__=="__main__":
    with fitz.open(sys.argv[1]) as d:
        counts,page,fm,total=inventory(d)
        print("ActualText markers in pages / forms:",page,fm,"unique forms",total)
        for (glyph,status),n in sorted(counts.items()):
            print(glyph,status,n)
