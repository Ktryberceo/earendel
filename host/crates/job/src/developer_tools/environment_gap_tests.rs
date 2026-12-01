use super::*;

#[test]
fn test_the_call_limit_the_host_enforces_is_the_one_it_states() {
    // test_developer_tools.ToolLoopTests: the prompt said "a few" calls, the host refused the fifth.
    let stated = format!("at most {MAX_CALLS_PER_TURN} tool calls that change or run something (and up to {MAX_READS_PER_TURN} reads) per turn, and none after finish");
    assert!(TOOL_INSTRUCTION.contains(&stated), "{stated}");
    assert_eq!(ToolsConfig::default().max_calls_per_turn, MAX_CALLS_PER_TURN);
}

/// Audit 2026-11-29: the opening said «offline» and «libraries come from the offline mirror» while
/// web_search and read_web_page were offered, and the open terminal changed only its wall sentence.
/// With the web tools the opening says what they reach and what does not; with the open terminal
/// the libraries and the workspace are described as they are (downloads work).
#[test]
fn the_opening_says_what_reaches_the_internet() {
    let web = instruction_with(TOOL_INSTRUCTION, "protected", true);
    assert!(web.contains(WEB_LINE_CLOSED) && !web.contains(WEB_LINE_OPEN), "{web}");
    assert_eq!(instruction_with(TOOL_INSTRUCTION, "protected", false), TOOL_INSTRUCTION, "no web tools: as before");
    let open = instruction_with(TOOL_INSTRUCTION, "open", true);
    assert!(open.contains(WEB_LINE_OPEN) && !open.contains("offline project workspace"), "{open}");
    // Founder decision 2026-11-30: the ordinary commands, no registry or mirror to explain.
    assert!(open.contains("npm install NAME") && open.contains("cargo add NAME"), "the libraries as they are: {open}");
    assert!(!open.contains("dependencies only from"), "{open}");
    // The brief of an open terminal says downloads work.
    let brief = crate::developer_brief::brief_messages_for(&json!("Write a CSV parser."), &json!("python"), &Value::Null, None, true).unwrap();
    // 2026-11-30: the ordinary command, not the mirror.
    assert!(brief.to_string().contains("pip install"), "{brief}");
    let closed = crate::developer_brief::brief_messages_for(&json!("Write a CSV parser."), &json!("python"), &Value::Null, None, false).unwrap();
    assert!(!closed.to_string().contains("pip install"));
}

/// Review 2026-11-29: the role line said «a local, offline project workspace» at the protected level,
/// whose terminal reaches the package registries, and a subagent read «There is no network» at every
/// level. Each level reads what is true for it: offline only at strict.
#[test]
fn every_text_about_the_terminal_says_what_is_true_for_its_level() {
    for level in ["protected", "ask", "open"] {
        let text = instruction_with(TOOL_INSTRUCTION, level, true);
        assert!(text.contains("working in a local project workspace") && !text.contains("offline project workspace"), "{level}: {text}");
    }
    assert!(instruction_for(TOOL_INSTRUCTION, "strict").contains("working in a local, offline project workspace"));
    let subagent = |level: &str| {
        let (place, network) = subagent_place(level);
        crate::developer_subagent::INSTRUCTION.replace("{place}", place).replace("{network}", network)
    };
    assert!(subagent("protected").contains("reach only the package registries") && !subagent("protected").contains("offline"));
    assert!(subagent("open").contains("with the network") && !subagent("open").contains("offline"));
    assert!(subagent("strict").contains("offline project workspace") && subagent("strict").contains("There is no network."));
    assert!(!crate::developer_subagent::INSTRUCTION.contains("offline") && crate::developer_subagent::INSTRUCTION.contains("{network}"));
}

/// Founder decision 2026-11-26: the job is told the terminal it really has. The protected one is
/// a normal terminal closed outside the project; the open one has no wall, and no text still
/// says «writes only in build/».
/// Founder decision 2026-11-29: the open terminal (now the default) is the person's own; its
/// opening says so, and python3 is the Mac's own there. Each swapped passage is really in one of
/// the instructions, so no swap is silently lost when a text changes.
#[test]
fn every_open_passage_is_found_and_python_is_the_macs_own() {
    for (closed, _) in OPEN_PASSAGES {
        assert!(TOOL_INSTRUCTION.contains(closed) || NO_SHELL_INSTRUCTION.contains(closed), "{closed}");
    }
    let open = instruction_for(TOOL_INSTRUCTION, "open");
    // 2026-11-30: the venv is one the model makes, as a developer would.
    assert!(open.contains("python3 -m venv .venv") && !open.contains("one Python, the project's own"), "{open}");
    assert!(open.contains("the Mac's own terminal, the person's") && !open.contains("The person opened this terminal"), "{open}");
    assert_eq!(instruction_for(TOOL_INSTRUCTION, "protected"), TOOL_INSTRUCTION, "protected unchanged");
}

