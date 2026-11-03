//! Mail, calendars, contacts, the text formats macOS's `textutil` reads, ePub and archives
//! (docs/design/file-readers.md §6). Pure Rust except `textutil`, which ships with macOS and runs
//! with `-noload` (no remote resource is fetched).

use super::{tidy, Kind, Limits, Units};
use base64::Engine as _;
use std::io::Read;

// --- Text helpers ---------------------------------------------------------------------------------

/// `bytes` in `charset` (UTF-8 when unknown), never failing.
fn decode_charset(bytes: &[u8], charset: &str) -> String {
    let label = charset.trim().trim_matches('"');
    match encoding_rs::Encoding::for_label(label.as_bytes()) {
        Some(encoding) if !label.is_empty() => encoding.decode(bytes).0.into_owned(),
        _ => String::from_utf8(bytes.to_vec()).unwrap_or_else(|_| encoding_rs::WINDOWS_1252.decode(bytes).0.into_owned()),
    }
}

fn quoted_printable(text: &[u8], header: bool) -> Vec<u8> {
    let mut out = Vec::with_capacity(text.len());
    let mut i = 0;
    while i < text.len() {
        match text[i] {
            b'=' if text.get(i + 1) == Some(&b'\r') && text.get(i + 2) == Some(&b'\n') => i += 3,
            b'=' if text.get(i + 1) == Some(&b'\n') => i += 2,
            b'=' if i + 2 < text.len() => {
                match u8::from_str_radix(std::str::from_utf8(&text[i + 1..i + 3]).unwrap_or("zz"), 16) {
                    Ok(b) => {
                        out.push(b);
                        i += 3;
                    }
                    Err(_) => {
                        out.push(b'=');
                        i += 1;
                    }
                }
            }
            b'_' if header => {
                out.push(b' ');
                i += 1;
            }
            b => {
                out.push(b);
                i += 1;
            }
        }
    }
    out
}

fn base64_bytes(text: &[u8]) -> Vec<u8> {
    let clean: Vec<u8> = text.iter().copied().filter(|b| !b.is_ascii_whitespace()).collect();
    base64::engine::general_purpose::STANDARD.decode(&clean).or_else(|_| base64::engine::general_purpose::STANDARD_NO_PAD.decode(clean.strip_suffix(b"=").unwrap_or(&clean))).unwrap_or_default()
}

/// RFC 2047 encoded words (`=?utf-8?B?...?=`) in a header; the space between two of them is dropped.
fn header_words(value: &str) -> String {
    let mut out = String::new();
    let mut rest = value;
    let mut after_word = false;
    while let Some(at) = rest.find("=?") {
        let (before, tail) = rest.split_at(at);
        let decoded = (|| {
            let mut parts = tail[2..].splitn(3, '?');
            let (charset, encoding, more) = (parts.next()?, parts.next()?, parts.next()?);
            let end = more.find("?=")?;
            let data = &more[..end].as_bytes();
            let bytes = match encoding.to_ascii_uppercase().as_str() {
                "B" => base64_bytes(data),
                "Q" => quoted_printable(data, true),
                _ => return None,
            };
            Some((decode_charset(&bytes, charset.split('*').next().unwrap_or(charset)), 2 + charset.len() + 1 + encoding.len() + 1 + end + 2))
        })();
        match decoded {
            Some((text, used)) => {
                if !(after_word && before.trim().is_empty()) {
                    out.push_str(before);
                }
                out.push_str(&text);
                rest = &tail[used..];
                after_word = true;
            }
            None => {
                out.push_str(before);
                out.push_str("=?");
                rest = &tail[2..];
                after_word = false;
            }
        }
    }
    out.push_str(rest);
    out.split_whitespace().collect::<Vec<_>>().join(" ")
}

