# QA Verifier

A custom agent for support tickets. It watches a Slack support channel, reproduces the bug against Saleor with a control check, finds the root cause using the GitHits API (the GitHits Private CLI, scoped to `githits-com/saleor-demo` and `githits-com/saleor-dashboard-demo`), then opens or links a GitHub issue and replies in the thread with cited source lines.

This tree is a read-only export. It does not include credentials, ticket fixtures, or an answer key.

## Architecture and flow

The sources under `live/diagrams/` are the same pictures. No rendered SVG or PNG was in the source tree.

### Architecture

```mermaid
flowchart TB
  desk["<b>Support Desk</b><br/>a poster writes a ticket<br/>into the Slack support channel"]
  channel["<b>Slack support channel</b><br/>ticket posted by the Support Desk bot"]

  desk -->|post| channel

  subgraph GROK["Part 1: Grok Bot (Bug Verifier Demo)"]
    direction TB
    ping["<b>Optional handoff</b><br/>a general-purpose bot can be<br/>told about the new ticket"]
    routine["<b>Routine run</b><br/>reads the channel, finds the ticket,<br/>hands off to the bot's chat"]
    chat["<b>Bot chat</b><br/>posts the ack, verifies, posts the verdict,<br/>opens or links an issue"]
    s8000["<b>Saleor :8000</b><br/>bugged Saleor 3.23.53 @ 9464e2c"]
    ping --> routine -->|handoff to the chat| chat
    chat -->|GraphQL| s8000
  end

  subgraph QA["Part 2: QA Verifier (qa-verifier/live)"]
    direction TB
    socket["<b>Socket Mode listener</b><br/>slack.py: acks every envelope,<br/>keeps only new Support Desk posts"]
    loop["<b>verifier.py</b><br/>plan with a control, judge, source check,<br/>trace, pick root cause, route"]
    s8001["<b>Saleor :8001</b><br/>its own copy, Postgres :5433, Redis :6380<br/>reseed.sh before each eval pass"]
    gp["<b>GitHits Private (CLI)</b><br/>calls the GitHits Private CLI<br/>saleor-demo and saleor-dashboard-demo only"]
    llm["<b>OpenRouter</b><br/>QA_MODEL, default deepseek-v4.1-flash"]
    gh["<b>GitHub Issues API</b><br/>saleor-demo or saleor-dashboard-demo<br/>dedupe, then open or link"]
    socket -->|queue, one ticket at a time| loop
    loop -->|GraphQL| s8001
    loop -->|search, symbol, read| gp
    loop -->|JSON-only prompts| llm
    loop -->|Reproduced + root cause only| gh
  end

  desk -.-> ping
  channel -->|events_api message| socket
  chat -->|thread replies| thread
  loop -->|chat.postMessage in thread:<br/>ack, verdict, Ran / Found / Did / Result| thread
  thread["<b>Ticket thread</b>"]

  classDef agent fill:#eef2ff,stroke:#4338ca,stroke-width:2px,color:#111827
  classDef githits fill:#ecfdf5,stroke:#047857,stroke-width:2px,color:#111827
  classDef plain fill:#ffffff,stroke:#1f2937,stroke-width:1.5px,color:#111827
  classDef slow fill:#fffbeb,stroke:#b45309,stroke-width:1.5px,color:#111827
  class chat,loop,socket agent
  class gp githits
  class routine,ping slow
  class desk,channel,thread,s8000,s8001,llm,gh plain
```

### Flow

