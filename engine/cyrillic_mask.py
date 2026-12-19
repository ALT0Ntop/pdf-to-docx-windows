import pymupdf as fitz
import re
cyr=re.compile(r'[\u0400-\u052f]')
def glyphs(p):
    for run in p.get_texttrace():
        if run['type'] not in (0,1) or run['opacity']<=0: continue
        for cp,gid,o,b in run['chars']:
            yield cp,gid,o,b,run['font']
def same_glyphs(expected,actual):
    groups={}
    for cp,gid,o,b,f in actual: groups.setdefault((cp,gid,f),[]).append((*o,*b))
    for cp,gid,o,b,f in expected:
        pool=groups.get((cp,gid,f),[])
        idx=next((i for i,v in enumerate(pool) if all(abs(a-z) <= 0.025 for a,z in zip((*o,*b),v))),None)
        if idx is None:return False
        pool.pop(idx)
    return not any(groups.values())
def artwork(p):
    return ([{k:v for k,v in z.items() if k != 'seqno'} for z in p.get_drawings()],
            [(i['bbox'],i['transform'],i['digest']) for i in p.get_image_info(hashes=True)])
def strip_native_cyrillic(page, text_lines, clips, clone):
    if page.rotation or page.first_annot is not None or not clips:return None,None
    overlaps=[s for b,spans,_,d in text_lines if d[0]>.995 and abs(d[1])<=.075 and max((s['size'] for s in spans),default=0)>=1 and any(b.intersects(c) for c in clips) for s in spans if cyr.search(s['text'])]
    if not overlaps:return None,None
    def spkey(s):
        return s['font'],s['origin'],s['bbox']
    native={spkey(s):s['text'] for s in overlaps}
    raw=page.get_text('rawdict',flags=fitz.TEXTFLAGS_RAWDICT & ~fitz.TEXT_PRESERVE_IMAGES)
    match=set()
    for block in raw['blocks']:
        for line in block.get('lines',()):
            for span in line['spans']:
                text=native.get(spkey(span))
                if text is not None and text==''.join(g['c'] for g in span['chars']):
                    match.update((ord(g['c']),tuple(round(a,2) for a in g['origin']),span['font']) for g in span['chars'] if cyr.fullmatch(g['c']) and g['c'].isalpha())
    if not match:return None,None
    original=list(glyphs(page))
    targets=[g for g in original if (g[0],tuple(round(a,2) for a in g[2]),g[4]) in match and any(fitz.Rect(g[3]).intersects(c) for c in clips)]
    if not targets or len(targets)>200:return None,None
    try:
        clone = clone()
        p=clone[page.number]
        for g in targets:
            mid=(fitz.Rect(g[3]).tl+fitz.Rect(g[3]).br)/2
            p.add_redact_annot(fitz.Rect(mid.x-.05,mid.y-.05,mid.x+.05,mid.y+.05),fill=False,cross_out=False)
        p.apply_redactions(images=0,graphics=0,text=0)
        if not same_glyphs([g for g in original if g not in targets], glyphs(p)):
            return None,('glyph mismatch',len(targets))
        if artwork(p) != artwork(page): return None, ('artwork mismatch',len(targets))
        return p.get_displaylist(annots=True),targets
    except (RuntimeError, ValueError, TypeError):
        return None,None
class NativeCyrillicMask:
    """Isolate redactions from the source; consume at most once per source page."""
    def __init__(self):
        self.trial = None
        self.failed = False

    def close(self):
        if self.trial is not None:
            self.trial.close()

    def display(self, page, text_lines, formula_tiles):
        if self.failed or not formula_tiles:
            return None

        def get_trial():
            if self.trial is None:
                # Cloning only the page drops document-level OCG visibility.
                data = page.parent.tobytes(encryption=fitz.PDF_ENCRYPT_NONE)
                self.trial = fitz.open(stream=data, filetype='pdf')
            return self.trial

        clips = [(tile + (-.5, -.5, .5, .5)) & page.rect for tile in formula_tiles]
        try:
            display, _ = strip_native_cyrillic(page, text_lines, clips, get_trial)
            return display
        except (RuntimeError, ValueError, TypeError, KeyError, AttributeError):
            # A converter or PDF unsupported by the optional mask keeps original tiles.
            if self.trial is None:
                self.failed = True
            return None

