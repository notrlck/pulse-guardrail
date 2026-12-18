[![CI](https://github.com/notrlck/pulse-guardrail/actions/workflows/ci.yml/badge.svg)](https://github.com/notrlck/pulse-guardrail/actions/workflows/ci.yml)

# pulse-guardrail

Automated performance benchmarking with explicit `PASS` / `HOLD` / `FAIL` regression gates. Instead of comparing two runs by eye or treating every fluctuation as a build break, `pulse-guardrail` evaluates measured metrics against shared baselines and thresholds, separating harmless noise from regressions that must block a change.

## Verdict Semantics

Each metric compares its measured value to a baseline in the "worse" direction (lower latency is better; higher throughput is better). The same comparison yields a per-metric verdict, which rolls up into a gate verdict:

| Verdict | Per-metric meaning | Gate outcome | Exit code |
| --- | --- | --- | --- |
| `PASS` | Movement in the worse direction is below `hold_pct` | All metrics pass and holds stay within limits | `0` |
| `HOLD` | Movement is at or above `hold_pct` but below `fail_pct` | Non-fatal anomaly needs a rerun, a narrower run, or human/reviewer judgment; not a silent pass | `2` |
| `FAIL` | Movement is at or above `fail_pct` | Hard regression blocks the gate | `1` |

### How `HOLD` Differs From `FAIL`

- **`HOLD` is a warning band, not a failure.** A metric in the `HOLD` band crossed the noise threshold but stayed below the hard-regression threshold. One `HOLD` (default `max_holds: 1`) yields a `HOLD` gate verdict and exit code `2`, signaling that the run needs a closer look or a repeat before shipping. Too many holds (`hold_count > max_holds`) escalates to `FAIL`, because a cluster of borderline regressions is no longer a non-fatal edge case.
- **`FAIL` is a hard gate.** Any metric at or above `fail_pct`, or failure count above `max_failures` (default `0`), yields a `FAIL` gate verdict and exit code `1`. Do not merge or ship until the regression is fixed or explicitly waived.
- **Missing or broken checks fail closed.** Timeouts, skipped checks, and malformed configs are never treated as `PASS`.

## Quick Start

`harness/run_check.py` is self-contained and uses only the Python 3 standard library (3.9+). It reads `gates/thresholds.example.json` and evaluates static synthetic sample metrics for three scenarios: `pass`, `hold`, and `fail`.

```bash
python3 harness/run_check.py
```

The default `--scenario all` mode is a demonstration: it prints each scenario's table, shows the `PASS` / `HOLD` / `FAIL` verdicts, and exits `0` so it can run as an unattended smoke check. To exercise the gate exit codes directly:

```bash
python3 harness/run_check.py --scenario pass   # exit 0
python3 harness/run_check.py --scenario hold   # exit 2
python3 harness/run_check.py --scenario fail   # exit 1
```

Optional arguments:

```bash
python3 harness/run_check.py --config path/to/thresholds.json --scenario hold
python3 harness/run_check.py --scenario hold --json
python3 harness/run_check.py --markdown
```

Configuration errors (missing file, invalid JSON, invalid metric definitions) print a message to stderr and exit `3`.

## Output Formats

The default output remains the human-readable ASCII table. Two optional flags provide machine-readable or documentation-friendly output; all flags preserve the same verdicts and exit codes (`0` = `PASS`, `2` = `HOLD`, `1` = `FAIL`, with the default `all` demo exiting `0`).

### `--json`

Prints a structured JSON report containing the suite name, mode, gate rules, per-scenario metrics, and the demo summary when `--scenario all` is used:

```bash
python3 harness/run_check.py --json
python3 harness/run_check.py --scenario pass --json   # exit 0
python3 harness/run_check.py --scenario hold --json   # exit 2
```

### `--markdown`

Prints a Markdown report with one table per scenario plus the demo summary, suitable for CI logs, pull request comments, or docs:

```bash
python3 harness/run_check.py --markdown
python3 harness/run_check.py --scenario fail --markdown   # exit 1
```

`--json` and `--markdown` are mutually exclusive; omit both for the default ASCII table.

## Threshold Configuration

Example files live under `gates/`. `gates/thresholds.example.json` defines latency, throughput, error-rate, and memory metrics plus gate rules:

```json
{
  "schema_version": 1,
  "suite": "synthetic-web-api",
  "gate_rules": {
    "max_failures": 0,
    "max_holds": 1,
    "exit_codes": { "PASS": 0, "FAIL": 1, "HOLD": 2 }
  },
  "metrics": [
    {
      "id": "p50_latency_ms",
      "label": "p50 latency",
      "unit": "ms",
      "direction": "lower_is_better",
      "baseline": 120.0,
      "hold_pct": 5.0,
      "fail_pct": 10.0
    }
  ]
}
```

Metric fields:

| Field | Meaning |
| --- | --- |
| `id` | Stable key used to look up a measured value |
| `label`, `unit` | Human-readable name and unit for tables and reports |
| `direction` | `lower_is_better` (latency, errors, memory) or `higher_is_better` (throughput) |
| `baseline` | Reference value from the accepted baseline run; must be non-zero |
| `hold_pct` | Regression percentage at or above which the metric becomes `HOLD` |
| `fail_pct` | Regression percentage at or above which the metric becomes `FAIL`; must be `>= hold_pct` |

Gate rules:

- `max_failures`: number of `FAIL` metrics tolerated (default `0`; usually should stay `0`).
- `max_holds`: number of `HOLD` metrics tolerated before the gate escalates to `FAIL` (default `1`).
- `exit_codes`: process exit code per gate verdict. Used by CI to allow holds to warn without always blocking, or to treat them as blocking if your workflow requires it.

## How a Gate Is Evaluated

1. **Load thresholds** and validate required fields, directions, and percentage ordering.
2. **Compute movement** for each metric relative to its baseline. For `lower_is_better`, a positive change is worse; for `higher_is_better`, a negative change is worse.
3. **Assign per-metric verdicts** using inclusive thresholds: `>= fail_pct` → `FAIL`, `>= hold_pct` → `HOLD`, otherwise `PASS`. Improvements always pass.
4. **Roll up the gate verdict**: too many `FAIL` metrics → `FAIL`; too many `HOLD` metrics → `FAIL`; one or more `HOLD` within limit → `HOLD`; otherwise `PASS`.
5. **Print the summary table** and return the configured exit code.

For a worked example with actual tables, see [`docs/sample-report.md`](docs/sample-report.md).

## CI Usage

The included [GitHub Actions workflow](.github/workflows/ci.yml) runs on every push and pull request, exercising the default ASCII report, `--json` and `--markdown` smoke checks, and the gate exit codes. A typical CI step treats `PASS` as green, `FAIL` as red, and `HOLD` as a warning that requires review:

```yaml
- name: Regression gate
  run: python3 harness/run_check.py --config gates/thresholds.example.json --scenario all
```

In a real pipeline, replace the synthetic sample loader with measurements from your benchmark run while keeping the same evaluation and exit-code contract.

## Repository Layout

```text
pulse-guardrail/
├── README.md
├── .github/
│   └── workflows/
│       └── ci.yml                # Push/PR smoke checks for all output formats + exit codes
├── gates/
│   └── thresholds.example.json   # Latency/throughput/error/memory metrics + gate rules
├── harness/
│   └── run_check.py              # Stdlib-only evaluation harness
├── docs/
│   └── sample-report.md          # Example PASS, HOLD, and FAIL reports
├── LICENSE
└── .gitignore
```

## Design Principles

- **Explicit verdicts over prose** — Every run ends in one of three machine-readable outcomes with a deterministic exit code.
- **Holds are visible** — Borderline movement produces a warning with a nonzero status, not a quiet green check.
- **Fail closed** — Missing measurements, malformed configs, and timeouts cannot pass a gate.
- **Zero dependencies** — The harness runs anywhere Python 3 is available, making thresholds easy to review and copy.
