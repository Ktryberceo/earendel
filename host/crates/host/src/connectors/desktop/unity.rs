//! MCP for Unity (CoplayDev/unity-mcp v10.3.0, MIT, 2026-10-04, tag commit aa5fc638): a Unity
//! package (`com.coplaydev.unity-mcp`, C# compiled by Unity) that listens on 127.0.0.1:6400–6499 in
//! the editor, and a Python server (`mcpforunityserver`, FastMCP) that Earendel runs over stdio.
//! docs/research/desktop-connectors.md.
//!
//! - The package goes into one project at a time, the person's choice: Earendel keeps it under its
//!   own folder and adds one line to that project's `Packages/manifest.json`
//!   (`"com.coplaydev.unity-mcp": "file:…"`), after copying the manifest aside. Removing it takes
//!   the line out again; nothing else in the project is touched by Earendel (Unity itself then
//!   updates `packages-lock.json`).
//! - The server's 71 packages are the ones in the project's own `uv.lock` for CPython 3.12 on arm64,
//!   one wheel each, with their SHA-256 (`unity_pins.json`, made by scripts/pin_unity_mcp_server.py).
//!   They are unpacked into the connector's folder; nothing of the chat's Python is used but the
//!   interpreter.
//! - Telemetry: the server's own switches are set (`DISABLE_TELEMETRY` and its two aliases), the
//!   editor's events reach the internet only through the server (TelemetryHelper.cs hands them to
//!   it), and the server's sandbox has no network but the editor's ports: nothing can leave.
//! - The server's home is its work folder, so its logs and telemetry files stay there; Unity's port
//!   files are read from the person's `~/.unity-mcp` through a link.

use super::{sha256_hex, Found, Plan, MAX_DOWNLOAD};
use crate::language::{tr, trf};
use serde_json::{json, Value};
use std::path::{Path, PathBuf};
use std::sync::OnceLock;

/// The package's source at the tag (GitHub's archive of it; its SHA-256 checked on 2026-11-01).
pub const SOURCE_URL: &str = "https://github.com/CoplayDev/unity-mcp/archive/refs/tags/v10.3.0.tar.gz";
pub const SOURCE_SHA256: &str = "1aacc170a7cc6d7b0f3adf0ddd525b766ee926ae44693dc9261969129b06b3b4";
pub const VERSION: &str = "10.3.0";
/// The folder of the package inside the archive.
const SOURCE_PACKAGE: &str = "unity-mcp-10.3.0/MCPForUnity";
pub const PACKAGE_ID: &str = "com.coplaydev.unity-mcp";
/// The editor's bridge: 6400, then the next free one up to 6499 (PortManager.cs).
pub const PORTS: std::ops::RangeInclusive<u16> = 6400..=6499;

/// Tools never offered: they reach cloud services (fal.ai, OpenRouter) or another app, or change
/// which tools the server shows.
pub const HIDDEN: &[&str] = &["generate_audio", "generate_image", "generate_model", "import_model", "blender_bridge", "manage_tools"];

/// Tools the server does not call read-only that Earendel runs at once, after reading them at the
/// tag: `find_gameobjects` only searches (its preflight may make Unity refresh assets);
/// `read_console` reads, unless `action` is `clear`, which then waits for the person's yes.
pub const REVIEWED_READS: &[(&str, Option<(&str, &str)>)] = &[("find_gameobjects", None), ("read_console", Some(("action", "clear")))];

/// One wheel or archive Earendel downloads, with its digest.
#[derive(Debug, Clone, PartialEq)]
pub struct Wheel {
    pub name: String,
    pub version: String,
    pub url: String,
    pub sha256: String,
}

#[derive(Debug, Clone, PartialEq)]
pub struct Pins {
    pub server: Wheel,
    pub tag_commit: String,
    pub packages: Vec<Wheel>,
}

/// The pinned server and its packages (`unity_pins.json`).
pub fn pins() -> &'static Pins {
    static PINS: OnceLock<Pins> = OnceLock::new();
    PINS.get_or_init(|| {
        let value: Value = serde_json::from_str(include_str!("../unity_pins.json")).expect("unity_pins.json");
        let wheel = |w: &Value| Wheel {
            name: w["name"].as_str().unwrap_or_default().into(),
            version: w["version"].as_str().unwrap_or_default().into(),
            url: w["url"].as_str().unwrap_or_default().into(),
            sha256: w["sha256"].as_str().unwrap_or_default().into(),
        };
        Pins {
            server: wheel(&value["server"]),
            tag_commit: value["tag_commit"].as_str().unwrap_or_default().into(),
            packages: value["packages"].as_array().map(|a| a.iter().map(wheel).collect()).unwrap_or_default(),
        }
    })
}

/// What [`install`] lays out under `connectors/unity`.
pub struct Layout {
    pub root: PathBuf,
}

