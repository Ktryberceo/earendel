//! Python `difflib` semantics: `SequenceMatcher` (Ratcliff/Obershelp with CPython's `autojunk`
//! heuristic) and `unified_diff`, ported line by line from CPython `Lib/difflib.py`
//! (the installed 3.15; the algorithm is unchanged since 3.9).
//!
//! `ratio()` decides whether an `apply_edit` failure shows the closest fragment and
//! `unified_diff` shapes the variant report the model reads, so results must match Python exactly.

use std::collections::{HashMap, HashSet};
use std::hash::Hash;

/// `Match(a, b, size)`.
#[derive(Clone, Copy, Debug, PartialEq, Eq, PartialOrd, Ord)]
pub struct Match {
    pub a: usize,
    pub b: usize,
    pub size: usize,
}

/// One opcode `(tag, i1, i2, j1, j2)`; tag is `replace`, `delete`, `insert` or `equal`.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Opcode {
    pub tag: &'static str,
    pub i1: usize,
    pub i2: usize,
    pub j1: usize,
    pub j2: usize,
}

/// `difflib.SequenceMatcher(isjunk, a, b, autojunk)`.
pub struct SequenceMatcher<'s, T: Eq + Hash> {
    a: &'s [T],
    b: &'s [T],
    b2j: HashMap<&'s T, Vec<usize>>,
    bjunk: HashSet<&'s T>,
    pub bpopular: HashSet<&'s T>,
    matching_blocks: Option<Vec<Match>>,
}

/// `_calculate_ratio(matches, length)`.
fn calculate_ratio(matches: usize, length: usize) -> f64 {
    if length > 0 {
        2.0 * matches as f64 / length as f64
    } else {
        1.0
    }
}

impl<'s, T: Eq + Hash> SequenceMatcher<'s, T> {
    /// `SequenceMatcher(None, a, b)` (autojunk on).
    pub fn new(a: &'s [T], b: &'s [T]) -> Self {
        Self::with_junk(a, b, None, true)
    }

    pub fn with_junk(a: &'s [T], b: &'s [T], isjunk: Option<&dyn Fn(&T) -> bool>, autojunk: bool) -> Self {
        let mut m = SequenceMatcher {
            a,
            b,
            b2j: HashMap::new(),
            bjunk: HashSet::new(),
            bpopular: HashSet::new(),
            matching_blocks: None,
        };
        m.chain_b(isjunk, autojunk);
        m
    }

    /// `__chain_b`.
    fn chain_b(&mut self, isjunk: Option<&dyn Fn(&T) -> bool>, autojunk: bool) {
        let b = self.b;
        for (i, elt) in b.iter().enumerate() {
            self.b2j.entry(elt).or_default().push(i);
        }
        if let Some(isjunk) = isjunk {
            for &elt in self.b2j.keys() {
                if isjunk(elt) {
                    self.bjunk.insert(elt);
                }
            }
            for elt in &self.bjunk {
                self.b2j.remove(elt);
            }
        }
        let n = b.len();
        if autojunk && n >= 200 {
            let ntest = n / 100 + 1;
            for (&elt, idxs) in &self.b2j {
                if idxs.len() > ntest {
                    self.bpopular.insert(elt);
                }
            }
            for elt in &self.bpopular {
                self.b2j.remove(elt);
            }
        }
    }

    /// `find_longest_match(alo, ahi, blo, bhi)`.
    pub fn find_longest_match(&self, alo: usize, ahi: usize, blo: usize, bhi: usize) -> Match {
        let (a, b) = (self.a, self.b);
        let isbjunk = |x: &T| self.bjunk.contains(x);
        let (mut besti, mut bestj, mut bestsize) = (alo, blo, 0usize);
        let mut j2len: HashMap<usize, usize> = HashMap::new();
        for (i, ai) in a.iter().enumerate().take(ahi).skip(alo) {
            let mut newj2len: HashMap<usize, usize> = HashMap::new();
            if let Some(js) = self.b2j.get(ai) {
                for &j in js {
                    if j < blo {
                        continue;
                    }
                    if j >= bhi {
                        break;
                    }
                    let k = if j > 0 { j2len.get(&(j - 1)).copied().unwrap_or(0) } else { 0 } + 1;
                    newj2len.insert(j, k);
                    if k > bestsize {
                        besti = i + 1 - k;
                        bestj = j + 1 - k;
                        bestsize = k;
                    }
                }
            }
            j2len = newj2len;
        }
        while besti > alo && bestj > blo && !isbjunk(&b[bestj - 1]) && a[besti - 1] == b[bestj - 1] {
            besti -= 1;
            bestj -= 1;
            bestsize += 1;
        }
        while besti + bestsize < ahi
            && bestj + bestsize < bhi
            && !isbjunk(&b[bestj + bestsize])
            && a[besti + bestsize] == b[bestj + bestsize]
        {
            bestsize += 1;
        }
        while besti > alo && bestj > blo && isbjunk(&b[bestj - 1]) && a[besti - 1] == b[bestj - 1] {
            besti -= 1;
            bestj -= 1;
            bestsize += 1;
        }
        while besti + bestsize < ahi
            && bestj + bestsize < bhi
            && isbjunk(&b[bestj + bestsize])
            && a[besti + bestsize] == b[bestj + bestsize]
        {
            bestsize += 1;
        }
        Match { a: besti, b: bestj, size: bestsize }
    }

