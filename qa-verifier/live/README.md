# Live loop

The agent in this directory watches a Slack support channel, reproduces a ticket against Saleor with a control check, finds the root cause by calling the GitHits Private CLI, then opens or links a GitHub issue and replies in the thread.

The public overview, diagrams, reply format, and measured results are in the [parent README](../README.md).

## Layout

| File | What it does |
| --- | --- |
| `run.py` | Entrypoint: `ticket <id>` or `slack` |
| `verifier.py` | `plan`, `judge`, `trace`, `pick_root`, `source_check`, `verify`, `validate_writeup` |
| `saleor.py` | Store checks: checkout, promo code, shipping address, stock |
| `saleor_api.py` | Saleor GraphQL calls used by `saleor.py` |
| `githits.py` | Calls the GitHits Private CLI, limited to the two demo repos |
| `issues.py` | Open an issue only for a reproduced, backed root cause, or link the open one |
| `slack.py` | Web API and Socket Mode. Ids and credentials come from the environment |
| `report.py` | Renders the thread reply in code |
| `evals.py` | Scores a caller-supplied answer key. The agent never reads it |
| `canary.py` | Shadow a candidate model next to the current one |

## Environment

Copy `../.env.example`. Nothing in this tree is a credential.

```bash
python3 qa-verifier/live/run.py slack
QA_TICKET_DIR=/path/to/tickets python3 qa-verifier/live/run.py ticket s1
QA_MODEL=qwen/qwen3.8-27b python3 qa-verifier/live/run.py ticket s2
QA_SEARCH_ROUNDS=1 python3 qa-verifier/live/run.py ticket s3
```

`QA_GROUND_TRUTH` and `QA_TICKET_DIR` are not included here. `evals.py` and `canary.py` need a live model, a Saleor store, and the GitHits Private CLI. The offline tests in `test_live.py` do not.