/// Text of HTML: scripts and styles dropped, blocks on lines of their own, entities decoded.
pub(crate) fn html_text(html: &str) -> String {
    let lower = html.to_ascii_lowercase();
    let mut out = String::with_capacity(html.len() / 2);
    let mut i = 0;
    let bytes = html.as_bytes();
    while i < bytes.len() {
        if bytes[i] == b'<' {
            let end = match html[i..].find('>') {
                Some(e) => i + e + 1,
                None => break,
            };
            let tag = lower[i + 1..end - 1].trim_start_matches('/').split(|c: char| c.is_whitespace() || c == '/').next().unwrap_or("").to_string();
            if (tag == "script" || tag == "style") && !lower[i + 1..].starts_with('/') {
                let close = format!("</{tag}");
                i = lower[end..].find(&close).map_or(bytes.len(), |c| end + c);
                continue;
            }
            if matches!(tag.as_str(), "br" | "p" | "div" | "li" | "tr" | "h1" | "h2" | "h3" | "h4" | "h5" | "h6" | "blockquote" | "pre" | "table" | "ul" | "ol" | "section" | "article" | "title") {
                out.push('\n');
            } else if matches!(tag.as_str(), "td" | "th") {
                out.push('\t');
            }
            i = end;
        } else {
            let next = html[i..].find('<').map_or(bytes.len(), |n| i + n);
            out.push_str(&entities(&html[i..next]));
            i = next;
        }
    }
    let lines: Vec<String> = out.lines().map(|l| l.split_whitespace().collect::<Vec<_>>().join(" ")).filter(|l| !l.is_empty()).collect();
    lines.join("\n")
}

fn entities(text: &str) -> String {
    if !text.contains('&') {
        return text.to_string();
    }
    let mut out = String::new();
    let mut rest = text;
    while let Some(at) = rest.find('&') {
        out.push_str(&rest[..at]);
        let tail = &rest[at..];
        let end = tail.find(';').filter(|e| *e <= 10);
        let decoded = end.and_then(|e| {
            let name = &tail[1..e];
            let c = match name {
                "amp" => '&',
                "lt" => '<',
                "gt" => '>',
                "quot" => '"',
                "apos" => '\'',
                "nbsp" => ' ',
                n if n.starts_with("#x") || n.starts_with("#X") => char::from_u32(u32::from_str_radix(&n[2..], 16).ok()?)?,
                n if n.starts_with('#') => char::from_u32(n[1..].parse().ok()?)?,
                "egrave" => 'è',
                "eacute" => 'é',
                "agrave" => 'à',
                "ograve" => 'ò',
                "ugrave" => 'ù',
                "igrave" => 'ì',
                "euro" => '€',
                _ => return None,
            };
            Some((c, e + 1))
        });
        match decoded {
            Some((c, used)) => {
                out.push(c);
                rest = &tail[used..];
            }
            None => {
                out.push('&');
                rest = &tail[1..];
            }
        }
    }
    out.push_str(rest);
    out
}

// --- Mail -----------------------------------------------------------------------------------------

struct Headers(Vec<(String, String)>);

impl Headers {
    fn get(&self, name: &str) -> Option<&str> {
        self.0.iter().find(|(k, _)| k.eq_ignore_ascii_case(name)).map(|(_, v)| v.as_str())
    }

    /// A parameter of a structured header (`charset`, `boundary`, `name`, `filename`).
    fn param(&self, header: &str, key: &str) -> Option<String> {
        let value = self.get(header)?;
        for part in value.split(';').skip(1) {
            let (k, v) = part.split_once('=')?;
            let k = k.trim().to_ascii_lowercase();
            if k == key {
                return Some(v.trim().trim_matches('"').to_string());
            }
            // RFC 2231: filename*=UTF-8''nome%20file.pdf
            if k == format!("{key}*") {
                let v = v.trim().trim_matches('"');
                let encoded = v.splitn(3, '\'').nth(2).unwrap_or(v);
                return Some(percent(encoded));
            }
        }
        None
    }

    fn content_type(&self) -> String {
        self.get("content-type").and_then(|v| v.split(';').next()).unwrap_or("text/plain").trim().to_ascii_lowercase()
    }
}

fn percent(text: &str) -> String {
    let b = text.as_bytes();
    let mut out = Vec::new();
    let mut i = 0;
    while i < b.len() {
        if b[i] == b'%' && i + 2 < b.len() {
            if let Ok(v) = u8::from_str_radix(std::str::from_utf8(&b[i + 1..i + 3]).unwrap_or("zz"), 16) {
                out.push(v);
                i += 3;
                continue;
            }
        }
        out.push(b[i]);
        i += 1;
    }
    String::from_utf8_lossy(&out).into_owned()
}

