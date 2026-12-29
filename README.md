# Evidence Ledger

An agent harness for [Physical-Engineering's Last Exam](https://github.com/google-research/ple) (PLE).

PLE tasks are long engineering jobs: read drawings, schedules and standards, then
deliver a calculation package or a design. The benchmark scores a design item
`0.4 p + 0.6 G O'`, where `G` is 1 only if every hard constraint holds. One missed
requirement caps the item at 0.4, so most lost points are lost on binding
requirements, not on arithmetic. And the cost of a run is context length times the
number of calls, because the documents that were read ride along on every later call.

## What we measured

Claude Opus 5.5, public dev tasks, against a plain agent of our own (the same model
and container access, one conversation, no ledger and no checks). Where a task was
run more than once the mean of the valid runs is used, never the best.

| | Plain agent | This harness |
|---|---|---|
| Mean score over the 21 dev tasks run both ways | 0.449 | 0.479 |
| Runs that cleared the all-or-nothing gate, on the three tasks where runs split | 1 of 5 | 4 of 7 |
| Cost per task at the competition's locked prices | about $4, 20 min | about $13, 64 min |

So the harness raises the odds of clearing a gate; it is not a different agent, and
it costs three times as much. Numbers this small are counts, not rates to rely on.

About `artifacts/`:

- 22 of the 29 dev tasks are there, each from the latest valid run of that task, not
  the best one. Seven app-world tasks are missing: their images did not fit the
  Docker host the runs were made on.
- The runs were driven from the host through `eval/run.py --url` (the model was
  reached through a Claude subscription, which the task containers cannot use), so
  `manifest.json` records no harness fingerprint.
- `trajectory.json` files were removed. They are not graded, and they hold the text
  of the task documents as read from the containers, which the dataset's terms do
  not let us repost.

This harness answers both with one artefact, the **evidence ledger**:

```
            read                                 solve                
 project ─► page by page, never whole ─► LEDGER ─► task + ledger only ─► deliverables
 files       every row cited                │            ▲   │
                    ▲                       │    failing │   ▼
                    └── rejected in code ───┘    lines   └ CHECKER (code, no model call)
                        when the quote is                    │
                        not on the page                      ▼
                                                    GATE: finish only when
                                                    every hard check passes
```

- **Three kinds of session.** A reading session reads the files and fills the ledger. A
  checking session then writes an executable check for each hard requirement, before
  any design exists. A solving session starts from the task text and the ledger,
  and cannot finish while a check fails. Nothing but the ledger and the check
  scripts crosses from one conversation to the next.
- **Checks before the design.** On the first dev tasks the agent's own verdict and
  the grader's disagreed in one direction: the agent believed a binding requirement
  held (no clashes, forces that agree) and it did not. A check written from the
  requirement, by a session that never sees how the design was made, does not share
  the design's blind spot. `EL_USE_TESTER=0` switches it off for comparison.
- **Reading in short conversations.** What a conversation has said is re-read on
  every later call: in a long reading session most of that is the model's own
  ledger rows, its reasoning and script output, not the pages. Past a context
  limit the reading session writes a short handover note and a fresh one continues
  from the ledger, the list of pages already opened, and that note.
- **Solving in short conversations too.** The solver's scripts, their output and
  its reasoning pile up the same way. Past a higher limit it writes a handover
  note; a fresh conversation continues from the ledger, the files it wrote, the
  last check and that note. Attestations go in one call, and the checker reports
  one line per kind of failure with a count, not one line per entity.
- **Code does the copying.** The model does not retype a schedule or a table. It
  points at the lines with a pattern (`ledger_extract`); code copies every
  matching line into rows and cites that line. Typing rows is the most expensive
  thing a reading session does, and the one place a digit gets mistyped.
- **Handed over by reference.** The solving session's first message names long
  tables and long entity lists and leaves their bodies in `ledger.json`, where its
  scripts read them anyway.
- **Clauses are found by code.** A register of requirements is matched on the
  clause as the document numbers it ("6.1", "(a)(1)", "Table 4"). Asked for that, a
  model writes a page number, a paraphrase, or two sources in one cell. Since every
  row already carries a quote that code located on a page, code walks up from that
  line to the heading it sits under (`ledger_harness/clauses.py`). A page number is
  not accepted as a clause, and a row naming two sources is sent back. A clause the
  model does name is kept when the document prints that number on the quoted page
  or as a heading just before it; otherwise the cell holds what code found.
  Real documents mislead a numbering scan in three ways, and the scan reads a
  refused number a second time for each: a contents list printed without dot
  leaders (the body then starts again at 1), numbered list items inside a section
  (which read as the next sections), and a volume whose parts each restart. The
  second reading is taken only when it explains more of the numbering that
  follows than staying the course does.
- **No clause left unread.** Code lists every numbered clause of the documents the
  reading session applied, and hands back the ones no row was read from, once, with
  their opening words. Which documents govern stays a reading judgement: a folder
  also holds superseded revisions and papers for another scope, which the ledger
  records as such and the register never cites.
- **The register shows what the design applied.** A register row is matched on
  document, clause and value, and the value is often one the design chose or
  computed (the coefficients of the system selected from a table, a period, an
  as-built dimension). The ledger was read before the design existed, so the
  solving session passes those values by row id (`applied`), names the rows its
  design turned on (`first`, for registers read only so far), and code writes
  them into rows whose document and clause it has already located.
- **The register is written by code** (`ledger_export`): one row per source, most
  binding first, the document named from the cited file, the clause from the page.
  By default a row keeps only numbers its cited document prints, because a derived
  figure in a register row makes the row say something the clause does not.
- **Drawings are looked at.** `view_image` shows a picture file or a PDF page, whole
  or a region enlarged, with rulers in sheet pixels on request. What is read off a
  picture cannot be matched by code, so such a value is accepted only as a drawing
  reading and counts after a second reading agrees. The solving session can also
  look at a plot of what it built.
- **The ledger** holds values, lookup tables, formulas, requirements, the standing
  of documents, the clauses listed by code and the files to deliver. Every value and
  requirement carries its file, page and the quoted words.
- **Citations are checked in code.** A row is refused when its quote is not on the
  cited page, or when the quote does not contain the value. A value read from a
  drawing counts only after two readings agree.
- **The checker** recomputes the deliverable from the ledger: copied values, computed
  values, every requirement for every entity it applies to. Units are converted by
  code, and mixing dimensions is reported as a unit failure. It calls no model and
  returns only the failing lines.
- **The gate.** `finish` is refused while a hard check fails. A check that fails three
  times closes the conversation and opens a fresh one that carries the ledger and the
  failure reasons.
- **The budget** reserves the next call (the context so far plus room for an answer)
  before it happens and makes the agent wrap up when it no longer fits the task's
  token cap or time limit. In a local run it can instead pause at the cap, ask the
  operator, and resume the same conversation (`ledger_harness/ask.py`).
- **A cache-stable conversation.** System prompts and tool lists are constants. Long
  tool outputs are saved to a file; the conversation keeps head and tail.
- **The cost journal** books every call as new input, cache write, cache read and
  output.

A deliverable row can name one sheet of a workbook (`book.xlsx#Piers`), and a
binding key can span several columns (`scenario+line`).

Nothing in the harness names or assumes a particular task.

## Layout

| Path | What it is |
|---|---|
| `submission.yaml` | Model declaration, build and start commands |
| `serve.py` | The WebSocket server the evaluator talks to |
| `taskbridge.py` | The competition kit's protocol implementation, unmodified |
| `mcp_bridge.py` | Stdio MCP server that hands the harness's tools to the CLI |
| `ledger_harness/ledger.py` | The ledger's schema, storage and text rendering |
| `ledger_harness/pages.py` | Page-by-page text of PDF, XLSX, DOCX, PPTX and text files; quote matching |
| `ledger_harness/clauses.py` | A document's own clause numbers: finding them, placing a quote under one |
| `ledger_harness/images.py` | A drawing as a picture: whole sheet, region, rulers |
| `ledger_harness/units.py`, `expr.py` | Quantities with units; a safe expression evaluator |
| `ledger_harness/checker.py` | The code checker and its six failure classes |
| `ledger_harness/gate.py`, `budget.py`, `journal.py` | Finishing gate, call budget, cost journal |
| `ledger_harness/tools.py` | The tools the model gets, and the rules they enforce |
| `ledger_harness/prompts.py` | The two fixed system prompts |
| `ledger_harness/run.py` | One task from first message to final message |
| `ledger_harness/drivers/` | `claude_code.py` (a real model) and `mock.py` (canned turns) |
| `tests/` | Tests of the rules above |

## The model loop

`ledger_harness/drivers/claude_code.py` runs the Claude Code CLI (pinned in
`package.json`) as the model loop, one process per session. Its built-in tools are
switched off and no settings, plugins or project files are loaded: each call
carries the harness's system prompt and its own tools, nothing else. The CLI reads
`ANTHROPIC_BASE_URL` and `ANTHROPIC_API_KEY`, which the evaluator injects.

`EL_DRIVER=mock` replaces the model with canned turns from a script
(`EL_MOCK_SCRIPT`). Tool calls still run for real.

## Settings

All optional, as `env:` in `submission.yaml`.

| Variable | Default | Meaning |
|---|---|---|
| `EL_DRIVER` | `claude-code` | `claude-code` or `mock` |
| `EL_READ_EFFORT`, `EL_SOLVE_EFFORT` | `high`, `high` | Reasoning effort of the two sessions. Reading ran at `low` at first to save tokens; reading-only runs showed the ledger then supported fewer of the register's requirements (86 % against 93 %) |
| `EL_TWO_SESSIONS` | `1` | `0`: one session reads and solves (for ablation) |
| `EL_USE_CHECKER` | `1` | `0`: `finish` is always accepted (for ablation) |
| `EL_TOKEN_CAP` | `100000000` | Tokens a task may use |
| `EL_SAME_CHECK_LIMIT`, `EL_MAX_RESTARTS` | `3`, `1` | When a stuck conversation is replaced |
| `EL_READ_CONTEXT_LIMIT` | `60000` | Tokens of context past which reading hands over to a fresh conversation (`0`: never) |
| `EL_SOLVE_CONTEXT_LIMIT` | `120000` | Tokens of context past which solving hands over to a fresh conversation (`0`: never) |
| `EL_IDLE_SEC` | `1500` | A model loop silent this long is stopped and resumed |
| `EL_BUDGET_ASK` | unset | Local runs only: a folder. At the token cap the harness writes `budget-request.json` there and waits for `budget-answer.json` (`{"add": N}`, `{"cap": N}` or `{"stop": true}`), then resumes the same conversation. Unset, it wraps up on its own |
| `EL_RECORD_PATH` | unset | Where to write the run record (JSON) |
| `EL_PRICE_WEIGHTS` | `1,1.25,0.05,5` | Relative price of input, cache write, cache read, output |

## Running the tests

```sh
python -m venv .venv && .venv/bin/pip install -r requirements.txt
.venv/bin/python -m unittest discover -s tests
```

## Limits

- The checker checks what the ledger states. A requirement the reading session never
  recorded is not checked.
- A value read from a drawing is confirmed by a second reading, not by code.
- Clause numbers are recognised in the common styles (decimal, hyphenated,
  parenthesised paragraphs, "Section N", steps, tables). A document numbered some
  other way gets no clause from code, and the row keeps what the model wrote.
- Tasks state different rules for their registers (rows read, what counts against a
  row). The export's defaults are the cautious reading of those rules; the solving
  session is told to follow what the task says.
- A requirement that cannot be written as an expression is covered by an attestation:
  the agent points to the words in its deliverable, and code confirms those words are
  there. That shows the requirement was addressed, not that it was met.

## License and attribution

Apache License 2.0 (see `LICENSE`). `taskbridge.py` is from
[google-research/ple](https://github.com/google-research/ple) (Copyright 2026 Google
LLC, Apache-2.0), unmodified. The Claude Code CLI is installed from npm at build time
under its own terms and is not part of this repository.
