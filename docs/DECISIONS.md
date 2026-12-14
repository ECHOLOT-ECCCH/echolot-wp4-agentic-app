# Decisions

Newest at the bottom. Each entry: date, what was decided, why. Elexifier's log is in
`docs/archive/elexifier/DECISIONS.md`.

## 2026-10-27 The repository becomes a lightweight agentic workbench for ECHOLOT

- The Elexifier app (dictionary conversion to DMLex, last commit `98999b1`) is cut down to a POC
  for per-record tasks over datasets: entity reconciliation through the ECHOLOT service first,
  enrichment and similar tasks later.
- The workflow is: files and preview, a chat that agrees what to do with each record, a Python
  script the agent writes (`process(record, ctx)`), runs on a Prefect deployment next to the
  services, and results to review and export. Task knowledge lives in service docs and scripts,
  not in the platform.
- Kept from Elexifier: the Pydantic AI runtime and `VercelAIAdapter` streaming, UI-message
  persistence, the approval flow, the tool result contract, the assistant-ui chat, the
  three-pane shell and the file upload.
- Dropped: XML/PDF/DMLex pipeline, Keycloak and sessions, bring-your-own-key credentials and the
  model catalog, Postgres, Procrastinate, NOTIFY/SSE, Garage, Caddy, the Docker sandbox runner
  and custom steps, and the deployment bundle.
- Execution moves to Prefect because ECHOLOT already uses it, the services are reachable from
  its host (ECHOLOT binds to 127.0.0.1:5000), and the service keys can stay there. The app talks
  to the Prefect REST API with httpx, verified against Prefect 3.7.5.dev5:
  - `/deployments/name/{flow}/{deployment}`, `/deployments/{id}/create_flow_run`,
    `/flow_runs/{id}`, `/flow_runs/{id}/set_state`.
  - Basic auth through `PREFECT_API_AUTH_STRING` / `PREFECT_SERVER_API_AUTH_STRING`.
  - `PREFECT_RUNNER_POLL_FREQUENCY` defaults to 10 s.
- Prefect parameters carry the script and URLs, not data. The runner pulls input and pushes
  progress and results to the app with a per-run token.
- Accepted for the POC: scripts run unsandboxed on the runner host after approval, and the app
  has no login (it binds to 127.0.0.1). Hardening is listed in PLAN section 14.

## 2026-10-27 Server skeleton (M0.2)

- Installed: FastAPI 0.162, SQLAlchemy 2.1.6, aiosqlite 0.22.1, pydantic 2.14, pydantic-settings
  2.16, uvicorn 0.54, structlog 26.1.
- SQLite pragmas are set on every connection: WAL, `busy_timeout=5000`, `foreign_keys=ON` (the
  cascades in `db.py` depend on it). Timestamps go through `UTCDateTime`, which stores naive UTC
  and returns aware UTC; defaults are set in Python (`utcnow`), not as server defaults.
- `runs.limit` is called `record_limit` (`limit` is an SQL keyword); `runs` also stores the
  `purpose` shown on the approval card.
- Storage keeps only `LocalStorage`, rooted at `ECHO_DATA_DIR` next to `app.db`; keys start with
  `workspaces/`. The Storage protocol and S3 backend can come back from `98999b1` with the
  object-store data plane.
- CI is cut to the check job until M0.6 (the old e2e and image publishing referenced deleted
  files).
- Dev machine: Node 22 installed with nvm (`nvm use 22`); the default Node there is 20.

## 2026-10-27 Records (M0.3)

- Uploads are raw request bodies only (`?name=` or `X-File-Name`), as the web app and
  `curl --data-binary` send them; the multipart path of the old router is dropped.
- CSV: the encoding is sniffed from the first 64 KB (BOM → `utf-8-sig`, valid UTF-8 → `utf-8`,
  otherwise `latin-1`, which never fails); the delimiter from `,;\t|` with `csv.Sniffer`; the
  first row is always the header. Empty and duplicate header names become `column_N` / `name_2`.
  Rows shorter than the header are filled with empty strings; longer rows add `column_N` keys.
  Both are counted in `meta.ragged_rows` with the first line numbers. Blank rows are skipped.
- JSON: a list of objects, or an object holding exactly one list (ECHOLOT's `{"entities": [...]}`),
  parsed whole up to 200 MB. JSONL streams; lines that are not objects are counted and skipped.
- A file that cannot be read as records is still stored, with `meta.format = null` and
  `meta.error`.
- The runner's input line is `{"_row": n, "record": {...}}` (PLAN 7.3 updated).
- Measured: a 100 MB, 678,651-row CSV uploads and normalizes in 3.4 s with server RSS flat at
  74–76 MB; a page at offset 1,000 answers in 21 ms.

## 2026-10-27 Agent and chat (M0.4)

- pydantic-ai-slim 2.62 (Elexifier ran 2.43). `VercelAIAdapter(sdk_version=7)`, `from_request`,
  `build_run_input`, `dump_messages(..., sdk_version=7)` and `run_stream(on_complete=...)` are
  unchanged, so `runtime.py` is lifted as is; the approval tests pass unchanged in substance.
- The model comes from `ECHO_MODEL_*` (`model_from_settings`); a provider that cannot be built
  answers 400 naming the settings. No per-turn model override, no usage records.
- `ui_messages.py` keeps normalization, `restore_attachments` and the viewing note; the PDF
  region and entry context chips are gone. Viewing kinds: file (with an optional row), task,
  script; run follows in M1.4.
- The workspace block in the instructions lists up to 20 input files with their record counts
  and file ids, and whether task notes exist, so the model rarely needs `list_files` first.
- Tool tests drive the real agent with a scripted `FunctionModel` (`tests/conftest.call_tool`).

## 2026-10-27 Web prune (M0.5)

- Removed: the PDF, entries, mapping, runs, steps, settings and auth features, the model picker,
  the PDF viewer, context chips, the SSE client and the XML tool bodies; dependencies react-pdf,
  pdfjs-dist, `@codemirror/lang-xml` and `@codemirror/merge`. The web package is `@echolot/web`.
- Routes: `/` (workspaces) and `/w/$workspaceId`. The preview store's targets are file (with an
  optional row), task, script and run, matching the server's ui-actions.
- Records open in a paged table (50 rows a page, go to row); clicking a row selects it, so the
  "[Looking at: …]" note names the row. A row the agent opens brings its page into view (state
  adjusted during render, which the linter accepts, instead of an effect).
- The task notes editor is the old spec editor on `GET/PUT /api/workspaces/{id}/task`; it is
  wired now, and M1.1 adds the agent's tools for it.
- Bug found in the walk-through: a conversation created by POST could answer 404 on the
  immediate GET of its messages, because the session dependency committed after the response
  was sent. `DbSession` now uses `Depends(get_db, scope="function")` (FastAPI 0.162), which
  commits before the response goes out.
- Walk-through (Playwright script against uvicorn + Vite, test model): create a workspace,
  upload a 120-row CSV, page to rows 50–99, select row 57, ask "What files do I have?", allow
  the demo tool, the turn completes; the stored message carries
  "[Looking at: row 57 of the file people.csv (file_id …)]".

## 2026-10-27 e2e and CI (M0.6)

- The Playwright config starts the API itself with the test model and SQLite under `data/e2e`
  (gitignored), and Vite; no login state, no Keycloak. Fixture: `e2e/fixtures/people.csv`
  (120 rows).
- Smoke tests: browse records (paging, go to row, select a row); chat with the test model,
  allow the demo tool, the conversation survives a reload; write and save the task notes.
  CodeMirror puts its aria-label on the wrapper, so the tests click `.cm-content` inside it.
- CI: the check job (no services) and the e2e job (Chromium with deps). Not run yet: the
  workflow only runs on GitHub, and nothing has been pushed.

## 2026-10-27 Task notes for the agent (M1.1)

- One text per workspace (`workspaces.task_md`), no versions: scripts are versioned and a run
  records its script, which is what reproducibility needs.
- Notes up to 4,000 characters go into the instructions block every turn, quoted, so a user's
  edit is in the model's context on the next turn without a tool call; longer notes are named
  and read with `task_read`.
- Without SSE, the chat refetches what changed: on each `data-ui-action` the target's query
  (task notes, files), and at the end of a turn the files and task notes.
- The editor keeps a draft only while the user is editing; a newer stored version (the agent
  wrote meanwhile) replaces the text when there is no draft, otherwise the header says so and
  offers "Discard mine".

## 2026-10-27 Scripts (M1.2)

- `check_script` (AST only, nothing is executed in the app): `process` must be a top-level
  `def` (not `async def`) taking `(record, ctx)`; extra parameters need defaults. `setup`, if
  present, takes `(ctx)`. Every `.service(...)` call needs a literal string as its first
  argument; the names, in order of first use, are stored on the version and shown as badges
  (and later on the approval card). Errors name the line and what is wrong.
- Versions are numbered per workspace (`max + 1`); the unique constraint turns a concurrent
  double write into an error rather than two versions 3. Good enough for the POC.
- `GET .../scripts` lists summaries without code; `GET .../scripts/{n|latest}` has the code.
  A saved user edit is version n+1 with author `user`; the agent sees "written by the user" in
  its workspace block and in `script_read`.

## 2026-10-27 Runner package (M1.3)

- `runner/` depends on httpx and rapidfuzz only; Prefect is the optional extra `flow` (M2). uv
  locks extras too, so `uv.lock` carries Prefect 3.8.8 and its tree without installing it, and
  the shared resolution pins websockets to 16.1 for the whole workspace.
- Records are processed on a thread pool with a bounded window (`concurrency × 4` in flight);
  results are written as the oldest pending record finishes, so the file is in `_row` order
  without holding all results in memory.
- Per-service concurrency is a semaphore inside `ServiceClient`, shared by all threads, so a run
  with `concurrency=16` against a service limited to 3 never has more than 3 calls in flight.
- Retries apply to the service's `retry_statuses`, timeouts and transport errors, with backoff
  `backoff_s × 2^n`; other 4xx/5xx fail the record at once. Errors read
  `ServiceError: 502 from echolot: <body excerpt> (after 3 attempts)`. Keys are only put in
  headers; `services.toml` rejects unknown keys, so an inline `api_key` is refused.
- `ctx.service(name)` for a name outside the run's services fails that record; a run service
  missing from the host's `services.toml`, or its key variable unset, fails the run before any
  record (no partial work against a misconfigured host).
- A record error keeps `type: message` in `_error`; the first 20 tracebacks go to the run log.
  `process` must return a dict without `_` keys, otherwise that record fails.
- Test packages: the runner's are in `runner/runner_tests/`, because two packages named
  `tests` clash in one pytest session.

## 2026-10-27 Executors and the runs API (M1.4)

- `ExecState.kind` uses Prefect's state type names for both executors, so the mapping of PLAN 7.5
  lives once (`runs.executor.app_status`). The LocalExecutor reports RUNNING / CANCELLING /
  COMPLETED / FAILED / CANCELLED from its subprocess, and CRASHED for a run it does not know (the
  app restarted).
- The LocalExecutor runs `python -m echolot_runner.cli params.json` in `data/runner/<run id>/`
  (params file mode 0600, it holds the token), with the app's environment and
  `RUNNER_SERVICES_FILE=ECHO_LOCAL_SERVICES_FILE` (default `./services.toml`, gitignored). The
  failure message is the CLI's "run failed: …" line, else the stderr tail.
- A run is committed before it is submitted (the runner may ask for its input at once). The
  first progress post moves a queued run to running; the poller never moves a run back to
  queued (Prefect can still say PENDING for a moment).
- The runner endpoints answer 404 for an unknown run, a wrong token and a finished run alike.
- The uploaded results are stored as a `result` file and normalized like an input, so they open
  as records too; the counts (`total`, `ok`, `error`) are taken from the file, not from the
  runner's last progress. COMPLETED without a result file is a failed run.
