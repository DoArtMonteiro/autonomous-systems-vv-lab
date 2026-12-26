//! Pasta onde o motor lê o perfil e a aprovação. Sai só do local do próprio executável, nunca do
//! ambiente nem dos argumentos. O lançador `desktop/horizonte28.py` aplica a mesma regra.
use std::ffi::OsStr;
use std::os::windows::fs::MetadataExt;
use std::path::{Path, PathBuf};
use std::sync::OnceLock;

const DEVELOPMENT: &str = "D:/Dev/BuildCache/vv-play/m32";
/// Só o módulo instalado tem este ficheiro na pasta acima de `engine/`.
const MARKER: &str = "vv-horizon-module.json";
const REPARSE_POINT: u32 = 0x400;

/// A raiz usada por `permit`, calculada uma vez por processo.
pub struct Root;

impl AsRef<OsStr> for Root {
    fn as_ref(&self) -> &OsStr {
        static FOUND: OnceLock<PathBuf> = OnceLock::new();
        FOUND
            .get_or_init(|| {
                std::env::current_exe().map_or_else(|_| DEVELOPMENT.into(), |exe| resolve(&exe))
            })
            .as_os_str()
    }
}

/// `<X>/horizon` se o executável está em `<X>/modules/horizon/<versão>/engine/` de um módulo.
/// Em qualquer outro caso, a raiz de desenvolvimento.
fn resolve(exe: &Path) -> PathBuf {
    module(exe).unwrap_or_else(|| DEVELOPMENT.into())
}

fn module(exe: &Path) -> Option<PathBuf> {
    fn named<'a>(path: &'a Path, name: &str) -> Option<&'a Path> {
        (path.file_name()? == name).then_some(path)
    }
    let engine = named(exe.parent()?, "engine")?;
    let package = engine.parent()?;
    let horizon = named(package.parent()?, "horizon")?;
    let data = named(horizon.parent()?, "modules")?.parent()?;
    // Sem seguir ligações: um marcador que seja pasta ou ligação não conta.
    let marker = std::fs::symlink_metadata(package.join(MARKER)).ok()?;
    (marker.is_file() && marker.file_attributes() & REPARSE_POINT == 0)
        .then(|| data.join("horizon"))
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::fs;

    /// Disposições partilhadas com o teste do lançador em `scripts/cinematic/m28/offline.py`.
    const LAYOUTS: &str = include_str!("../../../scripts/cinematic/m28/root_layouts.json");

    struct Scratch(PathBuf);

    impl Scratch {
        fn new(name: &str) -> Self {
            let folder =
                std::env::temp_dir().join(format!("vv-horizon-root-{}-{name}", std::process::id()));
            fs::create_dir_all(&folder).unwrap();
            Self(folder)
        }
    }

    impl Drop for Scratch {
        fn drop(&mut self) {
            let _ = fs::remove_dir_all(&self.0);
        }
    }

    #[test]
    fn the_engine_root_follows_the_shared_layouts() {
        let cases: Vec<serde_json::Value> = serde_json::from_str(LAYOUTS).unwrap();
        assert!(!cases.is_empty());
        for (index, case) in cases.iter().enumerate() {
            let text = |key: &str| case[key].as_str().unwrap();
            let data = Scratch::new(&index.to_string());
            let package = data.0.join(text("package"));
            fs::create_dir_all(&package).unwrap();
            match text("marker") {
                "file" => fs::write(package.join(MARKER), "{}").unwrap(),
                "folder" => fs::create_dir(package.join(MARKER)).unwrap(),
                "none" => {}
                other => panic!("unknown marker {other}"),
            }
            let expected = match text("engine_root") {
                "module" => data.0.join("horizon"),
                "development" => PathBuf::from(DEVELOPMENT),
                other => panic!("unknown root {other}"),
            };
            let exe = package.join(text("engine")).join("vv-horizon.exe");
            assert_eq!(resolve(&exe), expected, "{}", text("case"));
        }
    }

    #[test]
    fn a_linked_marker_is_not_a_module() {
        let data = Scratch::new("link");
        let package = data.0.join("modules/horizon/0.1.0");
        fs::create_dir_all(&package).unwrap();
        let target = data.0.join("marker.json");
        fs::write(&target, "{}").unwrap();
        if let Err(error) = std::os::windows::fs::symlink_file(&target, package.join(MARKER)) {
            // Sem o modo de programador o Windows recusa criar a ligação (erro 1314).
            assert_eq!(error.raw_os_error(), Some(1314), "{error}");
            eprintln!("LINK CASE NOT EXERCISED: this account cannot create symbolic links");
            return;
        }
        let exe = package.join("engine/vv-horizon.exe");
        assert_eq!(resolve(&exe), PathBuf::from(DEVELOPMENT));
        eprintln!("LINK CASE EXERCISED");
    }

    #[test]
    fn a_test_executable_uses_the_development_root() {
        assert_eq!(AsRef::<OsStr>::as_ref(&Root), OsStr::new(DEVELOPMENT));
    }
}
