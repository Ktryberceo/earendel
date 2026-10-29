//! Fixtures shared by the engine tests: scratch folders, a fake Ollama model folder in both of
//! Ollama's layouts, and Earendel's own store.
#![allow(dead_code)]

use serde_json::{json, Value};
use sha2::{Digest, Sha256};
use std::collections::BTreeMap;
use std::fs;
use std::path::{Path, PathBuf};
use std::sync::atomic::{AtomicUsize, Ordering};

static NEXT: AtomicUsize = AtomicUsize::new(0);

pub fn scratch(name: &str) -> PathBuf {
    let n = NEXT.fetch_add(1, Ordering::SeqCst);
    let dir = std::env::temp_dir().join(format!("earendel-engine-{name}-{}-{n}", std::process::id()));
    let _ = fs::remove_dir_all(&dir);
    fs::create_dir_all(&dir).unwrap();
    dir
}

pub fn digest(bytes: &[u8]) -> String {
    Sha256::digest(bytes).iter().map(|b| format!("{b:02x}")).collect()
}

pub fn write_blob(dir: &Path, bytes: &[u8]) -> (PathBuf, String) {
    fs::create_dir_all(dir).unwrap();
    let hex = digest(bytes);
    let path = dir.join(format!("sha256-{hex}"));
    fs::write(&path, bytes).unwrap();
    (path, hex)
}

/// Every path under `root` with its size and modification time.
pub fn tree_snapshot(root: &Path) -> BTreeMap<PathBuf, (u64, std::time::SystemTime)> {
    let mut out = BTreeMap::new();
    let mut stack = vec![root.to_path_buf()];
    while let Some(dir) = stack.pop() {
        for item in fs::read_dir(&dir).unwrap() {
            let path = item.unwrap().path();
            let meta = fs::symlink_metadata(&path).unwrap();
            if meta.is_dir() {
                stack.push(path.clone());
            }
            out.insert(path, (meta.len(), meta.modified().unwrap()));
        }
    }
    out
}

pub struct FakeModel {
    pub manifest: String,
    pub manifest_bytes: Vec<u8>,
    pub model_path: PathBuf,
    pub projector_path: Option<PathBuf>,
}

pub struct FakeOllama {
    root: PathBuf,
}

impl FakeOllama {
    pub fn new(root: &Path) -> FakeOllama {
        fs::create_dir_all(root.join("blobs")).unwrap();
        FakeOllama { root: root.to_path_buf() }
    }

    pub fn own_store(root: &Path) -> FakeOllama {
        FakeOllama::new(root)
    }

    fn layers(&self, model: &[u8], projector: Option<&[u8]>, params: Value) -> (Vec<u8>, String, PathBuf, Option<PathBuf>) {
        let blobs = self.root.join("blobs");
        let (model_path, model_hex) = write_blob(&blobs, model);
        let mut layers = vec![json!({"mediaType": "application/vnd.ollama.image.model", "digest": format!("sha256:{model_hex}"), "size": model.len()})];
        let projector_path = projector.map(|p| {
            let (path, hex) = write_blob(&blobs, p);
            layers.push(json!({"mediaType": "application/vnd.ollama.image.projector", "digest": format!("sha256:{hex}"), "size": p.len()}));
            path
        });
        let params = serde_json::to_vec(&params).unwrap();
        let (_, params_hex) = write_blob(&blobs, &params);
        layers.push(json!({"mediaType": "application/vnd.ollama.image.params", "digest": format!("sha256:{params_hex}"), "size": params.len()}));
        let manifest = serde_json::to_vec(&json!({"schemaVersion": 2, "mediaType": "application/vnd.docker.distribution.manifest.v2+json", "layers": layers})).unwrap();
        let hex = digest(&manifest);
        (manifest, hex, model_path, projector_path)
    }

    /// Ollama 0.40's layout: the manifest is a blob, the tag a symlink to it.
    pub fn model_v2(&self, repo: &str, tag: &str, model: &[u8], projector: Option<&[u8]>, params: Value) -> FakeModel {
        let (bytes, hex, model_path, projector_path) = self.layers(model, projector, params);
        write_blob(&self.root.join("blobs"), &bytes);
        let dir = self.root.join("manifests-v2/ollama.com/library").join(repo);
        fs::create_dir_all(&dir).unwrap();
        let _ = fs::remove_file(dir.join(tag));
        std::os::unix::fs::symlink(format!("../../../../blobs/sha256-{hex}"), dir.join(tag)).unwrap();
        FakeModel { manifest: hex, manifest_bytes: bytes, model_path, projector_path }
    }

    /// The older layout: the manifest is a plain file under the tag's name.
    pub fn model_v1(&self, repo: &str, tag: &str, model: &[u8], projector: Option<&[u8]>, params: Value) -> FakeModel {
        let (bytes, hex, model_path, projector_path) = self.layers(model, projector, params);
        let dir = self.root.join("manifests/registry.ollama.ai/library").join(repo);
        fs::create_dir_all(&dir).unwrap();
        fs::write(dir.join(tag), &bytes).unwrap();
        FakeModel { manifest: hex, manifest_bytes: bytes, model_path, projector_path }
    }

    /// Earendel's own store, as `pull` writes it.
    pub fn model_own(&self, repo: &str, tag: &str, model: &[u8], projector: Option<&[u8]>, params: Value) -> FakeModel {
        let (bytes, hex, model_path, projector_path) = self.layers(model, projector, params);
        write_blob(&self.root.join("blobs"), &bytes);
        let dir = self.root.join("manifests").join(repo);
        fs::create_dir_all(&dir).unwrap();
        fs::write(dir.join(tag), &bytes).unwrap();
        FakeModel { manifest: hex, manifest_bytes: bytes, model_path, projector_path }
    }
}