- Rows join each result line with its input record; the CSV export is input columns, output
  columns (renamed `<name>_out` on a clash), `status`, `error`, nested values as JSON, built by
  merging the two row-ordered streams.
- Retry-failed creates a new run over the failed rows with the latest script and the parent's
  concurrency and params (`selection = {"rows": [...]}`, `parent_run_id`).
- Tested over real HTTP: uvicorn on a free port inside the test, a fake service on another, the
  real runner subprocess: sample, full run with one failing record, rows, error filter, CSV and
  JSONL export, retry, cancel of a slow run, a failing setup, token checks.

## 2026-10-27 Run tools and prompt (M1.5)

- `submit_run` gained an optional `script_version` (PLAN 7.9 updated): the approval card shows
  which version will run, and the agent can pin the one it just wrote. Without it the latest
  version at approval time runs.
- A sample is a run with `limit` ≤ 25: the tool waits up to 120 s (polling the executor itself,
  not only the background poller) and returns the first 20 rows with input and output, values
  clipped. Larger runs return at once with an `open_run` ui-action.
- Run and service logic moved out of the router (`runs.service.start_run`,
  `retry_failed_run`) so the API and the tools share it; `AgentDeps` carries the executor.
- Service docs are read from `ECHO_SERVICES_DIR` (default `./services`) on every call, so a doc
  edited on disk is used at once; `README.md` there is not a service.
- The canned test model does not see `submit_run` and `retry_failed` (it calls every tool it
  sees; one demo approval per turn keeps the approval tests and the e2e meaningful). Real models
  and the FunctionModel tests see them.
- The system prompt is filled with a plain `replace("{workspace_block}", …)`: its code examples
  contain braces, which `str.format` would take for fields.
- Tool tests run against the live app (real port, real runner subprocess); a helper approves or
  denies the gated call through `DeferredToolResults`. A denied `submit_run` creates no run.

## 2026-10-27 Run UI (M1.6)

- The run list and an open run refetch every 2 s while unfinished and stop once finished; the
  run's status is part of the rows query key, so results appear when it turns done.
- The results table shows `#`, status, the output columns and the error first, then the input
  columns muted: the walk-through showed four input columns (a long URI first) pushing the
  outputs out of view.
- "Run 20" / "Run all" in the script editor start a run of the shown version on the chosen
  input file (a user action: no approval card); they are disabled while the editor has
  unsaved changes.
- Bug found by the e2e run: with a relative `ECHO_DATA_DIR` the LocalExecutor gave the runner a
  relative params path, but the subprocess starts in its own directory. The executor now
  resolves its root (regression test `test_local_executor.py`).