impl Layout {
    pub fn package(&self) -> PathBuf {
        self.root.join("package")
    }
    pub fn deps(&self) -> PathBuf {
        self.root.join("deps")
    }
    pub fn launcher(&self) -> PathBuf {
        self.root.join("run.py")
    }
    /// The server's home and the only folder it writes.
    pub fn work(&self) -> PathBuf {
        self.root.join("work")
    }
    pub fn backups(&self) -> PathBuf {
        self.root.join("backups")
    }
    pub fn receipt(&self) -> PathBuf {
        self.root.join("installed.json")
    }
    pub fn installed(&self) -> bool {
        self.receipt().is_file() && self.launcher().is_file() && self.deps().join("main.py").is_file() && self.package().join("package.json").is_file()
    }
    fn read_receipt(&self) -> Value {
        std::fs::read_to_string(self.receipt()).ok().and_then(|t| serde_json::from_str(&t).ok()).unwrap_or_else(|| json!({}))
    }
    pub fn version(&self) -> Option<String> {
        self.read_receipt().get("version")?.as_str().map(str::to_string)
    }
    /// The projects the package was added to.
    pub fn projects(&self) -> Vec<String> {
        self.read_receipt().get("projects").and_then(Value::as_array).map(|a| a.iter().filter_map(|p| p.as_str().map(str::to_string)).collect()).unwrap_or_default()
    }
}

/// Started by Earendel's Python with `-I -B`: the server's packages only, stdio transport.
const LAUNCHER: &str = "import sys\nsys.path[0:0] = [sys.argv[1]]\nsys.argv = ['mcp-for-unity', '--transport', 'stdio']\nfrom main import main\nsys.exit(main())\n";

/// A Unity project on this Mac.
#[derive(Debug, Clone, PartialEq)]
pub struct Project {
    pub path: PathBuf,
    pub name: String,
    /// `m_EditorVersion` of ProjectSettings/ProjectVersion.txt.
    pub editor: String,
}

impl Project {
    pub fn manifest(&self) -> PathBuf {
        self.path.join("Packages/manifest.json")
    }
    pub fn json(&self) -> Value {
        json!({"path": self.path.display().to_string(), "name": self.name, "editor": self.editor})
    }
}

/// `path` as a Unity project: a real folder (not a link) with Assets, ProjectSettings/ProjectVersion.txt
/// and Packages/manifest.json; the package needs Unity 2021.3 or later.
pub fn project(path: &Path) -> Result<Project, String> {
    let path = std::fs::canonicalize(path).map_err(|_| tr("La cartella non esiste.").to_string())?;
    let version = std::fs::read_to_string(path.join("ProjectSettings/ProjectVersion.txt")).map_err(|_| tr("Non è un progetto Unity: manca ProjectSettings/ProjectVersion.txt.").to_string())?;
    if !path.join("Assets").is_dir() {
        return Err(tr("Non è un progetto Unity: manca la cartella Assets.").into());
    }
    let manifest = path.join("Packages/manifest.json");
    let packages_real = std::fs::symlink_metadata(path.join("Packages")).map(|m| m.file_type().is_dir()).unwrap_or(false);
    if !packages_real || !std::fs::symlink_metadata(&manifest).map(|m| m.file_type().is_file()).unwrap_or(false) {
        return Err(tr("Il progetto non ha Packages/manifest.json come file normale.").into());
    }
    let editor = version.lines().find_map(|l| l.strip_prefix("m_EditorVersion:")).map(|v| v.trim().to_string()).unwrap_or_default();
    let numbers: Vec<u32> = editor.split(|c: char| !c.is_ascii_digit()).filter_map(|p| p.parse().ok()).take(2).collect();
    if numbers.len() == 2 && (numbers[0], numbers[1]) < (2021, 3) {
        return Err(trf!("Il progetto usa Unity {}: il connettore chiede Unity 2021.3 o successivo.", editor));
    }
    let name = path.file_name().map(|n| n.to_string_lossy().into_owned()).unwrap_or_default();
    Ok(Project { path, name, editor })
}

/// The projects Unity Hub knows (its `projects-v1.json`), those that are still Unity projects.
pub fn hub_projects(home: &Path) -> Vec<Project> {
    let file = home.join("Library/Application Support/UnityHub/projects-v1.json");
    let Some(value) = std::fs::read_to_string(file).ok().and_then(|t| serde_json::from_str::<Value>(&t).ok()) else { return Vec::new() };
    let mut paths = Vec::new();
    collect_paths(&value, &mut paths);
    let mut projects: Vec<Project> = paths.iter().filter_map(|p| project(Path::new(p)).ok()).collect();
    projects.sort_by_key(|p| p.name.to_lowercase());
    projects.dedup_by(|a, b| a.path == b.path);
    projects
}

