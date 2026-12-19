# Lead scoring rubric

| Evidence | Points |
|---|---:|
| Concrete in-scope need for web, app, CRM, or business automation | 40 |
| Confirmed budget or budget still under discussion | 25 or 10 |
| Urgent timeline, roughly within two weeks, or a later defined timeframe | 20 or 10 |
| Declared decision authority or stakeholder involvement | 15 or 5 |

Unknown, unsupported, exploratory timing, and explicit absence each add zero for
their respective signal. Explicit out-of-scope inquiries are Cold. Start from
the evidence and retain the score components with the decision.

- **Hot** requires at least 75 points, a supported in-scope need, and at least
  two positive buying signals among budget, timeline, and authority. Explicit
  absence of budget, explicit absence of decision influence, or exploratory
  timing blocks Hot. Missing one signal can still qualify when the others are
  strong. For example, urgent need plus a final approver can reach 75 without a
  known budget.
- **Warm** means at least 40 points and the Hot conditions are unmet. A real
  service need can justify a personalized follow-up after clarification.
- **Cold** means below 40 points or explicit out-of-scope evidence. Clear
  out-of-scope inquiries park immediately.

Service fit carries the most weight because a rapid consult is useful when the
business can address a concrete problem. Timing and budget reflect readiness,
and authority reflects the path to a purchase. Missing information does not
earn points. A lead can clarify budget or timing without repeating known project
details. After 24 hours of silence, the workflow acts conservatively on the
existing evidence.

Points count only with usable evidence: the quoted words must appear in the
message, carry content and not be negated. A later timeline replaces an earlier
one, and budget or authority can strengthen. Other contradictions go to review.
Opt-outs, sensitive cases and instruction-only messages are **not scored**.

Confidence is an evidence heuristic on 0–1. It is 0.90 for explicit out-of-scope
evidence, 0.62 plus 0.10 per covered buying field for evidenced in-scope need,
and 0.30 without that foundation. Evidence of an explicit absence counts toward
confidence even when it earns zero points. Below 0.55 after clarification goes
to human review. Guardrail overrides and extraction failure can use a provisional
decision. The evaluation reports observed correctness by confidence range on
the small synthetic sample.
