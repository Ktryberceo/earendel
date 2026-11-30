"""Use delivered artifacts in the run folder. Evidence is returned only after checks pass."""

from __future__ import annotations

import base64
import colorsys
import csv
import io
import json
import math
import mimetypes
import re
import sqlite3
import statistics
import struct
import subprocess
import tempfile
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path
from urllib.parse import quote, unquote, urlsplit

from known_answers import has_number


def require(condition, message):
    if not condition:
        raise ValueError(message)


def facts(text, expect):
    for pattern in expect.get("facts", []):
        require(
            has_number(text, int(pattern)) if pattern.isdigit() else re.search(pattern, text, re.I),
            f"Missing requested fact: {pattern}",
        )
    if "lines" in expect:
        require(len([s for s in text.splitlines() if s.strip()]) == expect["lines"], "Wrong line count")


def workbook(path, expect):
    from openpyxl import load_workbook

    # Use Calc's calculation engine, with a private profile and no cached formula
    # results in its input. Evaluate every total against the underlying expenses.
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        source = root / "input" / "budget.xlsx"
        source.parent.mkdir()
        load_workbook(path).save(source)
        subprocess.run(
            [
                "soffice",
                "-env:UserInstallation=" + (root / "profile").as_uri(),
                "--headless",
                "--convert-to",
                "xlsx",
                "--outdir",
                root,
                source,
            ],
            capture_output=True,
            check=True,
        )
        sheet = load_workbook(root / source.name, data_only=True).active
    rows = [row for row in sheet if any(cell.value is not None for cell in row)]
    n, months = expect["categories"], expect["months"]
    require(len(rows) >= n + 2, "Wrong number of categories")
    header, *expenses, totals = rows[-(n + 2) :]
    start = next(cell.column for cell in expenses[0] if cell.value is not None)
    if len(rows) > n + 2:
        require(
            not any(isinstance(c.value, (int, float)) for c in header[start:]), "Wrong number of categories"
        )
    require(all(row[start - 1].value is not None for row in expenses), "Missing expense categories")
    width = max(cell.column for row in [header, *expenses, totals] for cell in row if cell.value is not None)
    require(width - start in {months, months + 1}, "Wrong number of monthly totals")
    recalculated = []

    def check(cell, expected):
        value = cell.value
        require(
            isinstance(value, (int, float)) and math.isclose(value, expected, abs_tol=1e-8),
            f"Incorrect total at {cell.coordinate}: expected {expected}, found {value}",
        )
        recalculated.append([cell.coordinate, value])

    monthly = []
    for col in range(start, start + months):
        amounts = [row[col].value for row in expenses]
        require(all(isinstance(v, (int, float)) for v in amounts), "Non-numeric monthly expense")
        monthly.append(sum(amounts))
        check(totals[col], monthly[-1])
    if width - start == months + 1:
        for row in expenses:
            check(row[width - 1], sum(c.value for c in row[start : start + months]))
        check(totals[width - 1], sum(monthly))
    return {"recalculated": recalculated}


def svg_colours(path):
    # Decode as a browser image (scripts and external resources disabled). Transparent
    # pixels, labels and unused paint definitions cannot satisfy a colour request.
    from PIL import Image
    from playwright.sync_api import sync_playwright

    with sync_playwright() as pw:
        browser = pw.chromium.launch(channel="chrome", headless=True)
        page = browser.new_page()
        pixels = page.evaluate(
            """async source => {
            const image = new Image();
            image.src = "data:image/svg+xml;base64," + source;
            await image.decode();
            const canvas = document.createElement("canvas");
            canvas.width = canvas.height = 256;
            canvas.getContext("2d").drawImage(image, 0, 0, 256, 256);
            return canvas.toDataURL("image/png").split(",")[1];
        }""",
            base64.b64encode(path.read_bytes()).decode(),
        )
        browser.close()
    colours = set()
    for _, (r, g, b, alpha) in (
        Image.open(io.BytesIO(base64.b64decode(pixels))).convert("RGBA").getcolors(256**2)
    ):
        if alpha < 32:
            continue
        hue, saturation, value = colorsys.rgb_to_hsv(r / 255, g / 255, b / 255)
        if 195 <= hue * 360 <= 255 and saturation >= 0.25 and value >= 0.15:
            colours.add("blue")
        if saturation <= 0.08 and value >= 0.93:
            colours.add("white")
    return colours