/// Headers (unfolded, encoded words decoded) and the body after the first blank line.
fn split_message(raw: &[u8]) -> (Headers, &[u8]) {
    let (head, body) = match find(raw, b"\r\n\r\n").map(|i| (i, i + 4)).or_else(|| find(raw, b"\n\n").map(|i| (i, i + 2))) {
        Some((h, b)) => (&raw[..h], &raw[b..]),
        None => (raw, &raw[raw.len()..]),
    };
    let text = String::from_utf8_lossy(head);
    let mut headers: Vec<(String, String)> = Vec::new();
    for line in text.lines() {
        if line.starts_with([' ', '\t']) {
            if let Some(last) = headers.last_mut() {
                last.1.push(' ');
                last.1.push_str(line.trim());
            }
        } else if let Some((k, v)) = line.split_once(':') {
            headers.push((k.trim().to_string(), v.trim().to_string()));
        }
    }
    (Headers(headers), body)
}

fn find(hay: &[u8], needle: &[u8]) -> Option<usize> {
    hay.windows(needle.len()).position(|w| w == needle)
}

#[derive(Default)]
struct Parts {
    plain: Vec<String>,
    html: Vec<String>,
    attachments: Vec<String>,
}

fn transfer_decoded(headers: &Headers, body: &[u8]) -> Vec<u8> {
    match headers.get("content-transfer-encoding").map(|v| v.trim().to_ascii_lowercase()).as_deref() {
        Some("base64") => base64_bytes(body),
        Some("quoted-printable") => quoted_printable(body, false),
        _ => body.to_vec(),
    }
}

fn size_text(bytes: usize) -> String {
    if bytes >= 1024 * 1024 {
        format!("{:.1} MB", bytes as f64 / 1_048_576.0)
    } else if bytes >= 1024 {
        format!("{} KB", bytes / 1024)
    } else {
        format!("{bytes} bytes")
    }
}

fn walk(headers: &Headers, body: &[u8], parts: &mut Parts, depth: usize) {
    let kind = headers.content_type();
    if kind.starts_with("multipart/") && depth < 8 {
        let Some(boundary) = headers.param("content-type", "boundary") else { return };
        let delimiter = format!("--{boundary}");
        let text = body;
        let mut pieces: Vec<&[u8]> = Vec::new();
        let mut rest = text;
        while let Some(at) = find(rest, delimiter.as_bytes()) {
            pieces.push(&rest[..at]);
            rest = &rest[at + delimiter.len()..];
            if rest.starts_with(b"--") {
                break;
            }
        }
        for piece in pieces.into_iter().skip(1) {
            let piece = piece.strip_prefix(b"\r\n").or_else(|| piece.strip_prefix(b"\n")).unwrap_or(piece);
            let (h, b) = split_message(piece);
            walk(&h, b, parts, depth + 1);
        }
        return;
    }
    let name = headers.param("content-disposition", "filename").or_else(|| headers.param("content-type", "name")).map(|n| header_words(&n));
    let attached = headers.get("content-disposition").is_some_and(|d| d.trim().to_ascii_lowercase().starts_with("attachment"));
    let data = transfer_decoded(headers, body);
    if attached || name.is_some() || !(kind.starts_with("text/plain") || kind.starts_with("text/html")) {
        let name = name.unwrap_or_else(|| "(no name)".into());
        parts.attachments.push(format!("{name} ({kind}, {})", size_text(data.len())));
        return;
    }
    let text = decode_charset(&data, &headers.param("content-type", "charset").unwrap_or_default());
    if kind.starts_with("text/html") {
        parts.html.push(html_text(&text));
    } else {
        parts.plain.push(text.replace("\r\n", "\n"));
    }
}

/// One message as text: its headers, attachments listed, then the body (plain text, else HTML).
fn message_text(raw: &[u8]) -> String {
    let (headers, body) = split_message(raw);
    let mut parts = Parts::default();
    walk(&headers, body, &mut parts, 0);
    let mut out = Vec::new();
    for key in ["From", "To", "Cc", "Date", "Subject"] {
        if let Some(v) = headers.get(key) {
            out.push(format!("{key}: {}", header_words(v)));
        }
    }
    if !parts.attachments.is_empty() {
        out.push(format!("Attachments: {}", parts.attachments.join("; ")));
    }
    let body = if parts.plain.iter().any(|p| !p.trim().is_empty()) { parts.plain.join("\n") } else { parts.html.join("\n") };
    out.push(String::new());
    out.push(body);
    tidy(&out.join("\n"))
}

