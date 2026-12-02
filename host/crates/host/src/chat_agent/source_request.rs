//! A named source requested for reading or download. Both the composer preview and the
//! final route use this predicate. Only the authenticated branch resolves the path.
use std::path::Path;

#[derive(Debug)]
pub(crate) enum RequestedCopy {
    Source(String),
    LastDelivery { archive: bool },
    ClarifyDelivery,
    Clarify(String),
}

pub(crate) fn requested_copy(text: &str) -> Option<RequestedCopy> {
    if text.contains('§') { return None; }
    // A filename in the description of yesterday's work cannot select today's
    // attachment. Isolate that history before resolving *either* kind of target.
    let (active, history_complete) = active_request(text);
    let text = active.as_ref();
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
        if let Some(range) = receipt_reference(&wording) {
            wording.replace_range(range, "§");
            RequestedCopy::LastDelivery { archive: pycompat::pyre!(r"\bzip\b").search(&wording).is_some() }
        } else {
            // A repeated transfer may refer to a thing described only in the chat.
            // Keep recognized one-file/whole-project deliveries on their existing
            // path. Ask before interpreting an unknown repeat as permission to edit.
            if !repeats_transfer(&wording) || super::asks_for_the_delivered_file(text, &[]).is_some() {
                return None;
            }
            return matches!(transfer_intent(&wording), Some(TransferIntent::Clarify | TransferIntent::Copy))
                .then_some(RequestedCopy::ClarifyDelivery);
        }
    };
    match transfer_intent(&wording)? {
        TransferIntent::Copy if history_complete => Some(target),
        TransferIntent::Copy | TransferIntent::Clarify => match target {
            RequestedCopy::Source(name) => Some(RequestedCopy::Clarify(name)),
            RequestedCopy::LastDelivery { .. } => Some(RequestedCopy::ClarifyDelivery),
            _ => None,
        },
        _ => None,
    }
}

/// Keep the original spelling of paths. A dot within a filename is not a
/// sentence boundary. Usually no history is present and the input is borrowed.
fn active_request(text: &str) -> (std::borrow::Cow<'_, str>, bool) {
    let mut previous = 0;
    let mut removed = Vec::new();
    let mut complete = true;
    for end in text.char_indices().filter_map(|(i, c)| {
        let next = i + c.len_utf8();
        let boundary = matches!(c, '!' | '?' | ';' | '\n') || (c == '.' && text[next..].chars().next().is_none_or(char::is_whitespace));
        boundary.then_some(next)
    }).chain(std::iter::once(text.len())) {
        let clause = text[previous..end].trim().trim_end_matches(['.', '!', '?', ';']).trim();
        let first = clause.split_whitespace().next().unwrap_or("");
        if ["i", "we", "io", "ho", "abbiamo"].iter().any(|subject| first.eq_ignore_ascii_case(subject)) {
            if let Some(known) = historical_stop(&clause.to_lowercase()) {
                removed.push(previous..end);
                complete &= known;
            }
        }
        previous = end;
    }
    if removed.is_empty() { return (std::borrow::Cow::Borrowed(text), true); }
    let mut active = String::new();
    let mut from = 0;
    for range in removed {
        active.push_str(&text[from..range.start]);
        active.push(' ');
        from = range.end;
    }
    active.push_str(&text[from..]);
    (std::borrow::Cow::Owned(active), complete)
}