def media(path, kind, expect):
    probe = subprocess.run(
        ["ffprobe", "-v", "error", "-show_streams", "-show_format", "-of", "json", path],
        check=True,
        capture_output=True,
    )
    data = json.loads(probe.stdout)
    stream = next(
        (s for s in data["streams"] if s["codec_type"] == ("audio" if kind == "wav" else "video")), None
    )
    require(stream and stream.get("codec_name"), "Requested media stream is missing")
    require(
        ("wav" if kind == "wav" else "mp4") in data["format"]["format_name"].split(","), "Wrong container"
    )
    duration = float(data["format"]["duration"])
    require(duration > 0 and abs(duration - expect.get("duration", duration)) < 0.15, f"Duration {duration}s")
    evidence = {"codec": stream["codec_name"], "seconds": duration}
    if "frequency" in expect:
        raw = subprocess.check_output(
            ["ffmpeg", "-v", "error", "-i", path, "-ac", "1", "-ar", "44100", "-f", "s16le", "-"]
        )
        samples = [v for (v,) in struct.iter_unpack("<h", raw)]
        crossings = [i for i in range(1, len(samples)) if samples[i - 1] <= 0 < samples[i]]
        require(len(crossings) >= 2, "No periodic audio")
        hz = 44100 / statistics.mean(b - a for a, b in zip(crossings, crossings[1:]))
        require(abs(hz - expect["frequency"]) < 3, f"Frequency {hz:.2f} Hz")
        evidence["frequency_hz"] = round(hz, 2)
    return evidence


def image_file(path, kind, expect):
    from PIL import Image, ImageChops

    with Image.open(path) as img:
        img.load()
        require(img.format.lower() == kind, f"Decoded format is {img.format}")
        require(list(img.size) == expect.get("size", list(img.size)), f"Wrong size {img.size}")
        evidence = {"pixels": list(img.size)}
        if kind == "gif":
            require(img.n_frames > 1, "GIF has only one frame")
            first = img.convert("RGB")
            require(
                any(ImageChops.difference(first, frame).getbbox() for frame in gif_frames(img)),
                "All frames identical",
            )
            evidence["frames"] = img.n_frames
        if "qr" in expect:
            import zxingcpp

            result = zxingcpp.read_barcode(img)
            require(
                result and result.text.rstrip("/") == expect["qr"].rstrip("/"), "Incorrect QR destination"
            )
            evidence["qr"] = result.text
        return evidence


def gif_frames(img):
    for index in range(1, img.n_frames):
        img.seek(index)
        yield img.convert("RGB")


def web_page(path, expect):
    from PIL import Image
    from playwright.sync_api import sync_playwright

    errors = []
    root = path.parent.resolve()
    origin = "http://acceptance.invalid"

    def local_asset(route):
        url = urlsplit(route.request.url)
        resource = (root / unquote(url.path).lstrip("/")).resolve()
        if url.netloc != "acceptance.invalid" or not resource.is_relative_to(root):
            errors.append(f"Off-project request: {url.path}")
            route.abort()
        elif resource.is_file():
            route.fulfill(
                body=resource.read_bytes(),
                content_type=mimetypes.guess_type(resource.name)[0] or "application/octet-stream",
            )
        elif url.path == "/favicon.ico":
            route.fulfill(status=204)
        else:
            route.fulfill(status=404, body="Missing project resource")

    with sync_playwright() as pw:
        browser = pw.chromium.launch(channel="chrome", headless=True)
        page = browser.new_page(service_workers="block")
        page.on("pageerror", lambda exc: errors.append(str(exc)))
        page.on("console", lambda msg: errors.append(msg.text) if msg.type == "error" else None)
        page.context.route("**/*", local_asset)
        page.context.route_web_socket("**/*", lambda ws: ws.close())
        page.goto(origin + "/" + quote(path.name), wait_until="load", timeout=0)
        page.evaluate(
            "() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)))"
        )
        screenshot = page.screenshot()
        text = page.locator("body").inner_text()
        browser.close()
    require(not errors, f"Browser errors: {errors}")
    img = Image.open(io.BytesIO(screenshot)).convert("RGB")
    require(any(low != high for low, high in img.getextrema()), "Flat colour in browser")
    facts(text, expect)
    return {"viewport": list(img.size), "console_errors": errors}