- Walk-through with a fake reconciler on :5099 (`services.toml` and a service doc in a scratch
  directory): a script calling `ctx.service("fakerecon")` ran on 20 records from the UI, 19 ok
  and 1 error (the fake's 502 after two attempts), with Retry 1 failed, CSV and JSONL offered.

## 2026-10-27 Flow and serve (M2.1)

- `echolot_runner.flow.run_script` (flow `run-script`, `persist_result=False`, no retries) calls
  the harness; the harness's `echolot_runner` log lines are forwarded to the flow run's logger.
  `python -m echolot_runner.serve` serves deployment `default` with `limit=RUNNER_MAX_RUNS`
  (default 4).
- Prefect 3.8.8 is in the root dev group (type checks, tests) and the runner's `flow` extra; the
  app does not import it. Its client side (`serve`, the runner) imports without the server API.
- Prefect 3.8.8's server cannot start with FastAPI ≥ 0.150 (`Body(min_items=...)`), and the
  workspace has FastAPI 0.162 for the app. So the flow is unit-tested through `run_script.fn`
  (no server, no run context), and a dev Prefect server runs in its own environment:
  `uvx --from 'prefect==3.8.8' --with 'fastapi<0.150' prefect server start` (docs/runner-host.md).
- Acceptance: with that server, `serve` from the workspace venv and a stand-in for the app's
  runner endpoints, a flow run created through the REST API with hand-written params completed in
  about 4 s (`PREFECT_RUNNER_POLL_FREQUENCY=2`) and uploaded 50 results.
- `~/.prefect` on the dev machine predates this work (ECHOLOT); the tests and the checks here ran
  with `PREFECT_HOME` in a scratch directory where a server was involved.

## 2026-10-27 Prefect executor (M2.2)

- `PrefectExecutor` (httpx, no Prefect import): deployment id looked up once by name and cached
  (forgotten on a 404 when creating a flow run), flow runs named `echolot-<run id prefix>` and
  tagged `echolot`, cancel as `set_state` CANCELLING (the serving runner then kills the
  process and reports CANCELLED). Basic auth as Prefect's client sends it:
  `Authorization: Basic base64(auth_string)`.
- Prefect wraps a flow's exception ("Flow run encountered an exception: RunFailed: …"); the
  prefix is stripped so the run's error reads in the runner's words. A flow run that no longer
  exists reports CRASHED; an unreachable server or a refused request raises `ExecutorError`,
  which the poller logs and retries on its next pass.
- The live tests switch to the Prefect executor with `ECHO_TEST_PREFECT_API_URL`; the fake
  service then listens on `ECHO_TEST_FAKE_SERVICE_PORT`, which the runner's `services.toml`
  names. Against a local Prefect 3.8.8 server with `serve` (poll frequency 1 s), the run tests
  (5, the token test skipped: it reads the local executor's params file) and the run-tool tests
  (6) pass: sample, full run with a failing record, rows, export, retry, cancel, setup failure.
- Regression caught on the way: moving the live fixture into `conftest.py` in M1.5 had cut the
  main run scenario test out of `test_runs.py` (make check stayed green with five tests). It is
  restored from `da9606a`, and the test lists of all test files were compared with M1.4.

## 2026-10-27 Live acceptance with Prefect and ECHOLOT (M2.3)

- On this machine: the app (`ECHO_EXECUTOR=prefect`, test model), a Prefect 3.8.8 server, the
  runner serving `run-script/default` (`PREFECT_RUNNER_POLL_FREQUENCY=2`) with `services.toml`
  pointing at ECHOLOT's standalone API on 127.0.0.1:5000. The key was loaded from ECHOLOT's
  `.env` into the runner's environment by the shell that started it, never printed.
- Data: 200 rows from 40 well-known people (mostly Basque art and letters) with a context
  sentence each; row 57 has an empty name, which the script turns into a record error.
- Script: strip `"` and `\` from the name, POST /reconcile, keep top QID, title, score, the
  number of candidates and the candidates.
- Results:
  - A 10-record sample went from submit to done in 5.7 s (runner poll 2 s, app poll 1 s).
  - The 200-record run took 53 s at concurrency 4, with progress in 22 steps; 199 ok and 1
    error (row 57, "ValueError: the record has no name"); the export had 201 lines.
  - Cancel after 11 records: CANCELLED about 3 s later. The Prefect server lists the runs as
    `echolot-<id>` with their states.
- Finding about the service, not the app: 90 of the 199 ok records got no candidate. Direct
  calls confirm it: Eduardo Chillida returns `[]` with and without a context sentence, Kirmen
  Uribe matches "Uribe (surname)" at 0.38, Albert Einstein matches Q937 at 0.98. Wikifier's
  `pageRankSqThreshold=0.8` seems to drop entities that are well known but not globally
  prominent. This goes into `services/echolot.md` (M3.1) and is the owner's to judge.

## 2026-10-27 The ECHOLOT service doc (M3.1, acceptance pending)

- `services/echolot.md` is written for the agent from the owner's context note and the M2.3
  findings: the entity and match shapes, the errors and which ones mean "stop", what the score
  does and does not mean, `matches: []` as a normal outcome, English only, the measured coverage
  gap, stripping `"` and `\`, and an example script that returns `top_qid`, `top_title`,
  `top_score`, `verdict` (agree, conflict, new, none from an existing Wikidata id) and the full
  `matches` list.
- `tests/test_service_docs.py` keeps the shipped docs honest: they parse, and the example script
  passes `check_script` and gives the four verdicts against a fake ECHOLOT through the real
  harness.
- The checklist box stays open until a real model has written a working script from the doc
  alone (needs a model key).

## 2026-10-27 Result cells (M3.2)

- `CellValue` renders every records and results cell: a list of objects with
  `wikidata_item_id` (or `title` and `url`) as up to three ranked candidates, each with the QID
  linked to wikidata.org, the title linked to its Wikipedia page and the score with a tooltip
  saying it ranks candidates and is not a certainty; "+N more" beyond three, the full list in
  the cell's tooltip. QID strings and http(s) URLs become links; empty lists read "none"; other
  values are compact JSON. A click on a link does not select the row.
- Checked on the 200-record ECHOLOT run of M2.3. The review also surfaced high-score matches of
  the wrong person (Rafael Ruiz Balerdi → Leonardo Balerdi 0.93, Aurelio Arteta → Mikel Arteta
  0.91), now in `services/echolot.md` so the agent flags them.

## 2026-10-27 Decisions per row (M3.3)

- A decision is `{"qid": "Q…"}` (a chosen candidate) or `{"qid": null}` ("none of these"),
  optionally with a note, stored per run and row (`run_decisions`); DELETE clears it. Only rows
  present in the run's results can be decided.
- Rows carry their decision; the rows endpoint filters on `decided` and on an output field's
  value (`field` + `equals`, e.g. the example script's `verdict`). The run view offers "not
  decided yet", "decided" and, when the output has a `verdict` column, one filter per verdict.
- The decision selector appears when an output column holds candidates (detected from the
  values, else a column named `matches`) and lists the row's candidates with a QID, plus "none of
  these".
- The CSV export gets a last `decision` column (the QID, `none`, or empty) as soon as the run has
  any decision; the JSONL export carries the decision object. `run_results` shows decisions to
  the agent.
- Checked on the 200-record ECHOLOT run of M2.3: "none of these" for row 6 (the wrong Balerdi)
  and Q220980 for row 12 (Pío Baroja) are in the "decided" filter and in the export. The check
  also caught a crash when an older API sent rows without a `decision` field; the selector now
  treats a missing decision as undecided.

## 2026-10-27 Service keys for the LocalExecutor (demo preparation)

- The app's `.env` is read into its settings, not into its process environment, so a service key
  put there never reached the runner subprocess: every run would fail with "needs its key in the
  environment variable …". The LocalExecutor now adds the `KEY=VALUE` lines of
  `ECHO_LOCAL_RUNNER_ENV_FILE` (default `./runner.env`, gitignored, read at every submit) to the
  subprocess's environment. Exporting the key in the shell that starts the app still works.
- On the Prefect runner host nothing changes: keys are in the runner's own environment
  (docs/runner-host.md).

## 2026-10-27 Dry run with a real model (demo preparation)

- Model: Claude Sonnet 5.5 through OpenRouter (`anthropic/claude-sonnet-5.5`); the Anthropic
  account had no API credit. Data: `demo/people-demo.csv`; services: the local executor and the
  real ECHOLOT.
- Five turns, driven like the browser (approval cards allowed): the agent profiled and sampled
  the file, read the ECHOLOT doc, wrote task notes, asked one question, wrote a readable script
  (accent-insensitive title check with rapidfuzz, threshold in `ctx.params`), ran an approved
  sample of 10 and the full 20, and reported honestly: 2 agree, 1 conflict, 13 new, 3 none, with
  Oteiza and Ruiz Balerdi flagged as wrong people. It noticed on its own that the Goya row's
  existing Q5593 is Picasso's QID. A second script version (retry with a shorter context) found
  nothing better, which it recorded in the task notes but hardly mentioned in the chat.
- Fixes from it: `run_status` takes `wait_s` (up to 60 s), because the agent polled it four
  times while a 20-record run went on; the prompt says to follow a run with one waiting call.
  The decision select has a fixed width (it varied per row).
- The conversation, tool groups, run view, candidate links and decisions rendered without
  browser errors.

## 2026-10-27 Usage screenshots

- `screenshots/` holds 15 step-by-step screenshots with a README, recorded against the app with
  Claude Sonnet 5.5 (OpenRouter), the local executor and `demo/people-demo.csv`;
  `apps/web/scripts/usage-screenshots.mjs` records them again (the agent's words vary per run).
- Recording them found a bug: a run started from the script view finished without its result file
  appearing under Results until the next agent turn. The run queries now refetch the file list
  when a run they follow finishes.
- Two demo-preparation entries above were dated 2026-10-28 by mistake; corrected to 2026-10-27.

## 2026-10-28 Repositories moved to the ECHOLOT-ECCCH organization

- This app: https://github.com/ECHOLOT-ECCCH/echolot-wp4-agentic-app, a copy of
  `pzajec/echolot-agentic-app` with its full history (`main`, the only branch). Issues and PRs
  were not copied.
- The ECHOLOT service: https://github.com/ECHOLOT-ECCCH/echolot-wp4-api-service, from
  `pzajec/ECHOLOT-reconciliation`. The uncommitted `/enrich` work was committed on `api-service`,
  which was then fast-forwarded into `main`; `main` is the branch to deploy, and PLAN 16 points
  there.
- The old repositories stay with their owner, to be archived.

## 2026-11-09 Accounts and bring-your-own model keys (M4.1, M4.2; branch `feat/users-and-byok`)

The owner asked for login and for users to bring their own keys and pick among model vendors,
"nice and simple, but robust enough to deploy for real testing with real users". Both existed in
Elexifier (`6ed7527` OIDC login with Keycloak, `84b1b04` credentials and catalogs) and were cut
for the demo. PLAN section 3 (Auth, Model) and the new contract 7.11 change with this entry.

- **Local accounts, not OIDC.** Elexifier's login needed a Keycloak next to the app; that is the
  part that made it heavy. Accounts here are e-mail and password, made by an admin (no sign-up:
  testers are invited), stored in the app's SQLite. Single sign-on stays possible later
  (BACKLOG). Passwords: stdlib scrypt with OWASP's N=2^15, r=8, p=3 (no new dependency),
  verified in a thread; unknown addresses are checked against a dummy hash so they take as long
  as a wrong password; at least 12 characters (between NIST's 8 and its 15 for password-only
  sign-in, as testers get a generated one first).
- **Server-side sessions** rather than signed cookies, so sign-out, a password change and
  disabling an account end sessions at once. The cookie holds a random token; the table holds
  its SHA-256. Expiry slides by use, written at most hourly.
- **CSRF by a required header** (`X-Echolot-Request`) on unsafe `/api/` requests, on top of
  SameSite=Lax: a page elsewhere cannot add the header without a CORS preflight that this app
  never answers. Simpler than Elexifier's double-submit token: no token to fetch or rotate. Done
  as pure ASGI middleware so the streamed chat and uploads pass untouched.
- **Throttling in memory** per e-mail and per client address. One process (PLAN section 3);
  a restart forgets the counts, acceptable for a pilot.
- **Workspaces are private.** Owner column, checked by a router dependency on every router under
  `/api/workspaces/{workspace_id}`, so a route that never loads the workspace is covered too.
  The test enumerates the routes from the OpenAPI schema (FastAPI 0.162 nests included routers,
  so `app.routes` does not list them) and expects 404 for another user and 401 for nobody. The
  workspace's own routes take the workspace as a dependency, so ownership is checked before the
  body is validated. Admins see only their own workspaces; nothing is shared yet.
- **Old databases.** No Alembic yet: `create_all` makes the new tables, and a short list of
  added columns is applied with `ALTER TABLE` at startup (`workspaces.owner_id`). Workspaces
  without an owner go to the first admin created.
- **One key per vendor per user**, Fernet-encrypted (`cryptography`, now a direct dependency)
  with `ECHO_SECRET_KEY` or a generated `<data_dir>/secret.key` (0600). Labelled multiple
  credentials per vendor (Elexifier) were dropped as more than testers need.
- **Vendors**: Anthropic, OpenAI, Google, Mistral, OpenRouter, DeepSeek. Mistral is new (an
  EU vendor, relevant to an EU project); it goes through `OpenAIChatModel` on
  `https://api.mistral.ai/v1`, because pydantic-ai's own Mistral provider needs the `mistralai`
  package. `openai_compatible` for users is off unless `ECHO_ALLOW_CUSTOM_ENDPOINTS`: a
  user-entered base URL lets a signed-in user make the server call internal addresses (SSRF);
  the operator's own `ECHO_MODEL_BASE_URL` is unaffected.
- **No silent fallback.** The SDKs read e.g. `OPENAI_API_KEY` when given no key; `build_model`
  now refuses a vendor that needs a key without one, so a user without a key never runs on a
  key in the server's environment.
- **The model choice is per user**, not per conversation or workspace: one place to look, and
  the agent run records which model and whose key served each turn. The server's
  `ECHO_MODEL_*` model is offered as "Server default" only when it is usable; with no key it is
  hidden and the chat answers 409 "add a key".
- **Model lists** come live from each vendor with the user's key (Elexifier's catalog, slimmed:
  no prices or capabilities), suggested models first, non-chat models (embeddings, speech,
  images) dropped, cached an hour per key; on failure the suggestions come back with the reason,
  and any id can be typed. A "Test" button sends one tiny request; its errors are shown with
  anything key-like masked.
- **Web.** `/login` and an `AuthGuard` around the rest; any 401 (API, upload, chat stream) goes
  to sign-in and back to the same page (`next` only accepts paths on this site). Settings has
  model keys, account and (for admins) users; a new user's temporary password is shown once.
  The model picker sits in the chat header. The chat transport now turns a refused turn's JSON
  body into its detail, which assistant-ui shows inline.
- Checked: `make check` (145 Python and 30 web tests) and `make e2e` (5 smoke tests, signing in
  with an account `playwright.config.ts` creates through `echolot-admin`). In a real browser:
  sign-in, the settings tabs, a Mistral key with a fake value (the vendor refused the listing,
  the suggestions appeared with the reason), a new user's temporary password, the picker in the
  chat header, and a turn refused for lack of a model showing the plain reason.
- Not done (M4.3): a pilot behind https with the owner.

## 2026-11-09 Docker Compose deployment (M4.3, first part)

The owner asked to prepare the app for docker-compose deployment.

- **Scripts do not run in the app's container by default.** With the local executor a script is
  a subprocess of the app, as the same user: it can read `/proc/1/environ` (the secret key, the
  server's model key) and `app.db` (the users' encrypted keys), so one tester's script could
  decrypt everyone's keys. The compose file therefore bundles what PLAN section 3 always meant
  runs to use: a Prefect server and a runner container (profile `runner`, on by default in
  `.env`), with no app volume and no app secret. A script reaches the app only with its run's
  token. The local executor stays available as `docker-compose.local-runs.yml`, documented as
  trusted users only. Independently, the local executor now drops the app's `ECHO_*` variables
  from the subprocess's environment (variables from `runner.env` still pass); that keeps
  secrets out of `os.environ` but is not isolation.
- **Service keys stay out of the app container** in the default stack: `config/` is mounted
  into the runner only (and into the app only by the local-runs override).
- **Caddy in front, the single-page app inside its image**, as Elexifier's `deploy/compose` did:
  automatic https for a domain, or `:80` behind an institution's proxy. Caddy proxies `/api`,
  `/runner` and `/healthz` and sends one `X-Forwarded-For` value, `{client_ip}`, which already
  honours `trusted_proxies`. uvicorn trusts it (`FORWARDED_ALLOW_IPS=*`, safe because the app
  publishes no port) and, in 0.54, takes the first value, so a client cannot choose its own
  address for sign-in throttling. Static files are compressed; the API is not, so the chat
  stream is passed on chunk by chunk (`flush_interval -1`). Security headers (nosniff, frame
  denial, referrer policy, HSTS) and caching (hashed assets immutable, the page revalidated)
  are set there.
- **One Dockerfile, three targets** (`web`, `app`, `runner`) from the repository root, with an
  allowlist `.dockerignore` so `deploy/.env` and `deploy/config/` never reach a build. The
  Python images install the locked dependencies first (cached), then the workspace packages
  non-editable; the app image has no Prefect and no dev tools, the runner image no app code.
  Both recipes were run on this machine with uv 0.9.5 (the image's) into fresh environments:
  the app imports and has `echolot-admin`, the runner has Prefect 3.8.8, neither has the other.
  Processes run as uid 10001.
- **The Prefect server is the official `prefecthq/prefect:3.8.8-python3.12` image**, with basic
  auth (`PREFECT_AUTH_STRING`, generated by `init.sh`, shared by app, server and runner). Our
  own environment cannot serve it: the workspace lock's FastAPI 0.162 breaks Prefect 3.8.8's
  server (docs/runner-host.md); the client side used by the runner is fine with it.
- **Compose features stay within v2.3** (this machine's): profiles, health conditions,
  `host-gateway`. `docker compose config` renders the default stack, the local-runs override
  and the smoke stack here, and refuses to start without `ECHO_SECRET_KEY` or
  `PREFECT_AUTH_STRING`. The three file paths (`APP_ENV_FILE`, `RUNNER_ENV_FILE`,
  `SERVICES_FILE`) are variables so the smoke test can use throwaway files.
- **Checked without Docker** (this account cannot reach the daemon, and downloading a Caddy
  binary to validate the Caddyfile was not allowed): the app and the runner from the
  image-equivalent environments, with the compose file's settings, against a Prefect 3.8.8
  server with basic auth; `smoke_check.py --api-only` passed: sign-in and the CSRF refusal, a
  streamed chat turn, a 3-record run through Prefect and the runner with the right results,
  sign-out. Neither log contained the secret key, the Prefect credentials or the password. The
  web stage was built from the allowlisted files alone. Not run here: the images, Caddy and the
  compose stack itself; CI's new `compose` job runs `deploy/smoke.sh`, which does all of it
  through Caddy, on the first push.


## 2026-11-09 An external Prefect server (M4.3)

The owner: "prefect will be running on some external address". The Compose deployment now
assumes that, and keeps the bundled server as an option.

- **The default stack is web and app.** The app sends runs to `ECHO_PREFECT_API_URL`; the runner
  serves the flow on that server, normally next to ECHOLOT on a host of its own
  (docs/runner-host.md, natively or with the runner image on the host's network, so ECHOLOT
  can stay on 127.0.0.1). `ECHO_PUBLIC_URL` defaults in `.env.example` to the site's own
  address, which that runner reaches through Caddy's `/runner/*`.
- **Options, by file rather than by profile.** `COMPOSE_PROFILES=runner` adds the runner to the
  stack, with the app's Prefect settings. `docker-compose.prefect.yml` adds a Prefect server
  of the stack's own and points the app and the runner at it (`init.sh --with-prefect` writes
  the `.env` for it; `smoke.sh` and CI use it). A separate file, because a runner depending on
  a server in an inactive profile is an error before Compose 2.20 (`required: false`).
- **One name per setting.** `.env` uses the app's names (`ECHO_PREFECT_API_URL`,
  `ECHO_PREFECT_AUTH_STRING`, `ECHO_PREFECT_API_KEY`), which reach the app through `env_file`;
  Compose maps them to the runner's `PREFECT_API_*` and the bundled server's
  `PREFECT_SERVER_API_AUTH_STRING`. `PREFECT_AUTH_STRING` is gone (the branch is unreleased).
  Empty values are safe: Prefect's client sends no header for an empty key or auth string
  (checked with 3.8.8).
- **An API key, too.** The executor sends `Bearer <key>` when only `ECHO_PREFECT_API_KEY` is set
  (Prefect Cloud, or a proxy with tokens), with basic auth first as in Prefect's client. A 403
  now reads as a refusal like a 401. This extends PLAN 7.6; the routes are unchanged.
- **The runner's Prefect follows the server.** `PREFECT_VERSION` (build argument; in `.env` for
  Compose) installs that version over uv.lock's 3.8.8 in the runner image; checked here with
  3.4.0 in an environment built as the image's: the runner imports and serves. The bundled
  server's image takes the same variable.
- **`echolot-admin check-runs`**, because we cannot test the owner's server from here: where
  runs go (the URL without credentials, the auth kind), then the server's version from
  `/admin/version` (or, when a server does not report it, that `/deployments/filter` answers
  like Prefect, which catches a URL without `/api`), the deployment, and its `status`, which
  Prefect sets to `READY` while a runner polls and `NOT_READY` 60 s after the last poll. A note
  says who can reach `ECHO_PUBLIC_URL` when it is a loopback or a one-label (Docker) name.
  `smoke.sh` waits for it to pass before the end-to-end check. The app also logs the Prefect
  URL and `ECHO_PUBLIC_URL` at start.
- **Checked against a real Prefect 3.8.8 server with basic auth** (uvx, as in M2.3): no runner →
  "no deployment"; wrong password and an API key against basic auth → refused (401); the URL
  without `/api` → "no Prefect API answers"; nothing listening → not reachable; with
  `echolot_runner.serve` running → all ok at the first try; 65 s after stopping it → "no runner
  has polled it lately". Credentials in the URL are not printed. `docker compose config`
  renders the default stack, the runner profile, the bundled override (and refuses it without
  an auth string) and the local-runs override; `init.sh` with and without `--with-prefect`
  writes a `.env` that Compose reads as intended. The images and the stack are still unbuilt
  here (no Docker daemon); CI's `compose` job covers the bundled variant.

## 2026-11-10 ECHOLOT's three reconciliation algorithms

ECHOLOT's `POST /reconcile` takes `?algorithm=wikifier|llm_based|rule_based` (default
`wikifier`), and that is its only per-request choice. The owner passed on the service's own
contract for dashboards; this app follows it in four places. Prefect is left as it was.

- **The agent's doc (`services/echolot.md`)** now describes the three: what each reads (for
  `rule_based` only `name`, `entity_type == "person"` and `information.gender`), what its
  matches look like (Wikipedia URLs for `wikifier`, Wikidata or ULAN URLs for the others), what
  its score means (`llm_based`: always 1.0, no confidence), and its traps: an empty reply from
  `llm_based` can be a failed Wikidata lookup, `rule_based` only knows its table and can change
  answers after a restart, scores are not comparable, agreement is by `wikidata_item_id`. A 503
  naming the algorithm means "not configured here", not "retry". The example script takes the
  algorithm from `ctx.params`, so the user switches between runs without a new script; a second
  example compares the algorithms per record (one column per algorithm, an `agreement` column).
  Both are run against a fake ECHOLOT in `test_service_docs.py`.
