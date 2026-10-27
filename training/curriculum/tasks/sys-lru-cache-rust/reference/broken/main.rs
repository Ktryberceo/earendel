// DEFECT: SET on a key already in the cache replaces the value but does not make it the most recently used, so the wrong key is evicted later.
use std::collections::HashMap;
use std::io::{self, BufRead, BufWriter, Write};
use std::process;

const NIL: usize = usize::MAX;

struct Node {
    key: String,
    value: String,
    prev: usize,
    next: usize,
}

/// LRU cache: a hash map from key to slot plus an intrusive doubly linked list over a slab,
/// so GET, SET and DEL are O(1). `head` is the most recently used slot, `tail` the least.
struct Lru {
    capacity: usize,
    map: HashMap<String, usize>,
    nodes: Vec<Node>,
    free: Vec<usize>,
    head: usize,
    tail: usize,
    hits: u64,
    misses: u64,
    evictions: u64,
}

impl Lru {
    fn new(capacity: usize) -> Self {
        Lru {
            capacity,
            map: HashMap::new(),
            nodes: Vec::new(),
            free: Vec::new(),
            head: NIL,
            tail: NIL,
            hits: 0,
            misses: 0,
            evictions: 0,
        }
    }

    fn unlink(&mut self, slot: usize) {
        let (prev, next) = (self.nodes[slot].prev, self.nodes[slot].next);
        if prev != NIL { self.nodes[prev].next = next; } else { self.head = next; }
        if next != NIL { self.nodes[next].prev = prev; } else { self.tail = prev; }
    }

    fn push_front(&mut self, slot: usize) {
        self.nodes[slot].prev = NIL;
        self.nodes[slot].next = self.head;
        if self.head != NIL { self.nodes[self.head].prev = slot; }
        self.head = slot;
        if self.tail == NIL { self.tail = slot; }
    }

    fn touch(&mut self, slot: usize) {
        if self.head != slot {
            self.unlink(slot);
            self.push_front(slot);
        }
    }

    fn get(&mut self, key: &str) -> Option<&str> {
        match self.map.get(key).copied() {
            Some(slot) => {
                self.hits += 1;
                self.touch(slot);
                Some(&self.nodes[slot].value)
            }
            None => {
                self.misses += 1;
                None
            }
        }
    }

    /// Stores the value; returns the evicted key, if any.
    fn set(&mut self, key: &str, value: &str) -> Option<String> {
        if let Some(&slot) = self.map.get(key) {
            self.nodes[slot].value = value.to_string();
            return None;
        }
        let mut evicted = None;
        if self.map.len() == self.capacity {
            let old = self.tail;
            self.unlink(old);
            let old_key = std::mem::take(&mut self.nodes[old].key);
            self.map.remove(&old_key);
            self.free.push(old);
            self.evictions += 1;
            evicted = Some(old_key);
        }
        let node = Node { key: key.to_string(), value: value.to_string(), prev: NIL, next: NIL };
        let slot = match self.free.pop() {
            Some(slot) => { self.nodes[slot] = node; slot }
            None => { self.nodes.push(node); self.nodes.len() - 1 }
        };
        self.map.insert(key.to_string(), slot);
        self.push_front(slot);
        evicted
    }

    fn del(&mut self, key: &str) -> bool {
        match self.map.remove(key) {
            Some(slot) => {
                self.unlink(slot);
                self.nodes[slot].key.clear();
                self.nodes[slot].value.clear();
                self.free.push(slot);
                true
            }
            None => false,
        }
    }

    fn stats(&self) -> String {
        format!("size {} hits {} misses {} evictions {}", self.map.len(), self.hits, self.misses, self.evictions)
    }
}

/// Executes one line and writes its output (nothing for a silent SET or an empty line).
fn execute(cache: &mut Lru, line: &str, number: usize, out: &mut impl Write) -> io::Result<()> {
    let words: Vec<&str> = line.split_whitespace().collect();
    match words.as_slice() {
        [] => Ok(()),
        ["SET", key, value] => match cache.set(key, value) {
            Some(evicted) => writeln!(out, "EVICT {}", evicted),
            None => Ok(()),
        },
        ["GET", key] => match cache.get(key) {
            Some(value) => writeln!(out, "{}", value),
            None => writeln!(out, "MISS"),
        },
        ["DEL", key] => writeln!(out, "{}", if cache.del(key) { "OK" } else { "MISS" }),
        ["STATS"] => writeln!(out, "{}", cache.stats()),
        _ => writeln!(out, "ERR {}", number),
    }
}

fn main() {
    let args: Vec<String> = std::env::args().skip(1).collect();
    let capacity = match args.as_slice() {
        [value] => value.parse::<usize>().ok().filter(|c| *c > 0),
        _ => None,
    };
    let capacity = match capacity {
        Some(c) => c,
        None => {
            eprintln!("usage: main <capacity>  (capacity must be a positive integer)");
            process::exit(2);
        }
    };
    let mut cache = Lru::new(capacity);
    let stdin = io::stdin();
    let stdout = io::stdout();
    let mut out = BufWriter::new(stdout.lock());
    for (index, line) in stdin.lock().lines().enumerate() {
        let line = match line {
            Ok(line) => line,
            Err(error) => {
                eprintln!("cannot read stdin: {}", error);
                process::exit(1);
            }
        };
        if execute(&mut cache, &line, index + 1, &mut out).is_err() {
            process::exit(1);
        }
    }
    let _ = out.flush();
}

#[cfg(test)]
mod tests {
    use super::*;

    fn run(capacity: usize, input: &str) -> String {
        let mut cache = Lru::new(capacity);
        let mut out = Vec::new();
        for (i, line) in input.lines().enumerate() {
            execute(&mut cache, line, i + 1, &mut out).unwrap();
        }
        String::from_utf8(out).unwrap()
    }

    #[test]
    fn example_from_the_request() {
        let input = "SET a 1\nSET b 2\nGET a\nSET c 3\nGET b\nSTATS\nPUT x\n";
        assert_eq!(run(2, input), "1\nEVICT b\nMISS\nsize 2 hits 1 misses 1 evictions 1\nERR 7\n");
    }

    #[test]
    fn evicts_in_least_recently_used_order() {
        assert_eq!(run(2, "SET a 1\nSET b 2\nSET c 3\nSET d 4\n"), "EVICT a\nEVICT b\n");
    }

    #[test]
    fn set_on_existing_key_refreshes_and_does_not_evict() {
        assert_eq!(run(2, "SET a 1\nSET b 2\nSET a 9\nSET c 3\nGET a\n"), "EVICT b\n9\n");
    }

    #[test]
    fn del_frees_room_and_reports_missing() {
        assert_eq!(run(2, "SET a 1\nSET b 2\nDEL a\nDEL a\nSET c 3\nSTATS\n"),
                   "OK\nMISS\nsize 2 hits 0 misses 0 evictions 0\n");
    }

    #[test]
    fn malformed_lines_report_their_number() {
        assert_eq!(run(1, "\nGET\nSET a\nset a 1\nSTATS x\n"), "ERR 2\nERR 3\nERR 4\nERR 5\n");
    }

    #[test]
    fn capacity_one() {
        assert_eq!(run(1, "SET a 1\nGET a\nSET b 2\nGET a\nGET b\n"), "1\nEVICT a\nMISS\n2\n");
    }
}