    /// `get_matching_blocks()`: ends with the sentinel `(len(a), len(b), 0)`.
    pub fn get_matching_blocks(&mut self) -> Vec<Match> {
        if let Some(blocks) = &self.matching_blocks {
            return blocks.clone();
        }
        let (la, lb) = (self.a.len(), self.b.len());
        let mut queue = vec![(0, la, 0, lb)];
        let mut matching_blocks = Vec::new();
        while let Some((alo, ahi, blo, bhi)) = queue.pop() {
            let x = self.find_longest_match(alo, ahi, blo, bhi);
            let (i, j, k) = (x.a, x.b, x.size);
            if k > 0 {
                matching_blocks.push(x);
                if alo < i && blo < j {
                    queue.push((alo, i, blo, j));
                }
                if i + k < ahi && j + k < bhi {
                    queue.push((i + k, ahi, j + k, bhi));
                }
            }
        }
        matching_blocks.sort();
        let (mut i1, mut j1, mut k1) = (0, 0, 0);
        let mut non_adjacent = Vec::new();
        for m in matching_blocks {
            if i1 + k1 == m.a && j1 + k1 == m.b {
                k1 += m.size;
            } else {
                if k1 > 0 {
                    non_adjacent.push(Match { a: i1, b: j1, size: k1 });
                }
                (i1, j1, k1) = (m.a, m.b, m.size);
            }
        }
        if k1 > 0 {
            non_adjacent.push(Match { a: i1, b: j1, size: k1 });
        }
        non_adjacent.push(Match { a: la, b: lb, size: 0 });
        self.matching_blocks = Some(non_adjacent.clone());
        non_adjacent
    }

    /// `get_opcodes()`.
    pub fn get_opcodes(&mut self) -> Vec<Opcode> {
        let (mut i, mut j) = (0, 0);
        let mut answer = Vec::new();
        for m in self.get_matching_blocks() {
            let (ai, bj, size) = (m.a, m.b, m.size);
            let tag = if i < ai && j < bj {
                "replace"
            } else if i < ai {
                "delete"
            } else if j < bj {
                "insert"
            } else {
                ""
            };
            if !tag.is_empty() {
                answer.push(Opcode { tag, i1: i, i2: ai, j1: j, j2: bj });
            }
            (i, j) = (ai + size, bj + size);
            if size > 0 {
                answer.push(Opcode { tag: "equal", i1: ai, i2: i, j1: bj, j2: j });
            }
        }
        answer
    }

    /// `list(get_grouped_opcodes(n))`.
    pub fn get_grouped_opcodes(&mut self, n: usize) -> Vec<Vec<Opcode>> {
        let mut codes = self.get_opcodes();
        if codes.is_empty() {
            codes = vec![Opcode { tag: "equal", i1: 0, i2: 1, j1: 0, j2: 1 }];
        }
        if codes[0].tag == "equal" {
            let c = codes[0];
            codes[0] = Opcode { i1: c.i1.max(c.i2.saturating_sub(n)), j1: c.j1.max(c.j2.saturating_sub(n)), ..c };
        }
        let last = codes.len() - 1;
        if codes[last].tag == "equal" {
            let c = codes[last];
            codes[last] = Opcode { i2: c.i2.min(c.i1 + n), j2: c.j2.min(c.j1 + n), ..c };
        }
        let nn = n + n;
        let mut groups = Vec::new();
        let mut group = Vec::new();
        for c in codes {
            let (mut i1, mut j1) = (c.i1, c.j1);
            if c.tag == "equal" && c.i2 - c.i1 > nn {
                group.push(Opcode { i2: c.i2.min(c.i1 + n), j2: c.j2.min(c.j1 + n), ..c });
                groups.push(std::mem::take(&mut group));
                i1 = i1.max(c.i2.saturating_sub(n));
                j1 = j1.max(c.j2.saturating_sub(n));
            }
            group.push(Opcode { i1, j1, ..c });
        }
        if !group.is_empty() && !(group.len() == 1 && group[0].tag == "equal") {
            groups.push(group);
        }
        groups
    }

    /// `ratio()`.
    pub fn ratio(&mut self) -> f64 {
        let matches = self.get_matching_blocks().iter().map(|m| m.size).sum();
        calculate_ratio(matches, self.a.len() + self.b.len())
    }

    /// `quick_ratio()`.
    pub fn quick_ratio(&self) -> f64 {
        let mut fullbcount: HashMap<&T, i64> = HashMap::new();
        for elt in self.b {
            *fullbcount.entry(elt).or_insert(0) += 1;
        }
        let mut avail: HashMap<&T, i64> = HashMap::new();
        let mut matches = 0;
        for elt in self.a {
            let numb = match avail.get(elt) {
                Some(&n) => n,
                None => fullbcount.get(elt).copied().unwrap_or(0),
            };
            avail.insert(elt, numb - 1);
            if numb > 0 {
                matches += 1;
            }
        }
        calculate_ratio(matches, self.a.len() + self.b.len())
    }