- **Matches are tagged with their algorithm** by the scripts (`{**m, "algorithm": a}`), because
  the reply's `algorithm` is outside the match list the review reads. The review then shows
  `llm_based`'s pick as "selected" instead of 1.00, names the algorithm in a list that mixes
  them, and the decision select offers every candidate column's QIDs once, with who proposed
  each ("wikifier 0.98, llm_based selected"). The server stores any QID, so nothing changed
  there.
- **The runner** gets `post(path, json, params)` (PLAN 7.1; a query in the path also works) and
  `concurrency_for` in `services.toml`: a lower limit for requests with a given query value,
  `{ "algorithm=llm_based" = 2 }` in the examples, because each such call makes six Wikidata
  requests and Wikidata's rate limit shows up as silent "no match". The narrower slot is taken
  before the service's, in a fixed order. In the runner, not in the script or the run's
  thread count, so a comparison script with 16 threads still keeps `llm_based` at 2.
- **Timeouts**: the examples go from 70 s to 180 s (the contract says at least 120: the first
  `rule_based` call indexes its table, `llm_based` retries Wikidata). 503 stays out of
  `retry_statuses`.
- Not changed: `uri` is still required; extra fields such as `algorithm` in our match lists are
  ours. Not tried against a live ECHOLOT: the instance on 127.0.0.1:5000 here still answers
  without the parameter (its `openapi.json` has none); the checkout next to this repository has
  the new code (`bdfd048`), whose registry and wikifier module match the contract.

## 2026-11-11 Enrichment from Wikidata (M5, planned)

- **What the owner wants:** the agent looks up what Wikidata holds for a sample's QIDs, suggests
  and analyses what to add, and writes the script that extracts the chosen data. Review happens
  on samples only: the datasets can have millions of rows, so the final script must run end to
  end, unattended. Everything per record is therefore one script (get the QID, however it is
  got, then extract), not a chain of runs.
- **Not prescribed:** where the QIDs come from (a column, reconciliation, reconciling only the
  rows without one, or reconciling anyway), the order of the steps, and the script's parameters.
  The user and the agent settle them per dataset; the docs show building blocks, not a flow.
- **Where the Wikidata access lives:** an endpoint in the ECHOLOT service,
  `POST /wikidata/statements`, not the app and not raw Wikidata from scripts. Turning Wikidata's
  JSON into usable values (item labels, dates at their precision, ranks) should be written once,
  not by the agent in every script; ECHOLOT already has the code for `/enrich`; caching,
  Wikimedia's User-Agent rule and rate limits belong in one place; and a large dataset may later
  need a local Wikidata copy behind the same endpoint, which scripts would not notice.
- **No new agent tools:** the agent explores through a sample run, like any service call, with
  the usual approval card. A direct lookup tool would make the app call a service itself (today
  only the runner does, with config and keys on the runner host). Revisit if the cards get in
  the way.
- **Two modes, one shape:** without `properties`, every property with a count and one example
  (exploring); with `properties`, every value of those (extracting). A famous person has
  hundreds of statements, most of them external identifiers, so an exploring script must
  condense what it returns: the agent reads at most 4,000 characters of a record.
- **Scale, noted for later:** at M2.3's rate (200 records in 53 s with `wikifier`) a million
  records take about three days to reconcile, before any Wikidata lookups, and Wikidata's
  public API is not meant for millions of requests. The app has not been run beyond 200 rows.

## 2026-11-11 `POST /wikidata/statements` in ECHOLOT (M5.1)

- Built in `echolot-wp4-api-service` on the branch `feat/wikidata-statements` (`eecc6a9`, off
  `llm-and-rule-based`, not pushed), on the Wikidata helpers `/enrich` uses: batches of 50,
  the label cache, dates at their precision. New: values keep their statement's rank
  (preferred first), carry typed fields beside `text` (`id` and `label` of items, `time`,
  `precision` and `calendar`, `amount` and `unit`, `language`), and a requested property the
  item lacks comes back as `count: 0`. Unknown QIDs are `found: false`, not an error; a
  redirect is followed and the reply's `id` is the target. Qualifiers and references are left
  out for now.
- That repository had no tests on this branch: pytest is added as a dev dependency, and 15
  tests run the endpoint against canned Wikidata replies (both modes, typed values, language
  fallback, the Julian calendar, redirects, unknown ids, bad input, 401, Wikidata failures).
- Live, 2026-11-11: summary of Q5593 and Q156736 together in 8.3 s with a cold label cache
  (92 KB; Picasso 435 properties, 365 of them external identifiers; Chillida 191 and 147);
  six chosen properties of both in 2.3 s, labels in Basque. Through the running service on
  127.0.0.1:5002, three properties of Aurelio Arteta in 0.8 s.
- Wikidata's data is not always right: on that day it gave Tel Aviv (Q33935) as Chillida's
  place of birth. The doc tells the agent to say values are copied as they stand.

## 2026-11-11 The Wikidata statements in the agent's doc (M5.2)

- `services/echolot.md` gets a last section on `/wikidata/statements`: the call, both modes,
  the reply with its typed values, errors, speed, and what to present. It names where a QID can
  come from (a column, `/reconcile` in the same script, both) without choosing: that is settled
  with the user per dataset. The front matter's description mentions it, so `list_services`
  shows it.
- Two short examples, both run through the harness against a fake in `test_service_docs.py`:
  an exploring script that condenses an item to one line per property and identifiers by name,
  each list cut to fit (checked on a fake item with 480 statements: under 4,000 characters), and
  an extracting script with one column per chosen property, values joined with `; ` and a
  `_qid` column beside item labels. The fake ECHOLOT in `run_script` now answers both endpoints.

## 2026-11-11 Lessons from the first deployment (M4.3)

- **Behind a proxy, the containers publish on 127.0.0.1 only:** Docker's published ports bypass
  `ufw`, so a port bound to the host's address would be open to the whole network around it.
- **ECHOLOT under a path prefix** runs with `--root-path <prefix>`, so its `/docs` work behind
  the prefix while the runner's calls without it still route.
- **The runner (uid 10001) must be able to read the mounted `services.toml`;** a group-only file
  fails every run at setup with `PermissionError`. It holds no secrets and stays world-readable.
- **Keys** are generated on the host, none copied from anyone's machine; testers bring their own.
- **Public repositories:** the organization disables deploy keys, so the owner made both
  repositories public.

## 2026-11-11 `service_call`: single requests on a card (M5.4)

- **Why:** looking at one QID, or trying one record, meant writing or changing the workspace's
  script, which makes a version, then a sample run. The M5 decision left this to be revisited
  when the cards got in the way; the owner chose a general tool over a Wikidata-specific one in
  the app, and a card for every call.
- **How it travels:** a call is stored apart from runs (`service_calls`) and goes through the
  executor like a one-record run. The runner gets the platform's own script, which sends the
  request with `ctx.service(name)`, and three endpoints under `/runner/calls/{id}` (PLAN 7.3)
  with a per-call token. So the service keys stay on the runner, as for runs, and both
  executors work unchanged. A call leaves no run, script version or result file; the tool waits
  up to 200 s (a service's 180 s timeout and its retries) and cancels after that.
- **The card** shows the purpose, the service, the method, path and query, and the body, so
  what leaves for the service is visible before it does. Only `service_call` is new on the
  approval list (CLAUDE.md, PLAN 7.9).
- **Limits:** POST or GET, a path from the service's doc (no URLs), a body up to 100,000
  characters, a reply kept up to 2 MB and shown to the model up to about 6,000 tokens, like any
  tool output. The prompt and `services/echolot.md` say when to use it (one item, one record,
  checking a request) and when to write a script instead.
- **Speed:** about the time of a sample run of one record: instant with the local executor, a
  few seconds through Prefect, where the runner checks for work every 2 s.

## 2026-11-12 `llm_based` through HiTZ's hosted service

- **The service:** HiTZ runs the Latxa reconciliation pipeline at
  `POST https://zerbitzuak.hitz.eus/api/reconciliation` (`name`, `info` as one text,
  `context`, `vector`, `top_k`). Its docs page shows no key for this endpoint, but it needs
  one, in an `apikey` header; keys come from https://zerbitzuak.hitz.eus/tresnak, Profile,
  Generate new API Key. Its reply has the draft's own fields (`desambiguation_result`,
  `full_results`, plus `reasoning`), so it is the hosted version of what `llm_based` ran locally.
- **Tried 2026-11-12:** Eduardo Chillida, Kirmen Uribe and Aurelio Arteta right (where
  `wikifier` found nothing or the wrong person), Pablo Picasso right, a made-up name "None";
  6 to 12 s per entity, 0.5 s with no candidates. With `vector` on it missed Arteta although
  the right candidate was in its list, so it stays off.
