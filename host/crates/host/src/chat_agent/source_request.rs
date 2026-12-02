//! A named source requested for reading or download. Both the composer preview and the
//! final route use this predicate. Only the authenticated branch resolves the path.
use std::path::Path;

#[derive(Debug)]
pub(crate) enum RequestedCopy {
    Source(String),
    LastDelivery,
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
    let mut transfer = false;
    for clause in wording.split(['.', '!', '?', ';', '\n']).map(str::trim).filter(|s| !s.is_empty()) {
        let clause = clause.trim_matches(',').trim();
        // An optional explanation must express the person's intent to inspect the named source.
        let reading = pycompat::pyre!(concat!(
            r"(?:(?:i\s+(?:want|need)\s+to|i(?:\s+would|'d)\s+like\s+to)\s+(?:read|inspect|review|open|view)\s+",
            r"(?:the\s+)?(?:current\s+|existing\s+)?(?:source\s+file\s+|file\s+)?",
            r"|(?:voglio|vorrei|desidero)\s+(?:leggere|vedere|aprire|consultare)\s+(?:(?:il\s+)?file\s+)?)",
            r"§(?:\s+(?:on\s+its\s+own|by\s+itself|da\s+solo))?",
        ));
        if matches!(target, RequestedCopy::Source(_)) && reading.fullmatch(clause).is_some() { continue; }
        // Keep the entire transfer clause constrained: a second action or a transformation
        // changes the request and belongs to normal routing.
        let sending = pycompat::pyre!(concat!(
            r"(?:(?:please|per\s+favore),?\s+|(?:can|could|would)\s+you\s+|puoi\s+)?",
            r"(?:attach|send|resend|share|give|pass|download|allega(?:mi)?|invia(?:mi)?|(?:ri)?manda(?:mi)?|dammi|passami)",
            r"\s+(?:me\s+)?(?:(?:only|just|solo|soltanto)\s+)?",
            r"(?:(?:the|that|this|il|la|quel|questo)\s+|l')?(?:(?:current|existing|singolo|solo)\s+)?",
            r"(?:(?:source\s+file|file\s+sorgente|file|source)\s+)?",
            r"(?:§|it|(?:source\s+file|file\s+sorgente|file))",
            r"(?:\s+(?:unchanged|(?:exactly\s+)?as\s+(?:it\s+is|is)|on\s+its\s+own|by\s+itself|così\s+com'è|invariato))?",
            r"(?:\s+(?:again|once\s+more|di\s+nuovo))?",
            r"(?:\s+(?:so\s+(?:that\s+)?i\s+can\s+(?:download|open|read|inspect|review|save)\s+it(?:\s+here)?",
            r"|(?:per|così\s+posso)\s+(?:scaricarlo|scaricarla|aprirlo|aprirla)))?",
            r"(?:,?\s+(?:please|thanks|grazie))?",
        ));
        if sending.fullmatch(clause).is_none() { return None; }
        transfer = true;
    }
    transfer.then_some(target)
}
