# Prewise Lead Automation

An end-to-end lead qualification workflow built for the Prewise Digital AI Engineer assignment.

The application accepts simulated Instagram and website enquiries, extracts structured details with Gemini, stores one deduplicated CRM record per lead, assigns a Hot/Warm/Cold score, and decides the next action. Hot leads can complete a simulated consultation booking, Warm leads receive a follow-up, Cold leads are parked, and uncertain or sensitive cases are handed to a person.

Gemini is used only to interpret the lead's language. Scoring, status transitions, consent checks, message limits and CRM actions are controlled in Python so they remain predictable and testable.

## Links

- **Live Streamlit demo:** Add the verified Streamlit URL here after deployment
- **Demo video:** Add the public Loom, Drive or YouTube link here
- **Evaluation report:** [EVALUATION.md](EVALUATION.md)
- **Prompt pack:** [PROMPTS.md](PROMPTS.md)
- **Scoring rubric:** [SCORING.md](SCORING.md)
- **Mini PRD:** [PRD.md](PRD.md)
- **Reflection:** [REFLECTION.md](REFLECTION.md)

## What the workflow does

1. **Capture:** Accepts Instagram-style and website-style payloads and converts them to one event schema.
2. **Qualify:** Uses Gemini with a Pydantic-backed response schema to extract the need, service fit, budget, timeline, authority, company, location and contact details.
3. **Store:** Saves the lead, qualification, decision, activity and audit data in SQLite. Exact normalized email or phone values are used for cross-channel deduplication.
4. **Score:** Applies a deterministic 100-point rubric in Python and returns a tier, reason, confidence and signal breakdown.
5. **Act:** Offers a consultation slot, sends a follow-up, parks the lead or creates a human handover.

## Architecture

```mermaid
flowchart TD
    IG[Instagram-style payload] --> Intake[Validate and normalize]
    Web[Website-style payload] --> Intake
    Intake --> CRM[(SQLite CRM)]
    CRM --> Guard{Safety or opt-out?}
    Guard -->|Yes| Human[Human review or suppress outreach]
    Guard -->|No| Extract[Gemini structured extraction]
    Extract --> Score[Python scoring and confidence]
    Score -->|Missing details| Clarify[Ask up to two questions]
    Clarify --> Intake
    Score -->|Hot| Book[Offer and confirm a simulated slot]
    Score -->|Warm| Follow[Send approved follow-up]
    Score -->|Cold| Park[Park lead]
    Score -->|Low confidence| Human
    Extract -->|Repeated failure| Errors[(Error queue)]
    CRM -->|Write failure| Errors
    Book --> History[(Activity and audit history)]
    Follow --> History
    Park --> History
    Human --> History
```

The main modules are:

| File | Responsibility |
|---|---|
| `app.py` | FastAPI endpoints, payload validation and local demo API |
| `streamlit_app.py` | Public-facing chatbot demo |
| `qualify.py` | Normalized schema, prompt versions, Gemini request and response validation |
| `workflow.py` | Qualification, scoring, clarification, routing and booking flow |
| `crm.py` | SQLite records, identity matching, idempotency, activity and error storage |
| `evaluate.py` | Repeatable evaluation harness and structured result generation |
| `test_workflow.py` | Workflow, reliability, guardrail and Streamlit tests |

## Scoring and routing

| Signal | Maximum points |
|---|---:|
| Concrete in-scope service need | 40 |
| Budget | 25 |
| Timeline | 20 |
| Decision authority | 15 |

- **Hot:** At least 75 points, a supported in-scope need, at least two positive buying signals and no explicit blocker.
- **Warm:** At least 40 points but does not meet all Hot conditions.
- **Cold:** Below 40 points or clearly outside the offered services.
- **Not scored:** Opt-outs, sensitive cases and instruction-only or adversarial messages bypass scoring.

Missing information earns no points. Every scored field must be supported by words from the lead's message. The full rules and confidence calculation are in [SCORING.md](SCORING.md).

The current Streamlit Hot example scores **85/100**:

- Service fit: 40/40
- Confirmed budget: 25/25
- Urgent timeline: 20/20
- Decision authority: 0/15

After reaching Hot, the assistant offers a slot, asks for explicit confirmation, commits the simulated booking and then shows the receipt in the conversation history.

## Reliability and guardrails

- Replayed webhook IDs return the stored result instead of creating another lead or action.
- Exact normalized email or phone values link the same person across the two sources.
- Conflicting identities are handed to a person instead of being merged automatically.
- Model requests use bounded retries, schema validation and at most one evidence-repair call.
- Status transitions are enforced in code rather than left to the prompt.
- Each lead can receive at most four automated messages.
- Opted-out leads receive no further automated outreach.
- Complaints, legal threats, abuse and requests for a person are handed over immediately.
- Prompt-injection text cannot directly set the score or trigger an action.
- Fixed templates prevent the model from inventing prices, commitments or availability.
- CRM, model and delivery failures are recorded for retry or review.

## Local setup

Python 3.12 is recommended. The commands below use PowerShell on Windows.

```powershell
git clone https://github.com/Shrutishrma/lead-automation.git
cd lead-automation
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
Copy-Item .env.example .env
```

Add your Gemini key to `.env`:

```env
GEMINI_API_KEY=your_key_here
```

Never commit `.env` or a real API key.

### Run the Streamlit demo

```powershell
.\.venv\Scripts\python.exe -m streamlit run streamlit_app.py
```

### Run the FastAPI demo

```powershell
$env:LEAD_DEMO_MODE = "1"
.\.venv\Scripts\python.exe -m uvicorn app:app --host 127.0.0.1 --port 8000
```

Open <http://127.0.0.1:8000>. The API documentation is available at <http://127.0.0.1:8000/docs> when public-demo mode is disabled.

`LEAD_DB_PATH` changes the SQLite database location and defaults to `lead.db`. Qualification uses prompt `v3` by default. Set `LEAD_PROMPT_VERSION` to `v1`, `v2` or `v3` when comparing prompt behaviour.

## Manual deployment on Streamlit Community Cloud

The repository already contains `streamlit_app.py` and the required Streamlit dependency.

1. Push the final code to the `main` branch of your public GitHub repository.
2. Open [share.streamlit.io](https://share.streamlit.io/) and sign in with the GitHub account that owns the repository.
3. Select **Create app** and then **Yup, I have an app**.
4. Choose:
   - Repository: `Shrutishrma/lead-automation`
   - Branch: `main`
   - Main file path: `streamlit_app.py`
5. Open **Advanced settings** before deploying.
6. Select Python 3.12 if the option is available.
7. In **Secrets**, add:

   ```toml
   GEMINI_API_KEY = "your-real-gemini-key"
   ```

8. Click **Deploy** and wait for the build to finish.
9. Open the generated `streamlit.app` URL in an incognito/private window.
10. Test all four sample buttons and complete the Hot booking flow:
    - submit the Hot lead;
    - verify that the score is 85/100;
    - choose a slot;
    - confirm the booking;
    - check that the receipt appears in the chat;
    - refresh the page and confirm the conversation is restored while the instance remains active.
11. Copy the verified URL into the **Links** section at the top of this README and push that small README update.

If the deployment fails, open **Manage app → Logs**. The most common causes are a missing Gemini secret, a wrong entry-file path or a dependency installation error.

### Streamlit storage limitation

The demo uses SQLite on Streamlit's temporary filesystem. A conversation can survive a page refresh while the same app instance is active, but Streamlit may remove the database when the app restarts, sleeps or moves to another instance. This is acceptable for a synthetic demonstration; a production version should use a persistent database such as Postgres or Supabase.

## Running the tests

```powershell
.\.venv\Scripts\python.exe -m pytest -q
```

The latest local run passed **120 automated tests**, including booking confirmation, replay protection, history restoration and Streamlit startup.

## Evaluation

The committed evaluation uses 30 labelled synthetic scenarios covering clearly Hot, Warm and Cold leads, incomplete enquiries, duplicates, adversarial inputs and noisy real-world phrasing.

```powershell
.\.venv\Scripts\python.exe evaluate.py --input-rate 0.30 --output-rate 2.50 --pause 15.2
.\.venv\Scripts\python.exe evaluate.py --cases cases_extra.json --prompts v3 --input-rate 0.30 --output-rate 2.50 --pause 15.2
```

| Prompt | Tier accuracy | Hot recall | Field accuracy | Correct routing | Mean latency |
|---|---:|---:|---:|---:|---:|
| v1 | 60.0% | 33.3% | 69/84 | 16/30 | 4.327 s |
| v2 | 76.7% | 66.7% | 75/84 | 23/30 | 2.930 s |

Prompt v2 performed better on the frozen evaluation set, especially on Hot-lead recall. The current v3 prompt adds stricter evidence handling and better treatment of short replies and sensitive wording. It was checked on the demo cases and eight targeted regression cases, but the original 30 cases were not rerun. I therefore do not claim that v3 improves the overall accuracy or recall shown above.

An earlier v3 verification used a different, fully specified Hot example and produced 100/100. That historical result remains in [EVALUATION.md](EVALUATION.md). The current Streamlit example intentionally omits confirmed decision authority and therefore produces 85/100. These are different inputs, not conflicting calculations.

See [EVALUATION.md](EVALUATION.md) for the confusion matrices, per-class precision and recall, extraction results, latency, estimated cost and failure analysis. Raw results are stored in `evaluation-results.json` and `evaluation-results-v3.json`.

## Assumptions and limitations

- Instagram, outbound messages and Google Meet bookings are simulated. No real message or calendar event is created.
- The public Streamlit demo must use synthetic data only.
- Webhook authentication is optional for local development. A production deployment would require signed provider webhooks and verified contact ownership.
- Evidence validation confirms that quoted words are present and not negated; it cannot fully prove that the model interpreted them correctly.
- Opt-out, complaint and injection patterns are mainly English rules.
- Identity matching cannot connect a person who uses unrelated contact details across channels.
- Follow-ups use constrained templates and are intentionally only lightly personalized.
- The local handover is a recorded CRM assignment, not a full reviewer dashboard.

## AI assistance

I used AI coding assistants while implementing and reviewing the project, particularly for debugging, test coverage and documentation. I made the architecture and product decisions, reviewed the generated changes, and verified the final workflow and evaluation results. Gemini is part of the application itself and is used only for structured lead qualification.