pub(crate) fn mail(bytes: &[u8], limits: &Limits) -> Result<Units, String> {
    // An mbox: messages each opened by a "From " line at the start of a line.
    if bytes.starts_with(b"From ") {
        let text = bytes;
        let mut starts = vec![0];
        let mut at = 0;
        while let Some(n) = find(&text[at..], b"\nFrom ") {
            starts.push(at + n + 1);
            at += n + 1;
        }
        let mut units = Vec::new();
        for (i, start) in starts.iter().enumerate().take(limits.max_pages) {
            let end = starts.get(i + 1).copied().unwrap_or(text.len());
            let chunk = &text[*start..end];
            let after = chunk.iter().position(|b| *b == b'\n').map_or(chunk.len(), |p| p + 1);
            // ">From " in a body is an escaped "From ".
            let message = String::from_utf8_lossy(&chunk[after..]).replace("\n>From ", "\nFrom ");
            units.push((Some(format!("message {}", i + 1)), message_text(message.as_bytes())));
        }
        return Ok(units);
    }
    let (headers, _) = split_message(bytes);
    if headers.0.is_empty() {
        return Err("unreadable".into());
    }
    Ok(vec![(None, message_text(bytes))])
}

// --- Calendars and contacts -------------------------------------------------------------------------

/// Content lines, unfolded: (name, parameters, value).
fn content_lines(text: &str) -> Vec<(String, Vec<(String, String)>, String)> {
    let mut joined: Vec<String> = Vec::new();
    for line in text.replace("\r\n", "\n").split('\n') {
        if line.starts_with([' ', '\t']) {
            if let Some(last) = joined.last_mut() {
                last.push_str(&line[1..]);
            }
        } else if !line.is_empty() {
            joined.push(line.to_string());
        }
    }
    joined
        .into_iter()
        .filter_map(|line| {
            let (head, value) = line.split_once(':')?;
            let mut parts = head.split(';');
            let name = parts.next()?.to_ascii_uppercase();
            let name = name.rsplit('.').next().unwrap_or(&name).to_string();
            let params = parts.filter_map(|p| p.split_once('=').map(|(k, v)| (k.to_ascii_uppercase(), v.trim_matches('"').to_string()))).collect();
            Some((name, params, value.to_string()))
        })
        .collect()
}

fn unescape(value: &str) -> String {
    value.replace("\\n", "\n").replace("\\N", "\n").replace("\\,", ",").replace("\\;", ";").replace("\\\\", "\\")
}

/// "2027-11-15 09:30", "2027-11-15" or the value as written; UTC and a time zone said.
fn when(value: &str, params: &[(String, String)]) -> (String, String) {
    let v = value.trim();
    let d = |s: &str| format!("{}-{}-{}", &s[0..4], &s[4..6], &s[6..8]);
    let key = v.trim_end_matches('Z').replace('T', "");
    let shown = if v.len() >= 15 && v.as_bytes()[8] == b'T' && v[..8].bytes().all(|b| b.is_ascii_digit()) {
        let zone = if v.ends_with('Z') { " UTC".to_string() } else { params.iter().find(|(k, _)| k == "TZID").map(|(_, z)| format!(" ({z})")).unwrap_or_default() };
        format!("{} {}:{}{zone}", d(v), &v[9..11], &v[11..13])
    } else if v.len() == 8 && v.bytes().all(|b| b.is_ascii_digit()) {
        d(v)
    } else {
        v.to_string()
    };
    (key, shown)
}

