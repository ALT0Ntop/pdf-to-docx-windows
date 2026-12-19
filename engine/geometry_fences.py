"""Conservative recognition of complete SymbolMT tall round-parenthesis pairs.

Return source-backed pairs only. The caller must still check that the full
enclosing equation consumes both sides, plus every glyph and drawing.
"""
from dataclasses import dataclass
from statistics import median

_LEFT = "\uf0e6\uf0e7\uf0e8"
_RIGHT = "\uf0f6\uf0f7\uf0f8"
_ACCEPTED_FONTS = {"symbol", "symbolmt"}


def _font(glyph):
    return glyph.font.rsplit("+", 1)[-1].lower().replace("-", "").replace(" ", "")


@dataclass(frozen=True)
class Side:
    glyphs: tuple
    x: float
    top: float
    bottom: float
    size: float


@dataclass(frozen=True)
class Pair:
    left: Side
    right: Side

    @property
    def glyphs(self):
        return (*self.left.glyphs, *self.right.glyphs)

    def supports(self, baseline, size):
        if not .83 <= self.left.size / size <= 1.19:
            return False
        low = max(self.left.glyphs[0].y, self.right.glyphs[0].y)
        high = min(self.left.glyphs[-1].y, self.right.glyphs[-1].y)
        return low + .07 * size < baseline < high - .07 * size


def _sides(glyphs, kind):
    eligible = sorted(
        (g for g in glyphs if g.char in kind and _font(g) in _ACCEPTED_FONTS and
         5 <= g.size <= 55),
        key=lambda g: (g.x, g.y),
    )
    columns = []
    for g in eligible:
        if not columns or g.x - columns[-1][0].x > min(.70, .062*g.size):
            columns.append([])
        columns[-1].append(g)
    for col in columns:
        current = []
        prev = None
        for g in sorted(col, key=lambda g: (g.y, g.bbox[1], g.char)):
            if (prev is not None and
                (not .14 * prev.size <= g.y-prev.y <= 1.03 * prev.size or
                 not .94 <= g.size/prev.size <= 1.06)):
                current = []
            prev = g
            if g.char == kind[0]:
                current = [g]
            elif g.char == kind[1] and current and len(current) < 12:
                current.append(g)
            elif g.char == kind[2] and current and 1 <= len(current) <= 12:
                src = (*current, g)
                em = median(g.size for g in src)
                if (max(q.x for q in src)-min(q.x for q in src) <= min(.7, .062*em) and
                    .38*em <= src[-1].y-src[0].y <= 5.2*em):
                    yield Side(src, median(q.x for q in src), min(q.bbox[1] for q in src),
                               max(q.bbox[3] for q in src), em)
                current = []
            else:
                current = []


def _matches(left, right):
    if not 1.0 * left.size <= right.x-left.x <= 32*left.size:
        return False
    if len(left.glyphs) != len(right.glyphs) or not .94 <= right.size/left.size <= 1.06:
        return False
    v = min(1.05, .075*left.size)
    return (abs(left.top-right.top) <= v and abs(left.bottom-right.bottom) <= v and
            all(abs(l.y-r.y) <= v for l,r in zip(left.glyphs,right.glyphs)))


def scan_parentheses(glyphs):
    """Match adjacent opposite sides. Reject nested/crossing ambiguity by design."""
    data = tuple(glyphs)
    left, right = list(_sides(data,_LEFT)), list(_sides(data,_RIGHT))
    result = []
    for a in left:
        possible = [b for b in right if _matches(a, b)]
        if not possible:
            continue
        b = min(possible,key=lambda q:q.x)
        # A nearer opening at the same height belongs to the nearer closing.
        # Reject the enclosing cluster, rather than invent a nesting order.
        if any(a.x < l.x < b.x and _matches(l,b) for l in left):
            continue
        if any(_matches(l,b) and l.x<a.x and not any(l.x<r.x<a.x and _matches(l,r) for r in right)
               for l in left):
            continue
        if not any(a.x+2 <= g.x < b.x-1 and
                   a.glyphs[0].y-.13*a.size < g.y < a.glyphs[-1].y+.13*a.size and
                   g.char.isalnum() for g in data):
            continue
        result.append(Pair(a,b))
    return sorted(result,key=lambda p:(p.left.top,p.left.x,p.right.x))