/// Live 2026-11-30: a job asked for a script that backs up a folder of the person's into a zip
/// tried it on their real 40 GB folder, was stopped after 10 minutes, left a 14 GB file behind and
/// said nothing partial was left. The open terminal reaches the person's folders: a program that
/// acts on them is tried on a sample made in the project, and the delivery says what ran.
#[test]
fn the_open_terminal_tries_programs_on_a_sample_not_the_persons_folders() {
    let open = instruction_for(TOOL_INSTRUCTION, "open");
    assert!(open.contains("small sample folder you make inside the project, never on the real ones"), "{open}");
    // What it did not run goes in finish's own field, which the delivery lists among its facts.
    assert!(open.contains("say in finish's not_run what you did not run"), "{open}");
    // The person's attached files are copies in the project (build/in/): those are still run on.
    assert!(open.contains("own folders or files outside the project"), "{open}");
    assert!(REAL_INPUT_REQUIRED_NOTE.contains("build/in/"), "attachments are inside the project");
}

#[test]
fn the_instruction_describes_the_terminal_of_the_level() {
    assert!(TOOL_INSTRUCTION.contains(TERMINAL_WALL), "the wall sentence is in the instruction");
    assert_eq!(instruction_for(TOOL_INSTRUCTION, "protected"), TOOL_INSTRUCTION);
    assert_eq!(instruction_for(TOOL_INSTRUCTION, "ask"), TOOL_INSTRUCTION);
    let open = instruction_for(TOOL_INSTRUCTION, "open");
    assert!(open.contains(TERMINAL_OPEN) && !open.contains("is closed"), "{open}");
    // Founder, 2026-11-29: tools download from the official registries; the strict sandbox has no
    // proxy and is told so.
    assert!(TOOL_INSTRUCTION.contains(TERMINAL_LIBRARIES) && TERMINAL_WALL.contains("registry.npmjs.org"));
    let strict = instruction_for(TOOL_INSTRUCTION, "strict");
    assert!(strict.contains(TERMINAL_WALL_STRICT), "{strict}");
    for (now, before) in STRICT_PASSAGES {
        assert!(TOOL_INSTRUCTION.contains(now) && strict.contains(before) && !strict.contains(now), "{now}");
    }
    assert!(!strict.contains("pypi.org") && !strict.contains("download from the official registries") && !strict.contains("crates.io"), "{strict}");
    let run_command = tools().as_array().unwrap().iter().find(|t| t["function"]["name"] == "run_command").unwrap()["function"]["description"].as_str().unwrap().to_string();
    for text in [TOOL_INSTRUCTION, run_command.as_str()] {
        assert!(!text.contains("only in build/") && text.contains("anywhere in the project") && text.contains("pytest") && text.contains("cargo"), "{text}");
    }
}

#[test]
fn the_actor_context_accepts_only_powers_of_two_in_range() {
    // test_environment_gaps.ContextSwitch: '', '131072', '100000', 'x'. Anything else is 262144,
    // the minimum for every service (founder decision 2026-10-29).
    assert_eq!(context_tokens(None), 262144);
    assert_eq!(context_tokens(Some("")), 262144);
    assert_eq!(context_tokens(Some("131072")), 131072);
    assert_eq!(context_tokens(Some(" 262_144\n")), 262144);
    assert_eq!(context_tokens(Some("100000")), 262144);
    assert_eq!(context_tokens(Some("x")), 262144);
    assert_eq!(context_tokens(Some("16384")), 262144);
    assert_eq!(context_tokens(Some("524288")), 262144);
    assert_eq!(context_tokens(Some("+32768")), 32768);
}

#[test]
fn g_format_matches_python() {
    for (x, want) in [(31.0, "31"), (8.5, "8.5"), (0.000012, "1.2e-05"), (1234567.0, "1.23457e+06"), (0.0001, "0.0001"),
        (123456.0, "123456"), (100000.0, "100000"), (1e16, "1e+16"), (-2.5, "-2.5"), (0.0, "0")]
    {
        assert_eq!(g_format(x), want, "{x}");
    }
}

#[test]
fn a_swatch_border_is_not_a_swatch() {
    let frames = vec![json!({"t": 0.5, "items": [
        {"rect": [10, 40, 24, 24], "color": [0.5, 0.5, 0.5]}, {"rect": [12, 42, 20, 20], "color": [1, 0, 0]},
        {"rect": [50, 40, 24, 24], "color": [0.5, 0.5, 0.5]}, {"rect": [52, 42, 20, 20], "color": [0, 0, 1]}]})];
    let rows = frame_timeline(&frames, 8).unwrap();
    assert_eq!(rows[0]["swatches"], json!(2));
    assert_eq!(rows[0]["sample_colors"], json!(["#0000ff", "#ff0000"]));
}

#[test]
fn runs_app_finds_build_app_as_a_word() {
    assert!(runs_app("build/app a b"));
    assert!(runs_app("cat x | build/app"));
    assert!(!runs_app("ls build/apps"));
    assert!(!runs_app("mybuild/app"));
}