fn collect_paths(value: &Value, out: &mut Vec<String>) {
    match value {
        Value::Object(map) => {
            if let Some(path) = map.get("path").and_then(Value::as_str) {
                out.push(path.to_string());
            }
            map.values().for_each(|v| collect_paths(v, out));
        }
        Value::Array(items) => items.iter().for_each(|v| collect_paths(v, out)),
        _ => {}
    }
}

pub fn plan(app: &Found, project: &Project, root: &Path, home: &Path, installed: bool) -> Plan {
    let tilde = |p: &Path| match p.strip_prefix(home) {
        Ok(rest) => format!("~/{}", rest.display()),
        Err(_) => p.display().to_string(),
    };
    let pins = pins();
    let mut steps = Vec::new();
    if !installed {
        steps.push(trf!(
            "Scarica MCP for Unity {} (CoplayDev, licenza MIT): il pacchetto per Unity da github.com e il server con i suoi {} pacchetti Python da PyPI, tutti alla versione fissata; controlla l'impronta SHA-256 di ogni file e si ferma se non corrisponde.",
            VERSION,
            pins.packages.len()
        ));
        steps.push(trf!(
            "Scrive pacchetto e server in {}. Il server gira in un recinto: legge solo i suoi file e il Python di Earendel, scrive solo nella sua cartella e si collega solo a Unity su 127.0.0.1 (porte 6400–6499). La telemetria di MCP for Unity è spenta.",
            tilde(root)
        ));
    }
    steps.push(trf!(
        "Aggiunge una riga a {}: «{}» dalla cartella di Earendel. Prima ne mette una copia in {}. Nient'altro del progetto viene toccato; Unity aggiornerà da sé packages-lock.json.",
        tilde(&project.manifest()),
        PACKAGE_ID,
        tilde(&root.join("backups"))
    ));
    steps.push(tr("Arc potrà cercare oggetti e leggere la console da solo; ogni modifica alla scena, agli asset e agli script, e ogni codice C# o voce di menu da eseguire, ti verrà mostrata prima e partirà solo con il tuo sì. Gli strumenti che generano asset con servizi cloud non sono offerti.").into());
    steps.push(tr("«Disinstalla» toglie la riga dal manifest di ogni progetto e cancella la cartella del connettore.").into());
    Plan {
        steps,
        then: vec![
            trf!("Apri «{}» in Unity {} e aspetta che importi il pacchetto.", project.name, app.version),
            tr("Poi Window › MCP for Unity: scegli il trasporto «Stdio» e avvia il bridge.").into(),
            tr("Se Unity propone di configurare altri client (Claude, Cursor…) o di installare uv o Roslyn, non serve per Earendel.").into(),
        ],
    }
}

/// Every pinned file, downloaded and checked; nothing is written before all match.
pub fn download(fetch: &dyn Fn(&str) -> Result<Vec<u8>, String>) -> Result<Vec<(String, Vec<u8>)>, String> {
    let pins = pins();
    let mut wanted: Vec<(&str, &str, &str)> = vec![("unity-mcp", SOURCE_URL, SOURCE_SHA256), (pins.server.name.as_str(), pins.server.url.as_str(), pins.server.sha256.as_str())];
    wanted.extend(pins.packages.iter().map(|w| (w.name.as_str(), w.url.as_str(), w.sha256.as_str())));
    let mut out = Vec::new();
    for (name, url, sha256) in wanted {
        let body = fetch(url)?;
        if body.len() > MAX_DOWNLOAD {
            return Err(trf!("{}: archivio troppo grande", name));
        }
        let digest = sha256_hex(&body);
        if digest != sha256 {
            return Err(trf!("{} scaricato non corrisponde alla versione fissata (SHA-256 {})", name, digest));
        }
        out.push((url.to_string(), body));
    }
    Ok(out)
}

