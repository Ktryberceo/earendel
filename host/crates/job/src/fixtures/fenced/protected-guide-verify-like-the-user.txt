description: Before finish: run the program as the user would on every example in the request, with real input files, compare output exactly, try once the input a person gives next, then finish.

# Verify like the user, before finish

Your unit tests encode your reading of the request. The examples in the request are the
user's. At `finish` the host runs the build and the project's tests and, when the person
attached a file, your last command on that file once more (a run that fails sends the job
back, once). It never runs the request's examples or checks an output against what the request
expects: the person tries them after the delivery, so a mismatch you did not find is one they
find. Find it first.

## 1. Collect every example
Re-read the request and list each concrete example: a command line, an input (file content or
stdin) and the expected output or behaviour (exit code, error message, created file). Include
examples given in prose ("for 3 it prints 6"). Each one becomes a run.

## 2. Build what you will run
- Rust: `run_check rust_build` after the LAST edit. `build/app` is the binary from the last
  successful build, so it is stale after any change to main.rs.
- Python / Node: nothing to build; `python3 script.py ...` or `node main.js ...`.
- A server (HTTP, TCP): a test starts the real program on a port from `EARENDEL_TEST_PORTS`
  and sends it the request's example requests (sandbox-rules, "Testing a server").

## 3. Create real input files
The user runs the program on files, so test on files, exactly as the example shows them.
- Small sample inputs that belong to the project: `write_file` them, e.g. `samples/orders.csv`.
- Throwaway inputs: generate them into `build/` with a command (what is there is not
  delivered; `write_file` does not write under `build/`):
  `python3 -c "open('build/one.txt', 'w').write('a b\nb\n')"`
- Copy the example text exactly: same delimiter, same header, same blank lines, same final
  newline (or its absence). Do not "clean up" the example.

## 4. Run each example and compare character by character
`run_command` with the example's exact arguments, e.g. `build/app --top 2 build/one.txt`, or
the example's text as `stdin`. Then compare the stdout with the expected output:
- every character: spaces, alignment, case, punctuation, decimal places, separators;
- line order and the final newline;
- the exit code (0 on success; non-zero on the error examples) and that errors went to stderr;
- files the program should create: read them back
  (`python3 -c "print(repr(open('build/out.txt').read()))"`).
"Almost the same" is a failure. Fix the code, rebuild, and run ALL examples again, not only
the one that failed.

## 5. Try what the user will try next, once
After the examples pass, try in one run the few of these that apply to this program, and make
sure it neither crashes nor hangs and that the message is useful. Skip the ones that do not
apply, and do not invent cases the request does not name:
- Empty input: an empty file (`python3 -c "open('build/empty.txt', 'w').close()"`) and
  empty stdin. Expect a clear result (zero counts, header only, or an error message), not a
  panic, traceback or division by zero.
- A malformed line in the middle of valid ones: wrong number of fields, a word where a
  number belongs, invalid UTF-8
  (`python3 -c "open('build/bad.txt', 'wb').write(b'ok\n\xff\xfe\n')"`). Expect the
  documented behaviour: skip with a warning on stderr, or stop with the line number and exit 1.
- A missing file and a bad option: exit non-zero, one-line message on stderr, no stack trace.
- A large input, to catch quadratic algorithms and per-line flushing:
  ```
  python3 -c "import random; r = random.Random(1); open('build/large.txt', 'w').write(''.join(r.choice(['a ', 'b ', 'c\n']) for _ in range(300000)))"
  ```
  then run the program on `build/large.txt`. It should finish in a few seconds. Cross-check
  one number with an independent computation, e.g.
  `python3 -c "print(len(open('build/large.txt').read().split()))"`.
- Boundaries the request names: zero, one, the maximum, negative numbers, ties in sorting.

## 6. Then finish, and say what you ran
When the examples and that run pass, call finish in the same turn: passing runs are the
evidence. Running the same commands again on unchanged code adds nothing.
In the finish summary, list each example you ran and its result ("example 2: output matches
exactly"), plus the edge cases. If something does not match and you cannot fix it, say so
plainly; do not claim it works.

## Common mismatches and their cause
| Symptom | Likely cause |
|---|---|
| Different order of equal items | HashMap / dict order; sort with a tie-breaker |
| 2.50 vs 2.5, 1,000.00 vs 1000.00 | format string; read the example's format |
| One value off by a cent | float money; use integer cents or Decimal |
| Extra blank line at the end | println after the last line, or a trailing `\n` in the text |
| Works on stdin, fails on a file | path not opened, or reading the wrong argument |
| Works in tests, fails from run_command | tests call an inner function; main does something else |
| Old behaviour after a fix | stale build/app: run rust_build again |
