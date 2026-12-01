use super::*;

#[test]
fn a_comment_in_another_script_is_found() {
    let sources = vec![("main.py".to_string(), "# Se il nuovo nome è uguale al vecchio,跳过\n".to_string()),
                       ("ok.py".to_string(), "# città, perché, € — ü\n".to_string())];
    assert_eq!(foreign_script_files(&sources, "rinomina le foto"), vec!["main.py".to_string()]);
    assert!(foreign_script_files(&sources, "traduci 你好 in italiano").is_empty());
}

#[test]
fn words_read_as_ascii_letters_only_are_found() {
    // Live final26: re.findall(r"[a-z]+", text.lower()) counted «città» as «citt» and dropped
    // «è»; the model's review and its own tests used ASCII words only.
    let f = |path: &str, text: &str| vec![(path.to_string(), text.to_string())];
    for (path, text) in [
        ("main.py", "parole = re.findall(r\"[a-z]+\", testo.lower())"),
        ("main.py", "re.findall(r'[A-Za-z]+', t)"),
        ("main.py", "re.split(r\"[^a-zA-Z]+\", t)"),
        ("words.js", "const w = text.match(/[a-z']+/g);"),
        ("lib/count.py", "WORD = re.compile(r\"\\b[a-zA-Z-]+\\b\")"),
    ] {
        assert_eq!(ascii_word_files(&f(path, text)), vec![path.to_string()], "{text}");
    }
    for (path, text) in [
        ("main.py", "re.findall(r\"[^\\W\\d_]+\", testo.lower())"),
        ("main.py", "re.findall(r\"[a-zà-ÿ]+\", t)"),
        ("main.py", "re.fullmatch(r\"[a-f0-9]+\", digest)"),
        ("main.py", "re.fullmatch(r\"[a-z0-9_]+\", name)"),
        ("words.js", "text.match(/\\p{L}+/gu)"),
        ("README.md", "usa [a-z]+ per le parole"),
    ] {
        assert!(ascii_word_files(&f(path, text)).is_empty(), "{text}");
    }
}

#[test]
fn digits_or_the_underscore_do_not_make_a_class_read_accents() {
    // Live final27d: re.findall(r"[a-zA-Z0-9]+", text.lower()) turned «perché perché» into
    // «perch 2» and lost «È è»; the 0-9 left in the class hid it from the check.
    let f = |path: &str, text: &str| vec![(path.to_string(), text.to_string())];
    for (path, text) in [
        ("main.py", "    words = re.findall(r\"[a-zA-Z0-9]+\", text.lower())"),
        ("main.py", "re.findall(r\"[a-z0-9_']+\", t)"),
        ("main.py", "re.split(r\"[^a-z\\d]+\", t)"),
        ("words.js", "const w = text.toLowerCase().match(/[a-z0-9]+/g);"),
        ("main.py", "re.findall(r\"\\w+\", t, re.ASCII)"),
        ("main.py", "WORD = re.compile(r\"\\w+\", flags=re.A)"),
        ("main.py", "pulito = ''.join(c for c in t if c in string.ascii_letters or c.isspace())"),
    ] {
        assert_eq!(ascii_word_files(&f(path, text)), vec![path.to_string()], "{text}");
    }
    for (path, text) in [
        ("main.py", "if not re.fullmatch(r\"[a-zA-Z0-9_]+\", name): raise ValueError(name)"),
        ("check.js", "if (!/^[a-z0-9-]+$/.test(slug)) throw new Error(slug);"),
        ("main.py", "re.findall(r\"\\w+\", t)"),
        ("main.py", "re.compile(r\"\\d+\", re.ASCII)"),
        ("main.py", "token = ''.join(random.choice(string.ascii_letters + string.digits) for _ in range(8))"),
    ] {
        assert!(ascii_word_files(&f(path, text)).is_empty(), "{text}");
    }
}

#[test]
fn a_bracket_left_open_on_its_line_does_not_hide_the_pattern_below() {
    // A list written over several lines («STOP = [» then its items) opens a bracket the line
    // does not close: the scan must go on to the next line, not stop for the whole file.
    let text = "STOP = [\n    \"il\",\n    \"la\",\n]\nprint('[')\nparole = re.findall(r\"[a-z]+\", testo.lower())\n";
    assert_eq!(ascii_word_files(&[("main.py".to_string(), text.to_string())]), vec!["main.py".to_string()]);
}

#[test]
fn an_unused_data_helper_is_used_or_not_delivered() {
    let helper = ("leggi_dati.py".to_string(), "def parse_number(t): ...".to_string());
    let uses = ("main.py".to_string(), "from leggi_dati import parse_number".to_string());
    let by_hand = ("main.py".to_string(), "voto = float(riga)".to_string());
    let plain = ("main.py".to_string(), "print(len(open(p).read().split()))".to_string());
    assert_eq!(helper_verdict("leggi_dati.py", &[helper.clone(), uses], 0), HelperVerdict::Keep);
    assert_eq!(helper_verdict("leggi_dati.py", &[helper.clone(), by_hand.clone()], 0), HelperVerdict::Block);
    assert_eq!(helper_verdict("leggi_dati.py", &[helper.clone(), by_hand], 1), HelperVerdict::Remove, "refused once only");
    assert_eq!(helper_verdict("leggi_dati.py", &[helper, plain], 0), HelperVerdict::Remove);
    let js = ("main.js".to_string(), "const v = parseFloat(x)".to_string());
    assert_eq!(helper_verdict("leggi_dati.js", &[js], 0), HelperVerdict::Block);
}

#[test]
fn literal_html_boundary_rejects_truncation_and_unrequested_open_documents() {
    let source = "<!doctype html><title>Scores</title><p>Home 2<p>Away 1";
    let request = format!("Save this source: {source}");
    for (content, stop, asked) in [
        (source, "length", request.as_str()),
        ("<!doctype html><title>Scores</title>", "stop", request.as_str()),
        (source, "stop", "Create a score page."),
    ] {
        let reply = json!({"content":content,"done_reason":stop});
        assert!(super::completed_html(&reply, asked).is_none());
    }
}
