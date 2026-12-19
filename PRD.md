# Lead qualification and consultation booking

## Users and problem

Prospective customers contact a small technology-services business through Instagram and its website. They need a timely acknowledgment and, when ready, a clear way to book a consultation. The sales coordinator needs one record per person, a defensible reason to prioritize the lead, and a review queue for cases that require judgment. The business owner needs to know whether the workflow captures qualified interest without creating unnecessary outreach.

## First release

The workflow captures an enquiry, links it to a canonical CRM lead where identity evidence supports a match, and extracts the service need and buying signals. It asks at most two clarification questions in a single message and uses the answer or a fixed expiry to make a decision. It offers and confirms a simulated Google Meet slot for Hot leads, sends an approved follow-up to Warm leads, and parks Cold leads. A person who opts out receives no further automation, regardless of source.

The review owner receives uncertain, conflicting, or sensitive cases, including complaints, abuse, legal threats, and requests for a person. They can use the recorded qualification, reason, confidence, and recent activity to decide what to do next. Booking exceptions and exhausted automated actions also go to review. The demo does not send real messages or book a calendar.

## Measures

| Measure | Definition |
|---|---|
| Speed to lead | Median and 95th percentile time from valid intake to first eligible outbound message or handover, segmented by route. Also report time spent waiting for a lead's reply separately. |
| Hot-lead capture rate | True Hot leads correctly scored Hot divided by all independently labelled Hot leads. Track the share of true Hot leads that reached booking or review separately. |
| Booking conversion | Confirmed consultations divided by leads offered a slot. Keep eligibility and explicit confirmation visible in the denominator. |
| Handover acceptance | Review cases acknowledged by the assigned owner divided by all review cases. This is a pilot measure and requires real owner actions. |
| Contact and safety quality | Extra messages per replay, ambiguous identity conflicts, sends after opt-out, and misrouted sensitive cases. Target zero duplicate and post-opt-out sends. |

## Risks and mitigations

| Risk | First-release control |
|---|---|
| Wrong score or misleading extraction | Evidence-backed fields, explicit unknowns, weighted rules, conservative expiry, and review for uncertainty or contradiction. |
| Duplicate outreach or missed opt-out | Canonical identity links, unique event and action keys, and a final consent and rate check in the action transaction. |
| Incorrectly joining two people | Exact normalized identity keys, no name-based merge, and review if strong identifiers disagree. |
| Injection or fabricated commitments | Treat lead text as untrusted input. Render approved templates and confirm an offered simulated slot before committing a booking. |
| Provider or CRM failure | Bounded retries, controlled fallback and handover, and a persistent failure queue. |
| Someone submits another person's contact details | Local demonstration only. Production needs signed webhooks and verified contact ownership before linking. |
| Collecting or exposing unnecessary personal data | Synthetic inputs only, redacted audit snapshots, and local credentials and databases excluded from Git. |