def calendar(path, expect):
    from dateutil.rrule import rrulestr
    from icalendar import Calendar

    events = Calendar.from_ical(path.read_bytes()).walk("VEVENT")
    require(events, "Calendar has no event")
    dates = []
    for event in events:
        start = event.decoded("DTSTART")
        rule = event.get("RRULE")
        if rule:
            require(rule.get("COUNT") or rule.get("UNTIL"), "Requested recurrence has no end")
            dates.extend(rrulestr(rule.to_ical().decode(), dtstart=start))
        else:
            dates.append(start)
    if "occurrences" in expect:
        require(
            len(set(dates)) == expect["occurrences"]
            and all(
                d.weekday() == expect["weekday"] and d.hour == expect["hour"] and d.minute == 0 for d in dates
            ),
            f"Wrong recurrence: {dates}",
        )
    return {"events": [d.isoformat() for d in dates]}


def database(path, kind, expect):
    db = sqlite3.connect(
        ":memory:" if kind == "sql" else path.resolve().as_uri() + "?mode=ro&immutable=1", uri=True
    )
    try:
        if kind == "sql":
            # Only the in-memory main database can be written.
            db.set_authorizer(
                lambda op, a, b, name, origin: (
                    sqlite3.SQLITE_DENY
                    if op
                    in (
                        sqlite3.SQLITE_ATTACH,
                        sqlite3.SQLITE_DETACH,
                        sqlite3.SQLITE_PRAGMA,
                        sqlite3.SQLITE_CREATE_VTABLE,
                    )
                    else sqlite3.SQLITE_OK
                )
            )
            db.executescript(path.read_text())
        names = [r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")]
        counts = {}
        for pattern in expect["tables"]:
            name = next((n for n in names if re.fullmatch(pattern, n, re.I)), None)
            require(name, f"Missing table {pattern}")
            counts[name] = db.execute('SELECT count(*) FROM "' + name.replace('"', '""') + '"').fetchone()[0]
            require(counts[name], f"Empty sample table {name}")
        return counts
    finally:
        db.close()


def verify(kind, path, expect):
    """Verify one primary file or the visible text of a plain answer."""
    if kind == "answer":
        require(path.strip(), "Empty answer")
        facts(path, expect)
        return {"matched": expect}
    path = Path(path)
    if kind in {"jpeg", "png", "gif"}:
        return image_file(path, kind, expect)
    if kind in {"mp4", "wav"}:
        return media(path, kind, expect)
    if kind == "html":
        return web_page(path, expect)
    if kind == "ics":
        return calendar(path, expect)
    if kind in {"sqlite", "sql"}:
        return database(path, kind, expect)
    if kind == "xlsx":
        return workbook(path, expect)
    text = ""
    info = {}
    if kind == "pdf":
        from pypdf import PdfReader

        pdf = PdfReader(path)
        text = "\n".join(p.extract_text() or "" for p in pdf.pages)
        require(len(pdf.pages) == expect.get("pages", len(pdf.pages)), "Wrong PDF page count")
        require(not expect.get("outline") or pdf.outline, "Missing PDF outline")
        info.update(pages=len(pdf.pages), outline=bool(pdf.outline))
    elif kind == "docx":
        from docx import Document

        paragraphs = Document(path).paragraphs
        text = "\n".join(p.text for p in paragraphs)
        headings = [p.text for p in paragraphs if p.style.name.startswith(("Heading", "Title"))]
        require(not expect.get("headings") or headings, "Missing Word headings")
        info["headings"] = headings
    elif kind == "pptx":
        from pptx import Presentation

        deck = Presentation(path)
        titles = []
        for slide in deck.slides:
            title = slide.shapes.title
            titles.append(
                title.text
                if title is not None
                else next(
                    (s.text.splitlines()[0] for s in slide.shapes if s.has_text_frame and s.text.strip()),
                    "(untitled)",
                )
            )
        require(
            len(titles) == expect.get("slides", len(titles)),
            f"Wrong slide count: expected {expect.get('slides')}, got {len(titles)}. Titles: {titles}",
        )
        for slide in deck.slides:
            for shape in slide.shapes:
                if shape.has_text_frame and shape.text.strip():
                    require(
                        shape.left >= 0
                        and shape.top >= 0
                        and shape.left + shape.width <= deck.slide_width
                        and shape.top + shape.height <= deck.slide_height,
                        f"Text box outside slide: {shape.name}",
                    )
                    text += shape.text + "\n"
        info["slides"] = len(deck.slides)
    elif kind in {"json", "geojson", "ipynb"}:
        data = json.loads(path.read_text())
        if kind == "geojson":
            features = data["features"]
            require(
                data["type"] == "FeatureCollection" and len(features) == expect["points"], "Wrong point count"
            )
            for f in features:
                geometry = f["geometry"]
                require(f["type"] == "Feature" and geometry["type"] == "Point", "Expected point feature")
                lon, lat, *_ = geometry["coordinates"]
                require(-180 <= lon <= 180 and -90 <= lat <= 90, "Invalid coordinates")
            for name, lon, lat in expect.get("locations", []):
                require(
                    any(
                        re.search(name, json.dumps(f.get("properties")), re.I)
                        and abs(f["geometry"]["coordinates"][0] - lon) < 0.02
                        and abs(f["geometry"]["coordinates"][1] - lat) < 0.02
                        for f in features
                    ),
                    f"Missing landmark near {lon}, {lat}: {name}",
                )
        elif kind == "ipynb":
            import nbformat

            nbformat.validate(data)
            require(any(c["cell_type"] == "code" for c in data["cells"]), "No notebook code")
        elif "rows" in expect:
            groups = [data] if isinstance(data, list) else [v for v in data.values() if isinstance(v, list)]
            require(
                any(
                    len(g) == expect["rows"]
                    and all(
                        isinstance(row, dict)
                        and all(any(re.fullmatch(p, k, re.I) for k in row) for p in expect["keys"])
                        for row in g
                    )
                    for g in groups
                ),
                "Wrong number of complete records",
            )
        text = json.dumps(data, ensure_ascii=False)
    elif kind == "yaml":
        import yaml

        data = yaml.safe_load(path.read_text())
        text = json.dumps(data)

        def walk(obj):
            if isinstance(obj, dict):
                for k, v in obj.items():
                    yield str(k).lower(), v
                    yield from walk(v)

        pairs = dict(walk(data))
        require(
            any(k in pairs for k in ("host", "hostname", "bind", "address"))
            and isinstance(pairs.get("port"), int),
            "Missing host or numeric port",
        )
        tls = pairs.get("tls", pairs.get("ssl"))
        require(tls is True or isinstance(tls, dict) and tls.get("enabled") is True, "TLS is not enabled")
        require(
            any(
                isinstance(v, (list, dict)) and len(v) == expect["virtual_hosts"]
                for k, v in pairs.items()
                if "host" in k or "server" in k
            ),
            "Wrong number of virtual hosts",
        )
    elif kind in {"svg", "xml"}:
        xml = ET.parse(path).getroot()
        if kind == "svg":
            require(xml.tag.split("}")[-1] == "svg", "Not SVG")
            if expect.get("colours"):
                painted = svg_colours(path)
                require(
                    set(expect["colours"]) <= painted,
                    f"Missing requested paint: {set(expect['colours']) - painted}",
                )
                info["colours"] = sorted(painted)
        else:
            urls = [n.text for n in xml.findall("{*}url/{*}loc")]
            require(
                xml.tag.split("}")[-1] == "urlset"
                and len(set(urls)) == expect["urls"]
                and all(re.match(r"https?://", u or "") for u in urls),
                "Incorrect sitemap URLs",
            )
        text = ET.tostring(xml, encoding="unicode")
    elif kind == "csv":
        text = path.read_text(encoding="utf-8-sig")
        rows = list(csv.reader(io.StringIO(text), csv.Sniffer().sniff(text, delimiters=",;\t")))
        require(
            len(rows) - 1 == expect["rows"] and all(len(r) == len(rows[0]) >= 2 for r in rows),
            "Incorrect CSV dimensions",
        )
        require(all(any(re.search(r"\d", v) for v in r) for r in rows[1:]), "Missing city populations")
        info["rows"] = len(rows) - 1
    elif kind == "vcf":
        import vobject

        cards = list(vobject.readComponents(path.read_text()))
        require(cards and all(c.name == "VCARD" and hasattr(c, "fn") for c in cards), "Invalid contact")
        text = "\n".join(c.serialize(validate=False) for c in cards)
    elif kind in {"epub", "zip"}:
        with zipfile.ZipFile(path) as archive:
            require(archive.testzip() is None, "Corrupt archive")
            names = archive.namelist()
            if kind == "epub":
                require(archive.read("mimetype") == b"application/epub+zip", "Invalid EPUB mimetype")
                package = ET.fromstring(archive.read("META-INF/container.xml")).find(".//{*}rootfile")
                package_path = Path(package.attrib["full-path"])
                manifest = ET.fromstring(archive.read(str(package_path)))
                items = {item.get("id"): item.get("href") for item in manifest.findall("{*}manifest/{*}item")}
                reading_order = [
                    items[ref.attrib["idref"]] for ref in manifest.findall("{*}spine/{*}itemref")
                ]
                require(len(set(reading_order)) >= expect["chapters"], "Missing chapters")
                chapters = [
                    ET.fromstring(archive.read(str(package_path.parent / unquote(href))))
                    for href in reading_order
                ]
                require(all("".join(c.itertext()).strip() for c in chapters), "Empty EPUB chapter")
            else:
                require(
                    any(Path(n).name.lower().startswith("readme") for n in names)
                    and sum(n.endswith(".py") for n in names) >= expect["modules"],
                    "Missing README or modules",
                )
            return {"entries": names}
    elif kind in {"txt", "md", "tex", "srt", "applescript", "sh"}:
        text = path.read_text()
        if kind == "srt":
            times = re.findall(r"(?m)^\d\d:\d\d:\d\d,\d{3} --> (\d\d):(\d\d):(\d\d),(\d{3})$", text)
            require(len(times) == expect["cues"], "Wrong cue count")
            h, m, s, ms = map(int, times[-1])
            require(h * 3600 + m * 60 + s + ms / 1000 == expect["end"], "Wrong subtitle end")
        elif kind == "sh":
            subprocess.run(["bash", "-n", path], check=True, capture_output=True)
        elif kind == "applescript":
            require(len(set(re.findall(r'https?://[^"\s]+', text))) >= expect["urls"], "Missing websites")
            subprocess.run(["osacompile", "-o", str(path) + ".scpt", path], check=True, capture_output=True)
        elif kind == "md":
            require(
                re.search(r"(?m)^#", text) and text.count("```") % 2 == 0, "Invalid README headings/fences"
            )
        elif kind == "tex":
            require(r"\begin{document}" in text and r"\end{document}" in text, "Incomplete LaTeX document")
    else:
        raise ValueError(f"No verifier for {kind}")
    require(text.strip(), f"Empty {kind}")
    facts(text, expect)
    return {**info, "facts": expect.get("facts", []), "characters": len(text)}