/// A stored attachment is identified by its kind and its position in the chat's
/// history. The qualifiers can occur before or after the noun in either language.
fn receipt_reference(words: &str) -> Option<std::ops::Range<usize>> {
    let word = pycompat::pyre!(r"\b[^\W\d_]+\b");
    let repeats = repeats_transfer(words);
    let mut group: Option<std::ops::Range<usize>> = None;
    let (mut object, mut previous, mut receipt_kind) = (false, false, false);
    for token in word.finditer(words) {
        let w = token.as_str();
        // "Download" can name either the requested action or a stored artifact.
        // Consume its grammatical role as the action before considering a noun.
        if w == "download" {
            let prefix = words[..token.end()].rsplit(['.', '!', '?', ';', '\n']).next().unwrap_or("").trim_start();
            if transfer_head_end(prefix) == Some(prefix.len()) { continue; }
        }
        let attachment = matches!(w, "delivery" | "attachment" | "download" | "export" | "allegato" | "consegna" | "esportazione");
        let kind = attachment || matches!(w, "version" | "archive" | "file" | "project" | "versione" | "archivio" | "progetto");
        let past = matches!(w, "last" | "previous" | "latest" | "recent" | "finished" | "completed" | "delivered"
            | "precedente" | "ultima" | "ultimo" | "completato" | "completata" | "concluso" | "conclusa" | "consegnato" | "consegnata");
        let part = kind || past || w == "most";
        let adjacent = group.as_ref().is_none_or(|r| words[r.end..token.start()].chars().all(char::is_whitespace));
        if !part || !adjacent {
            if object && (previous || (repeats && receipt_kind)) { return group; }
            group = None;
            (object, previous, receipt_kind) = (false, false, false);
        }
        if part {
            let r = group.get_or_insert(token.start()..token.end());
            r.end = token.end();
            object |= kind;
            receipt_kind |= attachment;
            previous |= past;
        }
    }
    group.filter(|_| object && (previous || (repeats && receipt_kind)))
}

fn repeats_transfer(words: &str) -> bool {
    pycompat::pyre!(r"\b(?:again|once more|resend|di nuovo|ancora|rimandami|reinvia(?:mi)?)\b").search(words).is_some()
}

impl RequestedCopy {
    /// An uncertain action is intercepted only if its object belongs to the branch.
    /// A clear request for an existing file can still report that it is missing.
    pub(crate) fn applies_in(&self, root: &Path) -> bool {
        let Self::Clarify(name) = self else { return true; };
        !root.ancestors().any(Path::is_symlink) && !crate::chat_commands::named_sources(root, name).is_empty()
    }
}

enum TransferIntent { Copy, Clarify, Other }

fn transfer_head_end(clause: &str) -> Option<usize> {
    pycompat::pyre!(concat!(
        r"^(?:(?:please|per\s+favore),?\s+|(?:can|could|would)\s+you\s+|puoi\s+)?",
        r"(?:attach|send|resend|share|give|pass|download|allega(?:mi)?|invia(?:mi)?|(?:ri)?manda(?:mi)?|dammi|passami)\b"
    )).search(clause).map(|m| m.end())
}

/// Extract the object of a requested copy, preserving the original path marker.
fn copy_source(text: &str) -> Option<&str> {
    let noun = pycompat::pyre!(concat!(
        r"^(?:me\s+)?(?:to\s+(?:get|receive|download|obtain)\s+)?(?:(?:a|the|one)\s+)?(?:(?:separate|downloadable)\s+)*copy\s+of\s+",
        r"|^(?:(?:avere|ricevere|scaricare|ottenere)\s+)?(?:(?:una|la)\s+)?copia\s+(?:(?:separata|scaricabile)\s+)*(?:di|del|della)\s+"
    )).search(text)?;
    Some(&text[noun.end()..])
}

