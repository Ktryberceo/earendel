// DEFECT: only the initially ready tasks are sorted; tasks that become ready later are queued FIFO instead of alphabetically
//! Build order from dependency lines `task: dep1 dep2 ...` read on stdin.
//!
//! Ready tasks are taken alphabetically smallest first (byte order), so the order is deterministic.
//! On a cycle, the shortest cycle through the smallest task on any cycle is reported (ties broken
//! by comparing the task lists in order), on stderr, with exit code 2.

use std::collections::{BTreeMap, BTreeSet, HashMap, HashSet, VecDeque};
use std::io::{self, Read};
use std::process;

type Graph = BTreeMap<String, BTreeSet<String>>;

fn parse(input: &str) -> Result<Graph, String> {
    let mut graph = Graph::new();
    for (index, raw) in input.lines().enumerate() {
        let line = raw.trim();
        if line.is_empty() {
            continue;
        }
        let Some((task, rest)) = line.split_once(':') else {
            return Err(format!("line {}: missing ':'", index + 1));
        };
        let task = task.trim();
        if task.is_empty() {
            return Err(format!("line {}: missing task name", index + 1));
        }
        if task.contains(char::is_whitespace) {
            return Err(format!("line {}: task name with spaces", index + 1));
        }
        let deps = graph.entry(task.to_string()).or_default();
        deps.extend(rest.split_whitespace().map(str::to_string));
    }
    let undeclared: Vec<String> = graph.values().flatten().filter(|d| !graph.contains_key(*d)).cloned().collect();
    for dep in undeclared {
        graph.entry(dep).or_default();
    }
    Ok(graph)
}

/// Ok(order) or Err(cycle path, starting and ending with the same task).
fn build_order(graph: &Graph) -> Result<Vec<String>, Vec<String>> {
    let mut missing: HashMap<&str, usize> = graph.iter().map(|(t, d)| (t.as_str(), d.len())).collect();
    let mut dependents: HashMap<&str, Vec<&str>> = HashMap::new();
    for (task, deps) in graph {
        for dep in deps {
            dependents.entry(dep.as_str()).or_default().push(task.as_str());
        }
    }
    let mut ready: VecDeque<&str> = graph.iter().filter(|(_, d)| d.is_empty()).map(|(t, _)| t.as_str()).collect();
    let mut order = Vec::with_capacity(graph.len());
    while let Some(task) = ready.pop_front() {
        order.push(task.to_string());
        for &next in dependents.get(task).map(Vec::as_slice).unwrap_or(&[]) {
            let count = missing.get_mut(next).expect("every task is in the graph");
            *count -= 1;
            if *count == 0 {
                ready.push_back(next);
            }
        }
    }
    if order.len() == graph.len() {
        return Ok(order);
    }
    let done: HashSet<&str> = order.iter().map(String::as_str).collect();
    for candidate in graph.keys().filter(|t| !done.contains(t.as_str())) {
        if let Some(cycle) = shortest_cycle(graph, candidate) {
            return Err(cycle);
        }
    }
    unreachable!("tasks left over always contain a cycle")
}

/// Breadth-first search from `start` along dependencies, neighbours in alphabetical order: the first
/// route found back to `start` is the shortest one and, among those, the alphabetically first.
fn shortest_cycle(graph: &Graph, start: &str) -> Option<Vec<String>> {
    let mut parent: HashMap<&str, &str> = HashMap::new();
    let mut seen: HashSet<&str> = HashSet::from([start]);
    let mut queue: VecDeque<&str> = VecDeque::from([start]);
    while let Some(task) = queue.pop_front() {
        for dep in &graph[task] {
            if dep == start {
                let mut path = vec![task];
                while let Some(&up) = parent.get(path.last().unwrap()) {
                    path.push(up);
                }
                path.reverse();
                path.push(start);
                return Some(path.into_iter().map(str::to_string).collect());
            }
            if seen.insert(dep.as_str()) {
                parent.insert(dep.as_str(), task);
                queue.push_back(dep.as_str());
            }
        }
    }
    None
}

fn main() {
    let mut input = String::new();
    if let Err(error) = io::stdin().read_to_string(&mut input) {
        eprintln!("app: cannot read stdin: {error}");
        process::exit(1);
    }
    let graph = match parse(&input) {
        Ok(graph) => graph,
        Err(message) => {
            eprintln!("app: {message}");
            process::exit(1);
        }
    };
    match build_order(&graph) {
        Ok(order) => {
            let mut text = order.join("\n");
            if !text.is_empty() {
                text.push('\n');
            }
            print!("{text}");
        }
        Err(cycle) => {
            eprintln!("cycle: {}", cycle.join(" -> "));
            process::exit(2);
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn run(input: &str) -> Result<Vec<String>, Vec<String>> {
        build_order(&parse(input).unwrap())
    }

    #[test]
    fn example_order() {
        let order = run("app: lib util\nlib: core\nutil: core\ntest: app\n").unwrap();
        assert_eq!(order, ["core", "lib", "util", "app", "test"]);
    }

    #[test]
    fn smallest_ready_task_goes_first_even_when_it_becomes_ready_later() {
        // a and c are ready at the start; finishing a makes b ready, and b comes before c.
        let order = run("b: a\nc:\na:\n").unwrap();
        assert_eq!(order, ["a", "b", "c"]);
    }

    #[test]
    fn lines_merge_and_undeclared_deps_are_tasks() {
        let order = run("x: b\nx: a a\n").unwrap();
        assert_eq!(order, ["a", "b", "x"]);
    }

    #[test]
    fn cycle_report_takes_shortest_then_alphabetical_route() {
        assert_eq!(run("b: a\na: c\nc: b d\nd: a\n").unwrap_err(), ["a", "c", "b", "a"]);
        assert_eq!(run("q: q\n").unwrap_err(), ["q", "q"]);
        assert_eq!(run("m: n\nn: m\nz: m\n").unwrap_err(), ["m", "n", "m"]);
        // the long route through b is not the shortest
        assert_eq!(run("a: b e\nb: c\nc: a\ne: a\n").unwrap_err(), ["a", "e", "a"]);
    }

    #[test]
    fn malformed_lines_give_their_number() {
        assert_eq!(parse("a: b\nno colon\n").unwrap_err(), "line 2: missing ':'");
        assert_eq!(parse("\n: b\n").unwrap_err(), "line 2: missing task name");
    }
}
