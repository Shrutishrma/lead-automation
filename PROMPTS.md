# Qualification prompt pack

The versioned system prompts are the `PROMPTS` entries in [qualify.py](qualify.py).
Both use `gemini-3.5-flash-lite` with temperature 0, minimal thinking, the same
output limit, and the same schema. `v1` states the task, evidence requirements,
and in-scope services. `v2` adds explicit distinctions for partial buying signals
and rules for quoted text and sensitive cases. The evaluation isolates prompt
wording from settings, test cases, score weights, and routing.

`v3` is the current default. It is `v2` plus three rules: product features about
complaints or support are not sensitive cases; an optional `question_asked` gives
context for a short reply; and each excerpt must be one continuous copy of the
message. `v3` has only been checked on the demo samples and regression cases.

## Qualification versions

| Version | Change | Measured live |
|---|---|---|
| 1 | Evidence was a free-form string map | Yes, the [baseline](EVALUATION.md) with v1 and v2 |
| 2 | Named and described evidence keys, stricter and more tolerant validation, one repair call | Demos and 8 regression cases only |

The audit log records the model, prompt version and qualification version. Version
2 changes how `v1` and `v2` behave too, so the baseline numbers describe version 1.

The user message is JSON with `message`, plus `question_asked` when the lead is
answering a clarification. Source IDs and
separate contact metadata stay in the local workflow. Inputs to this exercise
are synthetic. The workflow filters recognizable injection attempts before
the request and sends no tools, CRM state, or prior model outputs to Gemini.

The source of truth for the shared qualification schema v1 is `Qualification` in
[qualify.py](qualify.py). Gemini receives its JSON Schema using the supported
schema subset, with a description and a named evidence key for every field
(`response_schema`). Python validates replies with the full Pydantic schema, then
keeps a fact only if its excerpt appears in the message on word boundaries, carries
content, contains any copied value, and is not negated. Case, spacing and quote
style are ignored.

| Fields | Values |
|---|---|
| `need`, `company`, `location`, `email`, `phone` | Bounded strings or null |
| `service_fit` | in_scope, out_of_scope, unknown |
| `budget` | confirmed, discussed, none, unknown |
| `timeline` | urgent, defined, exploratory, unknown |
| `authority` | decision_maker, involved, none, unknown |
| `sensitive`, `opt_out` | Booleans |
| `evidence` | Object mapping populated fields to verbatim message excerpts |

An unsupported field becomes unknown or null. On a malformed response, the
repair instruction supplies sanitized validation error types and requests
schema-compliant JSON. If a valid reply loses a fact for lack of usable
evidence, one repair call names those fields. Retries use the same prompt version
and original safe message, with at most three calls in total. The model cannot set the score, mutate a lead, select a slot, or
write outbound copy. The audit stores redacted, validated extraction and the
model and prompt version used for the decision.
