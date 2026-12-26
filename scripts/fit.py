#!/usr/bin/env python3
"""Make files fit within AI upload and context limits, entirely on this machine.

    fit.py scan PATH...      estimate what files cost in tokens
    fit.py fit FILE...       shrink or split files that are over a limit
    fit.py pack PATH...      merge many files into a few, with a contents list
    fit.py outline FILE      list a file's sections with line numbers

Originals are never modified and existing outputs are never overwritten.
Needs only the standard library, plus Pillow for images and pypdf for PDFs.
"""
import argparse
import io
import math
import os
import re
import subprocess
import sys
import zipfile
from pathlib import Path
from xml.etree import ElementTree

MB = 1_000_000
IMAGES = {".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp", ".tif", ".tiff"}
OFFICE = {".docx", ".pptx", ".xlsx"}
SKIP_DIRS = {".git", "node_modules", "__pycache__", ".venv", "venv", "dist", "build",
             "limit-breaker-out", ".limit-breaker"}
SECRET = re.compile(
    r"^(\.env(?!\.(example|sample|template)$)(\..*)?|.*\.(pem|key|p12|pfx|keystore)|"
    r"id_(rsa|dsa|ecdsa|ed25519)|credentials(\.json)?|\.netrc|\.npmrc|\.pypirc)$", re.I)
MAX_UNZIPPED = 500 * MB


class FitError(Exception):
    """A problem with one file, worth reporting without stopping the others."""


# ---------- reading ----------

def estimate_tokens(text):
    """Rough count: about 3.5 ASCII characters, or under one CJK character, per token."""
    ascii_chars = len(text.encode("ascii", "ignore"))
    return math.ceil(ascii_chars / 3.5 + (len(text) - ascii_chars) * 1.2)


def decode_text(data):
    """Return text, or None when the bytes look binary."""
    if data[:2] in (b"\xff\xfe", b"\xfe\xff"):
        try:
            return data.decode("utf-16")
        except UnicodeDecodeError:
            return None
    if b"\0" in data[:8192]:
        return None
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = data.decode("latin-1")
        controls = sum(c < " " and c not in "\t\n\r\f\x1b" for c in text[:8192])
        return None if controls > len(text[:8192]) * 0.02 else text


def _tag(element):
    return element.tag.rsplit("}", 1)[-1]


def _paragraphs(root):
    lines = []
    for p in root.iter():
        if _tag(p) != "p":
            continue
        parts = []
        for node in p.iter():
            if _tag(node) == "t":
                parts.append(node.text or "")
            elif _tag(node) == "tab":
                parts.append("\t")
            elif _tag(node) == "br":
                parts.append("\n")
        lines.append("".join(parts))
    return "\n".join(lines)


def _numbered(names, pattern):
    found = [(int(m.group(1)), n) for n in names if (m := re.fullmatch(pattern, n))]
    return [n for _, n in sorted(found)]


def _column(ref):
    n = 0
    for c in ref:
        if not c.isalpha():
            break
        n = n * 26 + ord(c.upper()) - 64
    return n


def _sheet_rows(root, shared):
    for row in root.iter():
        if _tag(row) != "row":
            continue
        cells, position = [], 0
        for cell in row:
            if _tag(cell) != "c":
                continue
            column = _column(cell.get("r", "")) or position + 1
            cells.extend([""] * min(column - position - 1, 1000))
            position = column
            value = next((v.text or "" for v in cell if _tag(v) == "v"), "")
            if cell.get("t") == "s" and value:
                value = shared[int(value)]
            elif cell.get("t") == "inlineStr":
                value = "".join(t.text or "" for t in cell.iter() if _tag(t) == "t")
            cells.append(value)
        yield "\t".join(cells)


def office_text(path):
    try:
        with zipfile.ZipFile(path) as z:
            if sum(i.file_size for i in z.infolist()) > MAX_UNZIPPED:
                raise FitError("unpacks to an unreasonable size")
            names = z.namelist()

            def xml(name):
                return ElementTree.fromstring(z.read(name))

            kind = path.suffix.lower()
            if kind == ".docx":
                return _paragraphs(xml("word/document.xml"))
            if kind == ".pptx":
                slides = _numbered(names, r"ppt/slides/slide(\d+)\.xml")
                return "\n\n".join(f"## Slide {i}\n{_paragraphs(xml(n))}"
                                   for i, n in enumerate(slides, 1))
            shared = []
            if "xl/sharedStrings.xml" in names:
                shared = ["".join(t.text or "" for t in si.iter() if _tag(t) == "t")
                          for si in xml("xl/sharedStrings.xml")]
            sheets = _numbered(names, r"xl/worksheets/sheet(\d+)\.xml")
            return "\n\n".join(f"## Sheet {i}\n" + "\n".join(_sheet_rows(xml(n), shared))
                               for i, n in enumerate(sheets, 1))
    except (zipfile.BadZipFile, KeyError, IndexError, ValueError, ElementTree.ParseError) as e:
        raise FitError(f"could not be read as {path.suffix}: {e}") from e


