//! Mail, calendars, contacts, textutil formats, ePub and archives, on files made here (never a
//! person's files): MIME and iCalendar text written by hand, Word/RTF/ODT/webarchive written by
//! macOS's own textutil, an ePub and archives written with the zip and flate2 crates.

use earendel_documents::{extract, Document, Kind, READ_CHARS};
use std::io::Write;
use std::path::PathBuf;

fn read(kind: Kind, bytes: &[u8]) -> Document {
    extract(kind, bytes).unwrap_or_else(|e| panic!("{kind:?}: {e}"))
}

fn all(doc: &Document) -> String {
    doc.pages.iter().map(|p| format!("[{}]\n{}", p.origin.clone().unwrap_or_default(), p.text)).collect::<Vec<_>>().join("\n")
}

const MAIL: &str = "From: =?UTF-8?B?R2l1bGlhIFJvc3Np?= <giulia@example.it>\r\n\
To: Marco Bianchi <marco@example.it>\r\n\
Subject: =?UTF-8?Q?Verbale_della_riunione_di_luned=C3=AC?=\r\n\
Date: Mon, 2 Nov 2026 09:15:00 +0100\r\n\
MIME-Version: 1.0\r\n\
Content-Type: multipart/mixed; boundary=\"XYZ\"\r\n\
\r\n\
--XYZ\r\n\
Content-Type: multipart/alternative; boundary=\"ALT\"\r\n\
\r\n\
--ALT\r\n\
Content-Type: text/plain; charset=utf-8\r\n\
Content-Transfer-Encoding: quoted-printable\r\n\
\r\n\
Ciao Marco,=0D=0Ala consegna =C3=A8 fissata al 15 marzo.\r\n\
--ALT\r\n\
Content-Type: text/html; charset=utf-8\r\n\
\r\n\
<p>Ciao Marco, versione HTML</p>\r\n\
--ALT--\r\n\
--XYZ\r\n\
Content-Type: application/pdf; name=\"preventivo.pdf\"\r\n\
Content-Disposition: attachment; filename=\"preventivo.pdf\"\r\n\
Content-Transfer-Encoding: base64\r\n\
\r\n\
JVBERi0xLjQKJcOkw7zDtsOfCg==\r\n\
--XYZ--\r\n";

#[test]
fn an_email_reads_as_headers_body_and_its_attachments_listed() {
    assert_eq!(Kind::of("Posta/verbale.EML"), Some(Kind::Mail));
    let doc = read(Kind::Mail, MAIL.as_bytes());
    assert_eq!(doc.pages.len(), 1);
    let text = &doc.pages[0].text;
    assert!(text.starts_with("From: Giulia Rossi <giulia@example.it>\nTo: Marco Bianchi <marco@example.it>\nDate: Mon, 2 Nov 2026 09:15:00 +0100\nSubject: Verbale della riunione di lunedì\nAttachments: preventivo.pdf (application/pdf, 19 bytes)\n\nCiao Marco,"), "{text}");
    assert!(text.contains("la consegna è fissata al 15 marzo."), "{text}");
    assert!(!text.contains("versione HTML"), "plain text preferred over HTML: {text}");
    // Only HTML: its text, without tags.
    let html = "From: a@b.it\nSubject: Solo HTML\nContent-Type: text/html; charset=iso-8859-1\n\n<html><style>p{}</style><p>Prezzo: 12&euro;</p><p>Citt\u{e0}</p></html>";
    let encoded: Vec<u8> = encoding_rs::WINDOWS_1252.encode(html).0.into_owned();
    let doc = read(Kind::Mail, &encoded);
    assert!(doc.pages[0].text.ends_with("Prezzo: 12€\nCittà"), "{}", doc.pages[0].text);
}

