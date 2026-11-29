# External benchmark evaluation

The repository includes an adapter for the Aider polyglot exercises. It evaluates a developer job and its model together. The external exercise tests supply the grade, independently of the host's delivery summary. [Adapter](../bench/leaderboards/aider_polyglot.py)

## How the adapter grades an exercise

1. Read the exercise instructions and Aider's prompt addendum from the supplied checkouts.
2. Prepare a project without the reference solution, hidden tests and example files. The adapter dispatches Python, JavaScript and Rust exercises to the Earendel job runner. For other languages it records that the job was not attempted and grades the original stub.
3. Restore the original tests for grading outside the model's workspace. When another try is permitted, include the grader's feedback in the next request.
4. Write Aider-compatible exercise results and separate Earendel evidence, including the runner output for each try. Use the number actually graded when reporting a partial run.

A measurement requires local Aider and polyglot exercise checkouts, a compatible grader for each language, the Rust job runner and a prepared model. The adapter options can be inspected from the source checkout without starting a model:

```sh
python3 -B bench/leaderboards/aider_polyglot.py run --help
```

The [adapter tests](../tests/test_leaderboard_aider_polyglot.py) cover task preparation, grading, evidence and result aggregation. An adapter test using a fixture does not give a model score.

## Historical five-exercise pilot

The November 2026 pilot compared builds 20 and 21 on the same five exercises with Qwen3.6 35B-A3B Q8_0 and its multi-token prediction head, a 262,144-token context and one-model memory mode. The recorded results on the external tests were:

| Build | Passed first try | Passed within two tries |
| --- | ---: | ---: |
| 20 | 2/5 | 3/5 |
| 21 | 4/5 | 5/5 |

The pilot included complex-numbers, phone-number, scale-generator, variable-length-quantity and word-count. The two builds used different delivery behavior, ran each exercise once and encountered other load on the Mac. A change of one exercise moves the rate by 20 percentage points. These are pilot results, not an official ranking, a full-suite score or evidence of current release performance. The contemporary report is in commit `dc69f8bc` and the build 20 failure analysis in `d61e6202`.


| Exercise | Build 20 attempts | Build 21 attempts |
| --- | --- | --- |
| JavaScript complex-numbers | Fail, pass | Fail, pass |
| JavaScript phone-number | Fail, fail | Pass |
| Python scale-generator | Fail, fail | Pass |
| Python variable-length-quantity | Pass | Pass |
| Rust word-count | Pass | Pass |

The scale-generator analysis found disagreement between the generated brief and the exercise stub. The phone-number analysis found a command-line interface added to code that the grader imported as a library. These examples explain why the external grader must run the original tests against the delivered files. They do not establish the cause of a failure in a later version.
