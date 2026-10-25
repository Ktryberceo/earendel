//! The `argparse` behaviour of `backup-state.py` and `check-backup.py` (long options with one
//! value, `--opt=value`, unique-prefix abbreviations, `-h`), with CPython 3.12's messages, exit
//! status 2 for errors and the usage/help texts it prints at the default 80-column width.

/// One `--name VALUE` option.
pub struct Opt {
    pub name: &'static str,
    pub required: bool,
    pub default: Option<&'static str>,
}

pub struct Parser {
    pub prog: &'static str,
    pub usage: &'static str,
    pub help: &'static str,
    pub options: &'static [Opt],
}

/// What `parse_args` decided: the values, or the exit (status, stdout, stderr) argparse makes.
pub enum Parsed {
    Values(Vec<(&'static str, Option<String>)>),
    Exit(i32, String, String),
}

impl Parser {
    fn error(&self, message: &str) -> Parsed {
        Parsed::Exit(2, String::new(), format!("{}{}: error: {message}\n", self.usage, self.prog))
    }

    /// `parser.parse_args(args)`.
    pub fn parse(&self, args: &[String]) -> Parsed {
        let longs: Vec<&str> = std::iter::once("--help").chain(self.options.iter().map(|o| o.name)).collect();
        // Classify every argument first (ambiguous prefixes fail here, before anything runs).
        enum Kind {
            Opt(String, Option<String>),
            Unknown(String),
            Value(String),
        }
        let negative = |s: &str| {
            let re = pycompat::pyre!(r"^-\d+$|^-\d*\.\d+$");
            re.is_match(s)
        };
        let mut kinds: Vec<Kind> = Vec::new();
        let mut rest_positional = false;
        for arg in args {
            if rest_positional {
                kinds.push(Kind::Value(arg.clone()));
                continue;
            }
            if arg == "--" {
                rest_positional = true;
                continue;
            }
            // `_parse_optional`
            if arg.is_empty() || !arg.starts_with('-') {
                kinds.push(Kind::Value(arg.clone()));
                continue;
            }
            if arg == "-h" || longs.contains(&arg.as_str()) {
                kinds.push(Kind::Opt(if arg == "-h" { "--help".into() } else { arg.clone() }, None));
                continue;
            }
            if arg.len() == 1 {
                kinds.push(Kind::Value(arg.clone()));
                continue;
            }
            if let Some((h, v)) = arg.split_once('=') {
                if h == "-h" || longs.contains(&h) {
                    kinds.push(Kind::Opt(if h == "-h" { "--help".into() } else { h.to_string() }, Some(v.to_string())));
                    continue;
                }
            }
            if arg.starts_with("--") {
                let (prefix, explicit) = match arg.split_once('=') {
                    Some((h, v)) => (h, Some(v.to_string())),
                    None => (arg.as_str(), None),
                };
                let matches: Vec<&str> = longs.iter().copied().filter(|l| l.starts_with(prefix)).collect();
                if matches.len() > 1 {
                    return self.error(&format!("ambiguous option: {arg} could match {}", matches.join(", ")));
                }
                if let Some(m) = matches.first() {
                    kinds.push(Kind::Opt(m.to_string(), explicit));
                    continue;
                }
            } else if let Some(tail) = arg.strip_prefix("-h") {
                // `-hX`: the single-dash -h with an attached argument.
                return self.error(&format!("argument -h/--help: ignored explicit argument '{tail}'"));
            }
            if negative(arg) || arg.contains(' ') {
                kinds.push(Kind::Value(arg.clone()));
                continue;
            }
            kinds.push(Kind::Unknown(arg.clone()));
        }
        let mut values: Vec<(&'static str, Option<String>)> = self.options.iter().map(|o| (o.name, o.default.map(str::to_string))).collect();
        let mut seen: Vec<&str> = Vec::new();
        let mut extras: Vec<String> = Vec::new();
        let mut i = 0;
        while i < kinds.len() {
            match &kinds[i] {
                Kind::Opt(name, explicit) if name == "--help" => {
                    if explicit.is_some() {
                        return self.error(&format!("argument -h/--help: ignored explicit argument '{}'", explicit.clone().unwrap_or_default()));
                    }
                    return Parsed::Exit(0, self.help.to_string(), String::new());
                }
                Kind::Opt(name, explicit) => {
                    let value = match explicit {
                        Some(v) => v.clone(),
                        None => match kinds.get(i + 1) {
                            Some(Kind::Value(v)) => {
                                i += 1;
                                v.clone()
                            }
                            _ => return self.error(&format!("argument {name}: expected one argument")),
                        },
                    };
                    if let Some(slot) = values.iter_mut().find(|(n, _)| n == name) {
                        slot.1 = Some(value);
                    }
                    if let Some(o) = self.options.iter().find(|o| o.name == name) {
                        seen.push(o.name);
                    }
                }
                Kind::Unknown(a) | Kind::Value(a) => extras.push(a.clone()),
            }
            i += 1;
        }
        let missing: Vec<&str> = self.options.iter().filter(|o| o.required && !seen.contains(&o.name)).map(|o| o.name).collect();
        if !missing.is_empty() {
            return self.error(&format!("the following arguments are required: {}", missing.join(", ")));
        }
        if !extras.is_empty() {
            return self.error(&format!("unrecognized arguments: {}", extras.join(" ")));
        }
        Parsed::Values(values)
    }
}

/// The value of `name` after a successful parse.
pub fn value<'a>(values: &'a [(&'static str, Option<String>)], name: &str) -> Option<&'a str> {
    values.iter().find(|(n, _)| *n == name).and_then(|(_, v)| v.as_deref())
}

/// Print an argparse exit and return its status.
pub fn exit(code: i32, out: &str, err: &str) -> i32 {
    use std::io::Write;
    let _ = std::io::stdout().write_all(out.as_bytes());
    let _ = std::io::stderr().write_all(err.as_bytes());
    code
}