- **In ECHOLOT, not as a service of its own:** `llm_based` calls HiTZ whenever ECHOLOT has
  `HITZ_API_KEY`, and the local draft (the OpenAI-compatible path) otherwise. The algorithm name,
  its match format (one match, score 1.0) and the runner's `concurrency_for` stay as they were,
  so scripts, the review and the public API need nothing new. A key HiTZ refuses answers 503
  (not configured), not 502, so the runner does not retry every record.
- **For the agent:** `services/echolot.md` says what runs `llm_based`, its speed (about 500
  records an hour per concurrent call, so weeks for a million records at 2 calls), and these
  results.
- **Keys:** the local test used the owner's key on their machine. Since 2026-11-27 each user
  brings their own (DECISIONS 2026-11-27).

## 2026-11-23 Running scripts safely on a shared host (M6, planned)

- **Why now:** a deployment runs every user's scripts on one host, often inside an
  organization's network. A script is any Python, by design, and comes from a signed-in user,
  someone with a stolen password, or a dataset whose text steers the agent and a user who
  approves without reading. Reviewed on 2026-11-23 against the code and a running deployment.
  Without an account there is little to attack (sessions on every route, scrypt, throttled
  sign-in, runner endpoints 404 without the run's token; `/enrich` only fetches
  `*.wikipedia.org`). A script, though, can today:
  - reach the internet, the local network and the host's own services;
  - use unlimited memory, CPU, processes and disk, and run for ever;
  - read the runner's environment: ECHOLOT's API key (usable from anywhere when the API is
    public) and Prefect's credentials, and through Prefect every run's parameters:
    other users' scripts, and the tokens of runs in progress, enough to download their input
    and overwrite their results.
  Taking over the host still needs a way out of the container, an unpatched kernel or runtime
  flaw: the runner is not privileged, has no Docker socket, sees no host directory but
  `services.toml` (read-only) and runs as uid 10001.
- **The order (PLAN 12g):** the network first (M6.1) and limits (M6.2, M6.3): Compose and a few
  lines in the poller, and they stop the reach into the local network, the outage and the
  endless run. Then the secrets (M6.4), which needs the harness split in two processes. Small
  fixes last.
- **The network:** only in the one-host set-up, where Prefect, the app and the runner share a
  Compose project. With an external Prefect server the runner needs a route out to it and to the
  app's public address; there, limiting where it goes is the runner host's firewall's job. Scripts
  are meant to reach the outside only through `ctx.service` (CLAUDE.md), so the internal network
  takes nothing a script should have.
- **The timeout:** in the app, through the executor's `cancel`, because Prefect's serve runs each
  flow run in a process of its own and kills it on cancel (SIGTERM, then SIGKILL; checked in
  Prefect 3.8.8), which a timeout inside the flow cannot do to a thread stuck in a script. No
  progress for 30 minutes is generous: the slowest normal record is a service's 180 s timeout
  with its retries. The 24-hour ceiling suits a host that runs samples (owner, 2026-11-13:
  large runs go elsewhere later); a deployment for large runs raises it or turns it off. A
  cancelled run keeps no results, as before.
