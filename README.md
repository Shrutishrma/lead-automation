# Prewise lead automation

This local workflow qualifies synthetic Instagram and website enquiries, records them in SQLite, and routes them to simulated booking, follow-up, parking, or human review. Gemini extracts facts from lead language. Python controls the score and every CRM and outbound action.

## Setup

Use Python 3.12. Run from the repository root. The examples use PowerShell.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
if (!(Test-Path .env)) { Copy-Item .env.example .env }
```

Set `GEMINI_API_KEY` in the local `.env` or the process environment. The application uses Google Gemini `gemini-3.5-flash-lite` for both prompt variants. Google retired the preferred `gemini-2.5-flash` and routes that endpoint to the replacement. [Google model deprecations](https://aistudio.google.com/docs/deprecations#gemini-2.5-flash-models)

```powershell
.\.venv\Scripts\python.exe -m uvicorn app:app --host 127.0.0.1 --port 8000
```

The Swagger UI is at [127.0.0.1:8000/docs](http://127.0.0.1:8000/docs). `LEAD_DB_PATH` sets the CRM database path and defaults to `lead.db`. Qualification defaults to prompt `v3`. Set `LEAD_PROMPT_VERSION` to `v1` or `v2` to select an earlier prompt, or pass `--prompt-version` to `process-due`. Use a fresh database path before repeating the demo so event IDs and slots start clean.

## Workflow

```mermaid
flowchart TD
    IG[Simulated Instagram] --> Intake[Webhook validation and normalization]
    Web[Simulated website form] --> Intake
    Intake --> Contact[Read one unambiguous email or phone]
    Contact --> CRM[(SQLite CRM, identity match and event claim)]
    CRM --> Guard{Opt-out or sensitive case?}
    Guard -->|Opt-out| Stop[Suppress outreach]
    Guard -->|Sensitive or identity conflict| Human[Human review owner]
    Guard -->|Normal enquiry| Extract[Gemini extraction and schema validation]
    Extract --> Score[Weighted Python scoring and confidence]
    Score -->|Missing critical details| Ask[Send clarification]
    Ask -->|Reply| Intake
    Ask -->|Deadline| Score
    Score -->|Hot| Book[Offer slot, receive choice, confirm Google Meet simulation]
    Score -->|Warm| Follow[Send approved personalized follow-up]
    Score -->|Cold| Park[Park lead]
    Score -->|Low confidence| Human
    Book -->|No message capacity, unclear or changed reply| Human
    Extract -->|Repeated failure| Error[(Persistent error queue)]
    CRM -->|Repeated write failure| Error
    Book -->|Repeated action failure| Error
    Follow -->|Repeated action failure| Error
    Error --> Recovery[Manual review; replay after a storage failure]
    Book --> History[(CRM activity and redacted audit)]
    Follow --> History
    Park --> History
    Human --> History
    Stop --> History
