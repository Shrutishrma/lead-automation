"""Run the labelled scenarios through the live workflow for both prompt variants."""

import argparse
import json
import os
import sqlite3
from collections import Counter
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path
from statistics import mean, median
from tempfile import TemporaryDirectory
from time import perf_counter

from sklearn.metrics import accuracy_score, confusion_matrix, precision_recall_fscore_support

from qualify import PROMPTS, NormalizedEvent
from workflow import process_due, process_event


ROOT = Path(__file__).resolve().parent
TIERS = ["Hot", "Warm", "Cold"]
START = datetime(2026, 12, 21, 9, tzinfo=timezone.utc)
RATE_SOURCE = "https://aistudio.google.com/docs/pricing#gemini-3.5-flash-lite"


def run_case(case, version, db_path, input_rate, output_rate):
    step_results = []
    exceptions = []
    now = START
    started = perf_counter()
    for event in case["events"]:
        try:
            if "due" in event:
                step_results.extend(
                    process_due(db_path=db_path, prompt_version=version, now=now + timedelta(hours=event["due"]))
                )
            else:
                step_results.append(process_event(
                    NormalizedEvent.model_validate(event), db_path=db_path, prompt_version=version, now=now
                ))
        except Exception as error:
            # Exception messages from frameworks or providers can contain user input.
            exceptions.append(type(error).__name__)
        now += timedelta(minutes=1)
    elapsed = perf_counter() - started
    unique_steps = [step for step in step_results if not step.get("duplicate")]
    final = unique_steps[-1] if unique_steps else {}
    decision = final.get("decision") or {}
    field_values = final.get("qualification") or {}
    usages = [step.get("usage") or {} for step in unique_steps]
    with closing(sqlite3.connect(db_path)) as connection:
        has_leads = connection.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='leads'"
        ).fetchone()
        leads = connection.execute("SELECT COUNT(*) FROM leads").fetchone()[0] if has_leads else 0
        errors = connection.execute("SELECT stage, code FROM errors").fetchall() if has_leads else []
        actions = dict(connection.execute("SELECT kind, COUNT(*) FROM actions GROUP BY kind")) if has_leads else {}
    counts = {
        "messages": actions.get("message", 0),
        "bookings": actions.get("booking", 0),
        "duplicates": sum(bool(step.get("duplicate")) for step in step_results),
        "leads": leads,
    }
    usage = {
        field: sum(item.get(field) or 0 for item in usages)
        for field in ("input_tokens", "output_tokens", "calls", "unknown_calls")
    }
    usage["bypassed_steps"] = sum(bool(item.get("bypassed")) for item in usages)
    known_cost = (usage["input_tokens"] * input_rate + usage["output_tokens"] * output_rate) / 1_000_000
    gold = case["gold"]
    return {
        "id": case["id"],
        "category": case["category"],
        "prediction": decision,
        "predicted_fields": {key: field_values.get(key) for key in gold["fields"]},
        "counts": counts,
        "latency_seconds": max(0, elapsed - sum(item.get("pacing_seconds", 0) for item in usages)),
        "paced_wall_seconds": elapsed,
        "usage": usage,
        "qualification_discards": [
            {"step": index, "fields": step["usage"]["discarded_fields"]}
            for index, step in enumerate(step_results, start=1)
            if not step.get("duplicate") and "discarded_fields" in (step.get("usage") or {})
        ],
        "known_cost_usd": known_cost,
        "complete_cost_usd": known_cost if not usage["unknown_calls"] and not exceptions else None,
        "exceptions": exceptions,
        "workflow_errors": [{"stage": stage, "code": code} for stage, code in errors],
    }


