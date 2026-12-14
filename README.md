# ECHOLOT Agentic Workbench

A proof-of-concept web app for per-record tasks over datasets, such as entity reconciliation
against the ECHOLOT reconciliation service, and later enrichment:

1. Upload input files (CSV, TSV, JSON, JSONL) and preview them.
2. Agree with an LLM agent in the chat on what should happen to each record.
3. The agent writes the function as a Python script, which you can read and edit.
4. The script runs on a sample, then on the whole dataset, as a job on a Prefect deployment
   that sits next to the services.
5. The results come back as a table to review and export.

Three panes: files, task, scripts and runs on the left, a preview in the middle, the chat on
the right. Each tester signs in with an account an admin made, works in private workspaces and
chooses the agent's model: the server's, or one from Anthropic, OpenAI, Google, Mistral,
OpenRouter or DeepSeek with their own key.

## Status

Cut down from the Elexifier app (dictionary conversion; last commit `98999b1`). Built and
tested: workspaces, file upload with a paged records view, task notes, the agent chat with
approvals, versioned scripts, runs on a local executor or a Prefect deployment (the runner in
`runner/`), results with reconciliation candidates and CSV/JSONL export, accounts with
private workspaces, and bring-your-own model keys (PLAN 7.11).
Still open: the checks with a real model and the owner's own data (M1.7, M3.1, M3.4). See
[docs/PLAN.md](docs/PLAN.md) for the architecture, contracts, milestones and current status,
[docs/DECISIONS.md](docs/DECISIONS.md) for the decision log, [CHANGELOG.md](CHANGELOG.md) for
what was added when (by commit), and
[docs/runner-host.md](docs/runner-host.md) for setting up the runner next to the services.

## Install on your computer

Needs [Docker](https://docs.docker.com/get-started/get-docker/) with Compose (Docker Desktop has
both), git and curl.

```bash
git clone https://github.com/ECHOLOT-ECCCH/echolot-wp4-agentic-app.git
cd echolot-wp4-agentic-app
./install.sh
```

The first time takes several minutes. It starts the app, a Prefect server, the runner, the script
sandbox and ECHOLOT's reconciliation API, checks that they work together, and prints the address
(http://localhost:8080, reachable from this computer only) and the first account's password.

**Update:** `git pull && ./install.sh`. **Stop:** `./install.sh compose stop`. **Remove:**
`./install.sh compose down` (with `-v`, the data too). More: `./install.sh --help`.

### Keys you add

Installing asks for none: the script makes the app's own secrets. Add these afterwards:

| Key | What for | Where |
|---|---|---|
| A model key, from Anthropic, OpenAI, Google, Mistral, OpenRouter or DeepSeek | The agent. **Required** to chat with it | In the app: Settings → Keys |
| An OpenRouter key | Reading scans and PDFs (a vision model reads the pages; the page images go to OpenRouter). Optional | In the app: Settings → Keys |
| [Wikifier](https://wikifier.org/register.html) key | `wikifier`, ECHOLOT's default algorithm. Optional | In the app: Settings → Keys |
| [HiTZ](https://zerbitzuak.hitz.eus/tresnak) key (Profile, Generate new API Key) | `llm_based`. Optional | In the app: Settings → Keys |

Each user adds their own keys, and the agent says when one is missing. An algorithm without its
key answers that it needs one. Without either key, ask the agent to use `rule_based`: it needs no
key, matches people only, and uses the Getty ULAN table the script downloads. Wikidata lookups
need no key either. (A Wikifier or HiTZ key in `deploy/local/echolot.env` serves every user who
has not added theirs; run `./install.sh` again after changing it.)

`deploy/local/` holds the keys and passwords in plain text: git ignores it, so keep it to
yourself.

## Development: requirements

- Python 3.12 (managed by [uv](https://docs.astral.sh/uv/))
- Node.js 22+ and pnpm (via `corepack enable`)
- GNU Make
- For real runs: a Prefect 3 server and a runner host that can reach the services (PLAN M2)
- For reconciliation: the ECHOLOT service,
  [ECHOLOT-ECCCH/echolot-wp4-api-service](https://github.com/ECHOLOT-ECCCH/echolot-wp4-api-service)

## Quick start (development)

```bash
make setup             # uv sync, pnpm install, playwright browsers
cp .env.example .env   # the test model needs no key; set ECHO_MODEL_* for a real one
# to call services from scripts: list them in ./services.toml (runner/services.example.toml)
# and put their keys in ./runner.env, e.g. ECHOLOT_API_KEY=... (both gitignored)
uv run echolot-admin create-user you@example.org --name "You" --admin   # prints a password
make api               # FastAPI on 127.0.0.1:8000, SQLite and files under ./data
make web               # Vite on :5173, sign in with the account above
make check             # lint, types, unit tests
make e2e               # browser smoke tests (start their own servers)
```

## Deploying for testers

[deploy/README.md](deploy/README.md): Docker Compose on one host, with https (Caddy) and the app.
Runs go to your Prefect server, where a runner next to ECHOLOT executes the scripts, away from
the app's data and secrets ([docs/runner-host.md](docs/runner-host.md)); the stack can also run
the runner, or a Prefect server of its own (`./init.sh --with-prefect`).

```bash
cd deploy && ./init.sh             # .env with a new secret key; then set SITE_ADDRESS,
                                   # ECHO_PREFECT_API_URL and its credentials, ECHO_PUBLIC_URL
docker compose up -d --build
docker compose exec app echolot-admin create-user you@example.org --admin
docker compose exec app echolot-admin check-runs    # the Prefect server and the runner
```

Testers sign in with accounts an admin makes (Settings → Users), bring their own model keys, or
use the server's model if `.env` provides one. `make deploy-smoke` builds the images and checks
the whole stack end to end.

## License

[MIT](LICENSE).
