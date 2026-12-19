"""ALTON 0.3.0. Convert digital PDFs locally without modifying the source."""
from argparse import ArgumentParser
from contextlib import redirect_stdout
from hashlib import sha256
from pathlib import Path
import importlib.metadata as md
from zipfile import ZipFile
from xml.parsers.expat import ParserCreate
import json
import os
import re
import sys
import tempfile
import time

BASE = Path(__file__).resolve().parent
REQUIREMENTS = ("PyMuPDF", "python-docx", "lxml", "fontTools", "typing_extensions")
BLOCK = 1024 * 1024


class Cancelled(Exception):
    pass


class Job:
    def __init__(self, token):
        self.log = self.stop = None
        self.last = 0
        if token:
            if not re.fullmatch("[a-f0-9]{32}", token):
                raise ValueError("Invalid job ID")
            root = Path(tempfile.gettempdir()) / ("ALTON-" + token)
            self.stop = root.with_suffix(".stop")
            self.log = root.with_suffix(".log").open("x", encoding="utf8")

    def send(self, message):
        if self.log:
            try:
                print(message.replace("\n", " "), file=self.log, flush=True)
            except OSError:
                self.log.close()
                self.log = None

    def check(self):
        if self.stop and self.stop.exists():
            raise Cancelled()

    def progress(self, page, total):
        self.check()
        if page in (0, total) or time.monotonic() - self.last > .25:
            self.send(f"PAGE {page} {total}")
            self.last = time.monotonic()


def check():
    if sys.version_info[:2] != (3, 12):
        raise RuntimeError("Нужен Python 3.12.")
    packages = {name: md.version(name) for name in REQUIREMENTS}
    sys.path.insert(0, str(BASE / "engine"))
    import fixed_layout
    return packages, fixed_layout


def digest(src, job, copy=None):
    value = sha256()
    with src.open("rb") as stream:
        while data := stream.read(BLOCK):
            job.check()
            if copy:
                copy.write(data)
            value.update(data)
    return value.digest()


def validate(path, pages, job):
    sections = 0
    parser = ParserCreate()
    def start(name, attrs):
        nonlocal sections
        if name == "w:sectPr":
            sections += 1
    parser.StartElementHandler = start
    with ZipFile(path) as package:
        package.getinfo("[Content_Types].xml")
        package.getinfo("word/_rels/document.xml.rels")
        with package.open("word/document.xml") as xml:
            while data := xml.read(BLOCK):
                job.check()
                parser.Parse(data, False)
            parser.Parse(b"", True)
    if sections != pages:
        raise RuntimeError("Не все страницы попали в DOCX.")


def convert(src, dst, engine, job):
    if src.suffix.casefold() != ".pdf" or not src.is_file():
        raise ValueError("Выберите существующий PDF.")
    if dst.suffix.casefold() != ".docx" or dst.exists() or not dst.parent.is_dir():
        raise ValueError("Нужно свободное имя DOCX в существующей папке.")
    with tempfile.TemporaryDirectory(prefix=".alton-", dir=dst.parent) as temp:
        snapshot = Path(temp) / "snapshot.pdf"
        docx = Path(temp) / "result.docx"
        job.send("COPY")
        with snapshot.open("xb") as target:
            original = digest(src, job, target)
        with redirect_stdout(sys.stderr):
            info = engine.write_doc(snapshot, docx, progress=job.progress)
        job.send("VERIFY")
        validate(docx, info["pages"], job)
        if digest(src, job) != original:
            raise RuntimeError("PDF изменился во время обработки. Повторите запуск.")
        job.check()
        if os.name == "nt":
            os.rename(docx, dst)  # Atomic and fails if a competing writer won.
        else:
            os.link(docx, dst)
    visual = info["visual_pages"]
    job.send("DONE " + str(len(visual)) + " " + ", ".join(map(str, visual[:12])))
    return dict(output=str(dst), pages=info["pages"], native_math_objects=info["native_math"],
                visually_retained_fragments=info["review_count"], visual_pages=visual,
                editable_pages=info["editable_pages"], source_unchanged=True,
                word_layout_confirmed_for_this_file=False)


def main():
    parser = ArgumentParser()
    parser.add_argument("--check", action="store_true")
    parser.add_argument("input", type=Path, nargs="?")
    parser.add_argument("--output", type=Path)
    parser.add_argument("--job", help="Desktop progress channel", metavar="ID")
    opt = parser.parse_args()
    job = Job(opt.job)
    try:
        packages, engine = check()
        if opt.check:
            if opt.input or opt.output:
                raise ValueError("--check does not take paths.")
            result = dict(result="preflight", python=sys.version.split()[0], local_dependencies=packages)
        else:
            if not opt.input:
                raise ValueError("Provide a PDF or use --check.")
            src = opt.input.resolve()
            out = (opt.output or src.with_name(src.stem+" [digital preview].docx")).absolute()
            result = convert(src, out, engine, job)
        print(json.dumps(result, ensure_ascii=True))
        return 0
    except Cancelled:
        job.send("CANCEL")
        return 3
    except Exception as exc:
        print(str(exc), file=sys.stderr)
        msg = "Не удалось прочитать PDF. Проверьте файл и повторите попытку."
        if isinstance(exc, PermissionError):
            msg = "Нет доступа к файлу или папке. Проверьте права на запись."
        elif isinstance(exc, FileExistsError):
            msg = "Файл уже появился в папке. Повторите запуск."
        elif isinstance(exc, OSError) and exc.errno == 28:
            msg = "Недостаточно места на диске."
        elif isinstance(exc, (ValueError, RuntimeError)) and any("А" <= c <= "я" for c in str(exc)):
            msg = str(exc)[:180]
        job.send("ERROR " + msg)
        return 1
    finally:
        if job.log:
            job.log.close()


if __name__ == "__main__":
    sys.exit(main())
