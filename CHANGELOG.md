# Changelog

What was added when, by commit, newest first. Each section names the branch the commits are on;
`main` is what has been merged. The reasons behind each change are in
[docs/DECISIONS.md](docs/DECISIONS.md), the milestones in [docs/PLAN.md](docs/PLAN.md). ECHOLOT's
API ([echolot-wp4-api-service](https://github.com/ECHOLOT-ECCCH/echolot-wp4-api-service)) keeps
its own changelog.

The history starts on 2026-12-03 with a fresh first commit (DECISIONS 2026-12-03): it holds
exactly the files of the earlier repository's `main` at `d149363`, which is kept private as an
archive. The hashes in the sections below the first commit are commits of that repository.

## Branch `feat/annotation` (2026-12-14)

| Commit | Date | What it adds | Where |
|---|---|---|---|
| (this commit) | 2026-12-15 | **Before the first look the agent no longer lists what reading gives (M10.4)** (owner): it says only what the steps are; the hash of `0991e58` filled in below | `apps/server/src/echolot_app/agent/prompts/system.md` |
| `0991e58` | 2026-12-15 | **The setup led by the agent as the expert: a suggested setup first, the choices one at a time on request (M10.4)** (owner): the agent explains what reading gives and why there is a setup, never its own machinery (drafts, versions, tools); after the first look it says what the pages show and how it would read them, with a suggestion for every choice and its reasons, and asks whether to take it or go through the choices one at a time; the agree card in the user's terms; the hash of `c79aca0` filled in below | `apps/server/src/echolot_app/agent/prompts/system.md`, `agent/tools/annotation.py`, `apps/web/src/features/chat/annotationCards.tsx` |
| `c79aca0` | 2026-12-15 | **The setup's questions asked naturally, apart from what the agent saw and suggests (M10.4)** (owner): no numbered questions; after the survey one message gives what the pages show and what the agent suggests, with reasons, and the questions follow, each offering the suggestion or the usual answer; `annotation_setup` names the next question without a number; the hash of `2ae2999` filled in below | `apps/server/src/echolot_app/agent/prompts/system.md`, `annotation/setup.py`, `agent/tools/annotation.py` |
| `2ae2999` | 2026-12-15 | **The setup for reading pages as the whole script every time, summed up in the agent's message (M10.4)** (owner: every question every time for now; no setup card at the top): eight questions, numbered and in the order of `echolot-annotate`'s setup screen (model, positions, tables, figures, names, duplicates, pages to leave out, anything else), each saying what the survey found; `annotation_setup` takes only the questions answered and names the next; the setup panel above the chat is gone, the agent writes the setup out at the end and the agree card shows it folded; the hash of `79c287d` filled in below | `apps/server/src/echolot_app/annotation/setup.py`, `agent/tools/annotation.py`, `agent/prompts/system.md`, `apps/web/src/features/chat/` |
| `79c287d` | 2026-12-14 | **The setup for reading pages asked as numbered questions, filling in a panel above the chat (M10.4, first part)** (owner: make the setup clearer): the setup's questions are fixed and asked in order, only those the pages call for, the last one taking anything else the survey noticed; `annotation_setup` saves the setup with where its questions stand (`questions`, `answered`, `not_needed`), changing a draft in place (`annotation_setups.progress`, added to older databases); `GET …/annotation` gives the rows with how each was settled; the chat's setup panel and the agree card show them; the hash of `b8428d3` filled in below | `apps/server/src/echolot_app/annotation/setup.py`, `agent/tools/annotation.py`, `agent/prompts/system.md`, `db.py`, `apps/web/src/features/chat/SetupPanel.tsx`, `apps/web/src/features/chat/annotationCards.tsx` |
| `b8428d3` | 2026-12-14 | **A PDF read from several threads no longer crashes the server (M10.3 fix)**: pdfium is not thread-safe, and a run's reads and the viewer render pages in worker threads at once, which ended the process (exit 139); every pdfium call now takes one lock, and a page cached by two threads at once is written through a file of each thread's own; the hash of `05cbf1c` filled in below | `apps/server/src/echolot_app/pages.py`, `apps/server/tests/test_pages.py` |
| `05cbf1c` | 2026-12-14 | **Pages read with a vision model on OpenRouter, in the chat (M10.3)** (owner: no local models, OpenRouter instead): a page goes as a PNG to a vision model on OpenRouter (`ECHO_ANNOTATION_MODEL`, default `google/gemini-3.7-flash`) with the user's OpenRouter key, and comes back as regions with boxes in page pixels, typed or handwritten text, tables as rows, figures described, and names (people, places, organisations, dates); the setup in versions, agreed on a card (`annotation_setups`); runs in the background, a few pages at a time (`annotation_runs`); each page kept under the key of its question, so it is not sent twice (`annotation_pages`); duplicates skipped, a refused key ends the run; the agent's `annotation_*` tools, gated where pages leave (survey, agree, run, retry); the viewer draws the regions and shows the text read; the cards show the setup and the pages to read; the scenario in the system prompt; the hash of `6753789` filled in below | `apps/server/src/echolot_app/annotation/`, `agent/tools/annotation.py`, `routers/annotation.py`, `routers/files.py`, `db.py`, `apps/web/src/features/preview/PageViewer.tsx`, `apps/web/src/features/chat/annotationCards.tsx`, `docs/` |
| `6753789` | 2026-12-14 | **Scans and PDFs as files of pages (M10.2)** (owner): images (JPEG, PNG, TIFF with several pages, WebP, BMP) and PDFs are read on upload for their pages and sizes (`meta.pages`, PDF pages at 200 dpi); `GET …/files/{id}/pages/{n}?width=` serves a page as a PNG, made once per width and kept with the file; the middle pane's page viewer pages, zooms and draws regions in the page's pixels; the agent's `list_files` gives a file's pages and `show_page` opens one (`UiAction.page`). Pillow and pypdfium2 added | `apps/server/src/echolot_app/pages.py`, `routers/files.py`, `agent/tools/files.py`, `apps/web/src/features/preview/PageViewer.tsx` |
| `fd89371` | 2026-12-14 | **Plans for provenance (M9) and image annotation in the chat (M10); M7.8 accepted** (owner): provenance made at the approved write-back with the partner's library, not on the runner; `echolot-annotate` driven by the agent's tools with a guided setup instead of its setup screen | `docs/PLAN.md` 12i and 12j, `docs/DECISIONS.md` 2026-12-14 |

## Branch `feat/neowiki` (2026-12-03, merged into `main` as `967c6de`)

| Commit | Date | What it adds | Where |
|---|---|---|---|
| `65d49f0` | 2026-12-03 | **The mapping's editor in the pane's text size**: its rows' labels were a size larger than the rest; the hash of `3200bc2` filled in below | `apps/web/src/features/mapping/` |
| `3200bc2` | 2026-12-03 | **Parts by the mapping (M7.13)** (owner): a part's row sets the part's fields (`fields`, links named by the linked record's name) and picks the part the record has by some of them (`match`): updated, added, or removed when its value is empty; a new part is written with its record in one revision (`PUT subject/{id}` with `dependentSubjects`, `POST subject-ids`, the dry run for a new Subject); a part is removed by dropping the link to it; a value or link for a part the record lacks adds the part, one per record however many rows fill it; a second write-back from the same import calls what NeoWiki has now already so; the mapping's editor offers whole parts with their fields; the fake NeoWiki answers `subject-ids`, `subject/validate`, `PUT subject/{id}` and drops parts nothing points to; the hash of `92b887b` filled in below | `apps/server/src/echolot_app/neowiki/`, `agent/`, `apps/web/src/`, tests, `docs/` |
| `92b887b` | 2026-12-03 | **Links by the mapping (M7.12)** (owner): a link's row finds the record it points to by its name (NeoWiki's label search) or by one of its fields (`find_by`, that Schema's records read once), and creates a missing one once (`if_none: create`, its values in `create`; `POST subjects`); links added, replaced or removed, kept links keep their relation IDs; the preview looks links up with the user's account and counts a created record once; the write compares links by record before writing; the import keeps the linked Schemas; the mapping's editor offers links with how their record is found and created; the fake NeoWiki answers `subject-labels`, `POST subjects` and `DELETE …/statements/…`; the hash of `75f032e` filled in below | `apps/server/src/echolot_app/neowiki/`, `agent/`, `routers/neowiki.py`, `apps/web/src/`, tests, `docs/` |
| `75f032e` | 2026-12-03 | **The mapping, and the write-back by it (M7.11)** (owner): the workspace's mapping in versions (`neowiki_mappings`, `GET/POST …/neowiki/mappings`), one row per field of the record by its path, the record's own and its parts' values, a template over the run's output columns and the record's fields, keep, replace or add, and an empty value skipped or removed; each row checked against the Schema and its parts' Schemas; the Mapping in the left pane, its view and editor in the middle pane; the agent's `mapping_read` and `mapping_write`; the write-back (`neowiki/writeback.py`) by a version of the mapping: outcomes to write, replace, add, remove, the preview's counts per row and example records with their changes marked on the tree, one Statement per write, a removal by NeoWiki's `DELETE`, the report one line per change; the approval card shows the mapping and its preview; the Schema's shape no longer says what can be written; the hash of `10a991f` filled in below | `apps/server/src/echolot_app/neowiki/`, `agent/`, `routers/neowiki.py`, `schemas.py`, `db.py`, `apps/web/src/`, tests, `docs/` |
| `10a991f` | 2026-12-03 | **Records as trees, and the record view (M7.10)** (owner): an import writes each NeoWiki record as a tree (its own values as text, its parts and links as nested records, `_neowiki` on every Subject with its ID, and for the record and its parts the Statements as read, links included); the file keeps its paths (`meta.paths`) and the fields its list shows (`meta.list_columns`, `PUT …/files/{id}/list-columns`, the agent's `choose_columns`); any JSON upload with objects inside is nested too; the record view lists the records with their label and chosen fields ("Fields") and shows the selected one as a tree, a linked record read in full opening in place; the file tools profile, search and count nested files by path, samples show trees without bookkeeping or empty fields; a run over nested records shows each one's label and chosen fields, its CSV export flattens them by path; the import keeps every Schema it read and where NeoWiki shows a Subject; the hash of `5078bde` filled in below | `apps/server/src/echolot_app/tree.py`, `neowiki/`, `records.py`, `agent/`, `routers/`, `runs/`, `apps/web/src/`, tests, `docs/` |
| `5078bde` | 2026-12-03 | **Records as trees, and a mapping that writes any field, planned (M7.10 to M7.13)** (owner): the record view replaces the table for NeoWiki's records; a mapping the user sees and edits says where each value goes, any field of a record, its parts and links included; approving it on the write-back's card lifts every other limit (records created, values removed); the hash of `f30671a` filled in below | `docs/` |
| `f30671a` | 2026-12-03 | **What a record holds, and its linked records (M7.9)** (owner): `neowiki_schemas` and `GET /api/neowiki/schemas/{name}` describe a Schema in full (each property with its column, the parts of the record with their fields, every link by its column path, each linked Schema's fields once, `write_back_can_set`), within what a tool's answer may hold; the workspace block names, for each imported file, what the write-back can set and which links were read; the system prompt on parts, links and what can be written; an import reads the records each record links to, one step away by default or the links chosen by column path (`follow`; "Linked records" in the import form), in columns under the link's path ("Gender · URL"), each with its parts and its links' labels in one request (`expand=page|relations`); the banner says what was read; the fake NeoWiki answers `expand=relations`; the hash of `2a441e2` filled in below | `apps/server/src/echolot_app/neowiki/`, `agent/`, `routers/neowiki.py`, `schemas.py`, `apps/web/src/`, tests, `docs/` |
| `2a441e2` | 2026-12-03 | **Decisions are rules agreed in the conversation** (owner): the per-row decision in the run view, its filter, its routes, `run_decisions` and the export's decision column removed; the NeoWiki write-back takes an output column (`column`, no `source`; "Value from" in the browser, the Wikidata template by default for a `qid` column); `services/echolot.md` and the system prompt describe deciding by an agreed rule, with a tested example script; the tools' summaries in a fixed order; the hash of `bee771d` filled in below | `apps/server/`, `apps/web/src/`, `apps/web/e2e/`, `services/echolot.md`, `docs/`, `README.md` |
| `bee771d` | 2026-12-03 | **Records link to NeoWiki's `Special:Subject`** (owner): the import's "NeoWiki record" column (was "NeoWiki page") and the write-back report's `record_url` open the record where NeoWiki shows it in full, Name and Statement included, in the wiki's own address form; a preview's example titles link there; the hash of `dc9f35a` filled in below | `apps/server/src/echolot_app/neowiki/`, `schemas.py`, `apps/web/src/features/runs/NeoWikiWriteBack.tsx`, `lib/types.ts`, tests, `docs/` |
| `dc9f35a` | 2026-12-03 | **Imported records a person can read** (owner): plain text instead of JSON; a related Subject's values in columns named by their path ("Birth · Timespan · Start"), several values in one cell separated by "; ", the label of a Subject on another page, a "NeoWiki page" link; `_neowiki` left out of the file's columns, so neither the table nor the CSV export shows it; the hash of `c028bc3` filled in below | `apps/server/src/echolot_app/neowiki/records.py`, `neowiki/service.py`, the agent's tool and prompt, `docs/PLAN.md`, `docs/DECISIONS.md`, tests |
| `c028bc3` | 2026-12-03 | **The NeoWiki round trip in the browser smoke check (M7.7):** the NeoWiki in memory served over HTTP for Playwright; the smoke check adds the bot password, imports Persons, runs a script, previews, writes back one value and opens the report, and the fake wiki confirms the one write; the hash of `c44f25d` filled in below | `apps/server/tests/neowiki_fake_server.py`, `apps/web/playwright.config.ts`, `apps/web/e2e/` |
| `c44f25d` | 2026-12-03 | **The agent's NeoWiki tools in the chat (M7.6):** labels for the five tools; the approval card of `neowiki_write_back` shows the purpose, the wiki, the property and the template, and, while it waits for a decision, the preview's counts and examples (or why there is none); the hash of `6df15f8` filled in below | `apps/web/src/features/chat/`, `lib/queries.ts` |
| `6df15f8` | 2026-12-03 | **NeoWiki in the browser (M7.2, M7.4, M7.5):** Settings → Keys gains the NeoWiki card (the bot password is checked on saving, shown only as the user name, and cleared from the form); "From NeoWiki" in the file list imports a Schema; a banner on an imported file says where it came from and what its records lack; the run view's "Write back to NeoWiki" section previews, writes after a confirmation, follows the progress and opens the report; `mockApi` answers a 204 without a body; the hash of `16ec78a` filled in below | `apps/web/src/features/settings/NeoWikiSection.tsx`, `features/files/NeoWikiImport.tsx`, `features/preview/NeoWikiBanner.tsx`, `features/runs/NeoWikiWriteBack.tsx`, `lib/neowiki.ts`, `lib/queries.ts`, `lib/types.ts`, tests |
| `16ec78a` | 2026-12-03 | **The agent's NeoWiki tools (M7.6):** `neowiki_schemas`, `neowiki_import` and `neowiki_preview_write_back` (they only read), `neowiki_write_back` (approval-gated; CLAUDE.md's list gains it) and `neowiki_write_back_status`, with the workspace owner's account; the workspace block names the wiki, the account and a file's Schema; the system prompt on the round trip; the hash of `9a4ebf9` filled in below | `apps/server/src/echolot_app/agent/`, `routers/chat.py`, `CLAUDE.md`, `apps/server/tests/test_neowiki_tools.py` |
| `9a4ebf9` | 2026-12-03 | **NeoWiki on the server: accounts, import and write-back (M7.2, M7.4, M7.5):** each user's bot password, checked by signing in and stored encrypted (`neowiki_accounts`); a Schema's Subjects imported as an input file, dependent Subjects inlined and the import's check counted (`meta.neowiki`); a write-back's preview from the import alone, then the write in the background (`neowiki_writebacks`), each row read again, checked and dry-run before one Statement is written, with a report file; the hash of `aec0a04` filled in below | `apps/server/src/echolot_app/neowiki/`, `routers/neowiki.py`, `db.py`, `state.py`, `schemas.py`, `main.py`, `CLAUDE.md`, `apps/server/tests/test_neowiki_routes.py` |
| `aec0a04` | 2026-12-03 | **The per-record check (M7.3):** a pydantic model built from a NeoWiki Schema (`create_model`) that answers with NeoWiki's own codes and severities (`required`, `invalid-url`, `invalid-date`, lengths, ranges, options, `single-value-only`, `type-mismatch`); a Schema in short for the agent; the hash of `a9e4d66` filled in below | `apps/server/src/echolot_app/neowiki/check.py`, `apps/server/tests/test_neowiki_check.py` |
| `a9e4d66` | 2026-12-03 | **The NeoWiki client (M7.1):** pydantic models of NeoWiki's wire format (Subjects, Statements by type, Schemas with their constraints and severities, violations, the answers to writes) and an async client: sign-in with a bot password, Schemas, a Schema's Subjects page by page, a page's Subjects and revision, the dry run, one Statement written; `ECHO_NEOWIKI_URL`; a NeoWiki 0.1.1 in memory for tests | `apps/server/src/echolot_app/neowiki/`, `settings.py`, `.env.example`, `apps/server/tests/neowiki_fake.py`, `test_neowiki_client.py` |
| `778fb56` | 2026-12-03 | **Milestone 7 planned, the NeoWiki round trip** (owner): records out of NeoWiki, changed in the workbench, written back under the user's own account after NeoWiki's dry run; the first case, Persons' `Equivalent` from reconciliation; ACDH's full runs become milestone 8; the hash of `6f52736` filled in below | `docs/PLAN.md`, `docs/DECISIONS.md` |

## Branch `docs/fresh-start` (2026-12-03, through a pull request)

| Commit | Date | What it adds | Where |
|---|---|---|---|
| `6f52736` | 2026-12-03 | **A fresh start, the notes** (owner): where the history starts, in this changelog, CLAUDE.md, PLAN's status and DECISIONS; the hashes of `594a228`, `0d77a63` and `2bfcf5c` filled in below | `CHANGELOG.md`, `CLAUDE.md`, `docs/PLAN.md`, `docs/DECISIONS.md` |

## The first commit (2026-12-03, pushed directly to the new repository)

| Commit | Date | What it adds | Where |
|---|---|---|---|
| `2f26ee8` | 2026-12-03 | **A fresh start** (owner): the files of the earlier repository's `main` at `d149363`, without its history; pzajec named as co-author (DECISIONS 2026-12-03) | all files |

## Branch `docs/no-deployment-details` (2026-12-02, through a pull request)

| Commit | Date | What it adds | Where |
|---|---|---|---|
| `594a228` | 2026-12-02 | **No deployment details in the repository** (owner): the deployments table and the rows that recorded a deployment taken out of this changelog, the deployment records out of PLAN and DECISIONS, the host-specific examples made generic; deployments are no longer recorded here | `CLAUDE.md`, `CHANGELOG.md`, `README.md`, `docs/`, `deploy/README.md`, `deploy/.env.example`, a comment in `schemas.py` |

## Branch `fix/confirm-password` (merged into `main` on 2026-12-02 as `3015f8f`, pull request #8)

| Commit | Date | What it adds | Where |
|---|---|---|---|
| `fe2dadc` | 2026-12-02 | The change recorded | `CHANGELOG.md`, `docs/DECISIONS.md`, `docs/PLAN.md` |
| `a3c21cd` | 2026-12-02 | **The password is chosen on the page the confirmation link opens:** a request for an account carries none; the page asks for it twice, and confirming sets it; a second request for an unconfirmed address replaces its details and link | `apps/server/src/echolot_app/` (`registration.py`, `auth.py`, `routers/registration.py`, `schemas.py`), `apps/web/src/features/auth/`, `apps/web/src/lib/`, tests, the browser test, `docs/PLAN.md` (7.12) |

## Branch `fix/runner-and-chat` (merged into `main` on 2026-12-02 as `9efc1b1`, pull request #7)

| Commit | Date | What it adds | Where |
|---|---|---|---|
| `d2d691c` | 2026-12-02 | The changes recorded | `CHANGELOG.md`, `docs/DECISIONS.md`, `docs/PLAN.md` |
| `1e542f5` | 2026-12-02 | **Repeated header names made unique in about linear time,** with the same names as before | `apps/server/src/echolot_app/records.py`, tests |
| `498da5d` | 2026-12-02 | **Images in the agent's replies are shown as their description, not loaded;** Caddy sends a Content-Security-Policy that loads images only from the app | `apps/web/src/components/assistant-ui/elements/markdown-text.tsx`, its test, `deploy/Caddyfile`, `deploy/smoke_check.py` |
| `20be1b5` | 2026-12-02 | **Service calls never follow a redirect,** so the keys a call carries stay with its service; a 3xx answer fails the call | `runner/src/echolot_runner/` (`services.py`, `harness.py`), tests |

## Branch `fix/sign-in` (merged into `main` on 2026-12-02 as `4bc18e7`, pull request #6)

| Commit | Date | What it adds | Where |
|---|---|---|---|
| `0ffb7cb` | 2026-12-02 | The changes recorded | `CHANGELOG.md`, `docs/DECISIONS.md`, `docs/PLAN.md` |
| `7b3af60` | 2026-12-02 | **The request queue answers every address alike** when it is full; confirmed requests waiting for an admin (50) and unconfirmed ones (`ECHO_REGISTRATION_MAX_UNCONFIRMED`, 200) are counted apart | `apps/server/src/echolot_app/` (`registration.py`, `settings.py`, `routers/registration.py`), tests, `docs/PLAN.md` (7.12) |
| `7b2741d` | 2026-12-02 | **One address per request, and mail only to it:** an e-mail address is one address; SMTP sends to its one recipient; the mails that answer a request greet without a name | `apps/server/src/echolot_app/` (`auth.py`, `mail.py`, `registration.py`), tests |
| `2e941c8` | 2026-12-02 | **Caddy reads the client address from the right of `X-Forwarded-For`** (`trusted_proxies_strict`); behind a proxy, `TRUSTED_PROXY_CIDR` must be its address | `deploy/Caddyfile`, `deploy/README.md`, `deploy/.env.example` |
| `004bcaa` | 2026-12-02 | **A sign-in is counted before its password is checked,** so sign-ins sent at once are all counted; a right password takes the count back for its client address | `apps/server/src/echolot_app/` (`auth.py`, `routers/auth.py`), tests |

## Branch `fix/limits` (merged into `main` on 2026-12-02 as `942d916`, pull request #5)

| Commit | Date | What it adds | Where |
|---|---|---|---|
| `c0f5427` | 2026-12-02 | The limits recorded | `CHANGELOG.md`, `docs/DECISIONS.md`, `docs/PLAN.md` |
| `662fb83` | 2026-12-02 | **What a script sends the runner is bounded:** 1 MB a message (a larger result fails its record), 4 MB waiting to be dealt with, 8 MB of results held back for an earlier record, past which the run fails; a message the runner cannot read, or anything else that stops its reader, fails the run at once | `runner/src/echolot_runner/` (`protocol.py`, `harness.py`, `worker.py`), tests, `deploy/README.md` |
| `9783fb2` | 2026-12-02 | **A run's script log capped; container logs rotated:** a run keeps at most 1,000 lines or 1,000,000 characters of its script's log; output a script writes outside `print` goes to `/dev/null`; every container logs with rotation (`LOG_MAX_SIZE`, `LOG_MAX_FILES`) | `runner/src/echolot_runner/` (`harness.py`, `worker.py`), `deploy/docker-compose*.yml`, `deploy/.env.example`, `deploy/README.md`, tests |
| `311e212` | 2026-12-02 | **Request bodies capped before they are read; a memory limit for the app:** 2 MB per request in the app (a conversation's messages 32 MB, read after the session check), 32 MB in Caddy outside uploads and the runner's results; `APP_MEMORY` (2g); a JSON upload read as records up to 20 MB | `apps/server/src/echolot_app/` (`main.py`, `routers/chat.py`, `records.py`), `deploy/` (`Caddyfile`, compose, `.env.example`, `README.md`, `smoke_check.py`), tests |

## Branch `feat/service-keys` (merged into `main` on 2026-12-02 as `5e70b2a`, pull request #2)

Goes with ECHOLOT's branch `feat/caller-keys`, which takes the keys per request.

| Commit | Date | What it adds | Where |
|---|---|---|---|
| `fe118f3` | 2026-12-02 | The request form for an account marks every required field with an asterisk (screen readers skip the mark; the fields say they are required); the hash above filled in | `apps/web/src/features/auth/RegisterPage.tsx`, its tests, `CHANGELOG.md` |
| `0b63835` | 2026-12-02 | **Users' own keys for Wikifier and HiTZ (M4.6):** Settings → Keys holds the model keys and the service keys, stored encrypted; the runner fetches the run owner's keys once per run or call (`keys_url`, never in Prefect's parameters) and sends each only as the header `user_keys` in `services.toml` maps; the agent sees only whether each key is there and says before a run when one is missing. No server keys stand in | `apps/server/src/echolot_app/` (`service_keys.py`, `routers/service_keys.py`, `routers/runner_io.py`, `db.py`, `runs/`, `agent/`), `runner/src/echolot_runner/`, `apps/web/src/features/settings/`, `services/echolot.md`, `services.example.toml` (both), tests, `CLAUDE.md`, docs |

## Branch `docs/pull-requests` (2026-11-27, the first through a pull request)

| Commit | Date | What it adds | Where |
|---|---|---|---|
| `0d77a63` | 2026-11-27 | Work reaches `main` only through pull requests that the owner merges with a merge commit; nobody pushes to `main` | `CLAUDE.md`, `docs/DECISIONS.md`, `CHANGELOG.md` |

## Branch `feat/registration` (fast-forwarded into `main` on 2026-11-27)

| Commit | Date | What it adds | Where |
|---|---|---|---|
| `c4344c1` | 2026-11-27 | **Requests for an account (M4.5):** people ask on the sign-in page, confirm their e-mail address by a link and wait for an admin's approval before they can sign in; off unless `ECHO_ALLOW_REGISTRATION` is set, which needs a mail backend. Admins are e-mailed about each confirmed request and approve or reject it in Settings → Users or with `echolot-admin approve-user|reject-user`; mail goes through SMTP or into `.eml` files (`echolot-admin send-test-mail`). The same answer for every address, limits per address and client, a hidden field for robots, at most 50 requests waiting. The e2e API gets its own `ECHO_PUBLIC_URL` | `apps/server/src/echolot_app/` (`registration.py`, `mail.py`, `routers/registration.py`, `db.py`, `settings.py`, `routers/auth.py`, `routers/admin.py`, `cli.py`), `apps/web/src/features/auth/`, `apps/web/src/features/settings/SettingsPage.tsx`, tests, `deploy/`, `CLAUDE.md`, docs |

## Branch `feat/local-install` (merged into `main` on 2026-11-25)

| Commit | Date | What it adds | Where |
|---|---|---|---|
| `2bfcf5c` | 2026-11-25 | The branch marked as merged into `main`, and the hashes filled in | `CHANGELOG.md`, `docs/PLAN.md` |
| `2f4ca6a` | 2026-11-25 | Full runs at ACDH through GitHub repositories: the owner's direction, a proposal to settle with ACDH, and what is open | `docs/DECISIONS.md`, `docs/PLAN.md` |
| `0c0c94e` | 2026-11-25 | The local install builds the images first, tries a failed build once more (a download timed out in the first run on Linux) and says why it stopped; the README lists the keys a user adds and where; M4.4 checked on Linux and done | `install.sh`, `README.md`, `docs/PLAN.md` |
| `f62ae7e` | 2026-11-24 | **Local install with one command (M4.4):** `./install.sh` builds and starts the whole stack on one computer, ECHOLOT's API included, on http://localhost:8080 for that computer only; it makes the settings and keys (`deploy/local/`, never overwritten), fetches the ULAN table so that `rule_based` needs no key, creates the first account and checks that runs and ECHOLOT work | `install.sh`, `deploy/docker-compose.echolot.yml`, `README.md`, `deploy/README.md`, `docs/PLAN.md`, `docs/DECISIONS.md` |

## `main` after the merge of 2026-11-24

New work branches off `main` and is merged back into it.

| Commit | Date | What it adds | Where |
|---|---|---|---|
| `33c8cca` | 2026-11-24 | The merge of `feat/runner-hardening`, and with it `feat/wikidata-statements` and `feat/users-and-byok` (pzajec agreed) | |

## Branch `feat/runner-hardening` (merged into `main` on 2026-11-24; built on `feat/wikidata-statements`)

Work by andrazrepar, 2026-11-23. Milestone 6 (running scripts safely on a shared host), after a
review of what a script can reach (DECISIONS 2026-11-23).

| Commit | Date | What it adds | Where |
|---|---|---|---|
| `b6fa93f` | 2026-11-24 | The three branches marked as merged into `main`, and the hashes filled in | `CHANGELOG.md`, `docs/PLAN.md` |
| `9213da2` | 2026-11-24 | **The API's documentation pages can be turned off (M6.5):** `ECHO_API_DOCS` (on by default, off in the Compose deployment); `/api/docs` and `/api/openapi.json` answered without a session. ECHOLOT's side (its docs switch, its image as a user) is in its repository. | `settings.py`, `main.py`, `deploy/docker-compose.yml`, `deploy/.env.example`, `tests/test_auth.py`, docs |
| `e6cf7b1` | 2026-11-24 | The hashes above filled in | `CHANGELOG.md`, `docs/PLAN.md` |
| `096af15` | 2026-11-24 | The sandbox's supervisor no longer counts a killed worker that waits to be collected as running, which made it retry and log a false alarm after every run (seen on the server) | `runner/src/echolot_runner/sandbox.py`, `runner/runner_tests/test_sandbox.py` |
| `47ade40` | 2026-11-24 | **Scripts in a sandbox container (M6.4):** a `sandbox` container with no network and no secrets runs each run's script in a worker under a uid of its own; the runner keeps the token, the keys and Prefect's credentials and makes the service calls over a Unix socket only it may open. A worker that dies fails the run with its reason; `print()` goes to the run log; a service path may not lead out of the service. Without Docker the worker is a child process with an empty environment. The runner gets `no-new-privileges` and no capabilities; its memory default goes to 1g, the sandbox has 2g. | `runner/src/echolot_runner/` (`worker.py`, `sandbox.py`, `protocol.py`, `harness.py`, `context.py`, `services.py`), `deploy/` (Dockerfile, compose, smoke), tests, docs |
| `8d8b26b` | 2026-11-24 | M6.4 designed (proposed): scripts in a `sandbox` container with no network and no secrets, a uid per run; the runner makes the service calls | `docs/DECISIONS.md`, `docs/PLAN.md` |
| `cea0010` | 2026-11-24 | M6.1 done; deploy/README.md says to check `ufw status` and to allow ssh before turning ufw on | `deploy/README.md`, `docs/PLAN.md`, `docs/DECISIONS.md` |
| `2653b56` | 2026-11-24 | The hash of `6a74095` filled in below | `CHANGELOG.md`, `docs/PLAN.md` |
| `6a74095` | 2026-11-23 | This section | `CHANGELOG.md` |
| `1bbd7d5` | 2026-11-23 | **Limits on the runner's container (M6.2):** memory with no swap beyond it (`RUNNER_MEMORY`, 2g), CPUs (`RUNNER_CPUS`, 2), processes and threads (`RUNNER_PIDS`, 512), a read-only filesystem with `/tmp` (`RUNNER_TMP_SIZE`, 1g) and the home directory in memory. A script that exhausts the memory fails its own run; the smoke check runs one and then a normal run. | `deploy/docker-compose.yml`, `deploy/smoke_check.py`, `deploy/README.md` |
| `a9766d1` | 2026-11-23 | **Run timeout (M6.3):** the poller stops a running run in which no record has finished for `ECHO_RUN_STALL_MINUTES` (30) or that has run for `ECHO_RUN_MAX_HOURS` (24), through the executor's cancel, so Prefect kills a script stuck in a loop; the run ends failed with the reason. The agent's workspace block names both limits. | `runs/poller.py`, `runs/service.py`, `settings.py`, `agent/agent.py`, `tests/test_run_limits.py` |
| `714746e` | 2026-11-23 | **The runner's network (M6.1):** with the bundled Prefect server the runner is only on the internal network `runs`: the app, Prefect and the services that join it, not the internet or the host's network. The bridge is named (`echolot-runs`) for the host's firewall. The smoke check runs a script that tries to reach the internet. | `deploy/docker-compose.prefect.yml`, `deploy/smoke.sh`, `deploy/smoke_check.py`, `deploy/README.md`, `CLAUDE.md` |
| `5004988` | 2026-11-23 | Milestone 6 planned: what a script can reach today, the order of the fixes, what is left to the owner | `docs/PLAN.md`, `docs/DECISIONS.md` |

## Branch `feat/wikidata-statements` (merged into `main` on 2026-11-24; built on `feat/users-and-byok`)

Work by andrazrepar, 2026-11-11 and 2026-11-12. Milestone 5 (enrichment from Wikidata).

| Commit | Date | What it adds | Where |
|---|---|---|---|
| `a6a0a34` | 2026-11-12 | The hashes of the rows above filled in | `CHANGELOG.md` |
| `67fed4e` | 2026-11-12 | `llm_based` now runs through HiTZ's hosted Latxa service when ECHOLOT has HiTZ's key (that change is in ECHOLOT's repository): the agent's doc says so, with its speed and results; DECISIONS records the service and the choice | `services/echolot.md`, `docs/DECISIONS.md` |
| `1cebcda` | 2026-11-12 | This changelog | `CHANGELOG.md`, `README.md`, `CLAUDE.md` |
| `46eeae1` | 2026-11-11 | **`service_call` (M5.4):** the agent sends one request to a service and gets the reply, e.g. one QID's Wikidata statements or one record reconciled, without writing a script or starting a run. Every call needs the user's approval on a card showing the service, method, path, query and body. Calls go through the executor and the runner like a one-record run, so service keys stay on the runner, and leave no run, script version or file. | `runs/calls.py`, `agent/tools/services.py`, `routers/runner_io.py` (`/runner/calls/{id}`), `db.py` (`service_calls`), web `runCards.tsx`; PLAN 7.3 and 7.9, CLAUDE.md |
| `8a9e25c` | 2026-11-11 | **The agent's instructions (M5.3):** the full run is unattended and can be millions of records, so a script must work end to end; with QIDs, the agent explores a sample on Wikidata, suggests data and extracts what the user chose | `agent/prompts/system.md` |
| `3a81819` | 2026-11-11 | **`/wikidata/statements` in the agent's ECHOLOT doc (M5.2):** request, reply, errors, speed, an exploring and an extracting example script, both tested against a fake ECHOLOT | `services/echolot.md`, `tests/test_service_docs.py` |
| `62427aa` | 2026-11-11 | M5.1 recorded: the endpoint itself is in ECHOLOT's repository (`eecc6a9` there) | `docs/` |
| `be54895` | 2026-11-11 | Milestone 5 planned: why the Wikidata access lives in ECHOLOT, why the final script is one end-to-end script, what is left to the user and the agent | `docs/PLAN.md`, `docs/DECISIONS.md` |

## Branch `feat/users-and-byok` (merged into `main` on 2026-11-24, with pzajec's agreement)

Work by pzajec, 2026-11-09 and 2026-11-10. Milestone 4 (accounts, own model keys, deployment).

| Commit | Date | What it adds |
|---|---|---|
| `a32eb66` | 2026-11-10 | ECHOLOT's three reconciliation algorithms (`wikifier`, `llm_based`, `rule_based`) in the agent's doc, the runner (`post` with query parameters, `concurrency_for`) and the run review |
| `620fc79` | 2026-11-09 | Deployment: runs go to an external Prefect server by default; the bundled one becomes an option; `echolot-admin check-runs` |
| `c29cc0f` | 2026-11-09 | Deployment: Docker Compose with Caddy, the app and an optional runner; `init.sh`, `smoke.sh` |
| `981c27d` | 2026-11-09 | Accounts and own model keys in the plan, decisions, README and CLAUDE.md |
| `449f01b` | 2026-11-09 | Web: sign-in, Settings (model keys, account, users), a model picker in the chat |
| `0571560` | 2026-11-09 | Server: user accounts with sessions, workspace ownership, encrypted bring-your-own model keys, `echolot-admin` |

## `main`

### 2026-10-27 to 2026-10-28: the ECHOLOT workbench (milestones 0 to 3)

Mostly pzajec, cut from the Elexifier app.

| Milestone | Commits | What it adds |
|---|---|---|
| M0 Skeleton | `ba0529b` `4dbb550` `2622fcd` `94a74e4` `1c5b669` `95311a8` | The plan; a SQLite app skeleton; workspaces, task notes and file upload normalized to records; the agent with file tools and the streaming chat; the web app cut to workspaces, records, task notes and chat; Playwright smoke and CI |
| M1 Scripts and local runs | `709db36` `8bdaa1e` `6347532` `da9606a` `f8673d3` `a5d6f30` | Task notes in the agent's instructions; versioned scripts with contract checks; the runner's harness, service client and CLI; runs with a local executor, runner endpoints, export and retry; run and service tools with approval cards; the run view |
| M2 Prefect | `162166f` `37df42b` `bce1bac` | The Prefect flow and serve entry point; the Prefect executor over REST; the live check with Prefect and ECHOLOT |
| M3 Reconciliation | `3a0af3a` `eebad0b` `e7dd5c2` | ECHOLOT's doc for the agent; result cells with ranked candidates and links; per-row decisions with filters and export |
| After M3 | `83c0f00` `40019c1` `1bc0401` `d6ac734` `c796811` `a53b354` `16114f1` | README status; service keys for the local executor (`runner.env`); a demo file; `run_status` can wait; result files listed at once; usage screenshots; the move to ECHOLOT-ECCCH |

### Before 2026-10-27

The Elexifier app this repository was cut from (last commit `98999b1`; its docs are in
`docs/archive/elexifier/`).