    /// `real_quick_ratio()`.
    pub fn real_quick_ratio(&self) -> f64 {
        let (la, lb) = (self.a.len(), self.b.len());
        calculate_ratio(la.min(lb), la + lb)
    }
}

/// Code points of a string: Python's `SequenceMatcher(None, str_a, str_b)` compares characters.
pub fn chars(s: &str) -> Vec<char> {
    s.chars().collect()
}

/// `SequenceMatcher(None, a, b).ratio()` for two strings.
pub fn ratio(a: &str, b: &str) -> f64 {
    let (a, b) = (chars(a), chars(b));
    SequenceMatcher::new(&a, &b).ratio()
}

/// `SequenceMatcher(None, a, b).quick_ratio()` for two strings.
pub fn quick_ratio(a: &str, b: &str) -> f64 {
    let (a, b) = (chars(a), chars(b));
    SequenceMatcher::new(&a, &b).quick_ratio()
}

/// `_format_range_unified(start, stop)`.
fn format_range_unified(start: usize, stop: usize) -> String {
    let mut beginning = start + 1;
    let length = stop - start;
    if length == 1 {
        return beginning.to_string();
    }
    if length == 0 {
        beginning -= 1;
    }
    format!("{beginning},{length}")
}

/// Options of `difflib.unified_diff` besides the two sequences.
pub struct UnifiedOptions<'o> {
    pub fromfile: &'o str,
    pub tofile: &'o str,
    pub fromfiledate: &'o str,
    pub tofiledate: &'o str,
    pub n: usize,
    pub lineterm: &'o str,
}

impl Default for UnifiedOptions<'_> {
    fn default() -> Self {
        UnifiedOptions { fromfile: "", tofile: "", fromfiledate: "", tofiledate: "", n: 3, lineterm: "\n" }
    }
}

/// `list(difflib.unified_diff(a, b, ...))` (no colour).
pub fn unified_diff<S: AsRef<str> + Eq + Hash>(a: &[S], b: &[S], o: &UnifiedOptions) -> Vec<String> {
    let mut out = Vec::new();
    let mut started = false;
    let lt = o.lineterm;
    for group in SequenceMatcher::new(a, b).get_grouped_opcodes(o.n) {
        if !started {
            started = true;
            let fromdate = if o.fromfiledate.is_empty() { String::new() } else { format!("\t{}", o.fromfiledate) };
            let todate = if o.tofiledate.is_empty() { String::new() } else { format!("\t{}", o.tofiledate) };
            out.push(format!("--- {}{fromdate}{lt}", o.fromfile));
            out.push(format!("+++ {}{todate}{lt}", o.tofile));
        }
        let (first, last) = (group[0], group[group.len() - 1]);
        let file1 = format_range_unified(first.i1, last.i2);
        let file2 = format_range_unified(first.j1, last.j2);
        out.push(format!("@@ -{file1} +{file2} @@{lt}"));
        for c in group {
            if c.tag == "equal" {
                for line in &a[c.i1..c.i2] {
                    out.push(format!(" {}", line.as_ref()));
                }
                continue;
            }
            if c.tag == "replace" || c.tag == "delete" {
                for line in &a[c.i1..c.i2] {
                    out.push(format!("-{}", line.as_ref()));
                }
            }
            if c.tag == "replace" || c.tag == "insert" {
                for line in &b[c.j1..c.j2] {
                    out.push(format!("+{}", line.as_ref()));
                }
            }
        }
    }
    out
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn ratio_matches_python() {
        assert_eq!(ratio("abcd", "bcde"), 0.75);
        assert_eq!(ratio("", ""), 1.0);
        assert_eq!(quick_ratio("abcd", "dcba"), 1.0);
        // Python: SequenceMatcher(None, 'private Thread currentThread;', 'private volatile Thread currentThread;').ratio()
        assert_eq!(ratio("private Thread currentThread;", "private volatile Thread currentThread;"),
                   0.8656716417910447);
    }

    #[test]
    fn autojunk_drops_popular_elements() {
        let b: Vec<char> = "ab".repeat(150).chars().collect();
        let a: Vec<char> = "ab".chars().collect();
        let mut m = SequenceMatcher::new(&a, &b);
        assert_eq!(m.bpopular.len(), 2);
        // popular elements are not junk: the match still extends over them, as in Python
        assert_eq!(m.get_matching_blocks(), vec![Match { a: 0, b: 0, size: 2 }, Match { a: 2, b: 300, size: 0 }]);
    }

    #[test]
    fn unified_diff_like_python() {
        let a = ["one", "two", "three", "four"];
        let b = ["zero", "one", "tree", "four"];
        let o = UnifiedOptions { fromfile: "Original", tofile: "Current", lineterm: "", ..Default::default() };
        assert_eq!(unified_diff(&a, &b, &o),
                   ["--- Original", "+++ Current", "@@ -1,4 +1,4 @@", "+zero", " one", "-two", "-three", "+tree", " four"]);
        assert!(unified_diff(&a, &a, &o).is_empty());
    }
}
