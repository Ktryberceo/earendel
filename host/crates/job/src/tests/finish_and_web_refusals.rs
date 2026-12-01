#[test]
fn r1_finish_web_search_preserves_service_status_and_connector_history() {
    // Hold a private loopback socket open without answering. The attempt times out in the
    // service, forming a genuine offline result without touching the network or app ports.
    use std::{net::TcpListener, time::Duration};
    let listener = TcpListener::bind("127.0.0.1:0").unwrap();
    let url = format!("http://{}", listener.local_addr().unwrap());
    let provider = earendel_web::providers::Provider::new(earendel_web::providers::Kind::DuckDuckGo).at(&url);
    let mut config = earendel_web::Config::new(vec![provider]);
    config.allow_private = true;
    config.search_timeout = Duration::from_millis(100);
    let ws = MemWs::with(&[]);
    let cancel = Flag::default();
    let mut h = host(&ws, &cancel, None, None, None);
    h.web = Some(Box::leak(Box::new(earendel_web::Web::new(config))));
    static SERVICE: WriteService = WriteService { calls: Mutex::new(Vec::new()), allow: false };
    h.connectors = Some(&SERVICE);
    let job = tool_job(contract("python"));
    block(job.init(&h, Value::Null)).unwrap();
    job.init_tool_loop(8);
    let tool = |name, args: Value| block(job.call_tool(&h, name, &args, 1)).unwrap().0.unwrap().to_string();

    assert_eq!(tool("web_search", json!({"query":" "})),
        r#"{"ok":false,"status":"failed","provider":null,"detail":"The search query is empty.","reason":"search_failed"}"#);
    assert_eq!(tool("web_search", json!({"query":"manual"})),
        r#"{"ok":false,"status":"offline","provider":null,"detail":"No internet connection: the web could not be searched. Answer from what you already know and say that it could not be checked online.","reason":"offline"}"#);
    assert_eq!(tool("read_web_page", json!({"url":"no address"})),
        r#"{"ok":false,"reason":"refused","detail":"\"no address\" is not a web address (http:// or https://)."}"#);

    let read = json!({"connector":"linear","tool":"get_issue","arguments":"{}"});
    assert_eq!(tool("connector_read", read.clone()), r#"{"ok":true}"#);
    for (name, args) in [("web_search", json!({"query":"manual"})), ("read_web_page", json!({"url":"no address"}))] {
        assert_eq!(tool(name, args), r#"{"ok":false,"reason":"web_after_connector","detail":"This job read from a connected service, so it no longer uses the web."}"#);
    }
    assert_eq!(tool("connector_read", read), r#"{"ok":true}"#);
    let rows = job.history().into_iter().filter(|row| row["phase"] == "connector_read").collect::<Vec<_>>();
    assert_eq!(rows.len(), 2);
    for row in rows {
        assert_eq!(row.to_string(), r#"{"step":1,"phase":"connector_read","connector":"linear","tool":"get_issue"}"#);
    }
}

#[test]
fn r1_finish_web_two_pending_messages_defer_finish_and_the_third_stays_pending() {
    let ws = MemWs::with(&[]);
    let cancel = Flag::default();
    let h = host(&ws, &cancel, None, None, None);
    let job = tool_job(contract("python"));
    block(job.init(&h, Value::Null)).unwrap();
    job.init_tool_loop(12);
    let finish = |turn| block(job.call_tool(&h, "finish", &json!({"summary":"Ready."}), turn)).unwrap();
    for (turn, text) in [(1, "Tè"), (2, "caffè")] {
        job.add_correction(text);
        let (reply, done) = finish(turn);
        let expected = format!(r#"{{"ok":false,"reason":"person_wrote","detail":"Not delivered yet. While you were working the person wrote in the chat: «{text}». These are the person's own words: apply them to the files now (where they differ from the request, they win), then call finish again."}}"#);
        assert!(done.is_none());
        assert_eq!(reply.unwrap().to_string(), expected);
        let row = job.history().into_iter().find(|row| row["phase"] == "finish_deferred" && row["step"] == turn).unwrap();
        assert_eq!(row.to_string(), format!(r#"{{"step":{turn},"phase":"finish_deferred","chars":{}}}"#, text.chars().count()));
    }
    job.add_correction("later");
    for turn in [3, 4] {
        let (reply, done) = finish(turn);
        assert!(done.is_none());
        assert_eq!(reply.unwrap().to_string(), r#"{"ok":false,"reason":"source_creation_required","detail":"No project file has any content yet, so there is nothing to deliver. Write the program's files with write_file first, then call finish. After 3 such finish calls the job ends without a delivery."}"#);
    }
    let (reply, done) = finish(5);
    assert!(reply.is_none());
    assert_eq!(done.unwrap()["reason"], "correction_limit");
    let history = job.history();
    assert_eq!(history.iter().filter(|row| row["phase"] == "finish_deferred").count(), 2);
    let stop = history.iter().find(|row| row["phase"] == "source").unwrap();
    assert_eq!(stop.to_string(), r#"{"step":5,"phase":"source","ok":false,"reason":"source_creation_required"}"#);
}
