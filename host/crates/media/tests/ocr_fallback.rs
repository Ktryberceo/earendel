//! An unavailable accurate recognizer must not discard a scan the fast recognizer can read.
use std::os::unix::fs::PermissionsExt;

#[test]
fn image_and_pdf_ocr_recover_if_accurate_recognition_fails() {
    let dir = std::path::Path::new(env!("CARGO_TARGET_TMPDIR")).join(format!("ocr-recovery-{}", std::process::id()));
    std::fs::create_dir_all(&dir).unwrap();
    let helper = dir.join("earendel-media");
    std::fs::write(&helper, r#"#!/bin/sh
case "$*" in
  *" fast") echo '{"pages":[{"page":1,"text":"Ticket 5729"}]}' ;;
  *) echo '{"error":"unreadable"}'; exit 1 ;;
esac
"#).unwrap();
    std::fs::set_permissions(&helper, std::fs::Permissions::from_mode(0o755)).unwrap();
    std::env::set_var("EARENDEL_MEDIA_BIN", &helper);
    assert_eq!(earendel_media::ocr_image(&dir.join("ticket.png")).unwrap(), "Ticket 5729");
    assert_eq!(earendel_media::ocr_pdf(&dir.join("ticket.pdf"), &[1]).unwrap(), vec![(1, "Ticket 5729".into())]);
    std::fs::remove_dir_all(dir).unwrap();
}