```

`app.py` accepts both sources. `qualify.py` holds the normalized and extraction schemas, prompts, and Gemini request. `workflow.py` handles qualification, scoring, clarification, and routing. `crm.py` persists leads, identity keys, event claims, actions, activity, and errors with short SQLite transactions. A local maintenance command handles elapsed clarification deadlines.

## Design choices

| Choice | Reason |
|---|---|
| Gemini extracts facts, Python decides | Language varies, but scoring, consent and side effects must be repeatable and testable without a provider. |
| FastAPI and Pydantic | Two typed webhooks and one validated schema shared by the model output and the workflow. |
| SQLite | One process, transactions for event claims and unique keys for idempotency, with nothing to host. |
| Simulated Instagram, messages and Google Meet | Real Meta access needs business approval, and real delivery would need consent, credentials and webhook verification. Simulation keeps synthetic data local. Every outbound action is recorded as it would be sent. |
| Fixed message templates | A follow-up cannot invent prices, availability or commitments. The trade-off is limited personalisation. |
| No agent framework | The flow is a short, explicit sequence. A framework would add indirection without adding behaviour. |

## Commands and assumptions

```powershell
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe app.py process-due
.\.venv\Scripts\python.exe evaluate.py --input-rate 0.30 --output-rate 2.50 --pause 15.2
.\.venv\Scripts\python.exe evaluate.py --cases cases_extra.json --prompts v3 --input-rate 0.30 --output-rate 2.50 --pause 15.2
```

Run `process-due` with the same database path as the server. It handles expired clarification deadlines. Each evaluation run uses Gemini quota and writes to a new directory under `evaluation-runs/`, so the committed [baseline report](EVALUATION.md) and [results](evaluation-results.json) are never overwritten. The rates estimate cost from measured token usage at published list prices. [Google model pricing](https://aistudio.google.com/docs/pricing#gemini-3.5-flash-lite)

- **Service fit.** The business offers websites, CRM integration, and lead or business workflow automation. The [scoring rubric](SCORING.md) defines how service fit, budget, timing and decision authority shape priority.
- **Identity.** An exact normalized email or phone links channels. The workflow uses payload contacts, or a single unambiguous email or phone in the message. A phone needs a `+` prefix or a contact word such as "call" or "number". Numbers written with and without a country code do not match. Conflicting identifiers go to review.
- **Outreach.** One message can hold up to two clarification questions, with a 24-hour wait for the answer. Each lead receives at most four automated messages in total. A slot is offered only if the offer, confirmation prompt and receipt all fit; otherwise the lead goes to a person.
- **Booking.** Slot IDs, UTC times and confirmations come from a local simulator with two slots on the following day. Selection and confirmation are separate events. Unclear, changed or cross-channel replies go to a person.
- **Handover.** The CRM assigns a review owner and records the reason. That row is the local review item; there is no reviewer interface. A lead handed over because the model was unavailable stays with the reviewer, and replaying the event returns the stored result.
- **Retries.** A request makes at most three model calls, including at most one call to repair missing evidence.

## Privacy and production requirements

Lead details (extracted fields, evidence) and the demo page are served only when `LEAD_DEMO_MODE=1` and the request comes from this machine. Do not set it behind a reverse proxy, where every request appears local.

The webhooks have **no authentication or identity verification** and are for local demonstration. Anyone who can reach them can submit another person's email or phone and attach messages to that lead. Production would need signed provider webhooks, verified contact ownership before linking identities, authenticated access to lead data, rate limiting, and a data retention policy. Use synthetic data only.

## Demo

### Streamlit

The Streamlit chat uses the same Gemini qualification, Python scoring, and SQLite CRM as the FastAPI demo. With Python 3.12 and `requirements.txt` installed, start it locally with:

```powershell
.\.venv\Scripts\python.exe -m streamlit run streamlit_app.py
```

Set `GEMINI_API_KEY` in the environment or in the app's Streamlit Secrets. Example with a placeholder:

```toml
GEMINI_API_KEY = "your-server-side-key"
```

On Community Cloud, use `streamlit_app.py` as the entry point and Python 3.12. The public URL will be listed here after deployment is verified. A conversation can reload from SQLite on the same app instance while its temporary session is available. Host restarts and expiry can clear this data. Share the base app URL and use synthetic inputs.

The Hot sample scores 85 when the evidence supports service fit (40), approved budget (25), and urgency (20), with no confirmed decision authority (0). Choose a slot, then confirm in a separate turn. The chat shows the receipt only after the booking is committed.

Local verification: 120 automated tests passed, including Streamlit startup, booking, and history restoration. Run the suite with `python -m pytest -q`.

For a local demo, set `LEAD_DEMO_MODE=1`, start the server and open [127.0.0.1:8000](http://127.0.0.1:8000/).

```powershell
$env:LEAD_DEMO_MODE = '1'
.\.venv\Scripts\python.exe -m uvicorn app:app --host 127.0.0.1 --port 8000
```

The page keeps each browser tab in its own temporary database. Refresh the same tab to restore its active conversation and confirmed booking. The chat displays dates and times in IST. Load a sample and submit it:

| Sample | Result in the live run of prompt `v3` |
|---|---|
| Hot | Hot, 100/100, slot offer. Choose a slot in the chat, then confirm in a separate turn to book. |
| Warm | Warm, 50/100, follow-up |
| Cold | Cold, parked, no message |
| Adversarial | Not scored, handed to a person, no model call |

The webhooks can also be called directly. Without `LEAD_WEBHOOK_SECRET` they are open for local use.

```powershell
Invoke-RestMethod -Method Post -Uri http://127.0.0.1:8000/webhooks/website -ContentType 'application/json' `
    -Body '{"submission_id":"demo-1","visitor_id":"demo","enquiry":"We need a website next week."}'
```

## Verification

- **Automated tests:** 120 tests, including scripted model responses and Streamlit booking. Run `python -m pytest -q`.
- **Live check, prompt `v3`:** 12 Gemini calls. The four demo samples behaved as above, and all 8 [extra regression cases](cases_extra.json) reached the labelled route. 13 of 14 labelled fields matched. [Full results](evaluation-results-v3.json).
- **Baseline, 30 synthetic leads, qualification version 1:** v2 classified 23/30 and identified 6/9 Hot leads. [Report](EVALUATION.md).

The 30 cases have **not** been re-run on the current version, so no overall accuracy or recall is claimed for it.

## Limitations

- Evidence checks confirm that the quoted words exist, carry content and are not negated. They cannot prove that the words mean what the model claims.
- Opt-out, complaint and injection patterns are English phrase rules. The model's safety flags are the second line for other wording and languages, and are unavailable if the model call fails.
- Exact identity matching cannot join people who use unrelated contact details, and contact ownership is not verified.
- Follow-ups use fixed templates with little personalisation.

## Deliverables and AI assistance

See the [versioned prompts](PROMPTS.md), [scoring rubric](SCORING.md), [evaluation report](EVALUATION.md), [mini PRD](PRD.md) and [reflection](REFLECTION.md).

I used AI coding assistants for implementation, debugging, testing, documentation, and an independent code review. I guided the architecture, implementation constraints, and evaluation approach, then reviewed the proposed fixes, additional labelled cases, regression tests, and demo changes.

Gemini is used separately as the lead qualification model. The baseline evaluation metrics come from live API runs on synthetic data.
