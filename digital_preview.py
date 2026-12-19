"""ALTON 0.2.0: local conversion of documents with selectable text."""
from argparse import ArgumentParser
from contextlib import redirect_stdout
from hashlib import sha256
from pathlib import Path
import importlib.metadata as md
from zipfile import ZipFile
from xml.etree import ElementTree
import json,os,sys,tempfile
BASE=Path(__file__).resolve().parent
LIMIT=64*1024*1024
REQUIREMENTS=('PyMuPDF','python-docx','lxml','fontTools','typing_extensions')
def check():
    if sys.version_info[:2]!=(3,12):raise RuntimeError('Preview tested with Python 3.12; use this major/minor.')
    packages={}
    for name in REQUIREMENTS:
        try: packages[name]=md.version(name)
        except md.PackageNotFoundError:raise RuntimeError('Local dependency missing: '+name) from None
    sys.path.insert(0,str(BASE/'engine'))
    import fixed_layout
    return packages,fixed_layout
def load_file(p):
    with p.open('rb') as f: data=f.read(LIMIT+1)
    if not 0<len(data)<=LIMIT or b'%PDF-' not in data[:1024]:
        raise ValueError('Only actual PDFs up to 64 MiB are supported.')
    return data
def definitely_digital(data,engine):
    f=engine.fitz
    with f.open(stream=data,filetype='pdf') as d:
        if d.is_encrypted or not 1<=len(d)<=76 or d.embfile_count():
            raise ValueError('Encrypted, attached-file, empty, or very long PDFs are outside this preview.')
        for p in d:
            if p.rotation or p.first_annot or p.first_widget or p.rect.get_area()>1_500_000:
                raise ValueError('This preview refuses rotated, interactive and oversized pages.')
            # Keep visible labels only. Never resolve or copy PDF actions to Word.
            for link in p.get_links():
                if link["kind"] == f.LINK_GOTO:
                    continue
                if link["kind"] != f.LINK_URI or not link.get("uri", "").lower().startswith(("https://", "http://", "mailto:")):
                    raise ValueError("Unsupported link action.")
            spans=p.get_texttrace()
            if not any(r['type'] in (0,1) and r['opacity']>=.9 and any(chr(c[0]).isalpha() for c in r['chars']) for r in spans):
                raise ValueError('This preview refuses scanned, mixed, blank or ambiguous pages.')
            if any(r['type'] not in (0,1) for r in spans):
                raise ValueError('PDF contains text layers this preview does not qualify.')
            if engine.has_near_full_page_raster(p):
                raise ValueError('PDF contains near-full-page raster coverage; retained original.')
def convert(src,dst,engine):
    if (src==dst or src.suffix.casefold()!='.pdf' or dst.suffix.casefold()!='.docx'
        or dst.exists() or not dst.parent.is_dir()):
        raise ValueError('Choose an actual PDF and a new DOCX path.')
    source=load_file(src); definitely_digital(source,engine)
    with tempfile.TemporaryDirectory(prefix='.dot-digital-preview-',dir=dst.parent) as temp:
        t=Path(temp);snapshot=t/'snapshot.pdf';docx=t/'result.docx'
        snapshot.write_bytes(source)
        with redirect_stdout(sys.stderr):
            findings=engine.write_doc(snapshot,docx,True)
        with ZipFile(docx) as z:
            ElementTree.fromstring(z.read('word/document.xml'))
            z.getinfo('[Content_Types].xml')
        if sha256(load_file(src)).digest()!=sha256(source).digest():
            raise RuntimeError('Source changed during conversion; no output published.')
        # On Windows rename fails when dst already exists, including races.
        # The staging directory lives on the same volume as dst.
        if os.name == "nt":
            os.rename(docx, dst)
        else:
            os.link(docx, dst)
    return {'output':str(dst),'pages':findings['pages'],'native_math_objects':findings['native_math'],
        'visually_retained_fragments':findings['review_count'],'source_unchanged':True,
        'word_layout_confirmed_for_this_file':False}
def main():
    a=ArgumentParser()
    a.add_argument('--check',action='store_true')
    a.add_argument('input',type=Path,nargs='?')
    a.add_argument('--output',type=Path)
    opt=a.parse_args()
    packages,engine=check()
    if opt.check:
        if opt.input or opt.output: raise ValueError('--check does not take paths.')
        return {'result':'preflight only: no conversion and no install','python':sys.version.split()[0],'local_dependencies':packages}
    if not opt.input: raise ValueError('Provide a PDF or use --check.')
    src=opt.input.resolve()
    out=(opt.output or src.with_name(src.stem+' [digital preview].docx')).resolve()
    return convert(src,out,engine)
if __name__=='__main__':
    try: print(json.dumps(main(),ensure_ascii=True))
    except (ValueError,OSError,RuntimeError) as e:
        print(str(e),file=sys.stderr)
        sys.exit(1)
