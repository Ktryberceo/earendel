//! `earendel-documents <pdf|docx|xlsx|pptx|ipynb>`: the document's bytes on stdin, its text as
//! JSON on stdout. Run by the host for every attached document, so a hostile file costs this
//! process (CPU-limited, killed at the time limit), never the host.

fn main() {
    let kind = std::env::args().nth(1).unwrap_or_default();
    let (stdin, stdout) = (std::io::stdin(), std::io::stdout());
    if earendel_documents::helper_main(&kind, &mut stdin.lock(), &mut stdout.lock()).is_err() {
        std::process::exit(1);
    }
}