/// Lays out the package, the server's packages and the launcher (the first download is the
/// package's source archive, the others wheels), then links the server's home to Unity's port files.
pub fn lay_out(layout: &Layout, downloads: &[(String, Vec<u8>)], home: &Path) -> Result<(), String> {
    std::fs::create_dir_all(&layout.root).map_err(|e| e.to_string())?;
    let work = layout.root.join(format!(".install-{}", super::super::oauth::random_token(8)));
    std::fs::create_dir(&work).map_err(|e| e.to_string())?;
    let outcome = (|| {
        let (source, wheels) = downloads.split_first().ok_or(tr("niente da installare"))?;
        let archive = work.join("source.tar.gz");
        std::fs::write(&archive, &source.1).map_err(|e| e.to_string())?;
        let ran = earendel_child::command("/usr/bin/tar").arg("-xzf").arg(&archive).arg("-C").arg(&work).arg("--no-same-owner").arg(SOURCE_PACKAGE).output().map_err(|e| e.to_string())?;
        if !ran.status.success() {
            return Err(trf!("archivio del pacchetto non leggibile: {}", String::from_utf8_lossy(&ran.stderr).trim()));
        }
        let package = work.join(SOURCE_PACKAGE);
        super::no_links(&package)?;
        if !package.join("package.json").is_file() {
            return Err(tr("il pacchetto non ha package.json").into());
        }
        let deps = work.join("deps");
        for (index, (url, bytes)) in wheels.iter().enumerate() {
            let name = url.rsplit('/').next().unwrap_or("wheel.whl");
            // Only the importable files: never a wheel's scripts or data meant for other folders.
            super::unzip(bytes, &work, &format!("{index}-{name}"), &deps, &[], &["*.data/*"])?;
        }
        std::fs::write(work.join("run.py"), LAUNCHER).map_err(|e| e.to_string())?;
        for (from, to) in [(package, layout.package()), (deps, layout.deps()), (work.join("run.py"), layout.launcher())] {
            if to.is_dir() {
                std::fs::remove_dir_all(&to).map_err(|e| e.to_string())?;
            }
            std::fs::rename(from, to).map_err(|e| e.to_string())?;
        }
        std::fs::create_dir_all(layout.work()).map_err(|e| e.to_string())?;
        let link = layout.work().join(".unity-mcp");
        if std::fs::symlink_metadata(&link).is_err() {
            std::os::unix::fs::symlink(home.join(".unity-mcp"), &link).map_err(|e| e.to_string())?;
        }
        Ok(())
    })();
    let _ = std::fs::remove_dir_all(&work);
    outcome
}

/// Adds the package to `project`'s manifest, the original copied aside first. Refuses a manifest
/// that already names the package from somewhere else (the person installed it their own way).
pub fn add_to_project(layout: &Layout, project: &Project) -> Result<(), String> {
    let manifest = project.manifest();
    let text = std::fs::read_to_string(&manifest).map_err(|e| e.to_string())?;
    let mut value: Value = serde_json::from_str(&text).map_err(|_| tr("Packages/manifest.json non è JSON valido.").to_string())?;
    let ours = format!("file:{}", layout.package().display());
    let dependencies = value.as_object_mut().ok_or(tr("manifest.json non è un oggetto"))?.entry("dependencies").or_insert_with(|| json!({}));
    let dependencies = dependencies.as_object_mut().ok_or(tr("dependencies non è un oggetto"))?;
    match dependencies.get(PACKAGE_ID).and_then(Value::as_str) {
        Some(existing) if existing == ours => return Ok(()),
        Some(existing) => return Err(trf!("Il progetto ha già {} ({}): Earendel non lo sostituisce.", PACKAGE_ID, existing)),
        None => {}
    }
    dependencies.insert(PACKAGE_ID.into(), json!(ours));
    std::fs::create_dir_all(layout.backups()).map_err(|e| e.to_string())?;
    let backup = layout.backups().join(format!("{}-manifest.json", &sha256_hex(project.path.display().to_string().as_bytes())[..12]));
    if !backup.exists() {
        std::fs::write(&backup, &text).map_err(|e| e.to_string())?;
    }
    write_manifest(&manifest, &value)?;
    let mut receipt = layout.read_receipt();
    let mut projects = layout.projects();
    let path = project.path.display().to_string();
    if !projects.contains(&path) {
        projects.push(path);
    }
    receipt["projects"] = json!(projects);
    std::fs::write(layout.receipt(), receipt.to_string()).map_err(|e| e.to_string())
}

/// Takes the package's line out of `project`'s manifest, if it is Earendel's.
pub fn remove_from_project(layout: &Layout, project: &Path) -> Result<(), String> {
    let manifest = project.join("Packages/manifest.json");
    let Ok(text) = std::fs::read_to_string(&manifest) else { return Ok(()) };
    let mut value: Value = serde_json::from_str(&text).map_err(|_| trf!("{} non è JSON valido: togli a mano la riga {}.", manifest.display(), PACKAGE_ID))?;
    let ours = format!("file:{}", layout.package().display());
    let Some(dependencies) = value.get_mut("dependencies").and_then(Value::as_object_mut) else { return Ok(()) };
    if dependencies.get(PACKAGE_ID).and_then(Value::as_str) != Some(ours.as_str()) {
        return Ok(());
    }
    dependencies.shift_remove(PACKAGE_ID);
    write_manifest(&manifest, &value)
}

