# Reflection

The workflow puts language interpretation in Gemini and keeps qualification rules, consent, status, and side effects in Python. This made the booking, replay, and opt-out behavior testable without a provider call. Exact identity keys work for the synthetic overlap cases and have a clear failure mode when a person changes contact details. Review is the fallback when two keys disagree or the available evidence is too weak for automated action.

The scoring rubric gives service fit the most weight. A lead can still qualify as Hot with an unknown budget, timing, or authority when the remaining evidence meets the threshold. This protects recall without awarding points for missing facts. Explicit buying blockers and contradictory evidence deserve a separate decision. The cost of conservatism is that vague but credible prospects may need another turn or human attention.

The live comparison favored v2. It identified 6 of 9 Hot leads, up from 3 of 9 with v1, and routed 23 of 30 correctly. V2 averaged 2.930 seconds of processing per lead with evaluation pacing excluded. Its estimated list-price cost averaged $0.000404 across 28 leads with complete usage. The missed Hot leads lacked validated service-fit evidence, so they went to review instead of booking. The same guard also sent some legitimate Warm leads to review. The 30 synthetic cases expose those trade-offs and offer limited evidence about production behavior or confidence calibration.

A later review found defects the 30 cases did not exercise: missed opt-outs,
product requirements treated as complaints or injections, a booking lost to the
message cap, and duplicate leads when a phone appeared only in the text. These are
fixed and tested. A 12-call live check passed on the demos and regression cases,
but the 30 cases have not been re-run, so the effect on Hot recall is unknown.

For a pilot, the next step would be to collect consented, independently labelled enquiries, assess missed Hot leads and unnecessary handovers, and check who acknowledges the review queue. Real delivery and calendar access would need authenticated, idempotent adapters and an explicit policy for consent, data retention, and access. Those integration decisions depend on the pilot's measured outcomes.
