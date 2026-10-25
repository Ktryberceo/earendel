use http_body_util::Full;
use hyper::{body::Bytes, server::conn::http1, service::service_fn, Request, Response};
use hyper_util::rt::TokioIo;
use std::convert::Infallible;
async fn handle(req: Request<hyper::body::Incoming>) -> Result<Response<Full<Bytes>>, Infallible> {
    let re = regex::Regex::new(r"(?i)\b(?:costruisc\w*|build)\b").unwrap();
    let fr = fancy_regex::Regex::new(r"(?<!non )crea").unwrap();
    let path = req.uri().path().to_string();
    let v = serde_json::json!({"path": path, "m": re.is_match(&path), "f": fr.is_match(&path).unwrap_or(false)});
    let db = rusqlite::Connection::open_in_memory().unwrap();
    let n: i64 = db.query_row("select 1", [], |r| r.get(0)).unwrap();
    use sha2::Digest; let h = sha2::Sha256::digest(path.as_bytes());
    use unicode_normalization::UnicodeNormalization; let nfc: String = path.nfc().collect();
    let _ = zip::ZipWriter::new(std::io::Cursor::new(Vec::new()));
    let _ = rustix::fs::openat(rustix::fs::CWD, ".", rustix::fs::OFlags::RDONLY | rustix::fs::OFlags::NOFOLLOW | rustix::fs::OFlags::DIRECTORY, rustix::fs::Mode::empty());
    let _ = socket2::Socket::new(socket2::Domain::IPV4, socket2::Type::STREAM, None);
    Ok(Response::new(Full::new(Bytes::from(format!("{} {} {:x} {}", v, n, h[0], nfc)))))
}
#[tokio::main(flavor = "current_thread")]
async fn main() {
    let port: u16 = std::env::args().nth(1).unwrap().parse().unwrap();
    let l = tokio::net::TcpListener::bind(("127.0.0.1", port)).await.unwrap();
    loop {
        let (s, _) = l.accept().await.unwrap();
        tokio::spawn(async move { let _ = http1::Builder::new().serve_connection(TokioIo::new(s), service_fn(handle)).await; });
    }
}
