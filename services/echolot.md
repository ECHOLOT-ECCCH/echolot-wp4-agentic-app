---
name: echolot
description: Proposes Wikidata items for one entity record, with one of three algorithms (wikifier, llm_based, rule_based); reconciliation candidates, not decisions. Also returns what Wikidata holds for items with a QID, for enriching a dataset
---
# echolot: entity reconciliation against Wikidata, and Wikidata data for enrichment

Two endpoints. `/reconcile`: send one entity record, get back candidate Wikidata items from the
algorithm you choose. The service only proposes candidates: it does not decide, verify or write
anything back. Which candidate to accept is a rule the user agrees with you in the conversation,
on a sample, and the script applies it to every record ("Deciding by an agreed rule" below): full
runs are not reviewed row by row. `/wikidata/statements` (last section): send QIDs, get back what
Wikidata holds for them, to check a candidate or to extract data for the dataset.

## Call

```
ctx.service("echolot").post("/reconcile", json=entity, params={"algorithm": "rule_based"})
```

One entity per call. `algorithm` is `wikifier` (the default when `params` is left out),
`llm_based` or `rule_based`, and it is the only choice a request makes: thresholds, languages,
models and data files are fixed on the server, so there is nothing else to set or tune. The
runner adds the keys, waits up to three minutes, retries a 502, and limits how many calls run at
once (fewer for `llm_based`). A batch is simply the script running over the records.

### The user's keys

Two algorithms call an external service with the **user's own key**, which the user adds in
Settings → Keys and the runner sends along; the workspace block says which keys the user has.