/// Written as Unity writes it: two spaces, keys in their order, a final newline; whole or not at all.
/// Never through a link: `Packages` must be a real folder and the manifest a real file inside the
/// project, checked again just before the rename; the temporary file is new, with a random name.
fn write_manifest(path: &Path, value: &Value) -> Result<(), String> {
    use std::io::Write;
    use std::os::unix::fs::OpenOptionsExt;
    let real = |p: &Path, dir: bool| std::fs::symlink_metadata(p).map(|m| if dir { m.file_type().is_dir() } else { m.file_type().is_file() }).unwrap_or(false);
    let packages = path.parent().ok_or(tr("manifest senza cartella"))?;
    if !real(packages, true) || !real(path, false) {
        return Err(trf!("{} non è un file normale in una cartella normale: Earendel non lo modifica.", path.display()));
    }
    let text = serde_json::to_string_pretty(value).map_err(|e| e.to_string())? + "\n";
    let temp = packages.join(format!(".manifest.json.earendel-{}", super::super::oauth::random_token(8)));
    let mut file = std::fs::OpenOptions::new().write(true).create_new(true).mode(0o644).custom_flags(libc_nofollow()).open(&temp).map_err(|e| e.to_string())?;
    let written = file.write_all(text.as_bytes()).and_then(|()| file.sync_all());
    if let Err(e) = written {
        let _ = std::fs::remove_file(&temp);
        return Err(e.to_string());
    }
    if !real(packages, true) || !real(path, false) {
        let _ = std::fs::remove_file(&temp);
        return Err(trf!("{} è cambiato durante la scrittura: Earendel non lo modifica.", path.display()));
    }
    std::fs::rename(&temp, path).map_err(|e| {
        let _ = std::fs::remove_file(&temp);
        e.to_string()
    })
}

/// `O_NOFOLLOW` on macOS.
const fn libc_nofollow() -> i32 {
    0x0100
}

/// Installs the server (if not there yet) and adds the package to `project`.
pub fn install(project: &Project, layout: &Layout, home: &Path, fetch: &dyn Fn(&str) -> Result<Vec<u8>, String>) -> Result<Value, String> {
    if !layout.installed() {
        let downloads = download(fetch)?;
        lay_out(layout, &downloads, home)?;
        let receipt = json!({
            "app": "unity",
            "version": VERSION,
            "tag_commit": pins().tag_commit,
            "source": {"url": SOURCE_URL, "sha256": SOURCE_SHA256},
            "server": pins().server.url,
            "packages": pins().packages.len(),
            "projects": [],
            "installed_at": super::super::now_s(),
        });
        std::fs::write(layout.receipt(), receipt.to_string()).map_err(|e| e.to_string())?;
    }
    add_to_project(layout, project)?;
    Ok(layout.read_receipt())
}

/// Takes the package out of every project it was added to, then deletes the connector's folder.
pub fn uninstall(layout: &Layout) -> Result<(), String> {
    for project in layout.projects() {
        remove_from_project(layout, Path::new(&project))?;
    }
    if layout.root.exists() {
        std::fs::remove_dir_all(&layout.root).map_err(|e| e.to_string())?;
    }
    Ok(())
}

/// The server's arguments under Earendel's Python.
pub fn args(layout: &Layout) -> Vec<String> {
    vec!["-I".into(), "-B".into(), layout.launcher().display().to_string(), layout.deps().display().to_string()]
}

/// The server's environment: its own home, Unity's port files, stdio, telemetry off.
pub fn env(layout: &Layout, home: &Path) -> Vec<(String, String)> {
    let work = layout.work().display().to_string();
    vec![
        ("HOME".into(), work.clone()),
        ("UNITY_MCP_STATUS_DIR".into(), home.join(".unity-mcp").display().to_string()),
        ("UNITY_MCP_LOG_DIR".into(), format!("{work}/logs")),
        ("UNITY_MCP_TRANSPORT".into(), "stdio".into()),
        ("DISABLE_TELEMETRY".into(), "true".into()),
        ("UNITY_MCP_DISABLE_TELEMETRY".into(), "true".into()),
        ("MCP_DISABLE_TELEMETRY".into(), "true".into()),
        ("PYTHONDONTWRITEBYTECODE".into(), "1".into()),
    ]
}

#[cfg(test)]
pub(crate) mod tests {
    use super::*;

    struct Scratch(PathBuf);
    impl Drop for Scratch {
        fn drop(&mut self) {
            let _ = std::fs::remove_dir_all(&self.0);
        }
    }

    fn scratch(name: &str) -> Scratch {
        let dir = std::env::temp_dir().join(format!("earendel-unity-{name}-{}-{}", std::process::id(), super::super::super::oauth::random_token(6)));
        std::fs::create_dir_all(&dir).unwrap();
        Scratch(std::fs::canonicalize(dir).unwrap())
    }

