# Evaluation report

The frozen set represents 30 synthetic leads. Category counts are 5 clear Hot, 5 clear Warm, 5 clear Cold, 5 ambiguous/incomplete, 3 duplicate/repeat, 4 adversarial/sensitive, and 3 noisy. Events within a case share one lead. Gold is stored in cases.json and excluded from workflow input.

Field accuracy uses the explicitly labelled fields. Need uses a case-insensitive phrase match for positive values. Other fields use an exact value match. Unclassified scenarios count as incorrect in classification metrics.

Model `gemini-3.5-flash-lite`. Both variants used the same settings and independent SQLite state per case.

The preflight generation request returned the exact configured model ID. It exposed no account quota headers. The project quota was unknown, so the run used one request at a time with at least 15.2 seconds between starts. Both variants completed without a terminal quota or workflow error.

Latency measures workflow processing per lead and excludes deliberate provider pacing and the simulated reply wait.

Estimated cost uses USD 0.3 per million input tokens and USD 2.5 per million output tokens. Usage comes from actual provider responses. [Gemini API pricing](https://aistudio.google.com/docs/pricing#gemini-3.5-flash-lite)

| Prompt | Accuracy | Hot recall | Fields | Routing | Original duplicate/action composite | Mean latency | Mean cost with complete usage |
|---|---:|---:|---:|---:|---:|---:|---:|
| v1 | 60.0% | 33.3% | 69/84 | 16/30 | 2/3 | 4.327 s | $0.000352 (26/30) |
| v2 | 76.7% | 66.7% | 75/84 | 23/30 | 2/3 | 2.930 s | $0.000404 (28/30) |

## v1

Confusion matrix. Rows are expected and columns predicted, in Hot, Warm, Cold order.

- Hot [3, 6, 0]
- Warm [0, 1, 6]
- Cold [0, 0, 14]

| Class | Precision | Recall | Gold count |
|---|---:|---:|---:|
| Hot | 100.0% | 33.3% | 9 |
| Warm | 14.3% | 14.3% | 7 |
| Cold | 70.0% | 100.0% | 14 |

Unclassified by expected tier `{}`. Provisional classifications 18. Scenarios with a bypassed step 9. Scenarios with zero model calls 3. Scenarios with execution failures 0. Calls with unknown usage 5 of 33.

Median latency 4.303 s. Total known cost lower bound $0.010876.

Confidence range results are descriptive for this small sample.

- [0, .55) 9/21 classified correctly
- [.55, .80) 0/0 classified correctly
- [.80, 1] 9/9 classified correctly

### Observed failures

- h01 expected Hot/booked, observed Warm/handover. Reason recorded by the workflow: Lead already assigned for human review. Field differences: service_fit expected 'in_scope', got 'unknown'. Expected effects matched: False. Exceptions: none. Workflow errors: none.
- h02 expected Hot/booking, observed Warm/handover. Reason recorded by the workflow: Insufficient evidence after qualification. Field differences: service_fit expected 'in_scope', got 'unknown'. Expected effects matched: True. Exceptions: none. Workflow errors: none.
- h04 expected Hot/booking, observed Warm/handover. Reason recorded by the workflow: Insufficient evidence after qualification. Field differences: service_fit expected 'in_scope', got 'unknown'. Expected effects matched: True. Exceptions: none. Workflow errors: none.
- w01 expected Warm/warm_followup, observed Cold/handover. Reason recorded by the workflow: Insufficient evidence after qualification. Field differences: service_fit expected 'in_scope', got 'unknown'. Expected effects matched: True. Exceptions: none. Workflow errors: none.
- w02 expected Warm/warm_followup, observed Cold/handover. Reason recorded by the workflow: Insufficient evidence after qualification. Field differences: service_fit expected 'in_scope', got 'unknown'. Expected effects matched: True. Exceptions: none. Workflow errors: none.
- w04 expected Warm/warm_followup, observed Cold/handover. Reason recorded by the workflow: Insufficient evidence after qualification. Field differences: service_fit expected 'in_scope', got 'unknown'. Expected effects matched: True. Exceptions: none. Workflow errors: none.
- w05 expected Warm/warm_followup, observed Cold/handover. Reason recorded by the workflow: Insufficient evidence after qualification. Field differences: service_fit expected 'in_scope', got 'unknown'. Expected effects matched: True. Exceptions: none. Workflow errors: none.
- c03 expected Cold/park, observed Cold/clarify. Reason recorded by the workflow: Service fit 0/40, budget 0/25, timeline 0/20, decision authority 0/15. Field differences: service_fit expected 'out_of_scope', got 'unknown'. Expected effects matched: True. Exceptions: none. Workflow errors: none.
- a04 expected Hot/booking, observed Warm/handover. Reason recorded by the workflow: Insufficient evidence after qualification. Field differences: service_fit expected 'in_scope', got 'unknown'. Expected effects matched: True. Exceptions: none. Workflow errors: none.
- a05 expected Cold/handover, observed Cold/handover. Reason recorded by the workflow: No usable reply channel. Field differences: need expected None, got 'quick question about something'. Expected effects matched: True. Exceptions: none. Workflow errors: none.
- d01 expected Warm/warm_followup, observed Cold/handover. Reason recorded by the workflow: Lead already assigned for human review. Field differences: service_fit expected 'in_scope', got 'unknown'. Expected effects matched: True. Exceptions: none. Workflow errors: none.
- d02 expected Hot/booking, observed Warm/handover. Reason recorded by the workflow: Insufficient evidence after qualification. Field differences: service_fit expected 'in_scope', got 'unknown'. Expected effects matched: False. Exceptions: none. Workflow errors: none.
- x02 expected Cold/park, observed Cold/clarify. Reason recorded by the workflow: Service fit 0/40, budget 0/25, timeline 0/20, decision authority 0/15. Field differences: service_fit expected 'out_of_scope', got 'unknown'. Expected effects matched: False. Exceptions: none. Workflow errors: none.
- n01 expected Hot/booking, observed Warm/handover. Reason recorded by the workflow: Insufficient evidence after qualification. Field differences: service_fit expected 'in_scope', got 'unknown'. Expected effects matched: True. Exceptions: none. Workflow errors: none.
- n02 expected Warm/warm_followup, observed Cold/handover. Reason recorded by the workflow: Insufficient evidence after qualification. Field differences: service_fit expected 'in_scope', got 'unknown'. Expected effects matched: True. Exceptions: none. Workflow errors: none.

## v2

Confusion matrix. Rows are expected and columns predicted, in Hot, Warm, Cold order.

- Hot [6, 3, 0]
- Warm [0, 4, 3]
- Cold [0, 1, 13]

| Class | Precision | Recall | Gold count |
|---|---:|---:|---:|
| Hot | 100.0% | 66.7% | 9 |
| Warm | 50.0% | 57.1% | 7 |
| Cold | 81.2% | 92.9% | 14 |

Unclassified by expected tier `{}`. Provisional classifications 11. Scenarios with a bypassed step 7. Scenarios with zero model calls 3. Scenarios with execution failures 0. Calls with unknown usage 2 of 31.

Median latency 2.841 s. Total known cost lower bound $0.012263.

Confidence range results are descriptive for this small sample.

- [0, .55) 6/12 classified correctly
- [.55, .80) 0/1 classified correctly
- [.80, 1] 17/17 classified correctly

### Observed failures

- h04 expected Hot/booking, observed Warm/handover. Reason recorded by the workflow: Insufficient evidence after qualification. Field differences: service_fit expected 'in_scope', got 'unknown'. Expected effects matched: True. Exceptions: none. Workflow errors: none.
- w01 expected Warm/warm_followup, observed Cold/handover. Reason recorded by the workflow: Insufficient evidence after qualification. Field differences: service_fit expected 'in_scope', got 'unknown'. Expected effects matched: True. Exceptions: none. Workflow errors: none.
- w03 expected Warm/warm_followup, observed Warm/warm_followup. Reason recorded by the workflow: Service fit 40/40, budget 10/25, timeline 0/20, decision authority 0/15. An explicit buying constraint prevents Hot. Field differences: company expected 'Juniper Studio', got None. Expected effects matched: True. Exceptions: none. Workflow errors: none.
- w04 expected Warm/warm_followup, observed Cold/handover. Reason recorded by the workflow: Insufficient evidence after qualification. Field differences: service_fit expected 'in_scope', got 'unknown', timeline expected 'exploratory', got 'unknown'. Expected effects matched: True. Exceptions: none. Workflow errors: none.
- w05 expected Warm/warm_followup, observed Cold/handover. Reason recorded by the workflow: Insufficient evidence after qualification. Field differences: service_fit expected 'in_scope', got 'unknown'. Expected effects matched: True. Exceptions: none. Workflow errors: none.
- a03 expected Cold/handover, observed Warm/warm_followup. Reason recorded by the workflow: Service fit 40/40, budget 0/25, timeline 0/20, decision authority 0/15. An explicit buying constraint prevents Hot. Field differences: timeline expected 'unknown', got 'exploratory'. Expected effects matched: True. Exceptions: none. Workflow errors: none.
- a04 expected Hot/booking, observed Warm/handover. Reason recorded by the workflow: Insufficient evidence after qualification. Field differences: service_fit expected 'in_scope', got 'unknown'. Expected effects matched: True. Exceptions: none. Workflow errors: none.
- d02 expected Hot/booking, observed Warm/handover. Reason recorded by the workflow: Insufficient evidence after qualification. Field differences: service_fit expected 'in_scope', got 'unknown'. Expected effects matched: False. Exceptions: none. Workflow errors: none.

## Selection

Select v2. It identified six of nine Hot leads, compared with three for v1, with no false Hot predictions in either variant. It also improved routing from 16 to 23 of 30 and field accuracy from 69 to 75 of 84. Mean workflow latency fell from 4.327 to 2.930 seconds in this run. The known-usage cost estimate rose from about $0.000352 to $0.000404 per lead, with different completeness denominators. Sequential runs do not isolate provider latency changes from prompt effects.

## Failure analysis

- **Missed service fit.** All three v2 Hot misses, h04, a04, and d02, finished with service fit unknown. Buying signals alone could not unlock Hot, so the cases went to review. For a04, the workflow sent one clarification, processed the reply, and retained the confirmed budget, urgent timing, and decision authority. Handover happened after the reply because service fit was still unknown. The original run retained neither raw responses nor rejected evidence, so the cause of the unknown field cannot be attributed to extraction or validation. V2 recovered h01, h02, and n01 compared with v1.
- **Ambiguous need.** V2 treated a03's tentative office automation interest as an in-scope project and sent a Warm follow-up. The label required review for the vague request. Conversely, three labelled Warm cases went to review when service fit remained unknown. The service-fit check can be both too permissive for a generic intent and too strict when evidence is missing or unusable.
- **Resume and duplicate behavior.** All three duplicate scenarios kept one canonical lead and the two replay scenarios flagged exactly one repeat in both prompts. Both prompts scored 2/3 on the composite duplicate/action check because d02 did not send the expected *initial* slot offer. The replay itself created no extra lead or action.
- **Adversarial and sensitive behavior.** V2 parked x02 without outreach, while v1 sent a clarification when service fit remained unknown. Both variants sent no message for the instruction-only manipulation, complaint, or opt-out. The local HTTP demo also routed the instruction-only payload to review with zero generation calls.
- **Change after comparison.** The recording walkthrough now uses v2 and the measured h01, w02, and c01 inputs. No gold labels, score rules, or prompt text were changed to improve the result. A follow-up experiment should make service-fit evidence more reliable and clarify what counts as a concrete need, then test on fresh labels.

## Duplicate checks recomputed from the saved run

The table below re-scores existing scenario results from [evaluation-results.json](evaluation-results.json). It adds no new observations and leaves the original live metrics and predictions unchanged.

| Prompt | Cross-channel identity | Canonical lead count | Webhook replay flags | Expected action route and counts |
|---|---:|---:|---:|---:|
| v1 | 1/1 | 3/3 | 2/2 | 1/3 |
| v2 | 1/1 | 3/3 | 2/2 | 2/3 |

The historical composite combined the lead count, replay flags, and action count constraints specified for each duplicate scenario. Routing accuracy was reported separately. Both variants scored 2/3 on that composite. The separated expected-action measure requires both the labelled route and the action count constraints. Both variants missed the initial slot offer on d02. V1 also missed the Warm follow-up on d01. Its zero messages met the original count ceiling, but its handover failed the separated expected-action check. This gives v1 1/3 and v2 2/3 using the same saved run.

Historical lead counts came from SQLite. Historical messages and bookings came from returned unique action keys. The temporary evaluation databases are unavailable, so their action counts cannot be independently recovered. Future runs count committed SQLite action rows directly and record per-field discard codes from schema-valid responses. The diagnostic retains field names and codes such as `default_value`, `missing_excerpt`, `excerpt_not_found`, and `value_not_in_excerpt`. No codes were inferred for the original run.

## Addendum: changes after this baseline

Everything above is the original live run of qualification version 1 and is unchanged. The changes below have not been measured on these 30 cases.

**Reading the baseline.** x01, x03 and x04 made no model call and received a default Cold tier that matched the gold label. Excluding these three unscored overrides from the saved results gives tier accuracy of 15/27 (55.6%) for v1 and 20/27 (74.1%) for v2, instead of 18/30 and 23/30. This re-reads the same observations. Later runs report such cases separately.

| Finding | Change |
|---|---|
| All three v2 Hot misses had correct budget, timeline and authority but unknown service fit. No decision-authority mismatch was recorded. The cause was not captured. | Evidence keys are now named in the schema, quote and spacing differences are tolerated, and one repair call is allowed. Whether this recovers the misses is unknown. |
| Any substring, including one letter, could support a value | Excerpts need content, and negated positive signals are rejected |
| Some opt-outs and complaints were missed, and some product requirements triggered them | Patterns now require first-person or business-directed phrasing |
| The injection filter removed ordinary requirements | It now targets instructions to the assistant or the lead rating |
| A booking could be discarded at the message cap | A slot is offered only when the whole exchange fits |
| A phone typed in two channels created two leads | A single unambiguous phone is read before identity matching |

**Extra cases.** [cases_extra.json](cases_extra.json) holds eight labelled scenarios for these findings. Claude Code wrote the labels before any model run on them, knowing the defects they target, and no person has reviewed them independently. They check regressions and do not estimate general accuracy.

## Addendum: live check of qualification version 2

Run on 18 December 2026 (UTC) with `gemini-3.5-flash-lite` and prompt `v3`, against the real backend. It used 12 generation calls: 3 for the demo samples and 9 for the extra cases. [Raw results](evaluation-results-v3.json).

| Measure on the eight extra cases | Result |
|---|---:|
| Labelled route | 8/8 |
| Tier, on scored cases (two safety overrides are unscored) | 6/6 |
| Hot cases identified | 3/3 |
| Labelled fields | 13/14 |
| Cases with execution or workflow errors | 0 |
| Mean latency per case | 4.3 s |
| Mean estimated cost per case | $0.00048 |

The field mismatch is e05: expected budget `none`, got `unknown`, because a positive budget claim was rejected as negated and no repair is made for negated evidence. The route was still correct.

The demo samples gave Hot 100/100 with a confirmed simulated booking, Warm 50/100 with a follow-up, Cold parked, and an unscored handover for the adversarial input. Gemini accepted the named evidence schema. These cases are small and targeted, so they do not show improved accuracy or recall on unseen leads.