#[test]
fn a_mailbox_reads_one_message_per_page() {
    let mbox = "From giulia@example.it Mon Nov  2 09:15:00 2026\nFrom: giulia@example.it\nSubject: Primo\n\nTesto uno.\n>From the start.\n\nFrom marco@example.it Tue Nov  3 10:00:00 2026\nFrom: marco@example.it\nSubject: Secondo\n\nTesto due.\n";
    assert_eq!(Kind::of("archivio.mbox"), Some(Kind::Mail));
    let doc = read(Kind::Mail, mbox.as_bytes());
    assert_eq!(doc.pages.len(), 2, "{}", all(&doc));
    assert_eq!(doc.pages[0].origin.as_deref(), Some("message 1"));
    assert_eq!(doc.pages[0].text, "From: giulia@example.it\nSubject: Primo\n\nTesto uno.\nFrom the start.");
    assert_eq!(doc.pages[1].text, "From: marco@example.it\nSubject: Secondo\n\nTesto due.");
    assert_eq!(doc.summary(), "e-mail, 2 messages");
}

#[test]
fn a_calendar_reads_its_events_in_time_order() {
    let ics = "BEGIN:VCALENDAR\r\nVERSION:2.0\r\nBEGIN:VEVENT\r\nSUMMARY:Consegna progetto\r\nDTSTART;VALUE=DATE:20270315\r\nEND:VEVENT\r\nBEGIN:VEVENT\r\nSUMMARY:Riunione settimanale\\, team\r\nDTSTART;TZID=Europe/Rome:20261116T093000\r\nDTEND;TZID=Europe/Rome:20261116T103000\r\nLOCATION:Sala A\r\nRRULE:FREQ=WEEKLY;COUNT=4\r\nDESCRIPTION:Ordine del giorno:\\nbudget e tempi, con un testo lungo che va\r\n  a capo\r\nEND:VEVENT\r\nEND:VCALENDAR\r\n";
    assert_eq!(Kind::of("agenda.ics"), Some(Kind::Calendar));
    let text = read(Kind::Calendar, ics.as_bytes()).pages[0].text.clone();
    assert_eq!(text, "Calendar, 2 events, in time order:\n- 2026-11-16 09:30 (Europe/Rome) – 2026-11-16 10:30 (Europe/Rome): Riunione settimanale, team | place: Sala A | repeats: FREQ=WEEKLY;COUNT=4 | notes: Ordine del giorno: budget e tempi, con un testo lungo che va a capo\n- 2027-03-15: Consegna progetto");
    assert!(extract(Kind::Calendar, b"not a calendar").is_err());
}

#[test]
fn contacts_read_one_line_each() {
    let vcf = "BEGIN:VCARD\nVERSION:3.0\nFN:Mario Rossi\nORG:Acme Srl;Ufficio tecnico\nTEL;TYPE=CELL:+39 333 1234567\nEMAIL:mario@example.it\nADR;TYPE=WORK:;;Via Roma 1;Milano;;20100;Italia\nEND:VCARD\nBEGIN:VCARD\nVERSION:2.1\nN;CHARSET=UTF-8;ENCODING=QUOTED-PRINTABLE:Bianchi;Lucia=C3=A0\nEND:VCARD\n";
    assert_eq!(Kind::of("rubrica.vcf"), Some(Kind::Contacts));
    let text = read(Kind::Contacts, vcf.as_bytes()).pages[0].text.clone();
    assert_eq!(text, "Contacts, 2:\n- Mario Rossi — Acme Srl, Ufficio tecnico; tel +39 333 1234567 (cell); email mario@example.it; address Via Roma 1, Milano, 20100, Italia (work)\n- Luciaà Bianchi");
}

fn scratch(name: &str) -> PathBuf {
    let dir = PathBuf::from(env!("CARGO_TARGET_TMPDIR")).join(format!("documents-{name}-{}", std::process::id()));
    std::fs::create_dir_all(&dir).unwrap();
    dir
}

