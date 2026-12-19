"""Conservative OMML for a flat relation or one-level inline scripts."""
from statistics import median
from xml.etree import ElementTree as ET
import re
from geometry_math import Glyph, Outcome, atom, elem

_SYM = {int(a,16): chr(int(b,16)) for a,b in (
    pair.split(":") for pair in (
    "22:2200 24:2203 28:0028 29:0029 2A:2217 2B:002B 2D:2212 2F:002F "
    "3C:003C 3D:003D 3E:003E 44:0394 46:03A6 47:0393 5B:005B 5D:005D "
    "61:03B1 62:03B2 64:03B4 65:03B5 66:03C6 67:03B3 68:03B7 6A:03D5 "
    "6C:03BB 6D:03BC 70:03C0 72:03C1 74:03C4 77:03C9 78:03BE 79:03C8 "
    "7B:007B 7D:007D A2:2032 A3:2264 A5:221E AB:2194 AE:2192 AF:2193 "
    "B1:00B1 B2:2033 B3:2265 B4:00D7 B6:2202 B9:2260 BA:2261 C4:2297 "
    "C5:2295 C8:222A CC:2282 CE:2208 D7:22C5 D9:2227 DB:21D4 DE:21D2 "
    "E5:2211 F2:222B").split())}
_REL = frozenset("\u2253=<>≤≥≠≡≈∈⊂→⇒⇔")
_BINARY = frozenset("+−-×÷*/∗⋅⊕⊗±∪∧")
_BASE = re.compile(r"[\u00b5A-Za-z0-9\u0391-\u03A9\u03B1-\u03C9ϑϕϵϱϖ]+")
_SAFE = re.compile(r"[\u00b5\u2253A-Za-z0-9\u0391-\u03A9\u03B1-\u03C9ϑϕϵϱϖ∞′″'.…⋯,;=%<>≤≥≠≡≈∈⊂→⇒⇔+−\-×÷*/∗⋅⊕⊗±∪∧∀∃()\[\]{}]")
_TOKEN = re.compile(r"[\u00b5A-Za-z0-9\u0391-\u03A9\u03B1-\u03C9ϑϕϵϱϖ+\-−,.]+")
_LATIN = re.compile(r"[A-Za-z]{4,}")

def _review(reason):
    return Outcome("review", "scripts-" + reason)

def _normalize(g):
    if len(g.char) != 1:
        return None
    cp = ord(g.char)
    font = g.font.split("+")[-1].lower().replace("-", "").replace(" ", "")
    if 0xE000 <= cp <= 0xF8FF:
        if font in {"symbol", "symbolmt"} and 0xF000 <= cp <= 0xF0FF:
            ch = _SYM.get(cp & 0xFF)
        elif font == "mtextra":
            ch = {0xF04B:"…", 0xF04C:"⋯"}.get(cp)
        elif font == "euclidextra":
            ch = {0xF04B:"…"}.get(cp)
        else:
            ch = None
    else:
        ch = g.char
    if not ch or not _SAFE.fullmatch(ch):
        return None
    return Glyph(ch,g.x,g.y,g.size,g.bbox,g.font)

def _balanced(text):
    stack = []
    counterpart = {")":"(","]":"[","}":"{"}
    for c in text:
        if c in "([{":
            stack.append(c)
        elif c in counterpart:
            if not stack or stack.pop() != counterpart[c]:
                return False
    return not stack

def _gaps(seq, em, maxgap=.95):
    return all(-.19*em <= b.bbox[0]-a.bbox[2] <= maxgap*em and b.x-a.x>.08*em
               for a,b in zip(seq,seq[1:]))

