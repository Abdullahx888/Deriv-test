# Support Triage Pipeline

An AI-powered support ticket triage pipeline using `gpt-4o-mini`.

Processes tickets through deterministic normalization → LLM batch inference → human review → validated final queue.

---

## Setup

```bash
# 1. Activate the virtual environment
source ../venv/bin/activate    # macOS/Linux
# or: ..\venv\Scripts\activate  (Windows)

# 2. Set your OpenAI API key in .env
echo "OPENAI_API_KEY=sk-..." > .env
```

---

## Environment Variables

| Variable | Required | Description |
|----------|----------|-------------|
| `OPENAI_API_KEY` | ✅ | OpenAI API key (in `.env`) |

---

## Run the Pipeline

```bash
python run_pipeline.py
```

You will be prompted during the **Human Review** stage to enter overrides:

```
Enter any overrides as: ticket_id,category,priority
Press Enter on an empty line when done.

> T003,technical,urgent
> T005,account,urgent
>
```

---

## Run Validation

```bash
python validate.py
```

Exits with code `0` on success, `1` on failure.

---

## Pipeline Stages

| Stage | Description |
|-------|-------------|
| `INIT` | Pipeline starts, paths initialized |
| `INPUTS_LOADED` | `tickets.json` + `triage_config.json` loaded |
| `TICKETS_NORMALIZED` | Deterministic normalization → `normalized_tickets.json` |
| `TRIAGE_PREDICTED` | Single batch LLM call → `triage_predictions.json` |
| `HUMAN_REVIEW_COMPLETE` | Reviewer overrides collected → `review_overrides.json` |
| `FINAL_QUEUE_GENERATED` | Final queue + escalations + summary generated |
| `VALIDATION_COMPLETE` | Inline validation checks run |
| `RESULTS_FINALISED` | All artifacts confirmed |

---

## Architecture

```
project/
├── app/
│   ├── main.py           FastAPI app stub
│   ├── pipeline.py       Stage orchestrator
│   ├── llm.py            Single-batch OpenAI call, fallback, logging
│   ├── normalization.py  Deterministic ticket normalization
│   ├── validation.py     Inline validation helpers + fallback logic
│   ├── review.py         Human review terminal prompt + override validation
│   ├── utils.py          Logger, JSON I/O, stage printer
│   └── models.py         Pydantic models for all pipeline stages
├── outputs/
│   ├── normalized_tickets.json   Pre-LLM normalized input
│   ├── triage_predictions.json   LLM predictions (validated)
│   ├── review_overrides.json     Human overrides
│   ├── final_queue.json          Final triage results
│   ├── queue_summary.md          Markdown summary report
│   └── escalations.json          Escalated tickets
├── logs/
│   └── llm_calls.jsonl           LLM call audit log
├── tickets.json          Input: raw support tickets
├── triage_config.json    Config: categories, priorities, routing rules
├── run_pipeline.py       Pipeline entry point
├── validate.py           Standalone validation script
└── .env                  API keys (not committed)
```

---

## Triage Configuration (`triage_config.json`)

| Setting | Default |
|---------|---------|
| `allowed_categories` | billing, technical, account, general, other |
| `allowed_priorities` | urgent, high, normal, low |
| `reply_word_limit` | 80 |
| `escalation_confidence_threshold` | 0.60 |

**Routing rules:**
- `billing` → `billing_queue`
- `technical` → `tech_support_queue`
- `account` → `account_management_queue`
- `general` → `general_support_queue`
- `other` → `manual_review_queue`

---

## Escalation Logic

A ticket is escalated if:
- `category == "other"`, OR
- `confidence < 0.60`

Escalations are saved to `outputs/escalations.json`.

---

## Fallback Behavior

If the LLM returns malformed output:
- `category` → `"other"`
- `priority` → `"normal"`
- `route_to` → `"manual_review_queue"`

Route-to is **always** computed by Python from routing rules, never trusted from LLM output.