#[test]
fn doc_rtf_odt_and_webarchive_read_through_textutil() {
    let dir = scratch("textutil");
    let source = dir.join("lettera.html");
    std::fs::write(&source, "<html><body><h1>Lettera</h1><p>Gentile cliente, la fattura n. 4512 scade il 15 marzo.</p><img src=\"https://example.com/x.png\"></body></html>").unwrap();
    for (format, name) in [("rtf", "lettera.rtf"), ("doc", "lettera.doc"), ("odt", "lettera.odt"), ("webarchive", "lettera.webarchive")] {
        let out = dir.join(name);
        let made = std::process::Command::new("/usr/bin/textutil").args(["-noload", "-convert", format, "-output"]).arg(&out).arg(&source).status().unwrap();
        assert!(made.success(), "{format}");
        assert_eq!(Kind::of(name), Some(Kind::Legacy), "{name}");
        let started = std::time::Instant::now();
        let doc = read(Kind::Legacy, &std::fs::read(&out).unwrap());
        eprintln!("{name} read in {:?}", started.elapsed());
        assert_eq!(doc.pages[0].text, "Lettera\nGentile cliente, la fattura n. 4512 scade il 15 marzo.", "{name}");
    }
    assert_eq!(extract(Kind::Legacy, b"plain words, no known format").unwrap_err(), "unreadable");
    let _ = std::fs::remove_dir_all(&dir);
}

fn zip_of(files: &[(&str, &[u8])]) -> Vec<u8> {
    let mut out = std::io::Cursor::new(Vec::new());
    let mut zip = zip::ZipWriter::new(&mut out);
    for (name, data) in files {
        zip.start_file(*name, zip::write::SimpleFileOptions::default()).unwrap();
        zip.write_all(data).unwrap();
    }
    zip.finish().unwrap();
    out.into_inner()
}