def summarize(cases, results):
    # Guardrail overrides are never scored, so they are counted apart from tier accuracy.
    overrides = [
        result["prediction"].get("scored") is False and result["prediction"].get("override") == "guardrail"
        for result in results
    ]
    scored = [
        (case["gold"]["tier"], result["prediction"].get("tier") or "Unclassified")
        for case, result, override in zip(cases, results, overrides, strict=True)
        if case["gold"]["tier"] and not override
    ]
    labels, predictions = [gold for gold, _ in scored], [predicted for _, predicted in scored]
    accuracy, matrix = 0.0, [[0] * len(TIERS) for _ in TIERS]
    precision = recall = support = [0] * len(TIERS)
    if scored:
        accuracy = accuracy_score(labels, predictions)
        matrix = confusion_matrix(labels, predictions, labels=TIERS).tolist()
        precision, recall, _, support = precision_recall_fscore_support(
            labels, predictions, labels=TIERS, average=None, zero_division=0
        )
    checks = Counter()
    failures = []
    ranges = {"[0, .55)": [0, 0], "[.55, .80)": [0, 0], "[.80, 1]": [0, 0]}
    for case, result in zip(cases, results, strict=True):
        gold = case["gold"]
        decision = result["prediction"]
        missed = []
        for field, expected in gold["fields"].items():
            checks["fields_total"] += 1
            # A missing extraction cannot get credit for predicting an explicit null.
            actual = result["predicted_fields"].get(field)
            if field == "need" and isinstance(expected, str):
                matches = isinstance(actual, str) and expected.casefold() in actual.casefold()
            else:
                matches = bool(result["prediction"]) and actual == expected
            checks["fields_correct"] += matches
            if not matches:
                missed.append(f"{field} expected {expected!r}, got {actual!r}")
        route_correct = decision.get("route") == gold["route"]
        checks["routes_correct"] += route_correct
        tier_scored = bool(gold["tier"]) and not (decision.get("scored") is False and decision.get("override") == "guardrail")
        tier_correct = not tier_scored or decision.get("tier") == gold["tier"]
        confidence = decision.get("confidence")
        if tier_scored and confidence is not None:
            band = next(label for label, upper in zip(ranges, (.55, .80, 1.01), strict=True) if confidence < upper)
            ranges[band][0] += 1
            ranges[band][1] += tier_correct
        action_checks = [
            result["counts"][field] == gold[field]
            for field in ("messages", "bookings") if field in gold
        ]
        if "max_messages" in gold:
            action_checks.append(result["counts"]["messages"] <= gold["max_messages"])
        effects = action_checks + [
            result["counts"][field] == gold[field] for field in ("duplicates", "leads") if field in gold
        ]
        checks["effect_scenarios"] += bool(effects)
        checks["effect_scenarios_correct"] += bool(effects) and all(effects)
        if case["category"] == "duplicate_repeat":
            sources = {event["source"] for event in case["events"] if "source" in event}
            if len(sources) > 1 and "leads" in gold:
                checks["identity_dedup_total"] += 1
                checks["identity_dedup_correct"] += result["counts"]["leads"] == gold["leads"]
            if "duplicates" in gold:
                checks["idempotency_total"] += 1
                checks["idempotency_correct"] += result["counts"]["duplicates"] == gold["duplicates"]
            if action_checks:
                checks["expected_actions_total"] += 1
                checks["expected_actions_correct"] += route_correct and all(action_checks)
        workflow_errors = result.get("workflow_errors", [])
        if not tier_correct or not route_correct or missed or not all(effects) or result["exceptions"] or workflow_errors:
            failures.append({
                "id": case["id"], "expected_tier": gold["tier"], "observed_tier": decision.get("tier"),
                "expected_route": gold["route"], "observed_route": decision.get("route"),
                "field_mismatches": missed, "side_effects_correct": all(effects),
                "exceptions": result["exceptions"], "observed_reason": decision.get("reason"),
                "workflow_errors": workflow_errors,
            })
    calls = sum(r["usage"]["calls"] for r in results)
    costs = [r["complete_cost_usd"] for r in results if r["complete_cost_usd"] is not None]
    latencies = [r["latency_seconds"] for r in results]
    return {
        "scenario_count": len(results),
        "classification_accuracy": accuracy,
        "tier_denominator": len(scored),
        "unscored_overrides": sum(overrides),
        "confusion_matrix": matrix,
        "unclassified_by_expected_tier": dict(Counter(
            expected for expected, observed in zip(labels, predictions, strict=True) if observed == "Unclassified"
        )),
        "per_class": {
            tier: {"precision": float(p), "recall": float(r), "support": int(n)}
            for tier, p, r, n in zip(TIERS, precision, recall, support, strict=True)
        },
        "hot_recall": float(recall[0]),
        "checks": dict(checks),
        "confidence_ranges": {
            interval: {"count": count, "correct": correct, "accuracy": correct / count if count else None}
            for interval, (count, correct) in ranges.items()
        },
        "provisional": sum(bool(r["prediction"].get("provisional")) for r in results),
        "bypassed_scenarios": sum(bool(r["usage"]["bypassed_steps"]) for r in results),
        "scenarios_without_model_calls": sum(not r["usage"]["calls"] for r in results),
        "calls": calls,
        "unknown_usage_calls": sum(r["usage"]["unknown_calls"] for r in results),
        "failed_scenarios": sum(bool(r["exceptions"] or r.get("workflow_errors")) for r in results),
        "latency_median_seconds": median(latencies),
        "latency_mean_seconds": mean(latencies),
        "known_cost_lower_bound_usd": sum(r["known_cost_usd"] for r in results),
        "mean_cost_per_lead_usd_complete_usage": mean(costs) if costs else None,
        "complete_usage_leads": len(costs),
        "failures": failures,
    }