```mermaid
flowchart TD
  ticket["<b>New Support Desk post</b><br/>Socket Mode event, acked first"]
  ack["<b>Thread reply 1: ack</b><br/>Picked up SD-xxxx"]
  plan{"<b>plan()</b><br/>model picks Saleor steps,<br/>tags bug and control"}
  nei["<b>Not enough information</b><br/>no checks run"]
  run["<b>run_plan()</b><br/>GraphQL on :8001: create_checkout,<br/>add_promo_code, shipping_address, stock_check"]
  judge{"<b>judge()</b><br/>verdict from API evidence only"}
  vline["<b>Thread reply 2: verdict line</b>"]
  cnr["<b>Could not reproduce</b>"]
  trace["<b>trace()</b> using the GitHits API<br/>2-3 code searches, then up to<br/>QA_SEARCH_ROUNDS-1 rounds of symbol reads"]
  root["<b>pick_root() + cite()</b><br/>function and lines, kept only if inside<br/>source GitHits returned"]
  sc{"<b>source_check()</b><br/>only when symptom seen<br/>but judged correct"}
  route["<b>Route</b><br/>fix repo = repo of the cited function"]
  issue{"<b>issues.file_issue()</b><br/>Reproduced + root cause only"}
  link["Link open issue<br/>same ticket id or same file"]
  open["Open new issue"]
  none["No issue"]
  wu["<b>writeup()</b><br/>model fills only summary, observed vs expected,<br/>next step, confidence; schema-checked"]
  final["<b>Thread reply 3: report.final()</b><br/>verdict and confidence, Ran, Found,<br/>Root cause with permalink and excerpt,<br/>up to 2 related citations, Did, Result"]

  ticket --> ack --> plan
  plan -->|names nothing to try| nei
  plan -->|steps| run --> judge
  judge --> vline
  judge -->|reproduced| trace
  judge -->|could not reproduce, symptom seen| trace
  judge -->|could not reproduce| cnr
  trace --> root
  root -->|verdict was reproduced| route
  root -->|symptom seen| sc
  sc -->|changed to reproduced: extra verdict line| route
  sc -->|kept| cnr
  route --> issue
  issue -->|duplicate found| link
  issue -->|no duplicate| open
  nei --> none
  cnr --> none
  link --> wu
  open --> wu
  none --> wu
  wu --> final

  classDef step fill:#ffffff,stroke:#1f2937,stroke-width:1.5px,color:#111827
  classDef decide fill:#eef2ff,stroke:#4338ca,stroke-width:2px,color:#111827
  classDef githits fill:#ecfdf5,stroke:#047857,stroke-width:2px,color:#111827
  classDef out fill:#f8fafc,stroke:#475569,stroke-width:1.5px,color:#111827
  class ticket,run,route,link,open,none,nei,cnr step
  class plan,judge,sc,issue decide
  class trace,root githits
  class ack,vline,wu,final out
```

### Sequence

```mermaid
sequenceDiagram
  autonumber
  participant D as Support Desk poster
  participant S as Slack support channel
  participant L as QA Verifier slack.py (Socket Mode)
  participant V as run.py + verifier.py
  participant M as OpenRouter (QA_MODEL)
  participant A as Saleor :8001
  participant G as GitHits Private (CLI)
  participant H as GitHub Issues API

  D->>S: Support Desk post
  S-->>L: events_api envelope
  L->>S: ack envelope_id, before any work
  L->>V: is_new_ticket? then queue (one at a time)
  V->>S: thread reply 1: ack
  V->>A: catalog()
  V->>M: plan(): steps tagged bug / control
  V->>A: run_plan(): GraphQL checks
  V->>M: judge(): verdict from evidence
  V->>S: thread reply 2: verdict line
  opt reproduced, or symptom seen but judged correct
    V->>M: trace(): search queries
    V->>G: code search using the GitHits API (two demo repos)
    loop up to QA_SEARCH_ROUNDS - 1
      V->>M: which functions to read next
      V->>G: search --source symbol, read
    end
    V->>M: pick_root(): function, lines, related
    opt symptom seen but judged correct
      V->>M: source_check() against the code
    end
  end
  opt Reproduced + root cause, routed repo is a demo repo
    V->>H: list open issues, dedupe
    V->>H: open issue, unless one is linked
  end
  V->>M: writeup(): summary, observed vs expected, next step, confidence
  V->>S: thread reply 3: verdict and confidence, Ran, Found,<br/>Root cause (permalink and excerpt), Did, Result
```

`live/diagrams/04-grok-vs-qa.mmd` is the December 9, 2026 comparison below. `live/diagrams/05-evals-canary.mmd` is how `evals.py` and `canary.py` score a caller-supplied answer key. The agent never reads that key.

## Reply format

`report.py` renders the Slack reply in code. The model only supplies a confidence, a one-line summary, observed versus expected, and a next step. Checks, citations, excerpts, the issue decision, and the usage footer come from the evidence.

```text
*<ticket> · Verdict: Reproduced* (confidence: high)
one-sentence summary

*Ran*
• [bug] `checkout call` → what the API returned
• [control] `comparison call` → the control

*Found*
• Observed: …. Expected: ….

*Root cause* (owner/repo)
• permalink to the file and line range, plus the source excerpt
• up to two related citations, same rule

*Did*
• opened an issue, linked an open one, or did not open one

*Result*
verdict; where the fix goes. next step

_model · tokens (input, cached, output) · cost · time_
```

`live/golden/` pins that shape for reproduced, could not reproduce, and not enough information. A citation is omitted unless every line in its range was returned by the CLI and the target is `github:owner/repo@sha`.

## Layout

Line counts are for this export.

