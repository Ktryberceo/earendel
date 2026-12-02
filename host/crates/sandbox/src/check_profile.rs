//! Names crossing the job, sandbox, journal, and model-facing check APIs.
//! A recipe uses one profile with its project-defined step in the separate path field.

macro_rules! check_profiles {
    ($( $variant:ident => $name:literal ),+ $(,)?) => {
        #[derive(Clone, Copy, Debug, Eq, PartialEq, serde::Serialize, serde::Deserialize)]
        pub enum CheckProfile {
            $( #[serde(rename = $name)] $variant, )+
        }

        impl CheckProfile {
            pub const fn as_str(self) -> &'static str {
                match self { $(Self::$variant => $name,)+ }
            }

            pub fn from_name(name: &str) -> Option<Self> {
                match name { $($name => Some(Self::$variant),)+ _ => None }
            }
        }
    };
}

check_profiles! {
    NodeCheck => "node_check",
    NodeTest => "node_test",
    PythonCheck => "python_check",
    PythonTest => "python_test",
    RustBuild => "rust_build",
    RustTest => "rust_test",
    CargoBuild => "cargo_build",
    CargoTest => "cargo_test",
    ScriptSyntax => "script_syntax",
    ShellCheck => "shell_check",
    ShellTest => "shell_test",
    LaunchGui => "launch_gui",
    LaunchCli => "launch_cli",
    Diagnose => "diagnose",
    CheckWeb => "check_web",
    CheckStaticFile => "check_static_file",
    CheckMedia => "check_media",
    Recipe => "recipe",
    SqliteMigrate => "sqlite_migrate",
}

impl CheckProfile {
    /// Offered in this order in the tool schema and in an unsupported-profile response.
    pub const TOOL: [Self; 10] = [
        Self::NodeCheck,
        Self::NodeTest,
        Self::PythonCheck,
        Self::PythonTest,
        Self::RustBuild,
        Self::RustTest,
        Self::CargoBuild,
        Self::CargoTest,
        Self::ShellCheck,
        Self::ShellTest,
    ];

    pub const fn names<const N: usize>(profiles: [Self; N]) -> [&'static str; N] {
        let mut names = [""; N];
        let mut i = 0;
        while i < N {
            names[i] = profiles[i].as_str();
            i += 1;
        }
        names
    }
}

#[cfg(test)]
mod tests {
    use super::CheckProfile;

    #[test]
    fn wire_names_are_exact_and_round_trip() {
        let names = [
            "node_check",
            "node_test",
            "python_check",
            "python_test",
            "rust_build",
            "rust_test",
            "cargo_build",
            "cargo_test",
            "shell_check",
            "shell_test",
            "script_syntax",
            "launch_gui",
            "launch_cli",
            "diagnose",
            "check_web",
            "check_static_file",
            "check_media",
            "recipe",
            "sqlite_migrate",
        ];
        assert_eq!(CheckProfile::names(CheckProfile::TOOL), names[..10]);
        assert_eq!(
            crate::workspace::PROFILES,
            [
                "rust_build",
                "rust_test",
                "cargo_build",
                "cargo_test",
                "python_check",
                "python_test",
                "node_check",
                "node_test",
                "launch_gui",
                "launch_cli",
                "diagnose",
            ]
        );
        assert_eq!(
            crate::workspace::LOOPBACK_PROFILES,
            ["python_test", "node_test"]
        );
        assert_eq!(
            crate::workspace::CHILD_PROFILES,
            ["python_test", "node_test", "launch_cli"]
        );
        for name in names {
            let profile = CheckProfile::from_name(name).unwrap();
            let wire = format!("\"{name}\"");
            assert_eq!(profile.as_str(), name);
            assert_eq!(serde_json::to_string(&profile).unwrap(), wire);
            assert_eq!(
                serde_json::from_str::<CheckProfile>(&wire).unwrap(),
                profile
            );
        }
        for unknown in ["", "Shell_Test", "test", "recipe_step", " web_check"] {
            assert_eq!(CheckProfile::from_name(unknown), None);
        }
    }
}