| Algorithm | Needs the user's key | Without it |
|---|---|---|
| `wikifier` | Wikifier (free, from wikifier.org) | every request fails with 400 |
| `llm_based` | HiTZ (from HiTZ's site) | every request fails with 400 |
| `rule_based` | none | works |

`/wikidata/statements` needs no key either. Before a sample or a run with `wikifier` or
`llm_based`, check that the user has the key; if not, say so and offer `rule_based` (for people)
while they add it.

Let the user choose the algorithm per run: read it from `ctx.params` (submit_run's
`script_params`, e.g. `{"algorithm": "rule_based"}`), so trying another one needs no new script.

### The entity (request body)

| Field | Type | Notes |
|---|---|---|
| `uri` | string, required | The entity's id in the source system, echoed back. Use the record's id column; when there is none, build a stable one (e.g. `f"row-{record['…']}"` from a unique column). |
| `name` | string, required | The name to reconcile. **Remove `"` and `\`** first: `wikifier` reads the entity as JSON text, where they are escaped and break the match. |
| `entity_type` | string, required | `"person"` for people, exactly: `rule_based` returns nothing for any other value, so map the file's own values ("Person", "human", "pertsona") to it. Others: `organization`, `place`, `work`, … |
| `identifiers` | object of strings, optional | e.g. `{"wikidata": "http://www.wikidata.org/entity/Q3777954", "VIAF": "…"}`. No algorithm looks them up; send them for completeness and compare in the script. |
| `information` | object, optional | Values are strings or lists of strings, e.g. `{"birth_year": "1928", "gender": "female", "publication": ["Inside the white cube"]}`. A number is rejected (422): send `"1928"`. |
| `context` | string, optional | A sentence about the entity: a work's title, a role, a place, dates. Built from the record's descriptive columns. Prefer English. |

Unknown extra fields are ignored.

### The reply

`{"uri": "...", "algorithm": "rule_based", "matches": [{"url": "...", "wikidata_item_id": "Q937" | null, "title": "...", "score": 0.97}, ...]}`, best first.
`matches: []` is a normal answer meaning "no match": report it as "no candidate", never raise
for it.

### Errors (raised as `ServiceError` after the runner's retries; `error.status` holds the code)

- 400 `Algorithm wikifier needs a Wikifier key: send yours in the X-Wikifier-Key header` (or
  `llm_based … HiTZ key … X-Hitz-Key`): the user has not added that key. Every record that uses
  the algorithm fails; stop and tell the user to add the key in Settings → Keys (not to send a
  header: the runner does that), then run again.
- 400 `Algorithm wikifier: Wikifier refused the key sent in the X-Wikifier-Key header` (or
  HiTZ): the user's key is wrong or no longer valid. Tell them to check it and enter it again
  in Settings → Keys.
- 422: the body is invalid (a required field missing, a number in `information`), or the
  algorithm name is unknown.
- 502: the algorithm's external service failed (Wikifier, or the language model); retried by the
  runner, then the record fails. Those records can be retried later.
- 503 `Algorithm llm_based is not configured: …`: this ECHOLOT does not have that algorithm set
  up; every record that asks for it fails, a retry will not help, and the other algorithms
  still work. Tell the user the message and offer another algorithm.
- 401, or 503 `API key is not configured`: the runner's key or the service's configuration is
  wrong; every record will fail. Stop and tell the user.

A sample run shows all of these on its first records, before the full run.

## Choosing an algorithm

| | `wikifier` (default) | `llm_based` | `rule_based` |
|---|---|---|---|
| How | Sends the whole entity as English text to Wikifier (an entity linker over English Wikipedia) and keeps the pages linked from the name. | Searches Wikidata for the name, describes the top 5 hits, and asks a language model which one, if any, is the same person: HiTZ's Latxa service, with the user's HiTZ key. | Looks the name up in a table of people (Getty ULAN, about 291,000 people, mostly artists, or a Wikidata dump), with phonetic blocking, biographical rules and name similarity. |
| Key | The user's Wikifier key | The user's HiTZ key | None |
| Uses | Every field, as text; `name` and `context` most. | `name`, all of `information` (only the first 5 `publication` entries), `context`. | `name`, `entity_type`, `information.gender`. Nothing else: `birth_year` and `context` have no effect. |
| For | Any entity type | People | People only |
| Matches | 0 or more | 0 or 1 | 0 or 1; several only when the top candidates tie |
| `url` | `http://en.wikipedia.org/wiki/…` | `http://www.wikidata.org/entity/Q…` | `http://www.wikidata.org/entity/Q…`, or `http://vocab.getty.edu/ulan/…` for a person the table has no Wikidata link for |
| `wikidata_item_id` | Usually; can be `null` | Always | `null` for a ULAN-only match |
| `score` | Wikifier's link confidence, 0 to 1 | Always `1.0`: the model picks one or none; there is no confidence | 0.9 to 1; whatever comes back passed the server's threshold |
| Speed | One external call | 6 to 12 s per entity through HiTZ (under a second when the name has no candidates); about 500 records an hour per concurrent call | Fast, except the first call after ECHOLOT starts (it indexes its table: seconds for ULAN, over a minute for the Wikidata dump) |

How to pick, when the user has no preference:

- **People with good descriptions** (dates, works, roles): `llm_based` reads them, and it knows
  Basque people well (2026-11-12, through HiTZ: Eduardo Chillida, Kirmen Uribe and Aurelio Arteta
  right, where `wikifier` found nothing or the wrong person). It is slow: try it on a sample, and
  for a large file tell the user how long it will take (the runner keeps it to 2 calls at a time,
  so a million records would take weeks).
- **Artists and other people likely in ULAN**, or many records fast: `rule_based`. It only uses
  the name and gender, so namesakes look the same to it.
- **Anything that is not a person**, or people famous enough for an English Wikipedia
  article: `wikifier`.
- **Unsure**: compare them on a sample (the second script below) and show the user how often
  they agree.

## What to expect from each

**Scores are not comparable between algorithms.** Never sort, threshold or average matches of
different algorithms on one scale. To see whether two algorithms agree, compare
`wikidata_item_id`, not `url`: `wikifier` returns Wikipedia URLs, the others Wikidata URLs.
Link a match as `https://www.wikidata.org/wiki/<wikidata_item_id>` when it has one, its `url`
otherwise.

`wikifier`
- **The score ranks; it does not verify.** It is the probability that the text mention refers to
  that page, not that it is the same entity. Never present 1.0 as confirmed.
- **The top match can be another person with the same name, with a high score.** `information`
  and dates are not checked. Seen in the 2026-10-27 test: Rafael Ruiz Balerdi (Basque painter)
  matched Leonardo Balerdi (a footballer) at 0.93, Aurelio Arteta (Basque painter) matched Mikel
  Arteta (Q185572, a football manager) at 0.91. Compare the candidate's title with the record
  before calling it a match, and flag surname-only or different-first-name matches. Several
  matches can appear, e.g. one for "Einstein" and one for "Albert Einstein".
- **English only, uneven coverage.** Entities without an English Wikipedia article cannot be
  found. In the 2026-10-27 test, 90 of 199 well-known people from Basque art and letters got no
  candidate (Eduardo Chillida: none; Kirmen Uribe: "Uribe (surname)" at 0.38), while very
  prominent people match well (Albert Einstein: Q937 at 0.98).

`llm_based`
- **The score means nothing**: it is always 1.0. Present the match as "selected by the model",
  never as 100 % or as confirmed; leave it out of score columns.
- **"No match" is not final.** When its Wikidata lookups fail (Wikidata is slow or rate-limits),
  it answers `matches: []` without an error. Many empty results in a run, especially a large one,
  can be lookup failures: say so, and offer to run those records again later rather than
  reporting them as absent from Wikidata.
- `title` can be the bare QID when the label could not be read.

`rule_based`
- **People only, and only those in its table.** Records whose `entity_type` is not exactly
  `"person"` get no match. With ULAN, people outside the art world are mostly missing.
- **Namesakes**: it does not see dates or context. A match for a common name needs a look.
- **A match without a QID** (`wikidata_item_id: null`, a ULAN `url`) is still a candidate: keep
  it, and count it apart from Wikidata matches.
- **Answers can change after ECHOLOT restarts** (a known defect of one of its dependencies), so
  an earlier run's result is not permanent.

## A good script

One algorithm, chosen by the run's `script_params` (`{"algorithm": "llm_based"}`); `wikifier`
when none is given:

```python
def process(record, ctx):
    algorithm = ctx.params.get("algorithm", "wikifier")
    name = record["name"].replace('"', "").replace("\\", "").strip()
    if not name:
        raise ValueError("the record has no name")
    kind = (record.get("type") or "").strip().lower()
    entity = {
        "uri": record["uri"],
        "name": name,
        "entity_type": "person" if kind in ("person", "human", "persona") else kind or "unknown",
        "context": record.get("description", ""),  # the descriptive column(s), as a sentence
    }
    if record.get("birth_year"):
        entity["information"] = {"birth_year": str(record["birth_year"])}  # strings only
    known = record.get("wikidata", "").rsplit("/", 1)[-1] or None   # an existing QID, if any
    if known:
        entity["identifiers"] = {"wikidata": f"http://www.wikidata.org/entity/{known}"}
    reply = ctx.service("echolot").post("/reconcile", json=entity, params={"algorithm": algorithm})
    matches = [{**m, "algorithm": algorithm} for m in reply["matches"]]
    top = matches[0] if matches else None
    top_qid = top["wikidata_item_id"] if top else None
    if known and top_qid:
        verdict = "agree" if known == top_qid else "conflict"
    elif top_qid:
        verdict = "new"
    elif top:
        verdict = "no QID"           # a ULAN-only or Wikipedia-only match
    else:
        verdict = "none"
    return {
        "algorithm": algorithm,
        "top_qid": top_qid,
        "top_title": top["title"] if top else None,
        "top_score": top["score"] if top and algorithm != "llm_based" else None,
        "verdict": verdict,          # agree | conflict | new | no QID | none
        "candidates": len(matches),
        "matches": matches,          # the full list, to show the user on a sample
    }
```

### Deciding by an agreed rule

Nobody reviews the rows of a run: the decision is a rule. On a sample, show the user the
candidates of a few records of each kind and propose a rule, then agree it and record it in the
task notes. Typical rules: accept the top candidate when Wikidata's label for it is the record's
name (accents and case aside) and it is a human (P31 Q5); accept only candidates with a QID;
accept nothing when the top two candidates are close. Write the rule into the script, which
outputs the accepted value (`qid`, empty when none) and why (`why`), so that a write-back can take
the `qid` column. Run the sample again, give the counts (accepted, refused and why) with
examples, and adjust the rule with the user until they are content; then the full run.

```python
import unicodedata


def process(record, ctx):
    algorithm = ctx.params.get("algorithm", "rule_based")
    name = record["name"].replace('"', "").replace("\\", "").strip()
    if not name:
        raise ValueError("the record has no name")
    entity = {
        "uri": record["uri"],
        "name": name,
        "entity_type": "person",
        "context": record.get("description", ""),
    }
    reply = ctx.service("echolot").post("/reconcile", json=entity, params={"algorithm": algorithm})
    matches = reply["matches"]
    top_qid = matches[0]["wikidata_item_id"] if matches else None
    qid, why = accept(name, top_qid, ctx)
    return {"top_qid": top_qid, "qid": qid, "why": why, "matches": matches}


def accept(name, top_qid, ctx):
    """The agreed rule: the top candidate, when Wikidata calls it by the record's name and it is
    a human. Returns the accepted QID (or None) and why."""
    if not top_qid:
        return None, "no candidate"
    item = ctx.service("echolot").post(
        "/wikidata/statements", json={"ids": [top_qid], "properties": ["P31"], "lang": "en"}
    )["items"][0]
    if fold(item.get("label") or "") != fold(name):
        return None, f"Wikidata calls {top_qid} {item.get('label')!r}"
    kinds = {v.get("id") for s in item["statements"] if s["property"] == "P31" for v in s["values"]}
    if "Q5" not in kinds:
        return None, f"{top_qid} is not a human"
    return top_qid, "the name matches and it is a human"


def fold(text):
    decomposed = unicodedata.normalize("NFKD", text)
    return "".join(c for c in decomposed if not unicodedata.combining(c)).casefold().strip()
```

Change `accept` to the rule the user agreed. Every check is a request: on a large run, check
only what the rule needs.

Adapt the column names to the file, and agree with the user which columns make the context and
which values of the type column mean a person. Keep `matches` in the output, each tagged with
its `algorithm`: the review shows every candidate with its QID, link and score, and shows
`llm_based`'s pick as "selected" instead of a score.

Comparing the algorithms on the same records, one column of matches per algorithm (the review
offers every algorithm's candidates in one decision). Leave out an algorithm the sample shows
as not configured with `script_params` `{"algorithms": ["wikifier", "rule_based"]}`:

```python
ALGORITHMS = ["wikifier", "llm_based", "rule_based"]


def process(record, ctx):
    name = record["name"].replace('"', "").replace("\\", "").strip()
    if not name:
        raise ValueError("the record has no name")
    entity = {
        "uri": record["uri"],
        "name": name,
        "entity_type": "person",  # this file holds people only
        "context": record.get("description", ""),
    }
    found = {}
    for algorithm in ctx.params.get("algorithms", ALGORITHMS):
        reply = ctx.service("echolot").post(
            "/reconcile", json=entity, params={"algorithm": algorithm}
        )
        found[algorithm] = [{**m, "algorithm": algorithm} for m in reply["matches"]]
    tops = {a: (m[0]["wikidata_item_id"] if m else None) for a, m in found.items()}
    qids = {q for q in tops.values() if q}
    if not qids:
        agreement = "none"           # no algorithm found a Wikidata item
    elif len(qids) > 1:
        agreement = "conflict"       # different items
    elif all(tops.values()):
        agreement = "all agree"
    else:
        agreement = "some agree"     # the same item, the others found none
    return {
        "agreement": agreement,
        **{f"{a}_qid": q for a, q in tops.items()},
        **found,
    }
```

The calls for one record run one after another; the run's records run in parallel, and the
runner keeps `llm_based` to a few calls at a time. A comparison costs one call per algorithm per
record, and `llm_based` dominates the time: compare on a sample of 20 to 50 records, not the
whole file.

## When presenting results

- Name the algorithm. Give counts: how many records got a candidate, how many agree, conflict,
  are new, have none, and for `rule_based` how many matched without a QID.
- Show a few concrete rows of each kind, with the QID link `https://www.wikidata.org/wiki/<QID>`.
- Never compare or average scores across algorithms; for `llm_based` there is no score.
- For a comparison: how often the algorithms agree, and examples where they differ.
- For "none": with `wikifier`, suggest a better context sentence or checking the spelling;
  with `llm_based`, a rerun of those records later (the lookups may have failed); with
  `rule_based`, that the person may not be in its table, and another algorithm.
- The candidates are proposals; what is accepted is the rule agreed with the user, and the
  counts say what it accepted and refused, and why.

## Wikidata statements: data for items that have a QID

```
ctx.service("echolot").post("/wikidata/statements", json={"ids": [qid], "properties": ["P569", "P19"], "lang": "en"})
```

Returns what Wikidata holds for items, as values a script can use. Use it to see what a sample's
items hold, to suggest to the user what could be added to the dataset, and then to extract what
the user chose, record by record, in the script that runs on the whole file. To look at one item,
send the request with service_call instead of a script: `service="echolot"`,
`path="/wikidata/statements"`, `body={"ids": ["Q156736"]}` (a famous item's overview is long, and
replies over about 6,000 tokens are cut: ask for `properties` when you know them).

The QID can come from a column of the file, from `/reconcile` in the same script, or both:
settle with the user, per dataset, where it comes from and which matches are good enough to
enrich. The script that runs on the whole file must get from a record to its data on its own.

### Request

- `ids`: 1 to 50 QIDs or entity URLs (`"Q5593"`, `"http://www.wikidata.org/entity/Q5593"`). A
  script sends the one QID of its record.
- `properties` (optional): property ids. **Left out: every property the item has, with its
  count and one example value** (to explore). **Given: every value of those properties** (to
  extract).
- `lang` (default `en`): the language of labels (`"eu"` for Basque), falling back to English.

### Reply

```
{"summary": false, "items": [{"requested": "Q5593", "found": true, "id": "Q5593",
  "label": "Pablo Picasso", "description": "Spanish painter (1881–1973)", "statements": [
    {"property": "P569", "label": "date of birth", "datatype": "time", "count": 1,
     "values": [{"text": "1881-10-25", "rank": "normal", "time": "+1881-10-25T00:00:00Z", "precision": 11}]},
    {"property": "P19", "label": "place of birth", "datatype": "wikibase-item", "count": 1,
     "values": [{"text": "Málaga", "rank": "normal", "id": "Q8851", "label": "Málaga"}]},
    {"property": "P27", "label": "country of citizenship", "datatype": "wikibase-item", "count": 0, "values": []}]}]}
```

- Every value has `text` (short and readable) and `rank`; preferred values come first. By type:
  `id` and `label` for items (places, occupations, people), `time` and `precision` (11 day,
  10 month, 9 year) for dates, whose `text` is already cut to the precision ("1924" when only
  the year is known), `amount`, `unit`, `unit_label` for quantities, `language` for texts.
- A property asked for that the item lacks has `count: 0`. Deprecated statements and "unknown
  value" are left out. Qualifiers (start and end dates of a position, for example) and
  references are not included.
- `found: false` means the QID does not exist on Wikidata: report it, do not raise. `id` is the
  item after a redirect and can differ from the QID sent: keep `id`.
- External identifiers (`datatype: "external-id"`: VIAF, ULAN, GND, ISNI, …) are properties
  like any other, and often worth adding.

Errors: 422 is a malformed QID or property id (fix the script); 502 is Wikidata failing or not
answering, retried by the runner, then the record fails and can be retried later; 401 and 503
as for `/reconcile`.

### Exploring a sample

A well-known person has hundreds of properties, most of them external identifiers (Pablo
Picasso: 435, 365 of them identifiers), and you see at most 4,000 characters of a record's
output. So an exploring script condenses: one line per property, identifiers by name only, each
list cut to fit. Run it on 10 to 20 records, then count across the sample how many items have
each property.

```python
def fit(parts, limit):
    text = ""
    for i, part in enumerate(parts):
        if len(text) + len(part) > limit:
            return f"{text} … +{len(parts) - i} more"
        text = f"{text} | {part}" if text else part
    return text


def process(record, ctx):
    qid = (record.get("wikidata") or "").rstrip("/").rsplit("/", 1)[-1]
    if not qid.startswith("Q"):
        return {"qid": None}
    reply = ctx.service("echolot").post("/wikidata/statements", json={"ids": [qid]})
    item = reply["items"][0]
    if not item["found"]:
        return {"qid": qid, "found": False}
    data, identifiers = [], []
    for s in item["statements"]:
        if s["datatype"] == "external-id":
            identifiers.append(f"{s['property']} {s['label']}")
        else:
            many = f" ({s['count']})" if s["count"] > 1 else ""
            data.append(f"{s['property']} {s['label']}{many}: {s['values'][0]['text']}")
    return {
        "qid": item["id"],
        "label": item["label"],
        "description": item.get("description"),
        "properties": len(item["statements"]),
        "data": fit(data, 2200),
        "identifiers": fit(identifiers, 1000),
    }
```

### Extracting what the user chose

One column per chosen property (the names agreed with the user), several values joined with
`; `, and the QID beside the label for items:

```python
PROPERTIES = {"P569": "birth_date", "P19": "birth_place", "P106": "occupation", "P245": "ulan_id"}


def process(record, ctx):
    qid = (record.get("wikidata") or "").rstrip("/").rsplit("/", 1)[-1]
    if not qid.startswith("Q"):
        return {"wikidata_qid": None, "wikidata_status": "no QID"}
    reply = ctx.service("echolot").post(
        "/wikidata/statements", json={"ids": [qid], "properties": list(PROPERTIES)}
    )
    item = reply["items"][0]
    if not item["found"]:
        return {"wikidata_qid": qid, "wikidata_status": "not on Wikidata"}
    out = {"wikidata_qid": item["id"], "wikidata_status": "found"}
    for s in item["statements"]:
        column = PROPERTIES[s["property"]]
        out[column] = "; ".join(v["text"] for v in s["values"]) or None
        if s["datatype"] == "wikibase-item":
            out[f"{column}_qid"] = "; ".join(v["id"] for v in s["values"]) or None
    return out
```

### Speed and limits

- One call per record: a Wikidata request plus label lookups, which the service caches, so it
  gets faster as a run goes on. Exploring a famous item takes a few seconds; extracting a few
  properties well under a second.
- Wikidata's public API is shared and rate-limited: a run of tens of thousands of records takes
  hours, and very large files need planning with the user (where the QIDs come from, which
  records to enrich, how long it will take).

### When presenting

- After exploring: per property, how many of the sampled items have it, grouped (dates and
  places, occupations and roles, relations, identifiers), with an example value. Suggest what
  fits the dataset and what is too sparse to be worth a column.
- Say which values can be several (occupations: Picasso has 31) and how the script will join
  them, and that dates come at the precision Wikidata has.
- **Values are Wikidata's as they stand, errors included.** On 2026-11-11 Wikidata gave Tel Aviv
  as Eduardo Chillida's place of birth (he was born in San Sebastián). Show the user a sample of
  extracted values before the whole run.