```text
.env.example                                 21
.gitignore                                    7
README.md                                   276
githits_agents/__init__.py                    1
githits_agents/llm.py                       150
githits_lookup.py                           193
live/.gitignore                               3
live/README.md                               33
live/canary.py                               81
live/diagrams/01-architecture.mmd            45
live/diagrams/02-qa-verifier-flow.mmd        50
live/diagrams/03-qa-verifier-sequence.mmd    39
live/diagrams/04-grok-vs-qa.mmd              14
live/diagrams/05-evals-canary.mmd            28
live/evals.py                               131
live/githits.py                              65
live/golden/could-not-reproduce.txt          17
live/golden/not-enough-information.txt       16
live/golden/reproduced.txt                   32
live/golden_cases.py                        161
live/issues.py                               89
live/model.py                                76
live/report.py                              130
live/run.py                                 129
live/saleor.py                              131
live/saleor_api.py                          221
live/slack.py                               144
live/test_live.py                           185
live/verifier.py                            366
private/__init__.py                           1
private/cli.py                              307
private/demo.toml.example                    28
requirements.txt                              1
```

## Guardrails

- **Repo allowlist.** Search, symbol lookup, and reads are refused unless the repo is `githits-com/saleor-demo` or `githits-com/saleor-dashboard-demo`. Hits from any other repo are dropped.
- **Defect gate.** If the code reader says the result is a deliberate rule (minimum spend, unknown code, unsupported country, real stock), a second read has to agree before the verdict stays "reproduced". A rule does not become an issue.
- **Backed citations.** A root-cause range is kept only when the excerpt covers every line and the permalink can be built from the CLI target. Anything else is dropped, and no issue is opened.
- **No pull requests and no fixes.** The agent opens or links a GitHub issue for the routed demo repo. It does not open a pull request and it does not edit the store.

## Language and dependencies

Python 3.13. The standard library, plus `websocket-client` for Socket Mode (`requirements.txt`). Model calls go to OpenRouter. There is no agent framework.

## Results

Measured using the GitHits API, scoped to the two demo repos.

Model sweep, N=3 on 8 tickets:

| Model | Rounds | Verdicts | Files | Lines | Tokens (input, cached, output) | Cost | Time | Model errors |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| deepseek-v4.1-flash | 4 | 24/24 | 6/9 | 5/9 | 297,373 (285,934 input, 16,846 cached, 11,439 output) | $0.0413 | 149.8 s | |
| deepseek-v4.1-flash | 1 | 23/24 | 4/9 | 3/9 | 99,059 (89,040 input, 15,750 cached, 10,019 output) | $0.0172 | 113.7 s | |
| gpt-6.1-sol | 4 | 21/24 | 6/9 | 6/9 | 245,944 (233,114 input, 0 cached, 12,830 output) | $0.6927 | 519.9 s | |
| qwen3.8-27b | 4 | 19/24 | 3/9 | 3/9 | 353,540 (340,176 input, 11,240 cached, 13,364 output) | $0.0620 | 232.4 s | |
| llama-3.1-8b-instruct | 4 | 9/24 | 1/9 | 0/9 | 334,154 (304,185 input, 12,288 cached, 29,969 output) | $0.0179 | 1035.3 s | 1 |
| gemma-3-12b-it | 4 | 9/24 | 1/9 | 1/9 | 450,518 (429,646 input, 96 cached, 20,872 output) | $0.0424 | 1666.7 s | 2 |

Live Slack, 2 passes of 8 tickets: 8/8 verdicts each. Median first reply 0.5 s. Median verdict about 2.7 s. Median final reply 7.15 to 8.6 s. $0.0116 to $0.0163 per pass.

## Grok Bot comparison

December 9, 2026, on the same Saleor demo and the same support channel setup. The comparison setup is a general-purpose Grok Bot assistant with the GitHits CLI, triggered by a Slack listener.

| | Grok Bot | QA Verifier |
| --- | --- | --- |
| Tickets | 8 posted | 8 tickets on each of two Slack passes |
| Verdicts | 2 replied: one Reproduced, one Reproduced (partly). The other 6 got no reply within the 60 to 76 minute wait | 8/8 correct verdicts on each pass |
| First reply | 63.5 min (Reproduced); 19.7 min (Reproduced, partly) | median 0.5 s. On the same 2 tickets, 0.5 to 0.9 s |
| Verdict | 64.7 min; 21.5 min | about 2.7 s median. On the same 2 tickets, 2.3 to 3.6 s |
| Final cited reply | — | 7.15 to 8.6 s. On the same 2 tickets, 8.3 to 10.5 s |
| Cost | not measured | $0.0116 to $0.0163 per 8-ticket pass |
| Answer key | the 2 verdicts were not checked | 8/8 correct on each pass |

In the last batch of 5, posted together, the assistant never started a run. Those 5 reflect the trigger not firing rather than its reasoning.

A general assistant gets a proof of concept working quickly, but a scalable, consistent workflow needs a specialized agent that runs the same way every time.
