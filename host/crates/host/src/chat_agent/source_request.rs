//! A named source requested for reading or download. Both the composer preview and the
//! final route use this predicate. Only the authenticated branch resolves the path.
use std::path::Path;

#[derive(Debug)]
pub(crate) enum RequestedCopy {
    Source(String),
    LastDelivery,
    Clarify(String),
}

pub(crate) fn requested_copy(text: &str) -> Option<RequestedCopy> {
    if text.contains('§') { return None; }
    let tokens = pycompat::pyre!(r#"`[^`\r\n]+`|"[^"\r\n]+"|«[^»\r\n]+»|\S+"#);
    let mut name = None;
    let mut wording = String::new();
    let mut last = 0;
    for token in tokens.finditer(text) {
        let literal = token.as_str().trim_end_matches(['.', '!', '?', ',', ';']);
        let path = literal.trim_matches(['`', '"', '«', '»']);
        if Path::new(path).extension().and_then(|e| e.to_str())
            .is_none_or(|e| e.is_empty() || !e.chars().all(char::is_alphanumeric)) { continue; }
        if path.contains(['\\', ':']) || path.strip_prefix("./").unwrap_or(path).split('/').any(|p| p.is_empty() || p.starts_with('.')) {
            return None;
        }
        if name.is_some_and(|prior| prior != path) { return None; }
        name = Some(path);
        wording.push_str(&text[last..token.start()]);
        wording.push('§');
        last = token.start() + literal.len();
    }
    wording.push_str(&text[last..]);
    let mut wording = wording.to_lowercase().replace('’', "'");
    let target = if let Some(name) = name {
        RequestedCopy::Source(name.to_owned())
    } else {
        // A previous delivery refers to a saved message attachment. Rebuilding an archive
        // here could include a subsequent interrupted edit.
        let previous = pycompat::pyre!(concat!(
            r"\b(?:(?:last|previous|latest)\s+(?:(?:finished|completed|delivered)\s+)?",
            r"(?:version|delivery|archive|file|attachment)|(?:ultima|precedente)\s+(?:versione|consegna)(?:\s+(?:completata|conclusa))?)\b",
        ));
        let matched = previous.search(&wording)?;
        let range = matched.start()..matched.end();
        wording.replace_range(range, "§");
        RequestedCopy::LastDelivery
    };
    match transfer_intent(&wording)? {
        TransferIntent::Copy => Some(target),
        TransferIntent::Clarify => match target {
            RequestedCopy::Source(name) => Some(RequestedCopy::Clarify(name)),
            _ => None,
        },
        _ => None,
    }
}

impl RequestedCopy {
    /// An uncertain action is intercepted only if its object belongs to the branch.
    /// A clear request for an existing file can still report that it is missing.
    pub(crate) fn applies_in(&self, root: &Path, listed: Option<&serde_json::Value>) -> bool {
        let Self::Clarify(name) = self else { return true; };
        let present = listed.and_then(|files| files.as_array()).is_some_and(|files| files.iter().filter_map(|v| v.as_str())
            .any(|path| path == name || (!name.contains('/') && Path::new(path).file_name().is_some_and(|n| n == name.as_str()))));
        present || (!root.ancestors().any(Path::is_symlink) && !crate::chat_commands::named_sources(root, name).is_empty())
    }
}

enum TransferIntent { Copy, Clarify, Other }

/// A source reference names an object. It cannot grant permission to modify it.
/// Parse the transfer independently of a first-person description of the source.
/// Unknown qualifiers on an otherwise explicit transfer need a decision before dispatch.
fn transfer_intent(wording: &str) -> Option<TransferIntent> {
    let transfer = pycompat::pyre!(concat!(
        r"^(?:(?:please|per\s+favore),?\s+|(?:can|could|would)\s+you\s+|puoi\s+)?",
        r"(?:attach|send|resend|share|give|pass|download|allega(?:mi)?|invia(?:mi)?|(?:ri)?manda(?:mi)?|dammi|passami)\b"
    ));
    let mut found = false;
    let mut understood = true;
    for clause in wording.split(['.', '!', '?', ';', '\n']).map(str::trim).filter(|s| !s.is_empty()) {
        let clause = clause.trim_matches(',').trim();
        if let Some(head) = transfer.search(clause) {
            found = true;
            let rest = &clause[head.end()..];
            understood &= source_description(rest, false);
        } else {
            // A statement about what the speaker wants to inspect can introduce the target.
            let wish = pycompat::pyre!(r"^(?:i\s+(?:(?:only|just)\s+)?(?:need|want|would\s+like)|i'd\s+like|vorrei|voglio|desidero)\b");
            if let Some(head) = wish.search(clause) {
                understood &= source_description(&clause[head.end()..], true);
            } else {
                // Preserve requests for an explanation alongside a file, as well as a
                // request explicitly resuming work. Other unknown clauses need a decision.
                if clause.split_whitespace().next().is_some_and(|w| super::READING_VERBS.contains(&w))
                    || super::explicitly_resumes_work(clause) { return None; }
                understood = false;
            }
        }
    }
    if !found { return None; }
    if understood { return Some(TransferIntent::Copy); }
    // Preserve explicit or compound actions (including "edit, then attach"). Unknown
    // descriptions, conditions or operations may not silently turn a transfer into a job.
    // A requested new output is handled by the project even if a file with that name exists.
    let new_output = pycompat::pyre!(r"\b(?:new|nuov[oa])\s+(?:(?:source\s+)?file\s+)?§|\bfile\s+nuovo\b");
    if new_output.search(wording).is_some() { return Some(TransferIntent::Other); }
    let explicit_action = wording.split(['.', '!', '?', ';', ',', '\n']).any(|clause| {
        let words = super::plain_words(clause);
        if words.iter().any(|w| matches!(w.as_str(), "not" | "don" | "never" | "without" | "senza" | "non")) {
            return false;
        }
        words.iter().enumerate().any(|(i, word)| {
            let at_command = i == 0 || matches!(words[i - 1].as_str(),
                "please" | "then" | "and" | "you" | "puoi" | "poi" | "e");
            at_command && (super::CHANGE_VERBS.contains(&word.as_str())
                || super::FILE_VERBS.contains(&word.as_str()) || super::WORK_VERBS.contains(&word.as_str())
                || matches!(word.as_str(), "change" | "replace" | "add" | "aggiungi" | "sostituisci"))
        })
    });
    Some(if explicit_action { TransferIntent::Other } else { TransferIntent::Clarify })
}

/// These are independent grammatical roles around a single object, accepted in any
/// order. The remaining text must be consumed completely by read-only modifiers.
fn source_description(text: &str, introduction: bool) -> bool {
    let object = pycompat::pyre!(concat!(
        r"(?:(?:me|only|just|solo|soltanto)\s+)*(?:(?:that|this|the|quel|questo|il|la)\s+|l')?",
        r"(?:(?:current|existing|singolo)\s+)?(?:(?:source\s+file|file\s+sorgente|file|source)\s+)?",
        r"(?:§|it|source\s+file|file\s+sorgente|file)"
    ));
    let mut rest = text.trim();
    if introduction {
        let read = pycompat::pyre!(r"^(?:to\s+(?:read|inspect|review|open|view)|leggere|vedere|aprire|consultare)\s+");
        if let Some(head) = read.search(rest) { rest = &rest[head.end()..]; }
    }
    let Some(noun) = object.search(rest) else { return false; };
    if noun.start() != 0 { return false; }
    rest = &rest[noun.end()..];
    let modifiers = pycompat::pyre!(concat!(
        r"^(?:(?:from|in)\s+(?:(?:this|the|my|our)\s+)?(?:project|workspace|folder)",
        r"|(?:exactly\s+)?as\s+(?:it\s+(?:is|stands)|is)|unchanged|by\s+itself|on\s+its\s+own|da\s+solo|così\s+com'è|invariato",
        r"|as\s+a\s+downloadable\s+file|(?:to|for\s+me\s+to|so\s+(?:that\s+)?i\s+can)\s+(?:read|open|view|inspect|review|download|save)(?:\s+it)?(?:\s+here)?",
        r"|(?:per|così\s+posso)\s+(?:scaricarlo|scaricarla|aprirlo|aprirla)|again|once\s+more|di\s+nuovo|please|thanks|grazie)\b"
    ));
    loop {
        rest = rest.trim_start_matches(|c: char| c == ',' || c.is_whitespace());
        if rest.is_empty() { return true; }
        let Some(m) = modifiers.search(rest) else { return false; };
        rest = &rest[m.end()..];
    }
}