#[test]
fn an_epub_reads_by_chapter_in_spine_order() {
    let opf = r#"<?xml version="1.0"?><package xmlns="http://www.idpf.org/2007/opf"><metadata xmlns:dc="http://purl.org/dc/elements/1.1/"><dc:title>Il faro</dc:title></metadata>
<manifest><item id="c2" href="testo/due.xhtml" media-type="application/xhtml+xml"/><item id="c1" href="testo/uno%20a.xhtml" media-type="application/xhtml+xml"/></manifest>
<spine><itemref idref="c1"/><itemref idref="c2"/></spine></package>"#;
    let epub = zip_of(&[
        ("mimetype", b"application/epub+zip"),
        ("META-INF/container.xml", br#"<?xml version="1.0"?><container><rootfiles><rootfile full-path="OEBPS/libro.opf" media-type="application/oebps-package+xml"/></rootfiles></container>"#),
        ("OEBPS/libro.opf", opf.as_bytes()),
        ("OEBPS/testo/uno a.xhtml", "<html><body><h1>Capitolo 1</h1><p>La guardiana si chiamava Ottavia.</p></body></html>".as_bytes()),
        ("OEBPS/testo/due.xhtml", b"<html><body><h1>Capitolo 2</h1><p>Il faro fu acceso nel 1904.</p></body></html>"),
    ]);
    assert_eq!(Kind::of("libro.epub"), Some(Kind::Epub));
    let doc = read(Kind::Epub, &epub);
    assert_eq!(doc.pages.len(), 2);
    assert_eq!(doc.pages[0].origin.as_deref(), Some("chapter 1"));
    assert_eq!(doc.pages[0].text, "Title: Il faro\n\nCapitolo 1\nLa guardiana si chiamava Ottavia.");
    assert_eq!(doc.pages[1].text, "Capitolo 2\nIl faro fu acceso nel 1904.");
}

#[test]
fn a_zip_lists_its_files_opens_the_readable_ones_and_never_follows_a_path_out() {
    let zip = zip_of(&[
        ("note/leggimi.txt", "Codice cliente: 7781".as_bytes()),
        ("../../fuori.txt", b"must not be opened"),
        ("agenda.ics", b"BEGIN:VCALENDAR\nBEGIN:VEVENT\nSUMMARY:Collaudo\nDTSTART:20261201T080000Z\nEND:VEVENT\nEND:VCALENDAR\n"),
        ("foto.jpg", &[0xFF, 0xD8, 0xFF, 0x00]),
        ("dentro.zip", b"PK\x05\x06"),
    ]);
    assert_eq!(Kind::of("consegna.ZIP"), Some(Kind::Archive));
    let doc = read(Kind::Archive, &zip);
    let listing = &doc.pages[0];
    assert_eq!(listing.origin.as_deref(), Some("archive contents"));
    assert_eq!(listing.text, "Archive, 5 files, 142 bytes unpacked:\n- note/leggimi.txt (20 bytes) — read below\n- ../../fuori.txt (18 bytes) — not opened: a path outside the archive\n- agenda.ics (96 bytes) — read below\n- foto.jpg (4 bytes)\n- dentro.zip (4 bytes)");
    assert_eq!(doc.pages[1].origin.as_deref(), Some("note/leggimi.txt"));
    assert_eq!(doc.pages[1].text, "Codice cliente: 7781");
    assert_eq!(doc.pages[2].origin.as_deref(), Some("agenda.ics: page 1"));
    assert!(doc.pages[2].text.ends_with("- 2026-12-01 08:00 UTC: Collaudo"), "{}", doc.pages[2].text);
    assert!(!all(&doc).contains("must not be opened"));
    let excerpt = doc.excerpt(1, READ_CHARS).unwrap();
    assert!(excerpt.text.starts_with("--- page 1 of 3: archive contents ---\nArchive, 5 files"), "{}", excerpt.text);
}

/// One ustar member.
fn tar_entry(out: &mut Vec<u8>, name: &str, kind: u8, data: &[u8]) {
    let mut head = [0u8; 512];
    head[..name.len()].copy_from_slice(name.as_bytes());
    head[100..107].copy_from_slice(b"0000644");
    head[124..135].copy_from_slice(format!("{:011o}", data.len()).as_bytes());
    head[156] = kind;
    head[257..263].copy_from_slice(b"ustar\0");
    head[148..156].copy_from_slice(b"        ");
    let sum: u32 = head.iter().map(|b| *b as u32).sum();
    head[148..155].copy_from_slice(format!("{sum:06o}\0").as_bytes());
    out.extend_from_slice(&head);
    out.extend_from_slice(data);
    out.extend(std::iter::repeat_n(0u8, data.len().div_ceil(512) * 512 - data.len()));
}

#[test]
fn a_tar_gz_reads_like_a_zip_and_lists_links_without_opening_them() {
    let mut tar = Vec::new();
    tar_entry(&mut tar, "progetto/README.md", b'0', b"# Sensore\nTensione 3.3 V");
    tar_entry(&mut tar, "progetto/link", b'2', b"");
    tar_entry(&mut tar, "/etc/passwd", b'0', b"root");
    tar.extend(std::iter::repeat_n(0u8, 1024));
    let mut gz = flate2::write::GzEncoder::new(Vec::new(), flate2::Compression::default());
    gz.write_all(&tar).unwrap();
    let bytes = gz.finish().unwrap();
    assert_eq!(Kind::of("backup.tar.gz"), Some(Kind::Archive));
    assert_eq!(Kind::of("dati.gz"), None);
    let doc = read(Kind::Archive, &bytes);
    assert_eq!(doc.pages[0].text, "Archive, 3 files, 28 bytes unpacked:\n- progetto/README.md (24 bytes) — read below\n- progetto/link (0 bytes) — not opened: a link\n- /etc/passwd (4 bytes) — not opened: a path outside the archive");
    assert_eq!(doc.pages[1].text, "# Sensore\nTensione 3.3 V");
    assert_eq!(doc.pages.len(), 2);
}

#[test]
fn an_archive_that_inflates_past_the_limit_is_refused() {
    // 80 MB of zeros, which deflate to a few kilobytes: past the 64 MB budget.
    let big = vec![0u8; 80 * 1024 * 1024];
    let zip = zip_of(&[("dati.txt", &big)]);
    assert!(zip.len() < 1024 * 1024);
    assert_eq!(extract(Kind::Archive, &zip).unwrap_err(), "too_large");
    let mut gz = flate2::write::GzEncoder::new(Vec::new(), flate2::Compression::default());
    let mut tar = Vec::new();
    tar_entry(&mut tar, "dati.txt", b'0', &big);
    gz.write_all(&tar).unwrap();
    assert_eq!(extract(Kind::Archive, &gz.finish().unwrap()).unwrap_err(), "too_large");
}
