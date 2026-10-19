use std::env;
use std::io::{self, Read};
use std::process;

/// Simulates one replacement algorithm over the reference string.
///
/// `pick_victim` receives the current frame contents (in index order), the
/// history of references up to and including the current one, and the future
/// references (after the current one), and must return the index of the frame
/// to evict.
fn simulate(
    frames: usize,
    refs: &[usize],
    name: &str,
    pick_victim: &dyn Fn(&[Option<usize>], &[usize], &[usize]) -> usize,
) -> (usize, Vec<String>) {
    let mut frame: Vec<Option<usize>> = vec![None; frames];
    let mut faults = 0usize;
    let mut trace = Vec::with_capacity(refs.len());

    for (i, &page) in refs.iter().enumerate() {
        let hit = frame.iter().any(|&f| f == Some(page));
        let is_fault = !hit;
        if is_fault {
            faults += 1;
            let idx = match frame.iter().position(|&f| f.is_none()) {
                Some(idx) => idx,
                None => pick_victim(&frame, &refs[..=i], &refs[i + 1..]),
            };
            frame[idx] = Some(page);
        }
        let content: Vec<String> = frame
            .iter()
            .map(|f| match f {
                Some(p) => p.to_string(),
                None => "-".to_string(),
            })
            .collect();
        trace.push(format!(
            "{} {} {} {} {}",
            name,
            i + 1,
            page,
            if is_fault { "F" } else { "H" },
            content.join(" ")
        ));
    }

    (faults, trace)
}

/// FIFO: evict the page that has been in memory the longest, i.e. the one
/// loaded by the earliest reference in the history.
fn fifo_victim(frame: &[Option<usize>], history: &[usize], _rest: &[usize]) -> usize {
    let mut loaded_at: Vec<(usize, usize)> = Vec::new();
    for (idx, &f) in frame.iter().enumerate() {
        if let Some(page) = f {
            let at = history.iter().position(|&p| p == page).unwrap();
            loaded_at.push((at, idx));
        }
    }
    // Oldest load = smallest load index; ties broken by lowest frame index.
    loaded_at.sort_by_key(|&(at, idx)| (at, idx));
    loaded_at[0].1
}

/// LRU: evict the page used least recently (every reference counts as use).
fn lru_victim(frame: &[Option<usize>], history: &[usize], _rest: &[usize]) -> usize {
    let mut last_used: Vec<(usize, usize)> = Vec::new();
    for (idx, &f) in frame.iter().enumerate() {
        if let Some(page) = f {
            let at = history.iter().rposition(|&p| p == page).unwrap();
            last_used.push((at, idx));
        }
    }
    // Least recently used = smallest "last use" index (furthest in the past).
    last_used.sort_by_key(|&(at, idx)| (at, idx));
    last_used[0].1
}

/// OPT (Belady): evict the page whose next use is furthest in the future.
/// Ties (including "never used again") broken by lowest frame index.
fn opt_victim(frame: &[Option<usize>], _history: &[usize], rest: &[usize]) -> usize {
    let mut next_use: Vec<(usize, usize)> = Vec::new();
    for (idx, &f) in frame.iter().enumerate() {
        if let Some(page) = f {
            let at = rest.iter().position(|&p| p == page).unwrap_or(usize::MAX);
            next_use.push((at, idx));
        }
    }
    // Furthest next use = largest `at`; ties broken by lowest frame index.
    next_use.sort_by_key(|&(at, idx)| (std::cmp::Reverse(at), idx));
    next_use[0].1
}

fn parse_frames(arg: &str) -> Result<usize, String> {
    let s = arg.trim();
    if s.is_empty() {
        return Err("numero di frame mancante".to_string());
    }
    let n: usize = s
        .parse()
        .map_err(|_| "numero di frame non valido".to_string())?;
    if n == 0 {
        return Err("numero di frame deve essere >= 1".to_string());
    }
    Ok(n)
}

fn parse_refs(input: &str) -> Result<Vec<usize>, String> {
    let mut refs = Vec::new();
    for tok in input.split_whitespace() {
        let t = tok.trim();
        if t.is_empty() {
            continue;
        }
        let p: usize = t
            .parse()
            .map_err(|_| format!("pagina non valida: '{}'", t))?;
        refs.push(p);
    }
    Ok(refs)
}

fn run() -> Result<(), String> {
    let args: Vec<String> = env::args().collect();
    if args.len() < 2 {
        return Err("manca il numero di frame".to_string());
    }
    let frames = parse_frames(&args[1])?;
    let trace = args.iter().any(|a| a == "--trace");

    let mut stdin = String::new();
    io::stdin()
        .lock()
        .read_to_string(&mut stdin)
        .map_err(|e| format!("errore di lettura da stdin: {}", e))?;
    let refs = parse_refs(&stdin)?;

    let (fifo_faults, fifo_trace) = simulate(frames, &refs, "FIFO", &fifo_victim);
    let (lru_faults, lru_trace) = simulate(frames, &refs, "LRU", &lru_victim);
    let (opt_faults, opt_trace) = simulate(frames, &refs, "OPT", &opt_victim);

    let mut out = String::new();
    if trace {
        for line in &fifo_trace {
            out.push_str(line);
            out.push('\n');
        }
        for line in &lru_trace {
            out.push_str(line);
            out.push('\n');
        }
        for line in &opt_trace {
            out.push_str(line);
            out.push('\n');
        }
    }
    out.push_str(&format!("FIFO {}\n", fifo_faults));
    out.push_str(&format!("LRU {}\n", lru_faults));
    out.push_str(&format!("OPT {}\n", opt_faults));

    print!("{}", out);
    Ok(())
}