def scripts_geometry(glyphs, wide_index=False, nary_body=False):
    """Call only for nonoverlapping formula crops with no drawing strokes."""
    raw = [g for g in glyphs if g.char.strip()]
    if not (2 if nary_body else 3) <= len(raw) <= 95:
        return _review("length")
    normalized = [_normalize(g) for g in raw]
    if any(g is None for g in normalized):
        return _review("unknown-glyph")
    # Use largest text size (excluding punctuation) as a structural prior.
    em = max((g.size for g in normalized if _BASE.fullmatch(g.char)), default=0.0)
    if not 5 <= em <= 75:
        return _review("scale")
    major = [g for g in normalized if .85*em<=g.size<=1.08*em and _BASE.fullmatch(g.char)]
    if not major:
        return _review("baseline")
    y = median(g.y for g in major)
    line = []
    script_glyphs = []
    for g in normalized:
        ratio = g.size/em
        dy = (g.y-y)/em
        if .85 <= ratio <= 1.11 and abs(dy) <= .145:
            line.append(g)
        elif .48 <= ratio <= .82 and (-.64 <= dy <= -.17 or .11 <= dy <= .42):
            script_glyphs.append((g, "sup" if dy<0 else "sub"))
        else:
            return _review("ambiguous-height")

    line.sort(key=lambda g:g.x)
    s = "".join(g.char for g in line)
    if not line or not _balanced(s) or _LATIN.search(s) or s[0] in _REL or s[-1] in _REL:
        return _review("baseline-syntax")
    relations = sum(c in _REL for c in s)
    if len(line)<2 and not script_glyphs:
        return _review("not-a-chain")
    if len(line)>1 and not script_glyphs and (not relations or not any(c.isalnum() for c in s)):
        return _review("not-a-chain")
    if any(a in _REL and b in _REL for a,b in zip(s,s[1:])):
        return _review("relation-overlap")
    if not _gaps(line,em,(2.75 if wide_index else 1.03) if script_glyphs else .76):
        return _review("baseline-gap")
    if not script_glyphs and s[0] in ",;":
        return _review("baseline-prefix")

    # Each small glyph has a unique intervening baseline gap to its right.
    scripts = {}
    i_max = len(line)-1
    for g, kind in sorted(script_glyphs, key=lambda a:a[0].x):
        matches=[]
        for i,b in enumerate(line):
            if not (_BASE.fullmatch(b.char) or b.char in ")]}"):
                continue
            right = line[i+1].x if i<i_max else b.bbox[2]+1.7*em
            # A script can overhang the end of an italic base slightly, but no
            # part may occupy the following baseline glyph's visual footprint.
            if (g.x >= max(b.x+.20*em, b.bbox[2]-.30*em) and
                g.x <= b.bbox[2]+1.35*em and
                g.bbox[2] <= right+.10*em):
                matches.append(i)
        if len(matches) != 1:
            return _review("ambiguous-attachment")
        scripts.setdefault(matches[0],{}).setdefault(kind,[]).append(g)
    for i, groups in scripts.items():
        b=line[i]
        for group in groups.values():
            grouptxt = "".join(g.char for g in group)
            if (not _TOKEN.fullmatch(grouptxt) or not any(c.isalnum() for c in grouptxt) or grouptxt[-1] in "+−-,." or len(group)>8 or
                max(g.y for g in group)-min(g.y for g in group)>.075*em or
                not _gaps(group,em,.30) or group[0].x-b.bbox[2]>(.53 if wide_index else .37)*em):
                return _review("uncertain-index")

    m=elem(None,"oMath")
    nodes=[]
    stack=[]
    matching={")":"(","]":"[","}":"{"}
    pairs={}
    for i,b in enumerate(line):
        if b.char in "([{":
            stack.append((b.char,i))
        elif b.char in matching:
            pairs[i]=stack.pop()[1]
    for i,b in enumerate(line):
        x=elem(None,"e")
        atom(x,b.char)
        group=[(i,x[0])]
        if i not in scripts:
            nodes.extend(group)
            continue
        if i in pairs:
            start=pairs[i]
            prior=[t for k,t in nodes if k>=start]
            if not prior:
                return _review("compound-base")
            nodes=[(k,t) for k,t in nodes if k<start]
            group=[(start,t) for t in prior]+group
        spec=scripts[i]
        node=elem(None,"sSubSup" if len(spec)==2 else "sSup" if "sup" in spec else "sSub")
        base=elem(node,"e")
        for _,n in group:
            base.append(n)
        for k in ("sub","sup"):
            if k in spec:
                atom(elem(node,k),"".join(g.char for g in spec[k]))
        nodes.append((group[0][0],node))
    for _,n in nodes:
        m.append(n)
    return Outcome("native", "scripts-inline" if script_glyphs else "scripts-flat-relation",
                   ET.tostring(m,encoding="unicode"))