    /// A Unity project as the editor lays it out.
    pub(crate) fn fake_project(root: &Path, name: &str, editor: &str, manifest: &str) -> PathBuf {
        let project = root.join(name);
        std::fs::create_dir_all(project.join("Assets")).unwrap();
        std::fs::create_dir_all(project.join("ProjectSettings")).unwrap();
        std::fs::create_dir_all(project.join("Packages")).unwrap();
        std::fs::write(project.join("ProjectSettings/ProjectVersion.txt"), format!("m_EditorVersion: {editor}\nm_EditorVersionWithRevision: {editor} (x)\n")).unwrap();
        std::fs::write(project.join("Packages/manifest.json"), manifest).unwrap();
        project
    }

    const MANIFEST: &str = "{\n  \"dependencies\": {\n    \"com.unity.ugui\": \"2.0.0\",\n    \"com.unity.modules.ai\": \"1.0.0\"\n  },\n  \"scopedRegistries\": []\n}\n";

    #[test]
    fn the_pins_are_the_tag_pypi_and_the_projects_own_lock() {
        let pins = pins();
        assert_eq!(pins.tag_commit, "aa5fc638d623f56178d50329d9ad8c541a57fe66");
        assert_eq!(pins.server.name, "mcpforunityserver");
        assert_eq!(pins.server.sha256, "89d8cc1227f7ed253e36e817880cf521799c27d4b83f61d159e1776a04a6f6c7");
        assert_eq!(pins.packages.len(), 71);
        for wheel in pins.packages.iter().chain([&pins.server]) {
            assert!(wheel.url.starts_with("https://files.pythonhosted.org/packages/") && wheel.url.ends_with(".whl"), "{}", wheel.url);
            assert!(wheel.sha256.len() == 64 && wheel.sha256.chars().all(|c| c.is_ascii_hexdigit()), "{}", wheel.name);
            let file = wheel.url.rsplit('/').next().unwrap();
            assert!(file.ends_with("-any.whl") || file.contains("macosx") && (file.contains("arm64") || file.contains("universal2")), "{file}");
        }
        for name in ["fastmcp", "mcp", "pydantic-core", "uvicorn", "websockets"] {
            assert!(pins.packages.iter().any(|w| w.name == name), "{name}");
        }
        assert!(SOURCE_URL.starts_with("https://github.com/CoplayDev/unity-mcp/archive/refs/tags/v10.3.0"));
    }

    #[test]
    fn a_project_is_a_unity_project_of_a_supported_version_and_hub_lists_only_those() {
        let dir = scratch("projects");
        let game = fake_project(&dir.0, "Gioco", "6000.2.1f1", MANIFEST);
        let old = fake_project(&dir.0, "Vecchio", "2020.3.48f1", MANIFEST);
        assert_eq!(project(&game).unwrap().editor, "6000.2.1f1");
        assert!(project(&old).unwrap_err().contains("2021.3"));
        assert!(project(&dir.0).unwrap_err().contains("ProjectVersion.txt"));
        std::fs::remove_dir_all(game.join("Assets")).unwrap();
        assert!(project(&game).unwrap_err().contains("Assets"));
        std::fs::create_dir_all(game.join("Assets")).unwrap();
        let home = dir.0.join("home");
        let hub = home.join("Library/Application Support/UnityHub");
        std::fs::create_dir_all(&hub).unwrap();
        let listed = json!({"schema_version": "v1", "data": {
            game.display().to_string(): {"path": game.display().to_string(), "title": "Gioco"},
            old.display().to_string(): {"path": old.display().to_string()},
            "/missing": {"path": "/missing"}}});
        std::fs::write(hub.join("projects-v1.json"), listed.to_string()).unwrap();
        let found: Vec<String> = hub_projects(&home).iter().map(|p| p.name.clone()).collect();
        assert_eq!(found, ["Gioco"]);
        assert!(hub_projects(&dir.0.join("nobody")).is_empty());
    }

    #[test]
    fn the_package_line_goes_in_with_a_backup_and_comes_out_leaving_the_rest_as_it_was() {
        let dir = scratch("manifest");
        let layout = Layout { root: dir.0.join("connectors/unity") };
        std::fs::create_dir_all(&layout.root).unwrap();
        std::fs::write(layout.receipt(), "{}").unwrap();
        let game = project(&fake_project(&dir.0, "Gioco", "6000.2.1f1", MANIFEST)).unwrap();
        add_to_project(&layout, &game).unwrap();
        let text = std::fs::read_to_string(game.manifest()).unwrap();
        let value: Value = serde_json::from_str(&text).unwrap();
        let keys: Vec<&String> = value["dependencies"].as_object().unwrap().keys().collect();
        assert_eq!(keys, ["com.unity.ugui", "com.unity.modules.ai", PACKAGE_ID], "the person's order kept, ours last");
        assert_eq!(value["dependencies"][PACKAGE_ID], json!(format!("file:{}", layout.package().display())));
        assert_eq!(value["scopedRegistries"], json!([]));
        let backups: Vec<_> = std::fs::read_dir(layout.backups()).unwrap().flatten().collect();
        assert_eq!(backups.len(), 1);
        assert_eq!(std::fs::read_to_string(backups[0].path()).unwrap(), MANIFEST);
        assert_eq!(layout.projects(), [game.path.display().to_string()]);
        add_to_project(&layout, &game).unwrap();
        assert_eq!(std::fs::read_to_string(game.manifest()).unwrap(), text, "twice is once");
        uninstall(&layout).unwrap();
        assert_eq!(std::fs::read_to_string(game.manifest()).unwrap(), MANIFEST, "the line out, the rest as it was");
        assert!(!layout.root.exists());
    }