/// A source reference names an object. It cannot grant permission to modify it.
/// Parse the transfer independently of a first-person description of the source.
/// Unknown qualifiers on an otherwise explicit transfer need a decision before dispatch.
fn transfer_intent(wording: &str) -> Option<TransferIntent> {
    let mut found = false;
    let mut understood = true;
    for clause in wording.split(['.', '!', '?', ';', '\n']).map(str::trim).filter(|s| !s.is_empty()) {
        let clause = clause.trim_matches(',').trim();
        // Placement in the conversation denotes delivery. Placement in a project path
        // is a different operation. Treat the destination independently of the object.
        let destination = chat_destination().search(clause).is_some();
        let delivery_format = pycompat::pyre!(r"\b(?:download(?:able)?|attachment|zip|scaricabile|allegato)\b").search(clause).is_some();
        let placement = placement_head().search(clause).filter(|_| destination).map(|h| h.end());
        if let Some(end) = transfer_head_end(clause).or(placement) {
            found = true;
            let rest = clause[end..].trim_start();
            understood &= source_description(copy_source(rest).unwrap_or(rest), false);
        } else {
            // A statement about what the speaker wants to inspect can introduce the target.
            let wish = pycompat::pyre!(r"^(?:i\s+(?:(?:only|just)\s+)?(?:need|want|would\s+like)|i'd\s+like|vorrei|voglio|desidero)\b");
            if let Some(head) = wish.search(clause) {
                let rest = clause[head.end()..].trim_start();
                // A copy is the requested result even when a qualifier needs a question.
                // Keep the source name and the operation separate: "copy X to Y" is work.
                let copy = copy_source(rest);
                let named_copy = copy.is_some() && clause.contains('§');
                let source = copy.unwrap_or(rest);
                let described = source_description(source, true);
                found |= named_copy || (delivery_format && clause.contains('§') && described);
                understood &= described;
            } else {
                // Preserve requests for an explanation alongside a file, as well as a
                // request explicitly resuming work. Other unknown clauses need a decision.
                if clause.split_whitespace().next().is_some_and(|w| super::READING_VERBS.contains(&w))
                    || super::explicitly_resumes_work(clause) { return None; }
                // An unfamiliar instruction with both a download/attachment format and
                // a chat destination is safe to clarify locally before starting work.
                if destination && clause.contains('§')
                    && delivery_format
                    && pycompat::pyre!(r"^(?:(?:can|could|would)\s+you\s+|puoi\s+)?(?:why|what|when|where|how|perché|come|quanto|explain|describe|spiegare|descrivere)\b").search(clause).is_none() {
                    found = true;
                }
                understood = false;
            }
        }
    }
    if !found { return None; }
    if understood { return Some(TransferIntent::Copy); }
    // Preserve explicit or compound actions (including "edit, then attach"). Unknown
    // descriptions, conditions or operations may not silently turn a transfer into a job.
    // A requested new output is handled by the project even if a file with that name exists.
    let new_output = pycompat::pyre!(concat!(r"\b(?:new|nuov[oa])\s+(?:(?:source\s+)?file\s+)?§",
        r"|\b(?:new|another)\s+(?:version|file|archive|attachment|export|project)\b",
        r"|\b(?:nuov[oa]\s+(?:versione|file|archivio|allegato|progetto)|file\s+nuovo)\b"));
    if new_output.search(wording).is_some() { return Some(TransferIntent::Other); }
    let dependent_edit = pycompat::pyre!(r"\b(?:after|before)\s+(?:fixing|changing|updating|editing|adjusting|replacing|adding|removing)\b");
    if dependent_edit.search(wording).is_some() { return Some(TransferIntent::Other); }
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

/// Completed first-person actions describe the past. Bound the object so an
/// unparsed instruction in the same clause leads to clarification before any edit.
fn historical_stop(clause: &str) -> Option<bool> {
    let past = pycompat::pyre!(concat!(
        r"^(?:(?:i|we)\s+(?:(?:have|had|already|just)\s+)*(?:stopped|cancelled|canceled|aborted|interrupted)",
        r"|(?:io\s+)?(?:ho|abbiamo)\s+(?:(?:già|appena)\s+)?(?:fermato|interrotto|annullato))\b"
    )).search(clause)?;
    let object = pycompat::pyre!(concat!(r"(?:(?:the|my|our|that|this|new|latest|last|current|previous|il|la|quel|quella|nuov[oa]|ultim[oa])\s+)*",
        r"(?:change|changes|edit|edits|job|task|run|work|it|update|modifica|modifiche|lavoro|esecuzione|operazione|aggiornamento)"));
    let rest = clause[past.end()..].trim();
    Some(rest.is_empty() || object.fullmatch(rest).is_some())
}

/// These are independent grammatical roles around a single object, accepted in any
/// order. The remaining text must be consumed completely by read-only modifiers.
fn chat_destination() -> &'static pycompat::re::Re {
    pycompat::pyre!(r"\b(?:(?:back\s+)?here|(?:in|into|to)\s+(?:this|the|our)\s+chat|(?:di\s+nuovo\s+)?qui|(?:in|nella)\s+(?:questa\s+)?chat)\b")
}