def virtualize_fences(base, pairs, baseline, size, glyph_type):
    """Treat a verified pair as two virtual baseline glyphs, holding source proof.

    If a caller later selects neither side, nothing is changed about the claim.
    It must reject selecting just one side or sharing the original source.
    """
    base = list(base)
    virtual = {}
    ready = []
    removed = set()
    for pair in pairs:
        if not pair.supports(baseline, size):
            continue
        if removed.intersection(pair.glyphs):
            continue
        added = []
        for mark, side in (("(", pair.left), (")", pair.right)):
            x0 = min(g.bbox[0] for g in side.glyphs)
            x1 = max(g.bbox[2] for g in side.glyphs)
            added.append(glyph_type(mark,x0,baseline,size,(x0,baseline-size,x1,baseline+.22*size),""))
        if any(g in base or g in virtual for g in added):
            continue
        ready.append(tuple(added))
        for g, side in zip(added,(pair.left,pair.right)):
            virtual[g] = side.glyphs
            removed.update(side.glyphs)
    return [g for g in base if g not in removed] + list(virtual), virtual, ready


def original_fence_claim(selected, virtual, ready):
    selected = set(selected)
    for left,right in ready:
        if (left in selected) != (right in selected):
            return None
    original = {g for g in selected if g not in virtual}
    for v in selected.intersection(virtual):
        group = virtual[v]
        if original.intersection(group):
            return None
        original.update(group)
    return original


def omml_fence_nodes(math, line, ready, namespace):
    """Prove virtual delimiters correspond to ordinary top-level Word runs.

    Return node identities before fraction surrogates are replaced. Reject
    delimiters swallowed by script grouping or unrecognised structural nodes.
    """
    if not any(a in line for a,b in ready):
        return []
    def visible(node):
        if node.tag==namespace+"r":
            t=node.find(namespace+"t")
            return "" if t is None else (t.text or "")
        if node.tag in {namespace+"sSub",namespace+"sSup",namespace+"sSubSup"}:
            e=node.find(namespace+"e")
            if e is None:
                raise ValueError("script without base")
            return "".join(visible(c) for c in e)
        raise ValueError("unaccounted OMML node")
    try:
        sections=[(node,visible(node)) for node in math]
    except ValueError:
        return None
    if "".join(txt for _,txt in sections)!="".join(g.char for g in line):
        return None
    positions={}
    offset=0
    for node,fragment in sections:
        if node.tag==namespace+"r" and fragment in ("(",")"):
            positions[offset]=node
        offset+=len(fragment)
    result=[]
    for a,b in ready:
        if a not in line and b not in line:
            continue
        if a not in line or b not in line:
            return None
        i,j=line.index(a),line.index(b)
        if i not in positions or j not in positions or i+1>=j:
            return None
        result.append((positions[i],positions[j]))
    return result


def wrap_omml_fences(math, fences, elem):
    """Replace only proven ordinary delimiter runs with a Word delimiter."""
    for a,b in fences:
        nodes=list(math)
        if a not in nodes or b not in nodes:
            return False
        lo,hi=nodes.index(a),nodes.index(b)
        if lo+1>=hi:
            return False
        d=elem(None,"d")
        props=elem(d,"dPr")
        elem(props,"begChr",val="(")
        elem(props,"endChr",val=")")
        elem(props,"grow",val="1")
        target=elem(d,"e")
        for g in nodes[lo+1:hi]:
            target.append(g)
        for g in nodes[lo:hi+1]:
            math.remove(g)
        math.insert(lo,d)
    return True