pub(crate) fn calendar(bytes: &[u8]) -> Result<Units, String> {
    let text = decode_charset(bytes, "utf-8");
    let lines = content_lines(&text);
    if !lines.iter().any(|(n, _, v)| n == "BEGIN" && v.eq_ignore_ascii_case("VCALENDAR")) {
        return Err("unreadable".into());
    }
    let mut events: Vec<(String, String)> = Vec::new();
    let mut current: Option<Vec<(String, Vec<(String, String)>, String)>> = None;
    for (name, params, value) in lines {
        match (name.as_str(), value.to_ascii_uppercase().as_str()) {
            ("BEGIN", "VEVENT") | ("BEGIN", "VTODO") => current = Some(Vec::new()),
            ("END", "VEVENT") | ("END", "VTODO") => {
                let Some(fields) = current.take() else { continue };
                let get = |k: &str| fields.iter().find(|(n, _, _)| n == k);
                let (key, start) = get("DTSTART").or_else(|| get("DUE")).map(|(_, p, v)| when(v, p)).unwrap_or_default();
                let mut line = start;
                if let Some((_, p, v)) = get("DTEND") {
                    line.push_str(&format!(" – {}", when(v, p).1));
                }
                line.push_str(&format!(": {}", get("SUMMARY").map(|f| unescape(&f.2)).unwrap_or_else(|| "(no title)".into())));
                for (field, label) in [("LOCATION", "place"), ("RRULE", "repeats"), ("ORGANIZER", "organizer"), ("STATUS", "status"), ("DESCRIPTION", "notes")] {
                    if let Some((_, _, v)) = get(field) {
                        let v = unescape(v).trim_start_matches("mailto:").trim_start_matches("MAILTO:").replace('\n', " ");
                        if !v.trim().is_empty() {
                            line.push_str(&format!(" | {label}: {}", v.trim()));
                        }
                    }
                }
                events.push((key, line));
            }
            _ => {
                if let Some(fields) = current.as_mut() {
                    fields.push((name, params, value));
                }
            }
        }
    }
    events.sort();
    let mut out = vec![format!("Calendar, {} event{}, in time order:", events.len(), if events.len() == 1 { "" } else { "s" })];
    out.extend(events.into_iter().map(|(_, l)| format!("- {l}")));
    Ok(vec![(None, out.join("\n"))])
}

pub(crate) fn contacts(bytes: &[u8]) -> Result<Units, String> {
    let text = decode_charset(bytes, "utf-8");
    let lines = content_lines(&text);
    let mut people = Vec::new();
    let mut card: Option<Vec<(String, Vec<(String, String)>, String)>> = None;
    for (name, params, value) in lines {
        match (name.as_str(), value.to_ascii_uppercase().as_str()) {
            ("BEGIN", "VCARD") => card = Some(Vec::new()),
            ("END", "VCARD") => {
                let Some(fields) = card.take() else { continue };
                let value = |f: &(String, Vec<(String, String)>, String)| {
                    let qp = f.1.iter().any(|(k, v)| k == "ENCODING" && v.eq_ignore_ascii_case("QUOTED-PRINTABLE"));
                    let charset = f.1.iter().find(|(k, _)| k == "CHARSET").map(|(_, v)| v.clone()).unwrap_or_default();
                    let raw = if qp { decode_charset(&quoted_printable(f.2.as_bytes(), false), &charset) } else { f.2.clone() };
                    unescape(&raw)
                };
                let first = |k: &str| fields.iter().find(|f| f.0 == k).map(value);
                let name = first("FN").or_else(|| first("N").map(|n| n.split(';').filter(|p| !p.is_empty()).rev().collect::<Vec<_>>().join(" "))).unwrap_or_else(|| "(no name)".into());
                let mut line = name;
                if let Some(org) = first("ORG") {
                    line.push_str(&format!(" — {}", org.trim_end_matches(';').replace(';', ", ")));
                }
                for (field, label) in [("TITLE", "role"), ("TEL", "tel"), ("EMAIL", "email"), ("ADR", "address"), ("BDAY", "birthday"), ("NOTE", "notes")] {
                    for f in fields.iter().filter(|f| f.0 == field) {
                        let mut v = value(f);
                        if field == "ADR" {
                            v = v.split(';').map(str::trim).filter(|p| !p.is_empty()).collect::<Vec<_>>().join(", ");
                        }
                        let kind = f.1.iter().find(|(k, _)| k == "TYPE").map(|(_, t)| format!(" ({})", t.to_lowercase())).unwrap_or_default();
                        if !v.trim().is_empty() {
                            line.push_str(&format!("; {label} {}{kind}", v.trim().replace('\n', " ")));
                        }
                    }
                }
                people.push(line);
            }
            _ => {
                if let Some(fields) = card.as_mut() {
                    fields.push((name, params, value));
                }
            }
        }
    }
    if people.is_empty() {
        return Err("unreadable".into());
    }
    let mut out = vec![format!("Contacts, {}:", people.len())];
    out.extend(people.into_iter().map(|p| format!("- {p}")));
    Ok(vec![(None, out.join("\n"))])
}

// --- textutil and ePub ----------------------------------------------------------------------------