fn placement_head() -> &'static pycompat::re::Re {
    pycompat::pyre!(r"^(?:(?:please|per\s+favore),?\s+|(?:can|could|would)\s+you\s+|puoi\s+)?(?:put|place|post|metti|mettere|inserisci|inserire)\b")
}

fn source_description(text: &str, introduction: bool) -> bool {
    let object = pycompat::pyre!(concat!(
        r"(?:(?:me|only|just|solo|soltanto)\s+)*(?:(?:that|this|the|my|our|quel|questo|il|la)\s+|l')?",
        r"(?:(?:current|existing|singolo)\s+)?(?:(?:source\s+file|file\s+sorgente|file|source)\s+)?",
        r"(?:§|it|source\s+file|file\s+sorgente|file)"
    ));
    let mut rest = text.trim();
    if introduction {
        let read = pycompat::pyre!(r"^(?:to\s+(?:read|inspect|review|open|view|download|receive)|leggere|vedere|aprire|consultare|scaricare|ricevere)\s+");
        if let Some(head) = read.search(rest) { rest = &rest[head.end()..]; }
    }
    if let Some(destination) = chat_destination().search(rest).filter(|m| m.start() == 0) {
        rest = rest[destination.end()..].trim_start();
    }
    let Some(noun) = object.search(rest) else { return false; };
    if noun.start() != 0 { return false; }
    rest = &rest[noun.end()..];
    let modifiers = pycompat::pyre!(concat!(
        r"^(?:(?:from|in)\s+(?:(?:this|the|my|our)\s+)?(?:project|workspace|folder)",
        r"|(?:(?:already|currently)\s+)?(?:(?:stored|saved|present)\s+)?on\s+(?:the\s+)?disk",
        r"|(?:(?:già|attualmente)\s+)?(?:(?:salvat[oa]|presente)\s+)?(?:su|sul)\s+disco",
        r"|(?:exactly\s+)?as\s+(?:it\s+(?:is|stands)|is)|unchanged|by\s+itself|on\s+its\s+own|da\s+solo|così\s+com'è|invariato",
        r"|as\s+(?:a\s+)?(?:(?:separate|downloadable)\s+)*(?:download|attachment|zip|file)(?:\s+file)?|(?:come|in\s+formato)\s+(?:un\s+)?(?:archivio\s+)?zip(?:\s+scaricabile)?|(?:to|for\s+me\s+to|so\s+(?:that\s+)?i\s+can)\s+(?:read|open|view|inspect|review|download|save)(?:\s+it)?(?:\s+here)?",
        r"|(?:per|così\s+posso)\s+(?:scaricarl[oa]|aprirl[oa]|leggerl[oa]|consultarl[oa])|again|once\s+more|di\s+nuovo|please|thanks|grazie)\b"
    ));
    loop {
        rest = rest.trim_start_matches(|c: char| c == ',' || c.is_whitespace());
        if rest.is_empty() { return true; }
        if let Some(destination) = chat_destination().search(rest).filter(|m| m.start() == 0) {
            rest = &rest[destination.end()..];
            continue;
        }
        let Some(m) = modifiers.search(rest) else { return false; };
        rest = &rest[m.end()..];
    }
}
