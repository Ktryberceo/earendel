//! Shared lexical scoring for locally available tool schemas.

/// Lowercase words of a request, a name or a description (`create_pull_request`, `Jira e Confluence`).
pub fn words(text: &str) -> Vec<String> {
    text.split(|c: char| !c.is_alphanumeric())
        .filter(|w| w.chars().count() >= 2)
        .map(str::to_lowercase)
        .collect()
}

/// The same word, or one the start of the other (issue, issues; comment, comments).
fn alike(a: &str, b: &str) -> bool {
    a == b || (a.len().min(b.len()) >= 4 && (a.starts_with(b) || b.starts_with(a)))
}

/// Higher score first, then fewer unmatched name words. Ties keep registry order.
pub fn rank(query: &[String], name: &str, description: &str, exact: bool) -> (usize, usize) {
    let names = words(name);
    let extra = names
        .iter()
        .filter(|w| !query.iter().any(|q| alike(q, w)))
        .count();
    if exact {
        return (usize::MAX, extra);
    }
    let body = words(description);
    let score = query
        .iter()
        .map(|q| {
            if names.iter().any(|w| alike(q, w)) {
                3
            } else if body.iter().any(|w| alike(q, w)) {
                1
            } else {
                0
            }
        })
        .sum();
    (score, extra)
}
