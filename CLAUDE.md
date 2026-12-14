# ECHOLOT Agentic Workbench

POC web app: upload a dataset, agree with an LLM agent what to do with each record, the agent writes the
function as a Python script, and the script runs per record on a Prefect deployment that calls services
(ECHOLOT reconciliation first; enrichment and others later).
Plan and status: docs/PLAN.md. Decisions log: docs/DECISIONS.md. Ideas: docs/BACKLOG.md.
What was added when, by commit: CHANGELOG.md.
The Elexifier app this repo was cut from: commit 98999b1 of the earlier repository (see Git), docs in
docs/archive/elexifier/.

## Session start
1. Read docs/PLAN.md: Status block, current milestone checklist. 2. Read the tail of docs/DECISIONS.md.
3. `git status`, `git log --oneline -15`. 4. Do the first unchecked task. One task per commit. Update Status when done.

## Commands (the Makefile matches these from M0.2 on)
make api          # FastAPI with reload on :8000 (SQLite and files under ECHO_DATA_DIR, default ./data)
make web          # Vite on :5173, proxies /api and /runner to :8000
make check        # ruff, pyright, pytest (server + runner), web lint, tsc, vitest. Must pass before every commit.
uv run echolot-admin create-user you@example.org --admin   # an account (prints a temporary password)
make e2e          # playwright smoke (test model, LocalExecutor, fake service)
./install.sh      # docker: the whole stack with ECHOLOT on this computer, for its user (README); settings in deploy/local/
make deploy-smoke # docker: build the images, start deploy/docker-compose.yml, check it end to end

## Layout
apps/server (FastAPI, agent, runs, SQLite) · apps/web (React) · runner (harness + Prefect flow, deployed to the
runner host, no dependency on the app) · services/*.md (agent-facing service docs) · deploy/ (Docker Compose:
images, Caddy, an optional runner and Prefect server; deploy/README.md)

## Conventions
- Python 3.12, uv workspace, src layout, ruff + pyright, async SQLAlchemy 2 (aiosqlite), pydantic v2, pytest-asyncio. Public functions typed.
- TypeScript strict, React 19, TanStack Router/Query, zustand, Tailwind + shadcn/ui, assistant-ui on AI SDK 7, CodeMirror 6.
- Contracts in docs/PLAN.md section 7 are fixed: script contract, runner params and I/O, results format, run status
  mapping, Executor, services, ToolResult/UiAction, agent tools and the approval-gated list.
- Verify library APIs against the installed version, not memory. Docs: ai.pydantic.dev (llms.txt), assistant-ui.com/llms.txt,
  ai-sdk.dev/docs, docs.prefect.io.

## Invariants
- Whole files never go to a model; the model sees at most 20 records per call (PLAN 7.10). The browser gets paged records.
- Model keys (the server's as a SecretStr in settings, users' Fernet-encrypted in the database) are never logged,
  never returned to the browser beyond a 4-character hint, never in the model's context. A service's own key (e.g.
  ECHOLOT's) exists only on the runner host. Users' service keys (Wikifier, HiTZ) are Fernet-encrypted in the
  database like model keys, reach the runner only through the once-per-run keys endpoint (never in Prefect
  parameters), and only as headers the runner's services.toml maps; never in the browser beyond the hint, the
  model's context, logs or the sandbox (PLAN 7.11, DECISIONS 2026-11-27). Users' NeoWiki bot passwords are
  Fernet-encrypted the same way and used only by the app, to talk to NeoWiki for that user: never sent to the
  runner, the model's context, logs or the sandbox, and to the browser only as the user name (PLAN 12h).
- Approval-gated: submit_run, retry_failed, service_call, neowiki_write_back, annotation_survey, annotation_agree,
  annotation_run, annotation_retry (page images go to OpenRouter, PLAN M10.3), and any delete tool. Runs started by the user in the UI need no card.
- Scripts reach services only through ctx.service(name). The app never executes scripts in its own process.
  On the runner they run in the sandbox container (no network, no secrets, a uid per run) and the harness
  makes their service calls; never give the sandbox a network, an env file or a secret (PLAN M6.4).
- With the bundled Prefect (deploy/docker-compose.prefect.yml) the runner is only on the internal network `runs`:
  a service it calls joins `runs`; never give the runner a network with a route out (PLAN M6.1).
- The app has no Prefect dependency; it talks to Prefect over REST. Prefect lives in runner/ only.
- Every /api route except sign-in and asking for an account (/api/auth/registration, register, confirm-email)
  needs a session; every route under /api/workspaces/{id} checks ownership (PLAN 7.11).
  Unsafe /api requests need the X-Echolot-Request header. Accounts are local: made by an admin, or asked for by the
  person, who confirms their e-mail address, and approved by an admin (PLAN 7.12; off unless ECHO_ALLOW_REGISTRATION).
  An approved request is a plain user. The registration answer never tells whether an address has an account.
- Do not add Postgres, Redis, Celery, brokers, Procrastinate, Next.js or another agent framework.

## Git
Work reaches `main` only through pull requests: a branch off `main`, conventional commits, one task per commit,
`make check` green first; push the branch and open a pull request (`gh pr create`), where CI runs. The owner reviews
and merges on GitHub with a merge commit, never squash or rebase (CHANGELOG.md cites hashes). Never push to `main`.
Follow the session's attribution instructions. Every commit that changes what the app does gets a row in
CHANGELOG.md (in a follow-up commit if need be, since a commit cannot name its own hash). The history starts on
2026-12-03 (DECISIONS 2026-12-03): hashes cited from before then are commits of the earlier repository, kept private
as an archive.

## Nothing about a deployment in the repositories
Both repositories (this one and ECHOLOT's API) are public. Nothing about a deployment goes into them: no host
names or addresses, no paths, settings or versions on a server, no firewall, ssh, mail or network set-up, no
record of which commit runs where. That holds for files, commit messages, branch names and pull requests.
Examples use example.org and documentation addresses (192.0.2.x). Deployments are recorded with the
deployment, not here (DECISIONS 2026-12-02). Before every commit and pull request, check the diff and the text.