- **Not now:** a throwaway container per run (the Elexifier sandbox's way). It isolates runs
  from each other best, but the app or a launcher then needs the Docker socket, which is root on
  the host. M6.4 gets the part that matters here, secrets out of the script's reach, without it.

## 2026-11-24 The host's firewall refuses the runner's bridge (M6.1 done)

- **Why:** Docker's internal network stops forwarding, not traffic to the host's own addresses: a
  script in the runner reached the host's services on the bridge's address. Only the host's
  firewall can refuse that.
- deploy/README.md gives the rule (refuse what comes in on `echolot-runs` before any rule that
  allows a port), says to check `ufw status`, and to allow ssh before turning ufw on.

## 2026-11-24 M6.4 design: scripts in a container of their own (proposed, for the owner)

- **Today:** the harness loads the script with `exec` into its own process. Everything the run
  holds is a line of Python away: the run's token and URLs, the HTTP client, the service keys
  (in each `ServiceClient`'s headers) and the Prefect credentials (in the environment, and with
  them every run's parameters on the Prefect server).
- **Why not the planned child process in the runner's container.** Checked in a running runner
  container (2026-11-24, variable names only): every process there runs as uid 10001 and reads every
  other's `/proc/<pid>/environ`: Prefect's serve (pid 1), Prefect's multiprocessing resource
  tracker and each flow-run process carry `ECHOLOT_API_KEY` and `PREFECT_API_AUTH_STRING`. A
  child with an empty environment still reads its parents'. Making each of them non-dumpable
  would close `/proc`, but Prefect starts helpers we do not control, and a flow-run process
  needs the Prefect credentials to report its state. The same uid also reads other runs' files
  in `/tmp` (a run killed for memory left its input there) and signals every process.
- **The design.** A second container, `sandbox`, runs the scripts; the runner keeps all that is
  secret and makes the service calls.
  - The sandbox has no network at all (`network_mode: none`), no env file, a read-only
    filesystem with a size-capped `/tmp`, and limits of its own (most of the runner's memory
    moves there). A script cannot open a connection: PLAN 7.1's rule, until now only in the
    agent's prompt, is enforced.
  - Its supervisor (`python -m echolot_runner.sandbox`) starts as root with only `CAP_SETUID`,
    `CAP_SETGID` and `CAP_KILL` (`cap_drop: [ALL]`, `no-new-privileges`). It listens on a Unix
    socket in a root-owned tmpfs volume, so a script cannot replace the socket, and for each
    connection starts a worker under a uid of its own: a fresh one per run from a range, not
    reused before the container restarts. It reads nothing from the connection; the worker
    talks to the harness directly.
  - The worker (`python -m echolot_runner.worker`) has an empty environment, makes itself
    non-dumpable, loads the script and runs `setup` and `process` on its thread pool as the
    harness does now. `ctx.service(name).get/post` sends the request over the connection and
    waits for the reply (or `ServiceError`); `ctx.log` and `ctx.params` as now. It receives the
    script, `script_params`, the service names and the records, never the token, URLs or keys.
  - The harness, in the runner, connects to the socket (mounted read-only), streams the records,
    writes the results and posts progress as now, and makes the service calls with
    `ServiceClient`, so keys, retries and concurrency limits stay where they are. It treats what
    the worker sends as untrusted: a service of the run, GET or POST, a path under the service's
    base URL, a size cap per message, only rows it sent.
  - When the connection ends (the run is done or cancelled, the M6.3 timeout, the flow-run
    process killed), the supervisor kills every process of that uid. When the worker dies (out
    of memory in the sandbox), the harness fails the run with that reason; the runner and other
    runs carry on.
- **What it gives:** a script finds no secret or token in its container, reaches no address,
  sees neither the runner's processes nor its files, and cannot read, signal or leave files for
  another run (another uid; the worker is non-dumpable).
- **What stays:** a script calls the run's services as the user approved; a runaway script can
  slow the other runs' scripts within the sandbox's limits, not the runner or the host; a kernel
  flaw stays the way out of any container.
- **Without Docker** (a native runner host, the LocalExecutor in dev and tests) the harness
  starts the worker as a child process with an empty environment over a socket pair: the same
  protocol and code, but the same uid, so it stops only careless access. Those set-ups are for
  trusted users, as now.
- **Contracts:** 7.1 unchanged for scripts except that the network rule is enforced; 7.2 to 7.4
  unchanged; the worker protocol is internal to the runner package (documented in `worker.py`).
- **With it:** `no-new-privileges` and `cap_drop: [ALL]` on the runner too (from M6.5), since its
  Compose service changes anyway.
- **Cost:** worker and supervisor about 250 lines, the harness's side about 150, Compose, tests
  in the child-process mode, smoke probes; about two days. Messaging adds well under a
  millisecond per record and per call, against service calls of 100 ms and more.
- **Considered:** one uid for all workers (no capabilities after binding the socket), simpler but
  concurrent runs could signal each other and read what the other leaves in `/tmp`; a container
  per run, which needs the Docker socket (DECISIONS 2026-11-23).

## 2026-11-24 M6.4 built: what the design did not say

- **Go-ahead:** the owner approved the design as proposed, with the supervisor's three
  capabilities and the memory split: runner 1 GB (its `/tmp` 512 MB), sandbox 2 GB.
- **Only the runner may open the socket:** root:10001, mode 0660, in a root-owned volume. A
  script cannot even ask the supervisor for a worker, let alone replace the socket.
- **The exit code reaches the harness:** after a worker ends, the supervisor sends
  `{"t": "exit", "code"}` before closing its copy of the connection, so a run killed for memory
  says so instead of "ended unexpectedly".
- **Per worker:** at most 256 processes and threads (`RLIMIT_NPROC`, which the uid of its own
  makes per run), no core dumps, non-dumpable, umask 077, a private directory as `HOME` and
  `TMPDIR`. When a worker ends, its uid's processes are killed and its uid removes what it left
  in `/tmp`.
- **`print()` goes to the run log** (it went to the runner's stdout, where nobody read it), and
  stderr as warnings. PLAN 7.1 and the agent's prompt say so.
- **The service path is checked** now that it comes from an untrusted process: `ServiceClient`
  refuses a path that leads to another host or out of the service's own path, `..` included,
  percent-encoded too.
- **Without the sandbox** (`RUNNER_SANDBOX_SOCKET` unset: tests, the app's LocalExecutor, a
  native runner host) the harness starts the same worker as a child process with an empty
  environment.
- **Checks:** `runner_tests/test_worker.py` (no secret in the worker's environment or memory,
  with a negative control run by hand; logs; a worker that dies or lies; paths; mistakes that
  fail one record), `test_sandbox.py` (the supervisor as an ordinary user: runs, the exit code,
  a stopped run ends its worker), and `deploy/smoke.sh --sandbox` in Docker: a uid of its own, no
  key or credential in the environment or `/proc`, no address, a service call through the
  runner, a run beside it out of reach, a memory-hog run that fails without harm to the next.

## 2026-11-24 M6.5: the documentation pages, and ECHOLOT as a user

- **The docs pages:** the app's `/api/docs` and `/api/openapi.json` answered without a session,
  listing every route. `ECHO_API_DOCS` turns them off; it defaults to on for development and the
  Compose deployment sets it off. ECHOLOT's `/docs`, `/redoc` and `/openapi.json` answer without
  a key too; its `API_DOCS` stays on by default, since partners running their own ECHOLOT read
  them, and a deployment whose API is public sets it off. If partners need a public API's docs
  page, turning it back on is one line.
- **ECHOLOT as a user:** its image ran as root. It now runs as uid 10001 (its Dockerfile, branch
  `feat/hardening` of its repository); it writes only to `/tmp`, and the mounted ULAN table must
  be world-readable.

## 2026-11-24 Full runs on ACDH's Prefect, through GitHub repositories (direction)

The owner: a full run over a whole dataset goes to the partner's Prefect at ACDH (OeAW).
Everything else stays in the app, with its own Prefect and runner:
- designing the script with the agent;
- runs on samples;
- the agent's single service calls.

The one firm requirement from the partner so far is that the work goes through GitHub
repositories. Their initial proposal is https://github.com/ECHOLOT-ECCCH/echolot-WP4-prefect-flows
(Matthias Schlögl, July 2026):
- **Server and compute:** Prefect 3.7.7 with basic auth. Flows run as pods on OeAW's Kubernetes
  cluster, work pool `acdh cluster workpool`.
- **Deploying:** a push to the flows repository's `main` deploys them (`prefect deploy --all` in
  GitHub Actions). Each pod clones that repository and installs its requirements.
- **Secrets:** Prefect Secret blocks, named in the flows' parameters.
- **Data moves through git.** The pipeline clones a data repository (`ECHOLOT-ECCCH/edm2hdto` in
  its `prefect.yaml`), converts the records with X3ML, pushes the RDF to a branch of its own and
  registers digital twins in ECCCH.
- **Reconciliation** is only a sketch, on the unmerged branch `ms/reconcile-dataset-flow`: Wikifier
  only, with the entities inline as a parameter.

What follows for us:
- **Scripts are reviewed before they run there.** A workbench script is new code for each
  dataset, and our sandbox is not part of their set-up, so the review in git is the gate: the
  approved script goes to a repository as a pull request, someone merges it, and the full run
  runs that exact commit.
- **Proposal, to settle with ACDH:**
  1. The workbench commits to a data repository, on a branch, and opens a pull request. The
     repository is made once, by hand (for example `ECHOLOT-ECCCH/workbench-runs`, private),
     with a folder per workspace. It is the only repository the app may write to. Each
     folder holds:
     - the script;
     - `run.yaml`: the script, the input, the services and `script_params`, with secrets by
       name only;
     - the input: the whole dataset, as uploaded to the workbench.
  2. After the merge, the app starts the run on ACDH's Prefect with the repository, the merged
     commit and the paths. This is a second `PrefectExecutor`. It needs no run token, since the
     data is in git.
  3. One generic flow on their side, added once with one entry in their `prefect.yaml`:
     - clones the repository at that commit;
     - runs the script with our harness, reading and writing files;
     - takes the service keys from their Secret blocks;
     - commits the results to a branch `workbench/<run>`.
  4. The app follows the run's state and reads the results from that branch for the run
     review.
- **In the runner:** a file mode for the harness (input and results as files, no app URLs). The
  contracts in PLAN 7 stay as they are for runs in the app.
- **Open:**
  - who reviews and merges;
  - datasets that already have a data repository of their own (like `edm2hdto`): read from
    it instead of copying;
  - the app's GitHub credential for private repositories (a GitHub App or a fine-grained
    token), held only by the app;
  - files over GitHub's 100 MB limit (git-lfs, which their pods install);
  - where ECHOLOT's API runs for full runs;
  - whether results come back to the app, or the pipeline goes on to the wiki or ECCCH.

## 2026-11-24 A local install with one command (M4.4)

The owner: a local install with a script. Until now a newcomer had to clone ECHOLOT's repository
too, make a key, write a Compose file and edit `.env` and `services.toml`; and `init.sh
--with-prefect` writes a `services.toml` (`host.docker.internal`) that its own runner, on the
internal network `runs`, cannot reach.

- **The same stack as on a server** (`docker-compose.yml` with `docker-compose.prefect.yml`), so
  there is one thing to test, and scripts run in the sandbox on a laptop too. The alternative,
  scripts inside the app container (`docker-compose.local-runs.yml`), is lighter by Prefect and
  the runner, but a script then reads the app's data and keys. Idle, the stack takes about 700 MB.
- **ECHOLOT in the stack** (`docker-compose.echolot.yml`): built from its GitHub repository's
  `main`, so no second clone; on the networks `default` and `runs`, with nothing published.
- **For this computer only:** the web port is bound to 127.0.0.1, with plain http and cookies
  without `Secure`. The first free pair of ports from 8080 on is taken (workbench, Prefect's
  UI), checked on 127.0.0.1 and ::1, since "localhost" may mean either in a browser.
- **No questions asked.** Without any key, `rule_based` works: the script fetches the ULAN table
  (24 MB, the project's public WP4 repository, at a fixed commit, with a checksum). The other
  algorithms' keys go in `deploy/local/echolot.env`. The first account is `admin@localhost`,
  with a generated password printed once.
- **Its own names:** settings and keys in `deploy/local/` (ignored by git), Compose project
  `echolot-local`, images `echolot-local/*`, so it does not touch a server set-up on the same
  machine. The script makes these files once and never overwrites them.
- **No other tools:** POSIX sh, Docker with Compose, curl; not python3.
- **Left out** (owner: just the local install): a one-command server install, images from a
  registry, the fix to `init.sh --with-prefect`, running the script in CI.

## 2026-11-26 Requests for an account, approved by an admin (M4.5)

The owner: people register themselves, and an admin approves each account before it can
sign in. Of three options (in the app only; e-mail notices; e-mail notices and a check that the
address is the person's), the owner chose the last. Until now accounts were made only by an admin
(2026-11-09, "no sign-up"); PLAN 7.11 and CLAUDE.md change with this entry, and 7.12 is the
contract.

- **The address check.** Without it an admin approves a name and an address that nobody has
  shown to be theirs. The link proves that the person reads that mailbox, and the confirmation
  is what tells the admins.
- **Off by default, per server, and only with mail:** the local install and other deployments
  keep accounts made by admins. The settings refuse registration without a mail backend.
- **One answer for every address** ("check your inbox", 202), so the form does not tell who
  has an account; the e-mail tells the owner of the address. The password is hashed every time,
  so the timing does not tell either.
- **The first request stands.** Asking again for an unconfirmed address sends its link again
  and keeps the first password: otherwise someone could put in their own password and have the
  owner of the address confirm it.
- **Confirming takes a click** on the page the link opens, not the opening itself: mail systems
  (Microsoft's Safe Links and the like) open links to check them.
- **Rejected requests are deleted** with what the person entered, and unconfirmed ones after two
  days; nothing about people who were not let in is kept. Only a confirmed address is told of a
  rejection.
- **All active admins are e-mailed** about a confirmed request and see a count on Settings →
  Users; one named reviewer is a later choice (BACKLOG).
- **Abuse:** limits per address and per client address, a hidden field for robots, at most 50
  requests waiting. No CAPTCHA: it would put a third party in the page.
- **Mail with the standard library** (smtplib in a thread), no new dependency. A file backend
  writes `.eml` files for development and the Playwright test.
- **`ECHO_SITE_URL`** for the links, because in a Compose stack `ECHO_PUBLIC_URL` is the address
  the runner uses (`http://app:8000` with the bundled runner).
- **Left out:** password reset by e-mail (now possible, BACKLOG), an allow-list of e-mail
  domains, a reason in the rejection e-mail.

## 2026-11-27 Work reaches `main` through pull requests

The owner. Until now a feature branch stayed on the developer's machine and `main` was
fast-forwarded and pushed from there, because the GitHub token in use could not open pull
requests in ECHOLOT-ECCCH (2026-11-24). Nobody could see a change on GitHub before it was in
`main`, and CI ran only after `main` had changed.

- **From now on:** a branch per task, pushed to GitHub, with a pull request; CI runs on it
  (`.github/workflows/ci.yml` runs on pull requests). The owner reviews and merges on GitHub.
- **Merge commits, never squash or rebase,** as before: CHANGELOG.md cites commit hashes, and
  a merge commit keeps them.
- **Nobody pushes to `main`,** Claude included; deployments are made from `main` after a
  merge (since 2026-12-02 without a record here).
- **Open:** branch protection on `main` (only merged pull requests with green CI), which would
  bind partners' pushes too: a choice for the team.

## 2026-11-27 Users bring their own keys for Wikifier and HiTZ

The owner: every user enters every key the work needs in the interface (the model key already,
now Wikifier and HiTZ, which ECHOLOT's `wikifier` and `llm_based` call), and the agent says when
one is missing. **No server keys as a fallback:** a deployment leaves ECHOLOT's own Wikifier,
HiTZ and OpenAI-compatible keys empty, so each user's work runs on their own accounts and
quotas. This changes the invariant that service keys exist only on the runner host
(CLAUDE.md, PLAN 7.11) and the contracts 7.2, 7.3 and 7.7.

- **Stored like model keys:** `service_keys`, one per user and key name, Fernet-encrypted;
  responses carry the last four characters. The kinds are fixed in the app
  (`service_keys.SERVICE_KEYS`: name, label, the services that use it, where to get one), as the
  model vendors are.
- **To the runner, never through Prefect:** the flow's parameters are stored and shown by
  Prefect, so they carry only `keys_url`. The harness fetches the run owner's keys from it with
  the run token, and **only once** per run or call: a second request answers 404, so someone who
  reads the token in Prefect cannot also take the keys unnoticed (the run would fail). The app
  sends only the keys of the services the script declares.
- **The runner host decides where each key goes:** `user_keys` in `services.toml` maps a key's
  name to the header a service reads it from; a key no service maps is never sent. The script
  and its sandbox never see the keys (the harness makes the calls, M6.4).
- **ECHOLOT takes a caller's key per request** (`X-Wikifier-Key`, `X-Hitz-Key`; also
  `X-Anthropic-Key` for `/enrich`, which the workbench does not use yet) and uses it instead of
  its own, which becomes optional. Without a key from either it answers 400 naming the key; a
  refused key the caller sent is 400 too. Wikifier is now called over https (the key travels in
  the body), and its answer to an unknown key, HTTP 200 with a status, is a refused key instead of
  "no match". A public ECHOLOT API then serves anyone who sends their own keys.
- **The agent sees only whether each key is there,** in the workspace block, and ECHOLOT's doc
  says which algorithm needs which key and what the 400s mean. It says so before a run instead
  of the run failing on every record; it never asks for a key in the chat.
- **External runners:** with ACDH's Prefect (DECISIONS 2026-11-24), the users' keys would reach
  ACDH's runner, which fetches them from the app. That needs `ECHO_PUBLIC_URL` on https and is
  part of the design to settle with ACDH.
- **Left out:** a test button for service keys (the app would have to call Wikifier and HiTZ
  itself; a sample run shows a refused key on its first record), and the user's Anthropic key
  for `/enrich` (BACKLOG).

## 2026-12-02 Limits on what a request or a script can make the server hold

A review of both public repositories (2026-12-02) looked at what a request from anyone, or a
signed-in user's script, can make the server hold in memory or write to disk.

- **Request bodies:** FastAPI parses a route's JSON body before the route's dependencies check
  the session, so the app caps every body it reads whole: 2 MB, and 32 MB for a conversation's
  messages, which are read only after the session check. Uploads and the runner's results stream
  under limits of their own. Caddy takes `MAX_UPLOAD_SIZE` only for those and 32 MB elsewhere.
- **JSON uploads:** read as records up to 20 MB, since a JSON document is parsed whole, at up to
  some 25 times its size in memory; this replaces the 200 MB of "2026-10-27 Records (M0.3)". A
  larger one is kept as a file and says to upload JSONL, which is read at any size.
- **The app's memory:** `APP_MEMORY` (2g), so the app restarts instead of taking the host's.
- **A run's output:** a run keeps at most 1,000 lines or 1,000,000 characters of its script's
  log (`print`, `ctx.log`), then says it was cut off; output a script writes any other way goes to
  `/dev/null`. Every container's log is rotated (json-file, `LOG_MAX_SIZE` 10m, `LOG_MAX_FILES`
  5); a service a host adds in a Compose file of its own needs the same, or the Docker daemon's
  `log-opts`.
- **What a script sends the runner:** 1 MB a message instead of 32 MB, since the runner parses
  what an untrusted script sends; a larger result fails its record. Calls being made and messages
  waiting for the harness share 4 MB; results held back for an earlier record may reach 8 MB,
  after which the run fails and says to lower its concurrency. Whatever stops the harness's reader
  fails the run at once, instead of leaving it waiting for the stall timeout.

## 2026-12-02 Sign-in and requests for an account

After a review of both public repositories (2026-12-02):

- **Sign-in throttling** counts an attempt as failed before the password is checked, and a right
  password takes that back for the client address. Before, the limit was checked, then the
  password, and only then the failure counted, so sign-ins sent at the same moment all passed.
- **The client address** is the first address from the right of `X-Forwarded-For` that is not a
  trusted proxy (Caddy's `trusted_proxies_strict`); the leftmost is what the client put there
  itself. Behind a proxy, `TRUSTED_PROXY_CIDR` must be the address the proxy connects from, or
  every request seems to be the proxy's and the limits count all testers as one.
- **An e-mail address is one address:** one @, no spaces, separators, quotes or brackets. SMTP
  sends each mail to its one recipient. The mails that answer a request (confirm, still pending,
  already registered) greet without a name, since anyone may ask with an address under any name.
- **The request queue** is checked before the address is looked up, so while it is full every
  address gets the same answer (503). Confirmed requests waiting for an admin
  (`ECHO_REGISTRATION_MAX_PENDING`, 50) and unconfirmed ones (`ECHO_REGISTRATION_MAX_UNCONFIRMED`,
  200) are counted apart, so requests nobody confirms cannot keep out the ones whose senders did.
  This changes PLAN 7.12 and "at most 50 requests waiting" of the entry of 2026-11-26.

## 2026-12-02 Redirects, images in replies, repeated header names

After a review of both public repositories (2026-12-02):

- **Service calls never follow a redirect.** httpx keeps custom headers on a redirect to another
  host, so the service's key and the user's keys would have gone wherever a redirect pointed,
  past the check that keeps a call under the service's address (which sees only the first URL).
  A 3xx answer now fails the call with that reason, and the runner's own client follows no
  redirects either: neither the app nor a service needs them.
- **Images in the agent's replies are shown as their description,** never loaded: an image's
  address is fetched the moment the reply appears and could carry what the model has read, and
  text in a dataset can ask the model for such an image. Caddy also sends a
  Content-Security-Policy that loads images only from the app (and `data:` and `blob:`
  addresses, for attachments) and allows no frames, plugins or other form targets.
- **Repeated header names** in a CSV or TSV are made unique in about linear time; the names are
  the same as before (`name_2`, `name_3`, the lowest free suffix).

## 2026-12-02 The password is chosen when the address is confirmed

The owner, after the review of the public repositories: a request for an account no longer
carries a password; the person chooses it on the page the confirmation link opens. This replaces
"the first request stands" of the entry of 2026-11-26.

- **Why:** a password chosen in the request is chosen by whoever filled in the form; chosen on
  the confirmation page, it is chosen by someone who reads the mailbox.
- **Until it is confirmed** a request holds a password that matches nothing, and signing in
  checks it as slowly as a real one, so the answer tells nothing about which addresses have a
  request.
- **A second request** for an unconfirmed address replaces its details and its link: nothing
  secret is set before confirming, and people may correct what they typed. The admins see the
  latest details.
- **A password the page refuses** (shorter than 12 characters) leaves the link working.
- **Requests made before this change** and not yet confirmed choose a new password when they
  confirm; confirmed ones keep theirs.

## 2026-12-02 No deployment details in the repositories

The owner: both repositories are public, so nothing about a deployment goes into them: no host
names or addresses, no paths, settings or versions on a server, no firewall, ssh, mail or
network set-up, no record of which commit runs where. That holds for files, commit messages,
branch names and pull requests. Examples use example.org and documentation addresses.

- **Taken out:** the deployments tables in both changelogs and the rows that recorded a
  deployment, the deployment records in PLAN and DECISIONS, and host-specific examples. What
  any deployment can use stays, without the host: the runner's bridge and the host's firewall,
  ports on 127.0.0.1 behind a proxy, `services.toml` readable by the runner.
- **Deployments are recorded with the deployment,** not here. This replaces the rule that every
  deployment gets a CHANGELOG row through a pull request of its own (2026-11-27, CLAUDE.md).

## 2026-12-03 A fresh start for both repositories

The owner: this repository and ECHOLOT's API start afresh, so that their public history holds
nothing about a deployment either. The rule of 2026-12-02 cleaned the files, not the commits
before it, and an edited pull request description keeps its earlier text in its history.

- **The first commit** holds exactly the files of the earlier `main` (`d149363` here, `0ba2fea`
  in ECHOLOT's API): its tree is the same git object, so nothing else came along. pzajec, whose
  commits are in the earlier history, is named as its co-author. It was pushed directly, since a
  new repository has no `main` to merge a pull request into; everything after it goes through
  pull requests again.
- **The earlier repositories** were renamed with `-archive` and made private, together with
  their pull requests. The new ones took the old names, so links keep working. Their rulesets,
  secret scanning and push protection are set up as before.
- **Hashes cited before this entry,** in CHANGELOG.md, PLAN, these decisions and CLAUDE.md, are
  commits of the earlier repository. They stay as written: they are exact for anyone with access
  to the archive, and the dates and branch names around them say the rest.
- Whatever was copied while the earlier history was public stays where it was copied; the fresh
  start keeps the history clean from here on.

## 2026-12-03 The NeoWiki round trip (M7)

The owner: the workbench takes records out of NeoWiki, the ECHOLOT core, changes them
(reconciliation first) and writes them back. The first case: Persons get their `Equivalent`
from reconciliation. Each user writes with their own NeoWiki bot password. Testing runs on the
workbench's own Prefect, so as not to bother ACDH; full runs there stay the aim (milestone 8).

- **ECHOLOT's Schemas** are those of
  [echolot-T2.3-semantic-interoperability](https://github.com/ECHOLOT-ECCCH/echolot-T2.3-semantic-interoperability)
  (`schemas/`, 72 on 2026-11-11). 237 of their 312 properties are relations: a Person's names,
  identifiers and birth are Subjects of their own, 20 Schemas' Subjects dependent (on their
  host's page). Eleven Schemas have an `Equivalent` URL property, where a reconciled Wikidata URI
  goes. None marks a constraint as an error, so NeoWiki refuses only wrong types (an invalid URL,
  a relation to the wrong kind of Subject): a Person without its required `Equivalent` is saved
  with a warning. Tried on a test wiki: `Q220980` as `Equivalent` is an `invalid-url` error,
  `http://www.wikidata.org/entity/Q220980` passes.
- **Validation.** NeoWiki checks every write through its REST API (its ADR 21, asked for by
  ECHOLOT), answers with the violations, and offers the same check as a dry run. It refuses a
  write only when `$wgNeoWikiEnforceValidation` is on, which 0.1.1 leaves off by default: tried on
  a test wiki, 0.1.1 saved `not a url` as an `Equivalent` and reported the `invalid-url` error. So
  the workbench's own dry run is the gate, and a wiki that takes its writes should turn the
  setting on. The workbench dry-runs each change and writes only those with no violation on the
  property it changes, warnings included: stricter than
  NeoWiki, with NeoWiki's rules. What a record already lacked elsewhere does not stop a change, as
  in NeoWiki. Writes outside the REST API (XML import, the raw JSON editor) are not checked by
  NeoWiki, so records read from it can already be wanting.
- **pydantic** for the wire format, in hand-written models in one module, so that a change of
  NeoWiki's pre-1.0 API fails there; and for a per-record check built from a Schema when needed,
  for the import's summary and early answers without a request per record. It does not replace
  the dry run. No hand-written models of ECHOLOT's Schemas: they are wiki pages that T2.3 edits.
- **The app talks to NeoWiki, not the runner.** The runner has no route out (M6.1), and import and
  write-back are not per-record script work. A script never sees NeoWiki or the account.
- **Each user's own account,** encrypted like the service keys, so each edit is the user's in the
  page history. It never reaches the runner, the model or the logs, and the browser sees only the
  user name.
- **One Statement per write** (`PUT subject/{id}/statements/{property}`). Writing a whole Subject
  replaces all its Statements, and one left out is deleted.
- **Conflicts.** NeoWiki 0.1.1, the latest release, does not refuse a write that would overwrite
  a newer edit; its main branch does (since 2026-11-24, for the next release). Until a release
  has it, the workbench reads the Subject again right before each write and skips the row if the
  property's value changed since the import; 0.1.1's answers carry no revision (a page's revision,
  for links, comes from MediaWiki's action API). A small window stays between the read and the
  write.
- **Readable records** (owner, 2026-12-03, on seeing the first import): a record is plain text,
  not JSON. Values of related Subjects on the same page get columns named by their path, several
  values share a cell separated by "; ", a Subject on another page shows its label (read once per
  import), and the bookkeeping the write-back needs (`_neowiki`) is left out of the file's columns.
  Scripts get the same plain record; whoever needs a related Subject's structure splits on "; ".
- **Records link to `Special:Subject`** (owner, the same day: "the way NeoWiki envisions it"). A
  page's automatic infobox leaves out relations to Dependent Subjects unless a Layout names them,
  so a Person's Name and Statement do not show there; `Special:Subject/<id>` shows the record in
  full. The import's "NeoWiki record" column and the write-back report link there, in the address
  form the wiki reports (`siteinfo`'s server and article path). The workbench changes no Layouts
  and no page text.
- **Risk.** NeoWiki's REST API is v0, and its documentation asks not to build on it yet. Everything
  NeoWiki-specific stays in one module, tested against a fake and against 0.1.1, and few routes
  are used. NeoWiki has no bulk write: a write-back is one request per Subject, paced.

## 2026-12-03 Decisions are rules agreed in the conversation, not a review per row

The owner, on seeing the run view's per-row review (M3.3): "i want all of this to be decided in
the conversation. Because ultimately we will work on samples and then full runs on another
prefect and those results will not be reviewed by a human."

- **How a match is decided now.** The agent shows the user the candidates of a sample, proposes
  a rule (for example: accept the top candidate when Wikidata calls it by the record's name and it
  is a human), and records the agreed rule in the task notes. The script applies it to every
  record and outputs the accepted value and why (`qid`, `why`; `services/echolot.md`, "Deciding by
  an agreed rule", with a tested example). The sample is run again, the counts and examples are
  talked through, and the rule adjusted until the user is content; the full run applies it
  without anyone reviewing rows.
- **Removed:** the per-row decision in the run view, the "decided" filter, the decision routes,
  `run_decisions` (databases from before keep the table, unused) and the decision column of the
  exports. The verdict filter stays: it is the script's own output.
- **The NeoWiki write-back** takes its values from an output column (`column`, no `source`), the
  template holding `{value}`; its approval card, with the preview's counts and examples, is the one
  human step before a wiki changes.

## 2026-12-03 What a record holds, and reading its linked records (M7.9)

The owner, on hearing that the agent learned a Schema's properties only by asking, and not which
of them it could write: yes to telling it, "and when we pull data from neowiki, we need to pull
all related subjects or have a way defining what to pull".

- **What ECHOLOT's records are made of.** A Person has 21 properties, 20 of them relations:
  - its names, identifiers, birth, death, statements and occupations are parts of the record
    (Subjects of dependent Schemas, on its page);
  - its gender, nationality, type, groups, images and sources are links to records on other
    pages, many of them vocabularies whose own value is a URI (Gender Types: `URL`).
  The write-back sets a record's own values (url, text, select, date, number): for a Person,
  `Equivalent` alone.
- **The agent sees the whole shape** before it lists fields, proposes an import or proposes a
  write-back. `neowiki_schemas` gives:
  - each property with the column an import gives it;
  - the parts, with their fields;
  - every link, by its column path;
  - each linked Schema's fields, once;
  - what the write-back can set.
  The workspace block repeats, for each imported file, what can be set and which links were read.
  A shape that would not fit a tool's answer (24,000 characters) leaves out the descriptions, then
  the linked Schemas' fields, and says so; ECHOLOT's largest is 18,055.
- **Linked records are read one step away by default:** the user's "all related subjects",
  bounded, so a linked record's own links show their labels. Reading them costs what reading their
  labels did. NeoWiki 0.1.1 gives a Subject, what it points to, and what its parts point to in one
  answer (`expand=relations`): each linked record is one request, and the labels of its own links
  come with it. That answer is the revision the wiki publishes, since 0.1.1 does not combine
  `expand=relations` with `latest`. The record's own Subjects are still read as stored now, which
  the write-back compares against.
- **Choosing what to read** is the import's `follow`, agreed with the user in the conversation
  like the rest:
  - links by their column path;
  - "*" for every link one step away;
  - a path through a linked record reads the links on its way, up to three links away;
  - [] for labels only.
  The browser offers "Read them too, one step away" or "Only their names". A chosen path no record
  links through is reported.
- **Not yet:**
  - Records that point at the record are not read: NeoWiki 0.1.1's `referencingSubjects`, up to 50
    per Subject.
  - Nothing writes a part of a record (a new Identifier or Name) or a link (Gender). 0.1.1 has the
    routes for both (`POST page/{id}/subjects`, a relation in `PUT …/statements/{property}`); they
    wait for the owner's choice of what to write.
- **Imports still run within the request.** Each record's page and each linked record is a
  request, so an import of thousands of records with many distinct linked records takes minutes;
  a background import is in the backlog.

## 2026-12-03 Records as trees, and a mapping that writes any field (M7.10 to M7.13)

The owner, after M7.9, on the write-back setting only a record's own values and on a flat table
showing what is a tree: "in principle the agent can write to any field in neowiki", and tables
should stay for CSVs and the like, "but for nested structures we need something better". Asked
three questions, the owner answered:
1. The record view replaces the table for NeoWiki's records, with chosen fields as the list's
   columns: yes.
2. What to write: "we need to write everything if necessary, we need some sort of mapping so that
   the user can see the mapping and can propose changes".
3. Creating records and removing values: "yes there should be no limits once the user approves
   the mapping".

- **NeoWiki 0.1.1 can write all of it** (checked in the release, not only on its main branch):
  - `PUT subject/{id}/statements/{property}` sets any Statement, a link being a relation to
    another Subject's ID;
  - `POST page/{id}/subjects` adds a Subject to a page, a part;
  - `PUT subject/{id}` and `POST subjects` write a record with its parts in one revision
    (`dependentSubjects`, with IDs from `POST subject-ids`), the latter on a new page;
  - `DELETE` removes a Statement or a Subject.
  It finds records by name (`subject-labels`, per Schema), not by a value; its Cypher queries need
  a wiki with Neo4j.
- **Records are trees.** An import writes each record nested:
  - its own values as plain text, several in one value separated by "; ", as before;
  - its parts and its links as lists of nested records, each linked record with its `Label`;
  - `_neowiki` on every Subject: its ID and Schema, and for the record and its parts the values
    as read, which the write-back compares against.
  Scripts get the tree: a JSON record is the object (7.1), so this replaces "Scripts get the same
  plain record" of "Readable records" above. The file keeps the paths a record's values sit at,
  the columns of the flat records before ("Birth · Location of Birth", "Gender · URL"): the agent
  profiles and searches by them, and they name the fields in the record list, the mapping and
  `follow`.
- **The record view.** A file of nested records (NeoWiki's first, any nested JSON too) opens as a
  list of its records, with the label and fields chosen by the user or the agent, and the selected
  record as a tree: its own values, its parts folded, its links by name, a linked record read in
  full opening in place. Tables stay for flat files and the run's outputs; a run over nested
  records shows each record's label and the chosen fields.
- **The mapping** says where values go in NeoWiki:
  - one per workspace, beside the task notes and the script, kept in versions like the script;
  - one row per field of the record, by its path;
  - the value: a template over the run's output columns and the record's own fields
    (`http://www.wikidata.org/entity/{qid}`), or fixed text;
  - what happens when the field holds a value (keep, replace, add) and when the value is empty
    (skip, remove);
  - for a link, how its target is found (by name, or by one of its fields such as `Equivalent`)
    and whether a missing one is created, with which values;
  - for a part, its fields, and which of them pick an existing part (the Identifier whose Type is
    VIAF).
  The script works out the values by the agreed rules; the mapping says only where they go, so
  each can be checked without reading the other. The user sees and edits it in the middle pane;
  the agent drafts it from the Schema's shape and the script's outputs, and changes it when asked.
- **Approving the mapping.** The write-back's card shows the mapping's version and what it would
  do: per row, how many values it writes, finds already there, replaces, creates or removes, and
  why it refuses others. Allowing it approves the mapping, and nothing else then limits what is
  written. What stays: NeoWiki's dry run before each change, the check that nothing changed since
  the import, each user's own account, an edit summary naming the run and the mapping's version,
  and one Statement per write for Subjects that exist.
- **Where a mapping writes:** the record, its parts and its links. A linked record's own values (a
  Place's `Equivalent`) are written by importing its Schema: two Persons born in one Place could
  otherwise ask for two different values.
- **Costs.** Finding a linked record by one of its fields reads that Schema's records once per
  write-back. Creating a record makes a page, so the bot password needs the grant for creating
  pages.
- **Order:** M7.10 the trees and the record view; M7.11 the mapping, and the write-back by it of
  values anywhere in a record, removals included; M7.12 links; M7.13 parts. A CSV made into new
  NeoWiki records by a mapping is in the backlog.

## 2026-12-03 The mapping as built (M7.11)

- **Contracts.** 7.8: `open_mapping` and `mapping_version`. 7.9: `mapping_read` and
  `mapping_write`; `neowiki_preview_write_back` and `neowiki_write_back` take a mapping version
  in place of property, column and template, and the browser's routes the same
  (`/neowiki/mappings`, `{mapping_version}`). The write-back by property, column and template is
  gone: a mapping with one row does what it did.
- **A row's field** is resolved against the Schema and its parts' Schemas. A part named like its
  one field is that field, as the record view shows it: a Person's "Name" is its Name part's
  name. A path through a link is refused (see "Where a mapping writes" above). Until M7.12 and
  M7.13 a row on a link or a whole part is refused with what comes when.
- **Outcomes** name what a change does: to write (the field was empty), to replace, to add, to
  remove; once written, written, replaced, added, removed. Already so, holding another value
  (kept), no value, not in the record, changed since the import, refused and failed as before.
- **The import is the snapshot.** The preview judges every change from the import, with the
  Schemas the import read. The write reads again each Subject it would change, with NeoWiki's
  Schemas as they are then; what was already so at the import is not read again, so a change
  made in NeoWiki since then is not undone by a write-back from an older import: import again.
- **Removing** a value is NeoWiki's `DELETE …/statements/{property}`. NeoWiki's rules still
  apply to it: removing a required value is refused (a `required` warning), as any change with a
  violation on its field is.

## 2026-12-03 Links by the mapping, as built (M7.12)

- **A link's row** names the record it points to by its value: its name (NeoWiki's label
  search, exact and case-blind; two records of one name are not guessed between, the change is
  refused) or one of its fields (`find_by`, e.g. `Equivalent`: that Schema's records are read
  once per preview or write-back). `if_none: create` makes a missing record on a page of its
  own, titled by its name (`create` holds its values, "Label" required when it is found by a
  field), once however many records ask for it. `target` says which Schema when a link can
  point to several. A new link has no relation ID: NeoWiki makes one; kept links keep theirs.
- **The preview asks NeoWiki** which records the values name, with the user's account: the only
  requests a preview makes. It counts a record to create once; the records after it link to it,
  as they will when written.
- **Live comparison by record.** Before writing a link, the write compares the records NeoWiki
  links to now with those it would link to, so that a second write-back from the same import
  finds them already there.
- **The import keeps the linked Schemas** (29 for a Person on the test wiki) with the file, for
  the mapping's rows to be checked without asking NeoWiki.

## 2026-12-03 Parts by the mapping, as built (M7.13)

- **NeoWiki's rules for parts** (0.1.1): exactly one relation points at a part, from its host on
  the same page; a part is written together with its host; a part nothing points to is removed.
  So a new part is written with its record in one revision (`PUT subject/{id}` with the
  record's label and every Statement as NeoWiki has it right before, the new relation, and
  `dependentSubjects`, its ID from `POST subject-ids`), after NeoWiki's dry run for a new Subject
  (`POST subject/validate`). A part is removed by dropping the relation to it. A changed part is
  written one Statement at a time, as any Subject.
- **A part's row** gives the part's fields (`fields`: values, and links named by the linked
  record's name) and the fields that pick the part the record has (`match`). Picked, the part is
  updated (keep, replace); none picked, a part is added; several picked, the change is refused;
  values empty but the match, the picked part is removed (`if_empty: remove`). `add` with no
  match adds a part unless one with the same values is there.
- **A part on the way.** A value or a link for a part the record lacks (a Birth's place) adds
  the part with it; values for one missing part in one record go into one new part. Only the
  last part on the way is added: a record without a Birth gets one for its place, not a Birth
  and a Timespan.
- **A second write-back from the same import** finds the parts the first added: before calling
  a change a conflict, the write looks at what NeoWiki has now (the parts, the links, the
  values) and calls it already so when it is.
- **A part named like its one field** (a Person's Name, an Identifier) is that field in a value
  row, and the whole part in a row with `fields`; the mapping's editor lists both.

## 2026-12-14 Provenance at the write-back; image annotation guided in the chat

The owner: M7.8 is accepted, and the next work is a plan for a partner's provenance work and for
`echolot-annotate` (WP4.4), whose setup moves into the chat as a scenario the agent leads.

- **Provenance is made at the write-back, not on the runner.** The partner's fork builds envelopes
  in the harness and writes them to NeoWiki with a wiki password on the runner host. That puts a
  NeoWiki credential where 7.11 forbids it, needs a route out of the runner (M6.1), writes without
  the user's account or approval, and leaves the envelopes unlinked to the Subjects the write-back
  edits. The write-back already runs under the user's account, after approval, with the run and the
  mapping version in hand, so it builds the envelopes there with the partner's library. Scripts
  may declare how a record was decided (M9.1); a missing declaration never fails a record.
- **Image annotation is called by the app, not by scripts.** A project there is a stateful job over
  many pages, so the agent drives it with tools (M10.3), and its gated steps (agree, run all, leave
  unread) take approval cards. The module's own setup script is the starting point for ours.
- Both plans wait for the open questions in PLAN 12i and 12j.

## 2026-12-14 Pages read with a vision model on OpenRouter, not with local models

The owner, on starting M10.3: no models downloaded to run here; use OpenRouter instead.

- **`echolot-annotate` with cloud models alone reads each page whole.** Its layout model, page
  classifier and name recognition (GLiNER) run in its own process, on torch; only the reading
  and description models can sit behind an OpenAI-compatible endpoint. Pointed at OpenRouter
  only, it gives a page's text, without regions, positions or names.
- **So the workbench reads pages itself, for now.** One call per page to a vision model on
  OpenRouter returns the regions in reading order with their boxes (on a 0-1000 scale, which
  Gemini and Qwen give reliably), how each is written, its text, a table's rows, a figure's
  description, and the names in it. The shapes follow the module's, so that M10.1 can put the
  module behind the same tools later. The default model is `google/gemini-3.7-flash`
  (`ECHO_ANNOTATION_MODEL`); the setup can name any vision model on OpenRouter.
- **The user's own key, and a card before pages leave.** The key is the user's OpenRouter key from
  Settings → Keys (or the server's, when the server's model is on OpenRouter); page images go to
  OpenRouter, so the survey, agreeing the setup (which covers the five-page preview), the full
  run and a retry are approval-gated. Leaving a page out is not: it sends nothing and a retry
  undoes it.
- **A page is asked once per question.** Each answer is kept under a key of the model and every
  setting that changes what is asked; a changed setup reads only what it changes, a run that
  stopped is finished by starting it again, and identical pages are skipped as duplicates.

