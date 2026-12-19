"""Conservative source proof for f and indexed phi double-norms."""
import math
from dataclasses import dataclass
from xml.etree import ElementTree as ET

M = "http://schemas.openxmlformats.org/officeDocument/2006/math"
def put(parent, tag, value=None):
    child = ET.SubElement(parent, "{%s}%s" % (M, tag))
    if value is not None:
        child.set("{%s}val" % M, value)
    return child

def atom(parent, value):
    put(put(parent, "r"), "t").text = value

@dataclass(frozen=True)
class Proof:
    box: tuple
    strokes: tuple
    omml: str
    power: bool

def prove_double_norm(drawings, glyphs, seed_x, seed_y, *, power):
    """Seed must be the occupant glyph's bbox center x and baseline y.
    Glyphs must be the full page (PageMath.chars), not a cropped fragment.
    Four nearby paths must be isolated single line strokes.
    """
    if not all(map(math.isfinite, (seed_x, seed_y))):
        return None
    supports = []
    for path in drawings:
        items = path["items"]
        if path["type"] != "s" or len(items) != 1 or items[0][0] != "l":
            continue
        _, p, q = items[0]
        if (abs(p.x-q.x) <= .08 and .45 <= (path.get("width") or 0) <= .60
            and 16.8 <= abs(p.y-q.y) <= 18.5):
            x = (p.x+q.x)/2
            top, bottom = sorted((p.y,q.y))
            if abs(x-seed_x) <= 20 and abs(seed_y-(top+bottom)/2) <= 6:
                supports.append((x,top,bottom,path["width"],path))
    supports.sort(key=lambda t: t[0])
    candidates = []
    for a,b,c,d in zip(supports,supports[1:],supports[2:],supports[3:]):
        if not (a[0]<b[0]<seed_x<c[0]<d[0] and 1.8<=b[0]-a[0]<=2.35
                and 1.8<=d[0]-c[0]<=2.35 and 11.5<=c[0]-b[0]<=21
                and all(abs(t[1]-a[1])<=.18 and abs(t[2]-a[2])<=.18
                        and abs(t[3]-a[3])<=.06 for t in (b,c,d))):
            continue
        x0,y0,x1,y1=a[0]-.32, a[1]-.32, d[0]+(.32 if not power else 8), a[2]+.32
        ids={id(t[-1]) for t in (a,b,c,d)}
        # Reject any intersecting extra vector path, even if it is not vertical.
        if any(id(p) not in ids and p["rect"][0]<=x1 and p["rect"][2]>=x0
               and p["rect"][1]<=y1 and p["rect"][3]>=y0 for p in drawings):
            continue
        inside=[]; exponent=[]
        for x,y,direction,g in glyphs:
            if not (y0-1 <= y <= y1 and x0<=x<=x1): continue
            if direction<.995: break
            if b[0]<x<c[0]:
                if g.bbox[0]<b[0]-.25 or g.bbox[2]>c[0]+.25: break
                inside.append(g)
            elif (power and d[0]<x<=x1 and g.char=="2" and 8.5<=g.size<=11.5
                  and d[0]+.5<=g.bbox[0]<=d[0]+3 and 7<=seed_y-g.y<=10):
                exponent.append(g)
            else:
                break
        else:
            bases=[g for g in inside if abs(g.y-seed_y)<=.2 and 14<=g.size<=16]
            if len(exponent)!=int(power) or len(bases)!=1:
                continue
            base=bases[0]; rest=[g for g in inside if g is not base]
            if base.char=="f" and "Italic" in base.font and not rest:
                index=None
            elif (base.char=="ϕ" and base.font=="SymbolMT" and len(rest)==1
                  and rest[0].char in ("k","n") and "Italic" in rest[0].font
                  and 8.5<=rest[0].size<=11.5 and 3<=rest[0].y-base.y<=5
                  and rest[0].bbox[0]>=base.bbox[2]-.5):
                index=rest[0].char
            else:
                continue
            root=ET.Element("{%s}oMath" % M)
            delimparent=put(put(root,"sSup"),"e") if power else root
            node=put(delimparent,"d"); props=put(node,"dPr")
            put(props,"begChr","‖"); put(props,"endChr","‖")
            body=put(node,"e")
            if index:
                sub=put(body,"sSub"); atom(put(sub,"e"),base.char); atom(put(sub,"sub"),index)
            else:
                atom(body,base.char)
            if power: atom(put(root[0],"sup"),"2")
            x1=exponent[0].bbox[2]+.1 if power else x1
            y0=min(y0,exponent[0].bbox[1]-.1) if power else y0
            candidates.append(Proof((x0,y0,x1,y1),tuple(t[:3] for t in (a,b,c,d)),
                                  ET.tostring(root,encoding="unicode"),power))
    return candidates[0] if len(candidates)==1 else None
