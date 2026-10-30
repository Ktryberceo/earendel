//! Control characters the host computes itself, for the acceptance contract (live test 2026-10-30,
//! b2: the contract model called RSSMRA80M01H501Z a valid codice fiscale; its control letter is L).
//! A model cannot compute a check digit reliably, so the contract never keeps one it invented: a
//! check that says a code is valid gets the code with the right control character, a check that
//! says it is refused keeps a wrong one.
//!
//! Formats: the Italian codice fiscale (16 characters, not the omocodia variants), the IBAN (compact,
//! mod 97) and the ISBN-13 (978/979, hyphens allowed).

use crate::jobs_py::{self as py, get, s};
use serde_json::Value;

/// Values of the odd positions (1st, 3rd, …) of a codice fiscale, for 0-9 and A-Z.
const CF_ODD: [u32; 36] = [
    1, 0, 5, 7, 9, 13, 15, 17, 19, 21, // 0-9
    1, 0, 5, 7, 9, 13, 15, 17, 19, 21, 2, 4, 18, 20, 11, 3, 6, 8, 12, 14, 16, 10, 22, 25, 24, 23, // A-Z
];

fn cf_index(c: char) -> Option<usize> {
    match c {
        '0'..='9' => Some(c as usize - '0' as usize),
        'A'..='Z' => Some(10 + c as usize - 'A' as usize),
        _ => None,
    }
}

/// The control letter of the first 15 characters of a codice fiscale (upper case).
pub fn codice_fiscale_char(first15: &str) -> Option<char> {
    let chars: Vec<char> = first15.chars().collect();
    if chars.len() != 15 {
        return None;
    }
    let mut total = 0;
    for (i, c) in chars.iter().enumerate() {
        let index = cf_index(*c)?;
        // Even positions (2nd, 4th, …): digits are worth themselves, letters A=0 … Z=25.
        total += if i % 2 == 0 { CF_ODD[index] } else if index < 10 { index as u32 } else { index as u32 - 10 };
    }
    char::from_u32('A' as u32 + total % 26)
}

fn is_codice_fiscale(code: &str) -> bool {
    pycompat::pyre!(r"[A-Z]{6}[0-9]{2}[A-Z][0-9]{2}[A-Z][0-9]{3}[A-Z]").is_fullmatch(code)
}

fn iban_check(code: &str) -> Option<String> {
    // Check digits: 98 - (BBAN + country + "00" as digits) mod 97.
    let moved = format!("{}{}00", &code[4..], &code[..2]);
    let mut rest: u32 = 0;
    for c in moved.chars() {
        let value = cf_index(c)? as u32;
        rest = if value >= 10 { (rest * 100 + value) % 97 } else { (rest * 10 + value) % 97 };
    }
    Some(format!("{:02}", 98 - rest))
}

fn is_iban(code: &str) -> bool {
    pycompat::pyre!(r"[A-Z]{2}[0-9]{2}[A-Z0-9]{11,30}").is_fullmatch(code)
}

fn isbn13_check(digits: &str) -> Option<char> {
    let values: Vec<u32> = digits.chars().map(|c| c.to_digit(10)).collect::<Option<_>>()?;
    if values.len() != 12 {
        return None;
    }
    let total: u32 = values.iter().enumerate().map(|(i, v)| if i % 2 == 0 { *v } else { v * 3 }).sum();
    char::from_digit((10 - total % 10) % 10, 10)
}

/// A code the host can check: the word with its right control character, and whether the word
/// already had it. None for anything else.
pub fn corrected(word: &str) -> Option<(String, bool)> {
    let upper = word.to_uppercase();
    if is_codice_fiscale(&upper) {
        let right = codice_fiscale_char(&upper[..15])?;
        let last = word.chars().last()?;
        let fixed = if last.is_lowercase() { right.to_ascii_lowercase() } else { right };
        return Some((format!("{}{fixed}", &word[..15]), last.to_ascii_uppercase() == right));
    }
    if is_iban(&upper) {
        let digits = iban_check(&upper)?;
        return Some((format!("{}{digits}{}", &word[..2], &word[4..]), upper[2..4] == digits));
    }
    let plain: String = word.chars().filter(|c| *c != '-').collect();
    if plain.len() == 13 && (plain.starts_with("978") || plain.starts_with("979")) && plain.chars().all(|c| c.is_ascii_digit()) {
        let right = isbn13_check(&plain[..12])?;
        let fixed = format!("{}{right}", &word[..word.len() - 1]);
        return Some((fixed, word.ends_with(right)));
    }
    None
}

/// A wrong control character for a code whose own one is right: the next letter or digit.
fn spoiled(word: &str) -> String {
    let mut chars: Vec<char> = word.chars().collect();
    if let Some(last) = chars.last_mut() {
        *last = match *last {
            'Z' => 'A',
            'z' => 'a',
            '9' => '0',
            c if c.is_ascii_alphanumeric() => (c as u8 + 1) as char,
            c => c,
        };
    }
    chars.into_iter().collect()
}

/// Words with which a check's sentence says the code is refused, in Italian and English.
const REFUSED: [&str; 12] =
    ["non ", "not ", "invalid", "errat", "sbagliat", "rifiut", "respint", "refus", "reject", "wrong", "falso", "false"];

fn says_refused(sees: &str) -> bool {
    let lowered = format!("{} ", sees.to_lowercase());
    REFUSED.iter().any(|w| lowered.contains(w))
}