    #[test]
    fn a_manifest_or_packages_folder_that_is_a_link_is_never_written() {
        let dir = scratch("links");
        let layout = Layout { root: dir.0.join("connectors/unity") };
        let game = fake_project(&dir.0, "Gioco", "6000.2.1f1", MANIFEST);
        let elsewhere = dir.0.join("elsewhere.json");
        std::fs::write(&elsewhere, MANIFEST).unwrap();
        std::fs::remove_file(game.join("Packages/manifest.json")).unwrap();
        std::os::unix::fs::symlink(&elsewhere, game.join("Packages/manifest.json")).unwrap();
        assert!(project(&game).unwrap_err().contains("file normale"));
        // Checked again when writing, if it became a link after the choice.
        let other = fake_project(&dir.0, "Altro", "6000.2.1f1", MANIFEST);
        let chosen = project(&other).unwrap();
        std::fs::remove_file(other.join("Packages/manifest.json")).unwrap();
        std::os::unix::fs::symlink(&elsewhere, other.join("Packages/manifest.json")).unwrap();
        assert!(add_to_project(&layout, &chosen).unwrap_err().contains("non è un file normale"));
        assert_eq!(std::fs::read_to_string(&elsewhere).unwrap(), MANIFEST, "the link's target untouched");
        let names: Vec<String> = std::fs::read_dir(other.join("Packages")).unwrap().map(|e| e.unwrap().file_name().to_string_lossy().into_owned()).collect();
        assert_eq!(names, ["manifest.json"], "no temporary file left");
    }

    #[test]
    fn a_package_the_person_installed_another_way_is_left_alone() {
        let dir = scratch("theirs");
        let layout = Layout { root: dir.0.join("connectors/unity") };
        let theirs = MANIFEST.replace("\"com.unity.ugui\"", &format!("\"{PACKAGE_ID}\": \"https://github.com/CoplayDev/unity-mcp.git?path=/MCPForUnity\",\n    \"com.unity.ugui\""));
        let game = project(&fake_project(&dir.0, "Gioco", "6000.2.1f1", &theirs)).unwrap();
        assert!(add_to_project(&layout, &game).unwrap_err().contains("non lo sostituisce"));
        remove_from_project(&layout, &game.path).unwrap();
        assert_eq!(std::fs::read_to_string(game.manifest()).unwrap(), theirs);
        assert!(!layout.backups().exists());
    }

    #[test]
    fn a_wrong_download_writes_nothing() {
        let dir = scratch("wrong");
        let layout = Layout { root: dir.0.join("connectors/unity") };
        let game = project(&fake_project(&dir.0, "Gioco", "6000.2.1f1", MANIFEST)).unwrap();
        let asked = std::cell::RefCell::new(Vec::new());
        let fetch = |url: &str| -> Result<Vec<u8>, String> {
            asked.borrow_mut().push(url.to_string());
            Ok(b"not it".to_vec())
        };
        let error = install(&game, &layout, &dir.0, &fetch).unwrap_err();
        assert!(error.contains("non corrisponde alla versione fissata"), "{error}");
        assert_eq!(asked.borrow().as_slice(), [SOURCE_URL], "stops at the first wrong file");
        assert!(!layout.root.exists());
        assert_eq!(std::fs::read_to_string(game.manifest()).unwrap(), MANIFEST, "the project is untouched");
    }

    fn tar_gz(dir: &Path, files: &[(&str, &str)]) -> Vec<u8> {
        let src = dir.join("tar-src");
        for (path, text) in files {
            let file = src.join(path);
            std::fs::create_dir_all(file.parent().unwrap()).unwrap();
            std::fs::write(file, text).unwrap();
        }
        let out = dir.join("source.tar.gz");
        assert!(earendel_child::command("/usr/bin/tar").arg("-czf").arg(&out).arg("-C").arg(&src).arg("unity-mcp-10.3.0").status().unwrap().success());
        std::fs::read(out).unwrap()
    }

    fn zip(dir: &Path, name: &str, files: &[(&str, &str)]) -> Vec<u8> {
        let src = dir.join(format!("zip-{name}"));
        for (path, text) in files {
            let file = src.join(path);
            std::fs::create_dir_all(file.parent().unwrap()).unwrap();
            std::fs::write(file, text).unwrap();
        }
        let out = dir.join(name);
        let names: Vec<&str> = files.iter().map(|(p, _)| *p).collect();
        assert!(earendel_child::command("/usr/bin/zip").arg("-q").arg(&out).args(&names).current_dir(&src).status().unwrap().success());
        std::fs::read(out).unwrap()
    }

