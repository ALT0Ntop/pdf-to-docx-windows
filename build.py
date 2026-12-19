"""Build the Windows x64 offline installer. Run with CPython 3.12."""
import base64
import hashlib
import importlib.metadata as md
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from zipfile import ZipFile, ZIP_DEFLATED
from shell.native import assets, compile_native, sdk

ROOT = Path(__file__).resolve().parent
os.chdir(ROOT)
PY = Path(sys.base_prefix)
CSC = Path(os.environ["WINDIR"]) / "Microsoft.NET/Framework64/v4.0.30319/csc.exe"
OUT = ROOT / "dist"
OUT.mkdir(exist_ok=True)
VERSION = "0.3.0"
NAME = "ALTON-PDF-Docx-" + VERSION
FILES = ("digital_preview.py", "README.md", "LICENSE", "THIRD_PARTY_NOTICES.md", "requirements.txt")

def compile_exe(target, sources, *flags):
    subprocess.run([str(CSC), "/nologo", "/target:winexe", "/platform:x64",
        "/optimize+", "/codepage:65001", "/reference:System.Windows.Forms.dll",
        "/reference:System.Drawing.dll", "/reference:System.IO.Compression.dll",
        "/reference:System.IO.Compression.FileSystem.dll", "/out:"+str(target),
        *flags, *map(str,sources)], check=True)

def copy(src, dest):
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(src, dest)

def runtime(rt):
    if sys.version_info[:2] != (3,12) or sys.maxsize < 2**32:
        raise RuntimeError("Use CPython 3.12 x64")
    for f in ("python.exe","python3.dll","python312.dll","LICENSE.txt"):
        copy(PY/f, rt/f)
    crt = os.getenv("ALTON_CRT")
    if not crt:
        roots = Path(os.environ["ProgramFiles"]) / "Microsoft Visual Studio"
        crt = sorted(roots.glob("*/*/VC/Redist/MSVC/*/x64/Microsoft.VC*.CRT/msvcp140.dll"))[-1].parent
    for lib in ("msvcp140.dll","vcruntime140.dll","vcruntime140_1.dll"):
        copy(Path(crt)/lib,rt/lib)
    (rt/"python312._pth").write_text(".\npython312.zip\nDLLs\npackages\n",encoding="ascii")
    for f in (PY/"DLLs").iterdir():
        if f.suffix in (".dll",".pyd") and not f.name.startswith(("_test","_tkinter","tcl","tk8")):
            copy(f,rt/"DLLs"/f.name)
    with ZipFile(rt/"python312.zip","w",ZIP_DEFLATED) as z:
        for f in sorted((PY/"Lib").rglob("*.py")):
            rel = f.relative_to(PY/"Lib")
            if rel.parts[0] not in {"site-packages","test","idlelib","tkinter","turtledemo","ensurepip","venv","dist-packages"}:
                z.write(f,rel.as_posix())
    for line in Path("requirements.txt").read_text().splitlines():
        if "==" not in line: continue
        name,version = line.split("==")
        dist = md.distribution(name)
        if dist.version != version: raise RuntimeError("Version mismatch: " + name)
        for f in dist.files:
            rel = Path(f)
            if rel.is_absolute() or ".." in rel.parts or "__pycache__" in rel.parts: continue
            if rel.parts[0] not in {"pymupdf","docx","lxml","fontTools","typing_extensions.py"} and not rel.parts[0].endswith(".dist-info"): continue
            if rel.as_posix().startswith(("pymupdf/layout/","pymupdf/mupdf-devel/","lxml/isoschematron/","lxml/includes/","docx/templates/default-docx-template/")): continue
            if rel.name in ("direct_url.json","RECORD","INSTALLER","REQUESTED"): continue
            if f.hash is None or f.hash.mode != "sha256": raise RuntimeError(str(f))
            data = f.locate().read_bytes()
            if base64.urlsafe_b64encode(hashlib.sha256(data).digest()).decode().rstrip("=") != f.hash.value:
                raise RuntimeError("Wheel RECORD mismatch: " + str(f))
            copy(f.locate(),rt/"packages"/rel)

def sources(dest):
    with ZipFile(dest,"w",ZIP_DEFLATED) as z:
        for file in [*map(Path,FILES),Path("build.py"),Path("Setup.cs"),Path(".gitignore"), Path("requirements-build.lock"),
                     *Path("shell").glob("*.cpp"), Path("shell/native.py"), Path("shell/AppxManifest.xml"),
                     *Path("launcher").glob("*.cs"),*Path("engine").glob("*.py"),*Path("tests").glob("*.py")]:
            z.write(file,file.as_posix())

def stage(app):
    runtime(app/"runtime")
    for f in [*map(Path,FILES),*Path("engine").glob("*.py")]:
        copy(f,app/f)
    icon=assets(app)
    compile_exe(app/"ALTON.exe",sorted(Path("launcher").glob("*.cs")), "/win32icon:"+str(icon))
    compile_native(app)
    (app/"INSTALL-READY.txt").write_text(VERSION)
    subprocess.run([str(app/"runtime/python.exe"),"-I","-B",str(app/"digital_preview.py"),"--check"],check=True)

def pack(app):
    src = OUT / (NAME+"-Source.zip")
    sources(src)
    copy(src,app/"Source.zip")
    manifest = app.parent/"manifest.txt"
    manifest.write_text("\n".join(str(p.relative_to(app)) for p in app.rglob("*") if p.is_file() and p.name!="Uninstall.exe"), encoding="utf8")
    uninstaller=app.parent/"Uninstall.exe"
    compile_exe(uninstaller,["Setup.cs"],"/define:REMOVE","/resource:"+str(manifest)+",files")
    copy(Path("shell/AppxManifest.xml"),app/"AppxManifest.xml")
    payload=app.parent/"ALTON.msix"
    subprocess.run([str(sdk()),"pack","/d",str(app),"/p",str(payload),"/o"],check=True)
    with ZipFile(payload) as z:
        if z.testzip() is not None: raise RuntimeError("Bad MSIX")
        names={p.replace(chr(92),"/") for p in z.namelist()}
        for p in app.rglob("*"):
            if p.is_file() and p.relative_to(app).as_posix() not in names:
                raise RuntimeError("Missing or encoded MSIX path: "+str(p))
    setup=OUT/(NAME+"-Setup.exe")
    compile_exe(setup,["Setup.cs"],"/resource:"+str(payload)+",payload",
                "/resource:"+str(uninstaller)+",uninstall","/win32icon:"+str(app.parent/"alton.ico"))
    (OUT/"SHA256SUMS.txt").write_text("".join(hashlib.sha256(p.read_bytes()).hexdigest()+"  "+p.name+"\n" for p in (setup,src)),encoding="ascii")
    print(setup,setup.stat().st_size)

if __name__=="__main__":
    with tempfile.TemporaryDirectory(dir=OUT) as tmp:
        app=Path(tmp)/"app"
        stage(app)
        pack(app)