fn main() {
    if let Err(msg) = run() {
        eprintln!("{}", msg);
        process::exit(2);
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn run_sim(
        frames: usize,
        refs: &[usize],
        pick: &dyn Fn(&[Option<usize>], &[usize], &[usize]) -> usize,
    ) -> (usize, Vec<String>) {
        simulate(frames, refs, "X", pick)
    }

    #[test]
    fn example_fifo() {
        let (faults, trace) = run_sim(3, &[7, 0, 1, 2, 0], &fifo_victim);
        assert_eq!(faults, 4);
        assert_eq!(trace[0], "X 1 7 F 7 - -");
        assert_eq!(trace[3], "X 4 2 F 2 0 1");
    }

    #[test]
    fn example_lru() {
        let (faults, _) = run_sim(3, &[7, 0, 1, 2, 0], &lru_victim);
        assert_eq!(faults, 4);
    }

    #[test]
    fn example_opt() {
        let (faults, _) = run_sim(3, &[7, 0, 1, 2, 0], &opt_victim);
        assert_eq!(faults, 4);
        // 7,0,1,2 are all faults; the final 0 is a hit.
    }

    #[test]
    fn empty_input_zero_faults() {
        let (f, t) = run_sim(3, &[], &fifo_victim);
        assert_eq!(f, 0);
        assert!(t.is_empty());
    }

    #[test]
    fn fifo_evicts_oldest() {
        // 2 frames: 1 2 3 -> fault on 3, evict 1 (oldest). Then 1 -> fault, evict 2.
        let (faults, trace) = run_sim(2, &[1, 2, 3, 1], &fifo_victim);
        assert_eq!(faults, 4);
        assert_eq!(trace[2], "X 3 3 F 3 2");
        assert_eq!(trace[3], "X 4 1 F 3 1");
    }

    #[test]
    fn lru_evicts_least_recently_used() {
        // 2 frames: 1 2 1 3 -> on 3, LRU is 2 (1 was just used). Evict 2.
        let (faults, trace) = run_sim(2, &[1, 2, 1, 3], &lru_victim);
        assert_eq!(faults, 3);
        assert_eq!(trace[3], "X 4 3 F 1 3");
    }

    #[test]
    fn opt_evicts_furthest_next_use() {
        // 3 frames: 1 2 3 4 1 2 3 -> on 4, next uses: 1@4, 2@5, 3@6 -> evict 3.
        let (faults, trace) = run_sim(3, &[1, 2, 3, 4, 1, 2, 3], &opt_victim);
        assert_eq!(faults, 5);
        // 1,2,3,4 are faults; 1,2 are hits; 3 is a fault (evicted at step 4).
        assert_eq!(trace[3], "X 4 4 F 1 2 4");
        assert_eq!(trace[6], "X 7 3 F 3 2 4");
    }

    #[test]
    fn opt_tie_breaks_lowest_index() {
        // 2 frames: 1 2 3 -> on 3, neither 1 nor 2 used again -> evict lowest index (1).
        let (faults, trace) = run_sim(2, &[1, 2, 3], &opt_victim);
        assert_eq!(faults, 3);
        assert_eq!(trace[2], "X 3 3 F 3 2");
    }

    #[test]
    fn hits_do_not_change_frames() {
        let (faults, trace) = run_sim(2, &[5, 5, 5], &fifo_victim);
        assert_eq!(faults, 1);
        assert_eq!(trace[1], "X 2 5 H 5 -");
        assert_eq!(trace[2], "X 3 5 H 5 -");
    }

    #[test]
    fn single_frame() {
        let (faults, trace) = run_sim(1, &[1, 2, 1], &fifo_victim);
        assert_eq!(faults, 3);
        assert_eq!(trace[0], "X 1 1 F 1");
        assert_eq!(trace[1], "X 2 2 F 2");
        assert_eq!(trace[2], "X 3 1 F 1");
    }

    #[test]
    fn parse_frames_valid() {
        assert_eq!(parse_frames("3"), Ok(3));
        assert_eq!(parse_frames(" 1 "), Ok(1));
    }

    #[test]
    fn parse_frames_invalid() {
        assert!(parse_frames("").is_err());
        assert!(parse_frames("0").is_err());
        assert!(parse_frames("-1").is_err());
        assert!(parse_frames("abc").is_err());
        assert!(parse_frames("1.5").is_err());
    }

    #[test]
    fn parse_refs_valid() {
        assert_eq!(parse_refs("7 0 1 2 0"), Ok(vec![7, 0, 1, 2, 0]));
        assert_eq!(parse_refs("1\n2 3\n"), Ok(vec![1, 2, 3]));
        assert_eq!(parse_refs("  "), Ok(vec![]));
        assert_eq!(parse_refs(""), Ok(vec![]));
    }

    #[test]
    fn parse_refs_invalid() {
        assert!(parse_refs("1 a 2").is_err());
        assert!(parse_refs("-3").is_err());
        assert!(parse_refs("1.5").is_err());
    }
}