    #[test]
    fn the_layout_takes_the_package_folder_and_the_importable_files_of_each_wheel() {
        let dir = scratch("layout");
        let layout = Layout { root: dir.0.join("connectors/unity") };
        let home = dir.0.join("home");
        let source = tar_gz(&dir.0, &[("unity-mcp-10.3.0/MCPForUnity/package.json", "{}"), ("unity-mcp-10.3.0/MCPForUnity/Editor/A.cs", "class A {}"), ("unity-mcp-10.3.0/Server/main.py", "not this")]);
        let server = zip(&dir.0, "server.whl", &[("main.py", "def main(): pass\n"), ("core/__init__.py", ""), ("mcpforunityserver-10.3.0.dist-info/METADATA", "m")]);
        let other = zip(&dir.0, "other.whl", &[("other/__init__.py", ""), ("other-1.0.data/scripts/run", "#!/bin/sh\n")]);
        let downloads = vec![("s".to_string(), source), ("a/server.whl".to_string(), server), ("b/other.whl".to_string(), other)];
        lay_out(&layout, &downloads, &home).unwrap();
        assert!(layout.package().join("package.json").is_file() && layout.package().join("Editor/A.cs").is_file());
        assert!(!layout.root.join("Server").exists(), "only the package folder of the archive");
        assert!(layout.deps().join("main.py").is_file() && layout.deps().join("core/__init__.py").is_file() && layout.deps().join("other/__init__.py").is_file());
        assert!(!layout.deps().join("other-1.0.data").exists(), "no wheel scripts");
        assert_eq!(std::fs::read_link(layout.work().join(".unity-mcp")).unwrap(), home.join(".unity-mcp"));
        assert_eq!(std::fs::read_to_string(layout.launcher()).unwrap(), LAUNCHER);
        let names: Vec<String> = std::fs::read_dir(&layout.root).unwrap().map(|e| e.unwrap().file_name().to_string_lossy().into_owned()).collect();
        assert!(!names.iter().any(|n| n.starts_with(".install-")), "{names:?}");
    }

    #[test]
    fn the_plan_names_the_project_and_its_manifest_and_follows_the_choice() {
        let home = Path::new("/Users/x");
        let app = Found { app: &super::super::APPS[1], path: PathBuf::from("/Applications/Unity/Hub/Editor/6000.2.1f1/Unity.app"), version: "6000.2.1f1".into() };
        let game = Project { path: home.join("Giochi/Gioco"), name: "Gioco".into(), editor: "6000.2.1f1".into() };
        let root = home.join("Library/Application Support/Earendel/connectors/unity");
        let first = plan(&app, &game, &root, home, false);
        let text = first.steps.join("\n");
        for needle in ["MCP for Unity 10.3.0", "MIT", "71 pacchetti", "SHA-256", "~/Giochi/Gioco/Packages/manifest.json", "~/Library/Application Support/Earendel/connectors/unity/backups", "6400–6499", "telemetria", "Disinstalla"] {
            assert!(text.contains(needle), "{needle}: {text}");
        }
        assert!(first.then.join("\n").contains("Stdio"));
        let again = plan(&app, &game, &root, home, true);
        assert!(!again.steps.join("\n").contains("Scarica"), "with the server in place only the project changes");
        let other = Project { path: home.join("Giochi/Altro"), name: "Altro".into(), ..game.clone() };
        assert_ne!(plan(&app, &other, &root, home, false).token(), first.token(), "the token is for this project");
    }

    #[test]
    fn the_server_gets_its_own_home_unitys_port_files_and_telemetry_off() {
        let layout = Layout { root: PathBuf::from("/S/connectors/unity") };
        let env = env(&layout, Path::new("/Users/x"));
        let get = |k: &str| env.iter().find(|(n, _)| n == k).map(|(_, v)| v.as_str());
        assert_eq!(get("HOME"), Some("/S/connectors/unity/work"));
        assert_eq!(get("UNITY_MCP_STATUS_DIR"), Some("/Users/x/.unity-mcp"));
        assert_eq!(get("UNITY_MCP_TRANSPORT"), Some("stdio"));
        for key in ["DISABLE_TELEMETRY", "UNITY_MCP_DISABLE_TELEMETRY", "MCP_DISABLE_TELEMETRY"] {
            assert_eq!(get(key), Some("true"), "{key}");
        }
        assert_eq!(args(&layout), ["-I", "-B", "/S/connectors/unity/run.py", "/S/connectors/unity/deps"]);
    }
}