/// The format `textutil` should be told, from the first bytes (the name is not trusted).
fn legacy_format(bytes: &[u8]) -> Option<&'static str> {
    if bytes.starts_with(b"{\\rtf") {
        Some("rtf")
    } else if bytes.starts_with(&[0xD0, 0xCF, 0x11, 0xE0, 0xA1, 0xB1, 0x1A, 0xE1]) {
        Some("doc")
    } else if bytes.starts_with(b"bplist00") {
        Some("webarchive")
    } else if bytes.starts_with(b"PK\x03\x04") && find(&bytes[..bytes.len().min(200)], b"application/vnd.oasis.opendocument.text").is_some() {
        Some("odt")
    } else {
        None
    }
}

pub(crate) fn legacy(bytes: &[u8], limits: &Limits) -> Result<Units, String> {
    let format = legacy_format(bytes).ok_or_else(|| "unreadable".to_string())?;
    if format == "odt" {
        super::archive(bytes, limits)?;
    }
    use std::sync::atomic::{AtomicU64, Ordering};
    static SEQ: AtomicU64 = AtomicU64::new(0);
    let dir = std::env::temp_dir().join(format!("earendel-textutil-{}-{}", std::process::id(), SEQ.fetch_add(1, Ordering::SeqCst)));
    std::fs::create_dir_all(&dir).map_err(|_| "unreadable".to_string())?;
    let input = dir.join(format!("document.{format}"));
    let result = (|| {
        std::fs::write(&input, bytes).map_err(|_| "unreadable".to_string())?;
        let mut child = std::process::Command::new("/usr/bin/textutil")
            .args(["-noload", "-nostore", "-convert", "txt", "-encoding", "UTF-8", "-stdout", "--"])
            .arg(&input)
            .stdin(std::process::Stdio::null())
            .stdout(std::process::Stdio::piped())
            .stderr(std::process::Stdio::null())
            .spawn()
            .map_err(|_| "unreadable".to_string())?;
        let mut out = Vec::new();
        child.stdout.take().expect("piped").take(limits.max_unpacked).read_to_end(&mut out).map_err(|_| "unreadable".to_string())?;
        let status = child.wait().map_err(|_| "unreadable".to_string())?;
        if !status.success() {
            return Err("unreadable".to_string());
        }
        Ok(String::from_utf8_lossy(&out).replace('\u{2028}', "\n").replace('\u{000c}', "\n"))
    })();
    let _ = std::fs::remove_dir_all(&dir);
    Ok(vec![(None, tidy(&result?))])
}

fn attribute(e: &quick_xml::events::BytesStart, key: &[u8]) -> Option<String> {
    e.attributes().flatten().find(|a| a.key.local_name().as_ref() == key).map(|a| String::from_utf8_lossy(&a.value).into_owned())
}

/// The book's chapters in reading order (its spine), each as text.
pub(crate) fn epub(bytes: &[u8], limits: &Limits) -> Result<Units, String> {
    use quick_xml::events::Event;
    let mut zip = super::archive(bytes, limits)?;
    let mut left = limits.max_unpacked;
    let container = super::entry(&mut zip, "META-INF/container.xml", &mut left)?;
    let mut reader = quick_xml::Reader::from_reader(container.as_slice());
    let mut opf_path = None;
    let mut buf = Vec::new();
    loop {
        match reader.read_event_into(&mut buf).map_err(|_| "unreadable".to_string())? {
            Event::Start(e) | Event::Empty(e) if e.local_name().as_ref() == b"rootfile" => opf_path = attribute(&e, b"full-path"),
            Event::Eof => break,
            _ => {}
        }
        if opf_path.is_some() {
            break;
        }
        buf.clear();
    }
    let opf_path = opf_path.ok_or_else(|| "unreadable".to_string())?;
    let base = opf_path.rsplit_once('/').map(|(d, _)| format!("{d}/")).unwrap_or_default();
    let opf = super::entry(&mut zip, &opf_path, &mut left)?;
    let mut reader = quick_xml::Reader::from_reader(opf.as_slice());
    let (mut manifest, mut spine, mut title) = (Vec::new(), Vec::new(), None);
    let mut in_title = false;
    loop {
        buf.clear();
        match reader.read_event_into(&mut buf).map_err(|_| "unreadable".to_string())? {
            Event::Start(e) | Event::Empty(e) => match e.local_name().as_ref() {
                b"item" => manifest.push((attribute(&e, b"id").unwrap_or_default(), attribute(&e, b"href").unwrap_or_default())),
                b"itemref" => spine.push(attribute(&e, b"idref").unwrap_or_default()),
                b"title" => in_title = title.is_none(),
                _ => {}
            },
            Event::Text(t) if in_title => {
                title = Some(String::from_utf8_lossy(&t).into_owned());
                in_title = false;
            }
            Event::Eof => break,
            _ => {}
        }
    }
    let mut units = Vec::new();
    for (number, id) in spine.iter().enumerate().take(limits.max_pages) {
        let Some((_, href)) = manifest.iter().find(|(i, _)| i == id) else { continue };
        let path = format!("{base}{}", percent(href.split('#').next().unwrap_or(href)));
        let Ok(xhtml) = super::entry(&mut zip, &path, &mut left) else { continue };
        let text = html_text(&String::from_utf8_lossy(&xhtml));
        if !text.trim().is_empty() {
            units.push((Some(format!("chapter {}", number + 1)), text));
        }
    }
    if let (Some(title), Some(first)) = (title, units.first_mut()) {
        first.1 = format!("Title: {}\n\n{}", entities(title.trim()), first.1);
    }
    if units.is_empty() {
        return Err("unreadable".into());
    }
    Ok(units)
}

