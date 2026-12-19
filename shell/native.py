"""Build the x64 Explorer command with MSVC and the Windows SDK."""
import os
import shutil
import tempfile
from pathlib import Path
import struct
import subprocess
import zlib

def logo(size):
    # Application resource: two sheets and a right arrow on cobalt.
    def pixel(x,y):
        if not (1<=x<43 and 1<=y<43): return b"\0\0\0\0"
        if 9<=x<29 and 7<=y<33: return b"\xff"*4
        if 15<=x<35 and 12<=y<38: return b"\x99\xc5\xff\xff"
        return b"\x17\x54\xbc\xff"
    def color(x,y):
        if (14<=x<=28 and 18<=y<=21) or (22<=x<=30 and abs(y-20)<=30-x):
            return b"\x17\x54\xbc\xff"
        return pixel(x,y)
    def piece(kind,data):
        return struct.pack(">I",len(data))+kind+data+struct.pack(">I",zlib.crc32(kind+data))
    raw=b"".join(b"\0"+b"".join(color(x*44//size,y*44//size) for x in range(size)) for y in range(size))
    return (b"\x89PNG\r\n\x1a\n"+piece(b"IHDR",struct.pack(">2I5B",size,size,8,6,0,0,0))+
            piece(b"IDAT",zlib.compress(raw))+piece(b"IEND",b""))

def assets(app):
    folder=app/"Assets"
    folder.mkdir(exist_ok=True)
    for name,size in (("Store",50),("App",44),("Tile",150)):
        (folder/(name+".png")).write_bytes(logo(size))
    icon=app.parent/"alton.ico"
    sizes=(16,32,48,64,128)
    images=[logo(s) for s in sizes]
    offset=6+16*len(sizes)
    data=struct.pack("<HHH",0,1,len(sizes))
    for size,blob in zip(sizes,images):
        data+=struct.pack("<BBBBHHII",size,size,0,0,1,32,len(blob),offset)
        offset+=len(blob)
    icon.write_bytes(data+b"".join(images))
    return icon

def sdk():
    roots=[Path(os.getenv("WindowsSdkDir",os.environ["ProgramFiles(x86)"]+r"\Windows Kits\10")),
           Path(r"D:\Windows Kits\10")]
    return next(sorted((r/"bin").glob("10.*/x64/makeappx.exe"))[-1] for r in roots if list((r/"bin").glob("10.*/x64/makeappx.exe")))

def compile_native(app):
    kit=sdk()
    version=kit.parent.parent.name
    base=kit.parents[3]
    vs=Path(os.environ["ProgramFiles"])/"Microsoft Visual Studio"
    vc=sorted(vs.glob("*/*/VC/Tools/MSVC/*/bin/Hostx64/x64/cl.exe"))[-1].parents[3]
    includes=[vc/"include"]+[base/"Include"/version/t for t in ("um","shared","ucrt","winrt","cppwinrt")]
    libs=[vc/"lib/x64"]+[base/"Lib"/version/t/"x64" for t in ("um","ucrt")]
    for unit in ("Command","Check"):
        target=app/"PdfCommand.dll" if unit=="Command" else app.parent/"Check.exe"
        subprocess.run([str(vc/"bin/Hostx64/x64/cl.exe"),"/nologo","/utf-8","/O2","/MT","/std:c++17",
            "/EHsc","/DUNICODE","/D_UNICODE",*["/I"+str(f) for f in includes],
            "/Fo"+str(app.parent/(unit+".obj")), "/Fe"+str(target),
            *(["/LD"] if unit=="Command" else []),str(Path(__file__).parent/(unit+".cpp")),
            "/link","/IMPLIB:"+str(app.parent/(unit+".lib")),*["/LIBPATH:"+str(f) for f in libs],
            "shlwapi.lib","shell32.lib","ole32.lib","uuid.lib","runtimeobject.lib","user32.lib","kernel32.lib"],check=True)
    with tempfile.TemporaryDirectory(dir=app.parent) as folder:
        test=Path(folder)
        shutil.copyfile(app.parent/"Check.exe",test/"ALTON.exe")
        shutil.copyfile(app/"PdfCommand.dll",test/"PdfCommand.dll")
        sample=test/"Тест № 1 & 2.pdf"
        sample.write_bytes(b"%PDF-1.4")
        subprocess.run([str(app.parent/"Check.exe"),str(test/"PdfCommand.dll"),str(sample)],check=True)

