#!/usr/bin/env python3
"""Run synthetic sample metrics against a threshold configuration.

The harness demonstrates explicit PASS / HOLD / FAIL regression gates:

* PASS  - every metric stays below its HOLD threshold.
* HOLD  - at least one metric is at or above its HOLD threshold, but still
          below its FAIL threshold, and the hold count is within max_holds.
* FAIL  - any metric is at or above its FAIL threshold, or the number of
          HOLD metrics exceeds max_holds.

Output formats:

* default    - human-readable ASCII tables
* --json     - machine-readable JSON report
* --markdown - Markdown report suitable for logs, comments, or docs

Exit codes for a single scenario come from ``gate_rules.exit_codes`` in the
threshold file (defaults: PASS=0, FAIL=1, HOLD=2). The default ``all``
scenario is a demonstration that prints every verdict and exits 0 so the
script can be run unattended as a smoke check.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

DEFAULT_CONFIG = (
    Path(__file__).resolve().parent.parent / "gates" / "thresholds.example.json"
)

# Synthetic measurements keyed by scenario and metric id. These are static
# demo values, not real benchmark results; replace them with readings from
# your own measurement pipeline when adapting the harness.
SAMPLE_SCENARIOS: dict[str, dict[str, float]] = {
    "pass": {
        "p50_latency_ms": 117.0,
        "p95_latency_ms": 231.0,
        "throughput_rps": 872.0,
        "error_rate_pct": 0.47,
        "memory_rss_mb": 500.0,
    },
    "hold": {
        "p50_latency_ms": 126.5,
        "p95_latency_ms": 236.0,
        "throughput_rps": 835.0,
        "error_rate_pct": 0.53,
        "memory_rss_mb": 535.0,
    },
    "fail": {
        "p50_latency_ms": 139.0,
        "p95_latency_ms": 246.0,
        "throughput_rps": 760.0,
        "error_rate_pct": 0.59,
        "memory_rss_mb": 545.0,
    },
}

SCENARIO_DESCRIPTIONS = {
    "pass": "healthy run: all metrics within thresholds",
    "hold": "non-fatal edge case: one metric in the HOLD band",
    "fail": "hard regression: latency and throughput breach FAIL thresholds",
}

SEVERITY = {"PASS": 0, "HOLD": 1, "FAIL": 2}
FALLBACK_EXIT_CODES = {"PASS": 0, "FAIL": 1, "HOLD": 2}


def load_config(path: Path) -> dict[str, Any]:
    """Load and lightly validate a thresholds JSON file."""
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError("threshold config must be a JSON object")

    metrics = data.get("metrics")
    if not isinstance(metrics, list) or not metrics:
        raise ValueError("config must define a non-empty 'metrics' list")

    required = {
        "id",
        "label",
        "unit",
        "direction",
        "baseline",
        "hold_pct",
        "fail_pct",
    }
    seen: set[str] = set()
    for index, metric in enumerate(metrics):
        if not isinstance(metric, dict):
            raise ValueError(f"metrics[{index}] must be an object")
        missing = required - metric.keys()
        if missing:
            fields = ", ".join(sorted(missing))
            raise ValueError(f"metrics[{index}] missing required field(s): {fields}")
        metric_id = metric["id"]
        if not isinstance(metric_id, str) or not metric_id:
            raise ValueError(f"metrics[{index}].id must be a non-empty string")
        if metric_id in seen:
            raise ValueError(f"duplicate metric id: {metric_id}")
        seen.add(metric_id)
        direction = metric["direction"]
        if direction not in {"lower_is_better", "higher_is_better"}:
            raise ValueError(
                f"metric '{metric_id}' has invalid direction '{direction}'"
            )
        for field in ("baseline", "hold_pct", "fail_pct"):
            try:
                float(metric[field])
            except (TypeError, ValueError) as exc:
                raise ValueError(
                    f"metric '{metric_id}' field '{field}' must be numeric"
                ) from exc
        baseline = float(metric["baseline"])
        hold_pct = float(metric["hold_pct"])
        fail_pct = float(metric["fail_pct"])
        if baseline == 0:
            raise ValueError(f"metric '{metric_id}' baseline must be non-zero")
        if hold_pct < 0 or fail_pct < 0:
            raise ValueError(f"metric '{metric_id}' thresholds must be non-negative")
        if fail_pct < hold_pct:
            raise ValueError(
                f"metric '{metric_id}' fail_pct must be >= hold_pct"
            )

    rules = data.get("gate_rules", {})
    if not isinstance(rules, dict):
        raise ValueError("gate_rules must be an object")
    rules.setdefault("max_failures", 0)
    rules.setdefault("max_holds", 1)
    rules.setdefault("exit_codes", dict(FALLBACK_EXIT_CODES))
    if not isinstance(rules["exit_codes"], dict):
        raise ValueError("gate_rules.exit_codes must be an object")
    data["gate_rules"] = rules
    return data


def evaluate_metric(metric: dict[str, Any], actual: float) -> dict[str, Any]:
    """Compare one actual value to its baseline and assign a verdict."""
    baseline = float(metric["baseline"])
    actual = float(actual)
    hold_pct = float(metric["hold_pct"])
    fail_pct = float(metric["fail_pct"])
    direction = metric["direction"]

    change_pct = (actual - baseline) / baseline * 100.0
    regression_pct = change_pct if direction == "lower_is_better" else -change_pct

    if regression_pct >= fail_pct:
        verdict = "FAIL"
    elif regression_pct >= hold_pct:
        verdict = "HOLD"
    else:
        verdict = "PASS"

    return {
        "id": metric["id"],
        "label": metric["label"],
        "unit": metric["unit"],
        "direction": direction,
        "baseline": baseline,
        "actual": actual,
        "change_pct": change_pct,
        "regression_pct": regression_pct,
        "hold_pct": hold_pct,
        "fail_pct": fail_pct,
        "verdict": verdict,
    }


def evaluate_scenario(
    config: dict[str, Any], sample: dict[str, float]
) -> tuple[list[dict[str, Any]], str, str]:
    """Evaluate every configured metric and compute the gate verdict."""
    metrics = config["metrics"]
    missing = [metric["id"] for metric in metrics if metric["id"] not in sample]
    if missing:
        raise ValueError(
            "synthetic sample is missing metric value(s): " + ", ".join(missing)
        )

    rows = [evaluate_metric(metric, sample[metric["id"]]) for metric in metrics]
    fail_count = sum(row["verdict"] == "FAIL" for row in rows)
    hold_count = sum(row["verdict"] == "HOLD" for row in rows)

    rules = config["gate_rules"]
    max_failures = int(rules.get("max_failures", 0))
    max_holds = int(rules.get("max_holds", 1))

    if fail_count > max_failures:
        verdict = "FAIL"
        reason = (
            f"{fail_count} FAIL (limit {max_failures}), "
            f"{hold_count} HOLD (limit {max_holds})"
        )
    elif hold_count > max_holds:
        verdict = "FAIL"
        reason = f"{hold_count} HOLD exceeded limit {max_holds}; 0 FAIL"
    elif hold_count:
        verdict = "HOLD"
        reason = f"{hold_count} HOLD within limit {max_holds}; 0 FAIL"
    else:
        verdict = "PASS"
        reason = "all metrics within HOLD thresholds"

    return rows, verdict, reason


def format_table(headers: list[str], rows: list[list[Any]]) -> str:
    """Render an ASCII table with aligned columns."""
    cells = [[str(cell) for cell in row] for row in rows]
    widths = [
        max(len(headers[i]), *(len(row[i]) for row in cells)) if cells else len(headers[i])
        for i in range(len(headers))
    ]
    separator = "+" + "+".join("-" * (width + 2) for width in widths) + "+"

    def render(row: list[str]) -> str:
        return (
            "| "
            + " | ".join(row[i].ljust(widths[i]) for i in range(len(headers)))
            + " |"
        )

    lines = [separator, render([str(h) for h in headers]), separator]
    lines.extend(render(row) for row in cells)
    lines.append(separator)
    return "\n".join(lines)


def gate_exit_code(config: dict[str, Any], verdict: str) -> int:
    """Return the configured process exit code for a gate verdict."""
    configured = config["gate_rules"].get("exit_codes", {})
    if isinstance(configured, dict) and verdict in configured:
        try:
            return int(configured[verdict])
        except (TypeError, ValueError):
            pass
    return FALLBACK_EXIT_CODES[verdict]


def build_report(
    config: dict[str, Any],
    evaluated: list[tuple[str, list[dict[str, Any]], str, str]],
    scenario_arg: str,
) -> dict[str, Any]:
    """Build the structured report shared by JSON and Markdown output."""
    rules = config["gate_rules"]
    configured_codes = rules.get("exit_codes", {})
    exit_codes = dict(FALLBACK_EXIT_CODES)
    if isinstance(configured_codes, dict):
        for key in exit_codes:
            if key in configured_codes:
                try:
                    exit_codes[key] = int(configured_codes[key])
                except (TypeError, ValueError):
                    pass

    scenarios = []
    for name, rows, verdict, reason in evaluated:
        scenarios.append(
            {
                "scenario": name,
                "description": SCENARIO_DESCRIPTIONS[name],
                "verdict": verdict,
                "reason": reason,
                "exit_code": gate_exit_code(config, verdict),
                "metrics": [
                    {
                        "id": row["id"],
                        "label": row["label"],
                        "unit": row["unit"],
                        "direction": row["direction"],
                        "baseline": row["baseline"],
                        "actual": row["actual"],
                        "change_pct": round(row["change_pct"], 2),
                        "regression_pct": round(row["regression_pct"], 2),
                        "hold_pct": row["hold_pct"],
                        "fail_pct": row["fail_pct"],
                        "verdict": row["verdict"],
                    }
                    for row in rows
                ],
            }
        )

    report: dict[str, Any] = {
        "suite": config.get("suite", "unnamed"),
        "mode": scenario_arg,
        "gate_rules": {
            "max_failures": int(rules.get("max_failures", 0)),
            "max_holds": int(rules.get("max_holds", 1)),
            "exit_codes": exit_codes,
        },
        "scenarios": scenarios,
    }
    if scenario_arg == "all":
        report["summary"] = [
            {
                "scenario": scenario["scenario"],
                "verdict": scenario["verdict"],
                "exit_code": scenario["exit_code"],
            }
            for scenario in scenarios
        ]
    return report


def render_markdown(report: dict[str, Any]) -> str:
    """Render a structured report as Markdown."""
    rules = report["gate_rules"]
    lines = [
        "# pulse-guardrail report",
        "",
        f"- **Suite:** `{report['suite']}`",
        f"- **Mode:** `{report['mode']}`",
        f"- **Gate rules:** `max_failures={rules['max_failures']}`, "
        f"`max_holds={rules['max_holds']}`",
    ]

    for scenario in report["scenarios"]:
        lines.extend(
            [
                "",
                f"## Scenario: `{scenario['scenario']}` - {scenario['description']}",
                "",
                "| Metric | Baseline | Actual | Change | Hold (worse) | Fail (worse) | Verdict |",
                "| --- | ---: | ---: | ---: | ---: | ---: | --- |",
            ]
        )
        for metric in scenario["metrics"]:
            lines.append(
                f"| {metric['label']} ({metric['unit']}) "
                f"| {metric['baseline']:.2f} "
                f"| {metric['actual']:.2f} "
                f"| {metric['change_pct']:+.2f}% "
                f"| >= +{metric['hold_pct']:g}% "
                f"| >= +{metric['fail_pct']:g}% "
                f"| {metric['verdict']} |"
            )
        lines.extend(
            [
                "",
                f"**Gate verdict:** `{scenario['verdict']}` ({scenario['reason']})",
            ]
        )

    if "summary" in report:
        lines.extend(
            [
                "",
                "## Demo summary",
                "",
                "| Scenario | Verdict | Gate exit code |",
                "| --- | --- | ---: |",
            ]
        )
        for item in report["summary"]:
            lines.append(
                f"| {item['scenario']} | {item['verdict']} | {item['exit_code']} |"
            )
        lines.extend(
            [
                "",
                "Demo mode completed with exit 0; choose --scenario pass|hold|fail "
                "to propagate that scenario's gate exit code.",
            ]
        )
    else:
        scenario = report["scenarios"][0]
        lines.extend(
            [
                "",
                f"Exit status: {scenario['exit_code']} ({scenario['verdict']})",
            ]
        )
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Run synthetic sample metrics through PASS/HOLD/FAIL gates."
    )
    parser.add_argument(
        "--config",
        type=Path,
        default=DEFAULT_CONFIG,
        help="Path to thresholds JSON (default: gates/thresholds.example.json)",
    )
    parser.add_argument(
        "--scenario",
        choices=["all", "pass", "hold", "fail"],
        default="all",
        help="Synthetic scenario to evaluate; 'all' is a demo and exits 0",
    )
    output_group = parser.add_mutually_exclusive_group()
    output_group.add_argument(
        "--json",
        action="store_true",
        help="Print a machine-readable JSON report instead of ASCII tables",
    )
    output_group.add_argument(
        "--markdown",
        action="store_true",
        help="Print a Markdown report instead of ASCII tables",
    )
    args = parser.parse_args(argv)

    try:
        config = load_config(args.config)
        scenario_names = (
            ["pass", "hold", "fail"] if args.scenario == "all" else [args.scenario]
        )

        evaluated: list[tuple[str, list[dict[str, Any]], str, str]] = []
        for name in scenario_names:
            rows, verdict, reason = evaluate_scenario(
                config, SAMPLE_SCENARIOS[name]
            )
            evaluated.append((name, rows, verdict, reason))

        report = build_report(config, evaluated, args.scenario)

        if args.json:
            print(json.dumps(report, indent=2))
            return 0 if args.scenario == "all" else report["scenarios"][0]["exit_code"]

        if args.markdown:
            print(render_markdown(report))
            return 0 if args.scenario == "all" else report["scenarios"][0]["exit_code"]

        for name, rows, verdict, reason in evaluated:
            table_rows = [
                [
                    f"{row['label']} ({row['unit']})",
                    f"{row['baseline']:.2f}",
                    f"{row['actual']:.2f}",
                    f"{row['change_pct']:+.2f}%",
                    f">= +{row['hold_pct']:g}%",
                    f">= +{row['fail_pct']:g}%",
                    row["verdict"],
                ]
                for row in rows
            ]

            print()
            print(f"Scenario: {name} - {SCENARIO_DESCRIPTIONS[name]}")
            print(f"Suite: {config.get('suite', 'unnamed')} (synthetic sample metrics)")
            print(
                format_table(
                    [
                        "Metric",
                        "Baseline",
                        "Actual",
                        "Change",
                        "Hold (worse)",
                        "Fail (worse)",
                        "Verdict",
                    ],
                    table_rows,
                )
            )
            print(f"Gate verdict: {verdict} ({reason})")

        print()
        if args.scenario == "all":
            summary_rows = [
                [name, verdict, str(gate_exit_code(config, verdict))]
                for name, _, verdict, _ in evaluated
            ]
            print("Demo summary:")
            print(format_table(["Scenario", "Verdict", "Gate exit code"], summary_rows))
            print(
                "Demo mode completed with exit 0; choose --scenario pass|hold|fail "
                "to propagate that scenario's gate exit code."
            )
            return 0

        verdict = evaluated[0][2]
        code = gate_exit_code(config, verdict)
        print(f"Exit status: {code} ({verdict})")
        return code
    except (OSError, ValueError, KeyError) as exc:
        print(f"run_check: error: {exc}", file=sys.stderr)
        return 3


if __name__ == "__main__":
    sys.exit(main())