// --- Archives -------------------------------------------------------------------------------------

/// Members opened at most, besides the listing.
const MAX_MEMBERS_OPENED: usize = 40;

struct Member {
    path: String,
    size: u64,
    /// Why the member is listed but never opened (a link, a path outside the archive).
    refused: Option<&'static str>,
    data: Option<Vec<u8>>,
}

/// A path that would leave the folder it is unpacked into, or is not a plain path.
fn unsafe_path(path: &str) -> bool {
    path.starts_with('/') || path.starts_with('\\') || path.contains('\0') || path.split(['/', '\\']).any(|p| p == "..") || path.get(1..2) == Some(":")
}

fn zip_members(bytes: &[u8], limits: &Limits) -> Result<Vec<Member>, String> {
    let mut zip = zip::ZipArchive::new(std::io::Cursor::new(bytes)).map_err(|_| "unreadable".to_string())?;
    if zip.len() > limits.max_entries {
        return Err("too_large".into());
    }
    let mut left = limits.max_unpacked;
    let mut out = Vec::new();
    for index in 0..zip.len() {
        let Ok(mut file) = zip.by_index(index) else { continue };
        if file.is_dir() {
            continue;
        }
        let path = file.name().to_string();
        let link = file.unix_mode().is_some_and(|m| m & 0o170000 == 0o120000);
        let refused = if link { Some("a link") } else if unsafe_path(&path) { Some("a path outside the archive") } else { None };
        let size = file.size();
        let mut data = None;
        if refused.is_none() && wanted(&path) && out.iter().filter(|m: &&Member| m.data.is_some()).count() < MAX_MEMBERS_OPENED {
            let mut buffer = Vec::new();
            // The declared size is not a limit: inflate under the budget left.
            (&mut file).take(left + 1).read_to_end(&mut buffer).map_err(|_| "unreadable".to_string())?;
            if buffer.len() as u64 > left {
                return Err("too_large".into());
            }
            left -= buffer.len() as u64;
            data = Some(buffer);
        }
        out.push(Member { path, size, refused, data });
    }
    Ok(out)
}

fn octal(field: &[u8]) -> u64 {
    let text = String::from_utf8_lossy(field);
    u64::from_str_radix(text.trim_matches(|c: char| c == '\0' || c.is_whitespace()), 8).unwrap_or(0)
}

