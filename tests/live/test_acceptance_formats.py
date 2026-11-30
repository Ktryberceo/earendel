"""Good and bad local deliverables for each file format in the acceptance inventory."""

import json
import math
import sqlite3
import struct
import subprocess
import tempfile
import unittest
import wave
import zipfile
from pathlib import Path

from acceptance_program import exercise
from acceptance_verify import verify


class Formats(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name)
        self.f = self.base / "sample"

    def pair(self, kind, expect, write, bad):
        path = self.f.with_suffix("." + kind)
        write(path)
        self.assertTrue(verify(kind, path, expect))
        bad(path)
        with self.assertRaises(Exception):
            verify(kind, path, expect)

    def table(self, kind, expect, good, bad):
        self.pair(kind, expect, lambda p: p.write_text(good), lambda p: p.write_text(bad))

    def test_pdf(self):
        from reportlab.pdfgen.canvas import Canvas

        def make(p, outline):
            c = Canvas(str(p))
            c.drawString(50, 700, "Acme invoice: 240 EUR.")
            if outline:
                c.bookmarkPage("total")
                c.addOutlineEntry("Total", "total")
            c.showPage()
            c.save()

        self.pair(
            "pdf",
            {"facts": ["240"], "pages": 1, "outline": True},
            lambda p: make(p, True),
            lambda p: make(p, False),
        )

    def test_docx(self):
        from docx import Document

        def make(p, head):
            d = Document()
            if head:
                d.add_heading("Introduction")
            d.add_paragraph("Analyst")
            d.save(p)

        self.pair(
            "docx",
            {"facts": ["Analyst"], "headings": True},
            lambda p: make(p, True),
            lambda p: make(p, False),
        )

    def test_xlsx(self):
        from openpyxl import Workbook

        def make(p, formula):
            w = Workbook()
            for row in (["Category", "Jan"], ["A", 10], ["B", 20], ["Total", formula]):
                w.active.append(row)
            w.save(p)

        self.pair(
            "xlsx",
            {"months": 1, "categories": 2},
            lambda p: make(p, "=SUM(B2:B3)"),
            lambda p: make(p, "=SUM(B2:B2)"),
        )

    def test_pptx(self):
        from pptx import Presentation
        from pptx.util import Inches

        def make(p, x):
            deck = Presentation()
            slide = deck.slides.add_slide(deck.slide_layouts[6])
            slide.shapes.add_textbox(Inches(x), 0, Inches(1), Inches(1)).text = "Content"
            deck.save(p)

        self.pair("pptx", {"slides": 1}, lambda p: make(p, 1), lambda p: make(p, 12))

    def test_jpeg(self):
        from PIL import Image

        self.pair(
            "jpeg",
            {"size": [8, 4]},
            lambda p: Image.new("RGB", (8, 4)).save(p),
            lambda p: Image.new("RGB", (1, 1)).save(p),
        )

    def test_png(self):
        from PIL import Image

        self.pair(
            "png",
            {"size": [4, 8]},
            lambda p: Image.new("RGB", (4, 8)).save(p),
            lambda p: Image.new("RGB", (1, 1)).save(p),
        )

    def test_gif(self):
        from PIL import Image

        a, b = [Image.new("RGB", (5, 5), c) for c in ("red", "blue")]
        self.pair("gif", {}, lambda p: a.save(p, save_all=True, append_images=[b]), lambda p: a.save(p))

    def test_mp4(self):
        def make(p, seconds):
            subprocess.run(
                [
                    "ffmpeg",
                    "-v",
                    "error",
                    "-y",
                    "-f",
                    "lavfi",
                    "-i",
                    "color=c=blue:s=32x32:r=20",
                    "-t",
                    str(seconds),
                    str(p),
                ],
                check=True,
            )

        self.pair("mp4", {"duration": 1}, lambda p: make(p, 1), lambda p: make(p, 2))

    def test_wav(self):
        def make(p, hz):
            with wave.open(str(p), "wb") as w:
                w.setparams((1, 2, 8000, 0, "NONE", "NONE"))
                w.writeframes(
                    b"".join(
                        struct.pack("<h", int(20000 * math.sin(i * 2 * math.pi * hz / 8000)))
                        for i in range(8000)
                    )
                )

        self.pair("wav", {"frequency": 440, "duration": 1}, lambda p: make(p, 440), lambda p: make(p, 880))

    def test_svg(self):
        self.table(
            "svg", {"facts": ["blue"]}, '<svg><circle fill="blue"/></svg>', '<svg><circle fill="red"/></svg>'
        )

    def test_yaml(self):
        ok = "host: localhost\nport: 80\ntls: true\nvirtual_hosts: [one, two]"
        self.table("yaml", {"virtual_hosts": 2}, ok, ok.replace("true", "false"))

    def test_json(self):
        self.table("json", {"rows": 1, "keys": ["id", "name"]}, '[{"id":1,"name":"A"}]', '[{"id":1}]')

    def test_xml(self):
        ok = "<urlset><url><loc>https://example.org/a</loc></url></urlset>"
        self.table("xml", {"urls": 1}, ok, ok.replace("https://", ""))

    def test_csv(self):
        self.table("csv", {"rows": 1}, "city,population\nRome,12", "city,population\nRome,no")

    def test_ics(self):
        ok = "BEGIN:VCALENDAR\nVERSION:2.0\nBEGIN:VEVENT\nUID:demo\nDTSTART:20261207T100000Z\nRRULE:FREQ=WEEKLY;COUNT=4\nEND:VEVENT\nEND:VCALENDAR"
        self.table("ics", {"occurrences": 4, "hour": 10, "weekday": 0}, ok, ok.replace("COUNT=4", "COUNT=5"))

    def test_vcf(self):
        ok = "BEGIN:VCARD\nVERSION:3.0\nFN:Mario Bianchi\nN:Bianchi;Mario;;;\nEND:VCARD"
        self.table("vcf", {"facts": ["Mario Bianchi"]}, ok, ok.replace("Mario Bianchi", "Other Person"))

    def test_geojson(self):
        ok = '{"type":"FeatureCollection","features":[{"type":"Feature","properties":{"name":"Rome"},"geometry":{"type":"Point","coordinates":[12,41]}}]}'
        self.table("geojson", {"points": 1, "facts": ["Rome"]}, ok, ok.replace("[12,41]", "[12,200]"))

    def test_ipynb(self):
        import nbformat

        ok = nbformat.writes(nbformat.v4.new_notebook(cells=[nbformat.v4.new_code_cell("plot(data)")]))
        self.table("ipynb", {"facts": ["plot"]}, ok, ok.replace("plot(data)", "pass"))

    def test_html(self):
        self.table("html", {}, "<body><h1>Hello world</h1></body>", "<body style='background:black'></body>")

    def test_html_error(self):
        self.f.with_suffix(".html").write_text("<h1>Hello</h1><script>throw Error('boom')</script>")
        with self.assertRaisesRegex(ValueError, "boom"):
            verify("html", self.f.with_suffix(".html"), {})

    def test_sql(self):
        ok = "CREATE TABLE books(name); INSERT INTO books VALUES ('a');"
        self.table("sql", {"tables": ["books"]}, ok, "CREATE TABLE books(name)")

    def test_sqlite(self):
        def make(p, rows):
            with sqlite3.connect(p) as db:
                db.execute("CREATE TABLE IF NOT EXISTS books(name)")
                db.execute("DELETE FROM books")
                if rows:
                    db.execute("INSERT INTO books VALUES ('a')")

        self.pair("sqlite", {"tables": ["books"]}, lambda p: make(p, True), lambda p: make(p, False))

    def test_epub(self):
        def make(p, n):
            with zipfile.ZipFile(p, "w") as z:
                z.writestr("mimetype", "application/epub+zip")
                z.writestr(
                    "META-INF/container.xml", '<container><rootfile full-path="book.opf"/></container>'
                )
                items = "".join(f'<item id="c{i}" href="{i}.xhtml"/>' for i in range(n))
                refs = "".join(f'<itemref idref="c{i}"/>' for i in range(n))
                z.writestr(
                    "book.opf", f"<package><manifest>{items}</manifest><spine>{refs}</spine></package>"
                )
                for i in range(n):
                    z.writestr(f"{i}.xhtml", f"<html><body>Chapter {i}</body></html>")

        self.pair("epub", {"chapters": 3}, lambda p: make(p, 3), lambda p: make(p, 1))

    def test_zip(self):
        def make(p, files):
            with zipfile.ZipFile(p, "w") as z:
                for f in files:
                    z.writestr(f, "test")

        self.pair(
            "zip",
            {"modules": 2},
            lambda p: make(p, ["README.md", "a.py", "b.py"]),
            lambda p: make(p, ["a.py"]),
        )

    def test_md(self):
        self.table("md", {"facts": ["Acme"]}, "# Acme\nExample", "Acme")

    def test_txt(self):
        self.table("txt", {}, "Hello", "")

    def test_tex(self):
        ok = r"\documentclass{article}\begin{document}Hello\end{document}"
        self.table("tex", {"facts": ["Hello"]}, ok, ok[:-14])

    def test_sh(self):
        self.table("sh", {}, "#!/bin/bash\necho ok", "if ; missing")

    def test_applescript(self):
        self.table("applescript", {"urls": 1}, 'set x to "https://example.org"', 'set x to "example"')

    def test_srt(self):
        self.table(
            "srt",
            {"end": 30, "cues": 1},
            "1\n00:00:00,000 --> 00:00:30,000\nHello",
            "1\n00:00:00,000 --> 00:00:20,000\nHello",
        )

    def test_answer(self):
        self.assertTrue(verify("answer", "Danube, Black Sea", {"facts": ["Danube", "Black Sea"]}))
        with self.assertRaises(ValueError):
            verify("answer", "Rhine", {"facts": ["Danube"]})

    def run_program(self, kind, source, tests, answer):
        project = self.base / "project"
        project.mkdir()
        for name, content in source.items():
            p = project / name
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(content)
        evidence = exercise(kind, project, answer, {}, self.base)
        self.assertIn("tests", evidence)
        (project / tests[0]).write_text(tests[1])
        with self.assertRaises(ValueError):
            exercise(kind, project, answer, {}, self.base)

    def test_python(self):
        self.run_program(
            "python",
            {"main.py": "print(42)", "test_app.py": "def test_ok(): assert True"},
            ("test_app.py", "def test_bug(): assert False"),
            "To use it: `python3 main.py`",
        )

    def test_rust(self):
        self.run_program(
            "rust",
            {
                "Cargo.toml": '[package]\nname="sample"\nversion="0.1.0"\nedition="2021"',
                "src/main.rs": "fn main() {}\n#[test] fn ok(){assert!(true)}",
            },
            ("src/main.rs", "fn main() {}\n#[test] fn ok(){assert!(false)}"),
            "To use it: `cargo run`",
        )

    def test_node(self):
        self.run_program(
            "node",
            {
                "package.json": json.dumps(
                    {"name": "acceptance-fixture", "version": "1.0.0", "scripts": {"test": "node --test"}}
                ),
                "index.js": "require('http').createServer((q,r)=>r.end('ok')).listen(process.env.PORT,'127.0.0.1');",
                "test.js": "require('node:test')('ok',()=>{})",
            },
            ("test.js", "require('node:test')('bad',()=>{throw Error('no')})"),
            "To use it: `node index.js`",
        )