/// Replace every checkable code in `text` with the form that matches `refused`.
fn fixed_text(text: &str, refused: bool, changes: &mut Vec<(String, String)>) -> String {
    let mut out = text.to_string();
    let words: Vec<&str> = text.split(|c: char| !(c.is_ascii_alphanumeric() || c == '-')).filter(|w| w.len() >= 13).collect();
    for word in words {
        let Some((right, was_right)) = corrected(word) else { continue };
        let wanted = match (refused, was_right) {
            (false, false) => right,
            (true, true) => spoiled(word),
            _ => continue,
        };
        changes.push((word.to_string(), wanted.clone()));
        out = out.replace(word, &wanted);
    }
    out
}

/// The contract with every code in its checks given the control character its sentence implies:
/// a code said to be valid gets the right one, a code said to be refused a wrong one. Also returns
/// the replacements made, (old, new).
pub fn fixed_contract(contract: &Value) -> (Value, Vec<(String, String)>) {
    let mut out = contract.clone();
    let mut changes = Vec::new();
    if let Some(checks) = out.get_mut("checks").and_then(Value::as_array_mut) {
        for check in checks {
            let refused = says_refused(&py::str_or_empty(get(check, "sees")));
            let given = &mut check["given"];
            if let Some(args) = given.get_mut("args").and_then(Value::as_array_mut) {
                for arg in args.iter_mut() {
                    *arg = s(&fixed_text(&py::str_of(arg), refused, &mut changes));
                }
            }
            if let Some(stdin) = given.get("stdin").and_then(Value::as_str).map(str::to_string) {
                given["stdin"] = s(&fixed_text(&stdin, refused, &mut changes));
            }
            if let Some(files) = given.get_mut("files").and_then(Value::as_array_mut) {
                for file in files.iter_mut() {
                    if let Some(text) = file.get("text").and_then(Value::as_str).map(str::to_string) {
                        file["text"] = s(&fixed_text(&text, refused, &mut changes));
                    }
                }
            }
            if let Some(shows) = check.get_mut("shows").and_then(Value::as_array_mut) {
                for show in shows.iter_mut() {
                    *show = s(&fixed_text(&py::str_of(show), refused, &mut changes));
                }
            }
        }
    }
    (out, changes)
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    #[test]
    fn the_codice_fiscale_control_letter_is_computed_not_guessed() {
        // Live test 2026-10-30, b2: the delivered validator rejected RSSMRA85T10A562S, the contract
        // called RSSMRA80M01H501Z valid and Arc's own tests RSSMRA85M23A651N. The right letters:
        assert_eq!(codice_fiscale_char("RSSMRA85T10A562"), Some('S'));
        assert_eq!(codice_fiscale_char("RSSMRA80M01H501"), Some('L'));
        assert_eq!(codice_fiscale_char("RSSMRA85M23A651"), Some('Z'));
        assert_eq!(corrected("RSSMRA85T10A562S"), Some(("RSSMRA85T10A562S".into(), true)));
        assert_eq!(corrected("RSSMRA80M01H501Z"), Some(("RSSMRA80M01H501L".into(), false)));
        assert_eq!(corrected("rssmra85m23a651n"), Some(("rssmra85m23a651z".into(), false)));
        assert_eq!(corrected("RSSMRA85T10A562"), None, "15 characters: not a code");
    }

    #[test]
    fn iban_and_isbn_check_digits_are_computed() {
        assert_eq!(corrected("IT60X0542811101000000123456"), Some(("IT60X0542811101000000123456".into(), true)));
        assert_eq!(corrected("IT99X0542811101000000123456"), Some(("IT60X0542811101000000123456".into(), false)));
        assert_eq!(corrected("GB82WEST12345698765432"), Some(("GB82WEST12345698765432".into(), true)));
        assert_eq!(corrected("978-88-04-66876-1").map(|(_, ok)| ok), Some(false));
        assert_eq!(corrected("9780306406157"), Some(("9780306406157".into(), true)));
        assert_eq!(corrected("1234567890123"), None);
    }

    #[test]
    fn the_contract_keeps_no_invented_check_digit() {
        // The b2 contract as the model wrote it: its "valid" code had the wrong letter, its
        // "invalid" one happened to be wrong too.
        let contract = json!({"kind": "cli", "command": ["python3", "main.py"], "output": "", "checks": [
            {"given": {"args": ["cf", "RSSMRA80M01H501Z"], "stdin": "", "files": [], "keys": ""}, "sees": "Il codice fiscale è valido.", "shows": []},
            {"given": {"args": ["cf", "RSSMRA80M01H501A"], "stdin": "", "files": [], "keys": ""}, "sees": "Il codice fiscale non è valido.", "shows": []},
            {"given": {"args": ["cf", "RSSMRA85T10A562S"], "stdin": "", "files": [], "keys": ""}, "sees": "Il codice viene rifiutato.", "shows": []},
            {"given": {"args": ["temp", "100", "C", "F"], "stdin": "", "files": [], "keys": ""}, "sees": "212 gradi Fahrenheit.", "shows": []}]});
        let (fixed, changes) = fixed_contract(&contract);
        assert_eq!(fixed["checks"][0]["given"]["args"], json!(["cf", "RSSMRA80M01H501L"]));
        assert_eq!(fixed["checks"][1]["given"]["args"], json!(["cf", "RSSMRA80M01H501A"]), "a refused code stays wrong");
        assert_eq!(fixed["checks"][2]["given"]["args"], json!(["cf", "RSSMRA85T10A562T"]), "a refused code is never a right one");
        assert_eq!(fixed["checks"][3], contract["checks"][3]);
        assert_eq!(changes.len(), 2, "{changes:?}");
        let (same, none) = fixed_contract(&json!({"kind": "cli", "checks": [{"given": {"args": ["5"], "stdin": "RSSMRA85T10A562S\n"}, "sees": "valido", "shows": []}]}));
        assert!(none.is_empty() && same["checks"][0]["given"]["stdin"] == json!("RSSMRA85T10A562S\n"));
    }
}