def open_pdf(path):
    try:
        import pypdf
    except ImportError:
        raise FitError("PDF support needs pypdf (python3 -m pip install pypdf)") from None
    try:
        reader = pypdf.PdfReader(str(path))
        if reader.is_encrypted and not reader.decrypt(""):
            raise FitError("is password-protected")
        len(reader.pages)
        return reader
    except FitError:
        raise
    except Exception as e:
        raise FitError(f"could not be read as a PDF: {e}") from e


def pdf_text(path):
    pages = [(p.extract_text() or "").strip() for p in open_pdf(path).pages]
    if not any(pages):
        raise FitError("has no text layer (probably a scan): split it as a PDF or run OCR")
    return "\n\n".join(f"## Page {i}\n{t}" for i, t in enumerate(pages, 1))


def extract_text(path):
    kind = path.suffix.lower()
    if kind in OFFICE:
        return office_text(path)
    if kind == ".pdf":
        return pdf_text(path)
    if kind in IMAGES:
        raise FitError("is an image, not text")
    text = decode_text(path.read_bytes())
    if text is None:
        raise FitError("is a binary format with no text to extract")
    return text


# ---------- splitting ----------

def trim_text(text):
    """Drop trailing spaces and runs of blank or repeated lines."""
    out, previous, repeats = [], None, 0

    def flush():
        if repeats and previous:
            out.append(previous if repeats == 1
                       else f"[previous line repeated {repeats} more times]")

    for line in map(str.rstrip, text.splitlines()):
        if line == previous:
            repeats += 1
            continue
        flush()
        out.append(line)
        previous, repeats = line, 0
    flush()
    return "\n".join(out) + "\n"


def _too_big(text, max_bytes, max_tokens):
    return (len(text.encode("utf-8", "replace")) > max_bytes
            or bool(max_tokens) and estimate_tokens(text) > max_tokens)


def split_text(text, max_bytes, max_tokens=None):
    """Split at line ends, cutting inside a line only when that line alone is too big."""
    pieces = []
    stack = [text]
    while stack:
        chunk = stack.pop()
        if len(chunk) < 2 or not _too_big(chunk, max_bytes, max_tokens):
            pieces.append(chunk)
            continue
        if "\n" in chunk[:-1]:
            units = chunk.splitlines(keepends=True)
        else:
            middle = len(chunk) // 2
            units = [chunk[:middle], chunk[middle:]]
        if len(units) == 2:
            stack.extend(reversed(units))
            continue
        groups, current, size, tokens = [], [], 0, 0.0
        for unit in units:
            b, t = len(unit.encode("utf-8", "replace")), estimate_tokens(unit)
            if current and (size + b > max_bytes or max_tokens and tokens + t > max_tokens):
                groups.append("".join(current))
                current, size, tokens = [], 0, 0
            current.append(unit)
            size, tokens = size + b, tokens + t
        groups.append("".join(current))
        if len(groups) == 1:  # per-line rounding can only overcount, so this fits
            pieces.append(chunk)
        else:
            stack.extend(reversed(groups))
    return pieces


# ---------- writing ----------

class Output:
    def __init__(self, folder):
        self.folder = Path(folder)

    def write(self, name, data):
        self.folder.mkdir(parents=True, exist_ok=True)
        stem, suffix = os.path.splitext(name)
        n = 1
        while True:
            path = self.folder / (name if n == 1 else f"{stem}-{n}{suffix}")
            try:
                with open(path, "xb") as f:
                    f.write(data)
                return path
            except FileExistsError:
                n += 1

    def write_parts(self, stem, suffix, parts):
        if len(parts) == 1:
            return [self.write(stem + suffix, parts[0])]
        width = len(str(len(parts)))
        return [self.write(f"{stem}.part{i:0{width}}of{len(parts)}{suffix}", p)
                for i, p in enumerate(parts, 1)]


