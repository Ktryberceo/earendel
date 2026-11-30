description: How to fix a failing build, test or run: first error first, smallest reproduction, stop after two failed attempts, list causes, change one thing.

# Debugging without going in circles

## 1. Read the real output, top to bottom
- Compiler output: fix the FIRST error only, then rebuild. Later errors are often caused by
  the first one (a missing brace, a wrong type) and disappear with it.
- Rust: `error[E0308]: mismatched types --> main.rs:42:17` gives file, line, column; the
  `expected X, found Y` line and the `help:` line usually contain the fix. Warnings never fail
  the build: ignore them until the errors are gone.
- Python: read the LAST line of the traceback (the exception) and the last frame that is in
  your file. `ModuleNotFoundError` for your own sibling module: in the strictest terminal, or
  without a shell, `run_command python3 tool.py` runs Python isolated (`-I`), which does not see
  the script's folder; keep the code in one file or load the module by path.
- Node: the first `at ...` line inside your file. `node:test` prints `not ok N - name` with
  `expected` / `actual`.
- A test failure: compare `left` and `right` (or expected / actual) character by character.
  Typical differences: trailing space, missing final `\n`, `\r\n`, tab vs spaces, ordering of
  equal keys, rounding (2.5 -> 2 vs 3), `-0.00`.
- A check with no output and a timeout: something waited forever (a server on a port that is
  not in `EARENDEL_TEST_PORTS`, a child server never stopped, stdin that never closes, a loop). A check whose test summary is
  missing: something called exit or aborted inside the tests.

## 2. Reproduce with the smallest input
Before changing code, make the failure happen on purpose with the smallest input that shows it:
one line, one record, one number. Run it with `run_command` (stdin works:
`build/app --mode x` with stdin `"a b\n"`). Then shrink: remove half the input; if it still
fails, keep the smaller half. A two-line reproduction tells you more than a 500-line log.

## 3. Form a hypothesis, test it with one command
Write down what you believe is wrong and what you would see if it were true. Then run ONE
command that would show it: print an intermediate value, run a single test, try the input
with and without the suspect character. Only then edit.

## 4. Change one thing, then re-run the same check
One edit per attempt, the smallest that addresses the cause. Re-run the exact check that
failed. If it now passes, run the other checks too (a fix can break something else).

## 5. The two-attempt rule
If two attempts at the same fix have failed, STOP editing. Then:
1. Write a list of 3-5 different possible causes, including the ones you dismissed:
   - the input is not what you think (encoding, delimiter, trailing newline, BOM, CRLF);
   - the code that runs is not the code you edited (stale build/app: run rust_build again);
   - the expectation is wrong (re-read the request and its examples literally);
   - an environment limit (the terminal is closed outside the project: no network beyond the leased loopback ports, no /tmp, only the libraries of the offline mirror);
   - a type or rounding detail (integer division, float formatting, Decimal from float).
2. Pick the likeliest and check it with one command that can prove it wrong.
3. Change one thing based on what the command showed.
Two failures with the same approach mean the approach is wrong, not that it needs a third try.

## Never
- Never rewrite a whole file to fix one error. Use `apply_edit` on the lines involved; a
  rewrite throws away working code and brings new errors.
- Never repeat an identical tool call. The same command on the same code gives the same
  result; change the code or the input first.
- Never weaken or delete a test so it passes, and never special-case the test input in the
  program. Fix the behaviour.
- Never guess at an API. Look for a usage in the project first, or write a three-line probe
  and run it.
- Never assume a file's content from memory: `read_file` it again before `apply_edit`.

## Useful probes
- Python: `python3 -c "import csv; print(csv.Sniffer().sniff('a;b\n1;2\n').delimiter)"`
- Python: `python3 -c "print(repr(open('samples/in.txt', encoding='utf-8', newline='').read()[:200]))"`
  shows `\r\n`, tabs, a BOM (`﻿`) and the final newline (without `newline=''`, `\r\n`
  is silently shown as `\n`).
- Node: `node -e "console.log(JSON.stringify(require('./lib.js').parse('1,2')))"`.
- Rust: add a test `#[test] fn probe() { println!("{:?}", parse("x")); panic!(); }`; the panic
  makes the runner show the printed value. Remove it afterwards.
- Your program: `build/app` with the smallest stdin, then compare with the expected text.
