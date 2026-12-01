use super::*;

#[test]
fn dense_document_pages_stay_navigable_in_the_light_window() {
    let dense = earendel_documents::Document::from_text(earendel_documents::Kind::Recording, &"🦔".repeat(12000));
    let first = document_reply("a", "", &dense, 1, 32768);
    assert_eq!(first["next_page"], 2);
    assert!(first["content"].as_str().unwrap().len() <= 16384);
    assert_eq!(document_reply("a", "", &dense, 3, 32768)["last_page"], 3);
    assert_eq!(document_reply("a", "", &dense, 1, 131072)["last_page"], 3);
    let ascii = earendel_documents::Document::from_text(earendel_documents::Kind::Recording, &"a".repeat(12000));
    assert_eq!(document_reply("a", "", &ascii, 1, 32768)["last_page"], 3);
}