def fit_image(path, args, out):
    try:
        from PIL import Image, ImageOps
    except ImportError:
        raise FitError("image support needs Pillow (python3 -m pip install pillow)") from None
    limit = int(min(args.max_mb, args.image_mb) * MB)
    try:
        with Image.open(path) as source:
            if path.stat().st_size <= limit and max(source.size) <= args.image_edge:
                return []
            if getattr(source, "n_frames", 1) > 1:
                print(f"  note: {path.name} has several frames; only the first is kept")
            image = ImageOps.exif_transpose(source)
            alpha = "A" in image.getbands() or "transparency" in image.info
            image = image.convert("RGBA" if alpha else "RGB")
    except (OSError, ValueError, Image.DecompressionBombError) as e:
        raise FitError(f"could not be read as an image: {e}") from e
    image.thumbnail((args.image_edge, args.image_edge), Image.Resampling.LANCZOS)

    def encode(kind, **options):
        buffer = io.BytesIO()
        image.save(buffer, kind, **options)
        return buffer.getvalue()

    if path.suffix.lower() == ".png":  # keep screenshots and text sharp when possible
        data = encode("PNG", optimize=True)
        if len(data) <= limit:
            return [out.write(path.stem + ".png", data)]
    if alpha:
        background = Image.new("RGB", image.size, "white")
        background.paste(image, mask=image.getchannel("A"))
        image = background
    while True:
        for quality in (90, 80, 70):
            data = encode("JPEG", quality=quality, optimize=True)
            if len(data) <= limit:
                return [out.write(path.stem + ".jpg", data)]
        if max(image.size) <= 64:
            raise FitError("cannot be made small enough for that size limit")
        image = image.resize([max(1, side * 3 // 4) for side in image.size],
                             Image.Resampling.LANCZOS)


def fit_pdf(path, args, out):
    limit = int(args.max_mb * MB)
    reader = open_pdf(path)
    total = len(reader.pages)
    if path.stat().st_size <= limit and total <= args.pdf_pages:
        return []
    import pypdf
    parts = []
    # Reversed so that pop() yields page ranges in order.
    stack = [(s, min(s + args.pdf_pages, total)) for s in range(0, total, args.pdf_pages)][::-1]
    while stack:
        start, end = stack.pop()
        writer = pypdf.PdfWriter()
        for i in range(start, end):
            writer.add_page(reader.pages[i])
        buffer = io.BytesIO()
        writer.write(buffer)
        if buffer.tell() > limit:
            if end - start == 1:
                raise FitError(f"page {start + 1} alone is over the size limit; "
                               "use --as-text or raise --max-mb")
            middle = (start + end) // 2
            stack += [(middle, end), (start, middle)]
            continue
        parts.append((start, end, buffer.getvalue()))
    width = len(str(total))
    return [out.write(f"{path.stem}.p{s + 1:0{width}}-{e:0{width}}.pdf", data)
            for s, e, data in parts]


def fit_file(path, args, out):
    """Return the files written, or an empty list when the original already fits."""
    kind = path.suffix.lower()
    limit = int(args.max_mb * MB)
    if kind in IMAGES:
        return fit_image(path, args, out)
    if kind == ".pdf" and not args.as_text:
        return fit_pdf(path, args, out)
    text = extract_text(path)
    converting = kind in OFFICE or kind == ".pdf"
    original_size = path.stat().st_size
    if args.trim:
        text = trim_text(text)
    over = original_size > limit or _too_big(text, limit, args.max_tokens)
    if not (over or args.trim or args.as_text and converting):
        return []
    suffix = ".txt" if converting else path.suffix
    parts = split_text(text, limit, args.max_tokens)
    return out.write_parts(path.stem, suffix, [p.encode("utf-8", "replace") for p in parts])


# ---------- finding files ----------

def list_files(paths):
    """Return (files, skipped). Folders respect .gitignore; secrets are left out."""
    files, skipped, seen = [], [], set()

    def add(path, explicit=False):
        key = path.resolve()
        if key in seen or not path.is_file():
            return
        seen.add(key)
        if SECRET.match(path.name):
            skipped.append((path, "looks like a secret"))
        elif path.is_symlink() and not explicit:
            skipped.append((path, "symbolic link"))
        else:
            files.append(path)

    for root in map(Path, paths):
        if not root.exists():
            raise FitError(f"{root}: no such file or folder")
        if root.is_file():
            add(root, explicit=True)
            continue
        try:
            git = subprocess.run(["git", "-C", str(root), "ls-files", "-coz", "--exclude-standard"],
                                 capture_output=True)
            listed = git.stdout.decode("utf-8", "surrogateescape").split("\0")[:-1] \
                if git.returncode == 0 else None
        except OSError:
            listed = None
        if listed is None:
            listed = []
            for folder, dirs, names in os.walk(root):
                dirs[:] = [d for d in dirs if d not in SKIP_DIRS]
                listed += [os.path.relpath(os.path.join(folder, n), root) for n in names]
        for name in sorted(listed):
            if not SKIP_DIRS.intersection(Path(name).parts[:-1]):
                add(root / name)
    return files, skipped


# ---------- commands ----------

def human(size):
    return f"{size / MB:.1f} MB" if size >= MB else f"{size / 1000:.1f} KB"


def image_tokens(path):
    try:
        from PIL import Image
        with Image.open(path) as image:
            w, h = image.size
    except Exception as e:
        raise FitError(f"image size unknown ({type(e).__name__})") from e
    scale = min(1, 1568 / max(w, h))
    return math.ceil(w * h * scale * scale / 750)


def cmd_scan(args):
    files, skipped = list_files(args.paths)
    rows = []
    for path in files:
        try:
            tokens = image_tokens(path) if path.suffix.lower() in IMAGES \
                else estimate_tokens(extract_text(path))
            rows.append((tokens, path))
        except (FitError, OSError) as e:
            skipped.append((path, str(e)))
    rows.sort(key=lambda r: -r[0])
    print(f"{'~tokens':>10}  {'size':>9}  file")
    for tokens, path in rows[:args.top]:
        print(f"{tokens:>10,}  {human(path.stat().st_size):>9}  {path}")
    if len(rows) > args.top:
        print(f"{sum(r[0] for r in rows[args.top:]):>10,}  {'':>9}  "
              f"({len(rows) - args.top} smaller files)")
    print(f"{sum(r[0] for r in rows):>10,}  {'':>9}  TOTAL, {len(rows)} files "
          "(rough estimate, not a billing figure)")
    report_skipped(skipped)
    return 0


def report_skipped(skipped):
    if skipped:
        print(f"\nNot included ({len(skipped)}):")
        for path, why in skipped[:40]:
            print(f"  {path}: {why}")
        if len(skipped) > 40:
            print(f"  ...and {len(skipped) - 40} more")


def cmd_fit(args):
    out, failed = Output(args.out), False
    for path in map(Path, args.files):
        try:
            if not path.is_file():
                raise FitError("no such file (for folders use pack)")
            written = fit_file(path, args, out)
        except (FitError, OSError) as e:
            print(f"FAILED {path}: {e}")
            failed = True
            continue
        if not written:
            print(f"OK {path}: already fits ({human(path.stat().st_size)})")
            continue
        print(f"DONE {path} ({human(path.stat().st_size)}):")
        for w in written:
            print(f"  {w} ({human(w.stat().st_size)})")
    return 1 if failed else 0


def cmd_pack(args):
    files, skipped = list_files(args.paths)
    base = Path(os.path.commonpath([f.resolve().parent for f in files])) if files else None
    limit = int(args.max_mb * MB)
    entries = []
    for path in files:
        try:
            text = extract_text(path)
        except (FitError, OSError) as e:
            skipped.append((path, str(e)))
            continue
        entries.append((path.resolve().relative_to(base).as_posix(),
                        trim_text(text) if args.trim else text))
    if not entries:
        report_skipped(skipped)
        raise FitError("nothing to pack")

    # Every part carries the contents list, so reserve room for it. The part
    # numbers in the list are not known yet; the reserve allows for them.
    listing = "".join(f"- {name} (part 9999-9999)\n" for name, _ in entries)
    reserve_bytes = len(listing.encode("utf-8", "replace")) + 500
    reserve_tokens = estimate_tokens(listing) + 200
    room_bytes = limit - reserve_bytes
    room_tokens = args.max_tokens - reserve_tokens if args.max_tokens else None
    if room_bytes < 1000 or room_tokens is not None and room_tokens < 500:
        raise FitError("the contents list alone nearly fills a part: raise the limits or pack less")

    parts, where, size, tokens = [[]], {}, 0, 0
    for name, text in entries:
        wrap = 2 * len(name.encode("utf-8", "replace")) + 100
        wrap_tokens = estimate_tokens(name) + 40
        if wrap >= room_bytes or room_tokens and wrap_tokens >= room_tokens:
            raise FitError(f"limits are too small for {name}")
        pieces = split_text(text, room_bytes - wrap,
                            room_tokens - wrap_tokens if room_tokens else None)
        for i, piece in enumerate(pieces, 1):
            label = f' section="{i} of {len(pieces)}"' if len(pieces) > 1 else ""
            block = f'<file path="{name}"{label}>\n{piece}\n</file>\n\n'
            b, t = len(block.encode("utf-8", "replace")), estimate_tokens(block)
            if parts[-1] and (size + b > room_bytes or room_tokens and tokens + t > room_tokens):
                parts.append([])
                size = tokens = 0
            parts[-1].append(block)
            size, tokens = size + b, tokens + t
            where.setdefault(name, []).append(len(parts))

    contents = "".join(
        f"- {name} (part {w[0]}" + (f"-{w[-1]}" if w[-1] != w[0] else "") + ")\n"
        for name, w in where.items())
    documents = [f"# Packed files, part {i} of {len(parts)}\n\nContents of all parts:\n"
                 f"{contents}\n{''.join(blocks)}" for i, blocks in enumerate(parts, 1)]
    written = Output(args.out).write_parts(
        args.name, ".md", [d.encode("utf-8", "replace") for d in documents])
    print(f"Packed {len(entries)} files into {len(written)}:")
    for path, document in zip(written, documents):
        print(f"  {path} ({human(path.stat().st_size)}, ~{estimate_tokens(document):,} tokens)")
    if len(written) > args.max_files:
        print(f"WARNING: {len(written)} parts is over the {args.max_files}-file limit; "
              "raise --max-tokens or pack fewer files")
    report_skipped(skipped)
    return 0


SECTION = re.compile(
    r"^(#{1,4}\s+\S"
    r"|\s{0,8}(export\s+|default\s+|public\s+|private\s+|protected\s+|static\s+|abstract\s+"
    r"|async\s+|pub(\([^)]*\))?\s+)*"
    r"(class|def|function|func|fn|interface|struct|enum|trait|impl|module|namespace)\s+\S"
    r"|\s*CREATE\s+(TABLE|VIEW|FUNCTION)\s)", re.I)


def outline(text, limit=60):
    """Return 'line: heading' strings, thinned evenly when there are too many."""
    lines = text.splitlines()
    found = [f"{i}: {line.strip()[:100]}" for i, line in enumerate(lines, 1)
             if SECTION.match(line[:200])]
    if not found:
        step = max(1, len(lines) // 12)
        found = [f"{i + 1}: {lines[i].strip()[:100]}" for i in range(0, len(lines), step)]
    if len(found) > limit:
        found = [found[i * len(found) // limit] for i in range(limit)]
    return found


def cmd_outline(args):
    text = extract_text(Path(args.file))
    print(f"{args.file}: {len(text.splitlines())} lines, ~{estimate_tokens(text):,} tokens")
    print("\n".join(outline(text)))
    return 0


def positive(kind):
    def parse(value):
        number = kind(value)
        if not 0 < number < float("inf"):
            raise argparse.ArgumentTypeError("must be greater than 0")
        return number
    return parse


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    number, whole = positive(float), positive(int)

    p = commands.add_parser("scan", help="estimate tokens")
    p.add_argument("paths", nargs="+")
    p.add_argument("--top", type=whole, default=25)
    p.set_defaults(run=cmd_scan)

    p = commands.add_parser("fit", help="shrink or split files")
    p.add_argument("files", nargs="+")
    p.add_argument("--out", default="limit-breaker-out")
    p.add_argument("--max-mb", type=number, default=30, help="size cap per file (default 30)")
    p.add_argument("--max-tokens", type=whole, help="token cap per text part")
    p.add_argument("--image-mb", type=number, default=10, help="size cap for images (default 10)")
    p.add_argument("--image-edge", type=whole, default=8000,
                   help="longest image side in pixels (default 8000)")
    p.add_argument("--pdf-pages", type=whole, default=100, help="pages per PDF part (default 100)")
    p.add_argument("--as-text", action="store_true", help="extract text from PDF and Office files")
    p.add_argument("--trim", action="store_true", help="collapse blank and repeated lines")
    p.set_defaults(run=cmd_fit)

    p = commands.add_parser("pack", help="merge many files into a few")
    p.add_argument("paths", nargs="+")
    p.add_argument("--out", default="limit-breaker-out")
    p.add_argument("--name", default="packed")
    p.add_argument("--max-mb", type=number, default=30)
    p.add_argument("--max-tokens", type=whole, help="token cap per part")
    p.add_argument("--max-files", type=whole, default=20, help="warn above this many parts")
    p.add_argument("--trim", action="store_true", help="collapse blank and repeated lines")
    p.set_defaults(run=cmd_pack)

    p = commands.add_parser("outline", help="list sections with line numbers")
    p.add_argument("file")
    p.set_defaults(run=cmd_outline)

    args = parser.parse_args(argv)
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="replace")
    try:
        return args.run(args)
    except (FitError, OSError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