def report(result):
    lines = [
        "# Evaluation report", "",
        f"Synthetic cases from {result.get('cases', 'cases.json')}. Events within a case share one lead. "
        "Gold labels are excluded from workflow input.", "",
        "Field accuracy uses the explicitly labelled fields. Need uses a case-insensitive phrase match for positive values. "
        "Other fields use an exact value match. Unclassified scenarios count as incorrect in classification metrics.", "",
    ]
    if result["status"] == "blocked":
        return "\n".join(lines + [
            "## Live run status", "", result["reason"], "",
            "The live prompt comparison, measured costs and latency, confidence analysis, and observed-error analysis remain pending.",
            "Cost estimates will apply published rates to live input and output token counts, including thinking tokens. "
            f"[Gemini API pricing]({RATE_SOURCE})",
            "",
        ])
    if result["status"] == "partial":
        lines += ["The table includes observed results from a partial run. Workflow or provider failures limit the comparison.",
                  result.get("reason", ""), ""]
    lines += [
        f"Model `{result['model']}`. Both variants used the same settings and independent SQLite state per case.", "",
        "Latency measures workflow processing per lead and excludes deliberate provider pacing and the simulated reply wait.", "",
        f"Estimated cost uses USD {result['input_rate']} per million input tokens and "
        f"USD {result['output_rate']} per million output tokens. Usage comes from actual provider responses. "
        f"[Gemini API pricing]({RATE_SOURCE})", "",
        "Within the duplicate scenarios, identity checks cover cross-channel matches, idempotency checks cover expected replay flags, "
        "and expected actions require the labelled route and committed SQLite action counts.", "",
        "| Prompt | Accuracy | Hot recall | Fields | Routing | Cross-channel identity | Webhook replay | Expected actions | Mean latency | Mean cost with complete usage |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for version, run in result["variants"].items():
        if not run.get("metrics"):
            lines.append(f"| {version} | — | — | — | — | — | — | — | — | — |")
            continue
        metrics = run["metrics"]
        checks = Counter(metrics["checks"])
        cost = metrics["mean_cost_per_lead_usd_complete_usage"]
        cost_cell = f"${cost:.6f} ({metrics['complete_usage_leads']}/{metrics['scenario_count']})" if cost is not None else "unknown"
        lines.append(
            f"| {version} | {metrics['classification_accuracy']:.1%} | {metrics['hot_recall']:.1%} "
            f"| {checks['fields_correct']}/{checks['fields_total']} | {checks['routes_correct']}/{metrics['scenario_count']} "
            f"| {checks['identity_dedup_correct']}/{checks['identity_dedup_total']} "
            f"| {checks['idempotency_correct']}/{checks['idempotency_total']} "
            f"| {checks['expected_actions_correct']}/{checks['expected_actions_total']} "
            f"| {metrics['latency_mean_seconds']:.3f} s | {cost_cell} |"
        )
    for version, run in result["variants"].items():
        if not run.get("metrics"):
            continue
        metrics = run["metrics"]
        lines += [
            "", f"## {version}", "",
            "Confusion matrix. Rows are expected and columns predicted, in Hot, Warm, Cold order.", "",
            *[f"- {tier} {row}" for tier, row in zip(TIERS, metrics["confusion_matrix"], strict=True)],
            "", "| Class | Precision | Recall | Gold count |", "|---|---:|---:|---:|",
            *[f"| {tier} | {m['precision']:.1%} | {m['recall']:.1%} | {m['support']} |"
              for tier, m in metrics["per_class"].items()],
            "",
            f"Tier metrics cover {metrics['tier_denominator']} scenarios. "
            f"Unscored guardrail overrides {metrics['unscored_overrides']}. "
            f"Unclassified by expected tier `{metrics['unclassified_by_expected_tier']}`. "
            f"Provisional classifications {metrics['provisional']}. "
            f"Scenarios with a bypassed step {metrics['bypassed_scenarios']}. "
            f"Scenarios with zero model calls {metrics['scenarios_without_model_calls']}. "
            f"Scenarios with execution failures {metrics['failed_scenarios']}. "
            f"Calls with unknown usage {metrics['unknown_usage_calls']} of {metrics['calls']}.", "",
            f"Median latency {metrics['latency_median_seconds']:.3f} s. "
            f"Total known cost lower bound ${metrics['known_cost_lower_bound_usd']:.6f}.", "",
            "Confidence range results are descriptive for this small sample.", "",
            *[f"- {band} {point['correct']}/{point['count']} classified correctly"
              for band, point in metrics["confidence_ranges"].items()],
            "", "### Observed failures", "",
        ]
        if not metrics["failures"]:
            lines.append("The checked predictions and effects matched the gold for every scenario.")
        for item in metrics["failures"]:
            fields = ", ".join(item["field_mismatches"]) or "none"
            lines.append(
                f"- {item['id']} expected {item['expected_tier']}/{item['expected_route']}, "
                f"observed {item['observed_tier']}/{item['observed_route']}. "
                f"Reason recorded by the workflow: {item['observed_reason']}. "
                f"Field differences: {fields}. Expected effects matched: {item['side_effects_correct']}. "
                f"Exceptions: {', '.join(item['exceptions']) or 'none'}. "
                f"Workflow errors: {item['workflow_errors'] or 'none'}."
            )
    preferred = result["selected_prompt"]
    if preferred:
        lines += [
            "", "## Selection", "",
            f"Select {preferred} by higher Hot recall, then route matches, classification accuracy, "
            "and extraction matches. The rubric and gold labels were fixed for this comparison.", "",
        ]
    else:
        lines += ["", "Prompt selection requires a complete execution of both variants.", ""]
    return "\n".join(lines)


def new_output_dir(path=None):
    path = path or ROOT / "evaluation-runs" / datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    path.mkdir(parents=True, exist_ok=False)
    return path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input-rate", type=float, required=True, help="USD per million input tokens")
    parser.add_argument("--output-rate", type=float, required=True, help="USD per million output and thinking tokens")
    parser.add_argument("--pause", type=float, default=15.2, help="Minimum seconds between Gemini requests, including retries")
    parser.add_argument("--cases", type=Path, default=ROOT / "cases.json", help="Labelled scenario file")
    parser.add_argument("--prompts", nargs="+", choices=PROMPTS, default=["v2", "v3"], help="Prompt versions to compare")
    parser.add_argument("--output-dir", type=Path, help="New directory for results (default: evaluation-runs/<UTC time>)")
    args = parser.parse_args()
    if min(args.input_rate, args.output_rate, args.pause) < 0:
        parser.error("Rates and pause must be nonnegative")
    import qualify

    try:
        output_dir = new_output_dir(args.output_dir)
    except FileExistsError:
        parser.error("Output directory already exists. Previous results are never overwritten.")
    qualify.load_dotenv()
    qualify.REQUEST_INTERVAL_SECONDS = args.pause
    result = {"status": "blocked", "model": qualify.MODEL, "input_rate": args.input_rate,
              "output_rate": args.output_rate, "request_interval_seconds": args.pause, "cases": args.cases.name,
              "qualification_version": qualify.QUALIFICATION_VERSION}
    output_path = output_dir / "evaluation-results.json"
    if not os.environ.get("GEMINI_API_KEY"):
        result["reason"] = "GEMINI_API_KEY was unavailable. No live evaluation calls were attempted."
    else:
        cases = json.loads(args.cases.read_text(encoding="utf-8"))
        result.update(status="in_progress", variants={version: {"predictions": []} for version in args.prompts})
        stop_codes = {"model_daily_quota", "model_http_429", "model_http_400", "model_http_401", "model_http_403", "model_http_404"}
        with TemporaryDirectory() as directory:
            for version in args.prompts:
                run = result["variants"][version]
                for case in cases:
                    prediction = run_case(
                        case, version, Path(directory) / f"{version}-{case['id']}.sqlite3",
                        args.input_rate, args.output_rate,
                    )
                    run["predictions"].append(prediction)
                    output_path.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
                    print(f"{version} {len(run['predictions'])}/{len(cases)}", flush=True)
                    failures = {error["code"] for error in prediction["workflow_errors"]} & stop_codes
                    if failures:
                        result["reason"] = f"Stopped after {version} case {case['id']}: {', '.join(sorted(failures))}."
                        break
                if run["predictions"]:
                    run["metrics"] = summarize(cases[:len(run["predictions"])], run["predictions"])
                if "reason" in result:
                    break
        eligible = {
            version: run["metrics"] for version, run in result["variants"].items()
            if len(run["predictions"]) == len(cases) and run["metrics"]["calls"] and not run["metrics"]["failed_scenarios"]
            and not run["metrics"]["unclassified_by_expected_tier"]
        }
        result["status"] = "executed" if len(eligible) == len(args.prompts) else "partial"
        result["selected_prompt"] = max(eligible, key=lambda version: (
            eligible[version]["hot_recall"],
            eligible[version]["checks"].get("routes_correct", 0),
            eligible[version]["classification_accuracy"],
            eligible[version]["checks"].get("fields_correct", 0),
        )) if len(eligible) == len(args.prompts) else None
    output_path.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    (output_dir / "EVALUATION.md").write_text(report(result), encoding="utf-8")
    print(f"Results written to {output_dir}")
    return 0 if result.get("selected_prompt") else 1


if __name__ == "__main__":
    raise SystemExit(main())