fn tar_members(bytes: &[u8], limits: &Limits) -> Result<Vec<Member>, String> {
    let mut raw = Vec::new();
    if bytes.starts_with(&[0x1F, 0x8B]) {
        flate2::read::GzDecoder::new(bytes).take(limits.max_unpacked + 1).read_to_end(&mut raw).map_err(|_| "unreadable".to_string())?;
        if raw.len() as u64 > limits.max_unpacked {
            return Err("too_large".into());
        }
    } else {
        raw = bytes.to_vec();
    }
    if raw.len() < 512 || &raw[257..262] != b"ustar" && octal(&raw[148..156]) == 0 {
        return Err("unreadable".into());
    }
    let mut out = Vec::new();
    let (mut at, mut long_name) = (0usize, None::<String>);
    while at + 512 <= raw.len() {
        let head = &raw[at..at + 512];
        if head.iter().all(|b| *b == 0) {
            break;
        }
        if out.len() >= limits.max_entries {
            return Err("too_large".into());
        }
        let size = octal(&head[124..136]);
        let kind = head[156];
        let start = at + 512;
        let end = start.saturating_add(size as usize).min(raw.len());
        at = start + (size as usize).div_ceil(512) * 512;
        let field = |r: std::ops::Range<usize>| String::from_utf8_lossy(&head[r]).trim_end_matches('\0').to_string();
        match kind {
            b'L' => {
                long_name = Some(String::from_utf8_lossy(&raw[start..end]).trim_end_matches('\0').to_string());
                continue;
            }
            b'x' => {
                let records = String::from_utf8_lossy(&raw[start..end]).into_owned();
                long_name = records.lines().find_map(|l| l.split_once(" path=").map(|(_, p)| p.to_string())).or(long_name);
                continue;
            }
            b'g' | b'5' => continue,
            _ => {}
        }
        let prefix = field(345..500);
        let name = long_name.take().unwrap_or_else(|| if prefix.is_empty() || &head[257..262] != b"ustar" { field(0..100) } else { format!("{prefix}/{}", field(0..100)) });
        let link = matches!(kind, b'1' | b'2');
        let refused = if link { Some("a link") } else if unsafe_path(&name) { Some("a path outside the archive") } else if !matches!(kind, b'0' | 0) { Some("not a regular file") } else { None };
        let data = (refused.is_none() && wanted(&name) && out.iter().filter(|m: &&Member| m.data.is_some()).count() < MAX_MEMBERS_OPENED).then(|| raw[start..end].to_vec());
        out.push(Member { path: name, size, refused, data });
    }
    Ok(out)
}

/// Members worth opening: documents this crate reads (not archives in archives) and text files.
fn wanted(path: &str) -> bool {
    match Kind::of(path) {
        Some(Kind::Archive) | Some(Kind::Recording) => false,
        Some(_) => true,
        None => {
            let lower = path.to_ascii_lowercase();
            let name = lower.rsplit('/').next().unwrap_or(&lower);
            !name.starts_with("._") && !lower.starts_with("__macosx/")
                && [".txt", ".md", ".csv", ".tsv", ".json", ".jsonl", ".xml", ".yaml", ".yml", ".toml", ".log", ".ini", ".html", ".htm", ".py", ".rs", ".js", ".ts", ".c", ".h", ".cpp", ".swift", ".sh", ".sql", ".tex"]
                    .iter()
                    .any(|s| name.ends_with(s))
        }
    }
}

pub(crate) fn archive(bytes: &[u8], limits: &Limits) -> Result<Units, String> {
    let members = if bytes.starts_with(b"PK\x03\x04") || bytes.starts_with(b"PK\x05\x06") { zip_members(bytes, limits)? } else { tar_members(bytes, limits)? };
    let total: u64 = members.iter().map(|m| m.size).sum();
    let mut listing = vec![format!("Archive, {} file{}, {} unpacked:", members.len(), if members.len() == 1 { "" } else { "s" }, size_text(total as usize))];
    for m in &members {
        let note = match (m.refused, &m.data) {
            (Some(why), _) => format!(" — not opened: {why}"),
            (None, Some(_)) => " — read below".to_string(),
            (None, None) => String::new(),
        };
        listing.push(format!("- {} ({}){note}", m.path, size_text(m.size as usize)));
    }
    let mut units: Units = vec![(Some("archive contents".into()), listing.join("\n"))];
    let inner = Limits { max_pages: limits.max_pages, ..*limits };
    for m in members {
        let Some(data) = m.data else { continue };
        let read = match Kind::of(&m.path) {
            Some(kind) => super::units(kind, &data, &inner).map(|u| u.into_iter().enumerate().map(|(i, (o, t))| (Some(format!("{}: {}", m.path, o.unwrap_or_else(|| format!("page {}", i + 1)))), t)).collect::<Units>()),
            None => match String::from_utf8(data) {
                Ok(text) if !text.contains('\0') => Ok(vec![(Some(m.path.clone()), tidy(&text))]),
                _ => Err("binary".into()),
            },
        };
        match read {
            Ok(more) => units.extend(more),
            Err(reason) => units.push((Some(m.path.clone()), format!("(could not be read: {reason})"))),
        }
        if units.len() >= limits.max_pages {
            break;
        }
    }
    Ok(units)
}
