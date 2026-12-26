import contextlib
import io
import json
import os
import random
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent.parent / "scripts"
sys.path.insert(0, str(SCRIPTS))
import fit  # noqa: E402

try:
    import PIL.Image as Image
except ImportError:
    Image = None
try:
    import pypdf
except ImportError:
    pypdf = None


class Case(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.dir = Path(temp.name)
        self.out = self.dir / "out"

    def run_fit(self, *args):
        buffer = io.StringIO()
        buffer.reconfigure = lambda **_: None
        with contextlib.redirect_stdout(buffer), contextlib.redirect_stderr(buffer):
            code = fit.main([str(a) for a in args])
        return code, buffer.getvalue()

    def outputs(self):
        return sorted(self.out.iterdir()) if self.out.exists() else []


class TextTests(Case):
    def test_split_is_lossless_and_within_limits(self):
        for text in ("line of text\n" * 5000, "x" * 50000, "漢字" * 9000,
                     "a\n" + "b" * 9000 + "\nc\n", "", "\n" * 5000):
            for tokens in (None, 300):
                parts = fit.split_text(text, 2000, tokens)
                self.assertEqual("".join(parts), text)
                for part in parts:
                    self.assertLessEqual(len(part.encode()), 2000)
                    if tokens:
                        self.assertLessEqual(fit.estimate_tokens(part), tokens)

    def test_trim(self):
        self.assertEqual(fit.trim_text("a  \n\n\n\nb\nb\nb\nb\nc\nc\n"),
                         "a\n\nb\n[previous line repeated 3 more times]\nc\nc\n")

    def test_fit_splits_and_never_overwrites(self):
        source = self.dir / "log.txt"
        source.write_text("hello world\n" * 1000)
        for _ in range(2):
            self.assertEqual(self.run_fit("fit", source, "--out", self.out, "--max-mb", 0.005)[0], 0)
        self.assertEqual(len(self.outputs()), 6)
        self.assertEqual(source.read_text(), "hello world\n" * 1000)

    def test_small_file_left_alone(self):
        source = self.dir / "a.txt"
        source.write_text("hi")
        self.assertIn("already fits", self.run_fit("fit", source, "--out", self.out)[1])
        self.assertEqual(self.outputs(), [])

    def test_failures_reported(self):
        blob = self.dir / "a.bin"
        blob.write_bytes(b"\0\1" * 100)
        bad = self.dir / "bad.docx"
        bad.write_bytes(b"nope")
        code, text = self.run_fit("fit", blob, bad, self.dir / "none", "--out", self.out)
        self.assertEqual((code, text.count("FAILED")), (1, 3))

    def test_office(self):
        def make(name, members):
            with zipfile.ZipFile(self.dir / name, "w") as z:
                for member, xml in members.items():
                    z.writestr(member, xml)
            return fit.office_text(self.dir / name)

        self.assertEqual(make("a.docx", {"word/document.xml":
            '<d xmlns:w="u"><w:p><w:r><w:t>One</w:t><w:tab/><w:t>two</w:t></w:r></w:p>'
            '<w:p><w:t>Three</w:t></w:p></d>'}), "One\ttwo\nThree")
        slide = '<s xmlns:a="u"><a:p><a:t>%s</a:t></a:p></s>'
        self.assertEqual(make("a.pptx", {"ppt/slides/slide10.xml": slide % "ten",
                                         "ppt/slides/slide2.xml": slide % "two"}),
                         "## Slide 1\ntwo\n\n## Slide 2\nten")
        self.assertEqual(make("a.xlsx", {
            "xl/sharedStrings.xml": "<sst><si><t>Name</t></si></sst>",
            "xl/worksheets/sheet1.xml": '<w><row><c r="A1" t="s"><v>0</v></c>'
                                        '<c r="C1"><v>5</v></c></row></w>'}),
                         "## Sheet 1\nName\t\t5")


class PackTests(Case):
    def test_pack(self):
        src = self.dir / "src"
        (src / "sub").mkdir(parents=True)
        (src / "a.py").write_text("print('a')\n")
        (src / "sub" / "b.txt").write_text("some words here\n" * 3000)
        (src / ".env").write_text("KEY=hunter2")
        (src / "x.bin").write_bytes(b"\0" * 50)
        code, text = self.run_fit("pack", src, "--out", self.out, "--max-tokens", 3000)
        self.assertEqual(code, 0)
        self.assertIn("looks like a secret", text)
        self.assertGreater(len(self.outputs()), 1)
        for path in self.outputs():
            body = path.read_text()
            self.assertLessEqual(fit.estimate_tokens(body), 3000)
            self.assertIn("- sub/b.txt (part", body)
            self.assertNotIn("hunter2", body)

    def test_gitignore(self):
        src = self.dir / "repo"
        src.mkdir()
        subprocess.run(["git", "init", "-q", src], check=True)
        for name, body in {".gitignore": "ignored.txt\n", "ignored.txt": "x", "kept.txt": "y"}.items():
            (src / name).write_text(body)
        names = {p.name for p in fit.list_files([src])[0]}
        self.assertEqual(names, {".gitignore", "kept.txt"})

    def test_secret_names(self):
        for name in (".env", ".env.local", "server.pem", "id_rsa", "credentials.json"):
            self.assertTrue(fit.SECRET.match(name), name)
        for name in (".env.example", "environment.py", "keyboard.py", "monkey.txt"):
            self.assertFalse(fit.SECRET.match(name), name)


@unittest.skipUnless(Image, "Pillow not installed")
class ImageTests(Case):
    def test_shrinks_noisy_png(self):
        source = self.dir / "a.png"
        Image.frombytes("RGBA", (700, 500), random.Random(1).randbytes(1_400_000)).save(source)
        code, text = self.run_fit("fit", source, "--out", self.out, "--image-mb", 0.05)
        self.assertEqual(code, 0, text)
        self.assertLessEqual(self.outputs()[0].stat().st_size, 50_000)

    def test_edge_limit_keeps_png(self):
        source = self.dir / "a.png"
        Image.new("RGB", (3000, 1000), "red").save(source)
        self.run_fit("fit", source, "--out", self.out, "--image-edge", 1500)
        with Image.open(self.outputs()[0]) as image:
            self.assertEqual((image.format, image.size), ("PNG", (1500, 500)))


@unittest.skipUnless(pypdf, "pypdf not installed")
class PdfTests(Case):
    def test_split_keeps_every_page(self):
        source = self.dir / "a.pdf"
        writer = pypdf.PdfWriter()
        for i in range(250):
            writer.add_blank_page(100 + i, 100)
        writer.write(source)
        self.run_fit("fit", source, "--out", self.out)
        widths = [int(p.mediabox.width) for f in self.outputs() for p in pypdf.PdfReader(f).pages]
        self.assertEqual(len(self.outputs()), 3)
        self.assertEqual(widths, list(range(100, 350)))
        code, text = self.run_fit("fit", source, "--as-text", "--out", self.out)
        self.assertEqual(code, 1)
        self.assertIn("no text layer", text)


class GuardTests(Case):
    def guard(self, path, stdin=None, threshold="1000", **tool_input):
        event = {"session_id": "s", "cwd": str(self.dir),
                 "tool_input": {"file_path": str(path), **tool_input}}
        env = {**os.environ, "CLAUDE_PLUGIN_DATA": str(self.dir / "data"),
               "LIMIT_BREAKER_READ_TOKENS": threshold}
        result = subprocess.run([sys.executable, SCRIPTS / "read_guard.py"], env=env, text=True,
                                input=stdin or json.dumps(event), capture_output=True)
        self.assertEqual((result.returncode, result.stderr), (0, ""))
        return result.stdout

    def test_outline_once_then_allowed(self):
        big = self.dir / "big.py"
        big.write_text("def first():\n" + "    x = 1\n" * 3000 + "def second():\n    pass\n")
        self.assertEqual(self.guard(big, offset=5, limit=10), "")
        self.assertEqual(self.guard(big, threshold="0"), "")
        reply = json.loads(self.guard(big))["hookSpecificOutput"]
        self.assertEqual(reply["permissionDecision"], "deny")
        self.assertIn("3002: def second():", reply["permissionDecisionReason"])
        self.assertEqual(self.guard(big), "")

    def test_never_blocks_on_problems(self):
        self.assertEqual(self.guard(self.dir / "missing"), "")
        self.assertEqual(self.guard("x", stdin="not json"), "")


if __name__ == "__main__":
    unittest.main()
