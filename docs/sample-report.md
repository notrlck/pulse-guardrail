# Sample Gate Report

This report shows the output produced by `harness/run_check.py` against the example thresholds in `gates/thresholds.example.json`. All measurements below are static synthetic samples; use the same structure when reporting real benchmark runs.

- **Suite:** `synthetic-web-api`
- **Threshold source:** `gates/thresholds.example.json`
- **Rules:** `max_failures: 0`, `max_holds: 1`
- **Verdicts:** `PASS` (exit `0`), `HOLD` (exit `2`), `FAIL` (exit `1`)

## 1. Passing Run (`PASS`)

Command: `python3 harness/run_check.py --scenario pass`

```text
Scenario: pass - healthy run: all metrics within thresholds
Suite: synthetic-web-api (synthetic sample metrics)
+------------------------+----------+--------+--------+--------------+--------------+---------+
| Metric                 | Baseline | Actual | Change | Hold (worse) | Fail (worse) | Verdict |
+------------------------+----------+--------+--------+--------------+--------------+---------+
| p50 latency (ms)       | 120.00   | 117.00 | -2.50% | >= +5%       | >= +10%      | PASS    |
| p95 latency (ms)       | 240.00   | 231.00 | -3.75% | >= +5%       | >= +10%      | PASS    |
| throughput (req/s)     | 850.00   | 872.00 | +2.59% | >= +5%       | >= +10%      | PASS    |
| error rate (%)         | 0.50     | 0.47   | -6.00% | >= +10%      | >= +25%      | PASS    |
| peak memory (RSS) (MB) | 512.00   | 500.00 | -2.34% | >= +6%       | >= +15%      | PASS    |
+------------------------+----------+--------+--------+--------------+--------------+---------+
Gate verdict: PASS (all metrics within HOLD thresholds)
```

**Interpretation:** Every metric is at or better than baseline (or within its hold band). The gate is green and exits `0`.

## 2. Hold Warning (`HOLD`)

Command: `python3 harness/run_check.py --scenario hold`

```text
Scenario: hold - non-fatal edge case: one metric in the HOLD band
Suite: synthetic-web-api (synthetic sample metrics)
+------------------------+----------+--------+--------+--------------+--------------+---------+
| Metric                 | Baseline | Actual | Change | Hold (worse) | Fail (worse) | Verdict |
+------------------------+----------+--------+--------+--------------+--------------+---------+
| p50 latency (ms)       | 120.00   | 126.50 | +5.42% | >= +5%       | >= +10%      | HOLD    |
| p95 latency (ms)       | 240.00   | 236.00 | -1.67% | >= +5%       | >= +10%      | PASS    |
| throughput (req/s)     | 850.00   | 835.00 | -1.76% | >= +5%       | >= +10%      | PASS    |
| error rate (%)         | 0.50     | 0.53   | +6.00% | >= +10%      | >= +25%      | PASS    |
| peak memory (RSS) (MB) | 512.00   | 535.00 | +4.49% | >= +6%       | >= +15%      | PASS    |
+------------------------+----------+--------+--------+--------------+--------------+---------+
Gate verdict: HOLD (1 HOLD within limit 1; 0 FAIL)
```

**Interpretation:** p50 latency increased by `5.42%`, crossing the `5%` hold threshold but staying below the `10%` fail threshold. One hold is within `max_holds: 1`, so the gate reports a non-fatal warning and exits `2`. Recommended next step: rerun the benchmark once to rule out noise; if the hold repeats, investigate before shipping. This is not a hard regression, but it is not a green pass either.

## 3. Failed Regression Gate (`FAIL`)

Command: `python3 harness/run_check.py --scenario fail`

```text
Scenario: fail - hard regression: latency and throughput breach FAIL thresholds
Suite: synthetic-web-api (synthetic sample metrics)
+------------------------+----------+--------+---------+--------------+--------------+---------+
| Metric                 | Baseline | Actual | Change  | Hold (worse) | Fail (worse) | Verdict |
+------------------------+----------+--------+---------+--------------+--------------+---------+
| p50 latency (ms)       | 120.00   | 139.00 | +15.83% | >= +5%       | >= +10%      | FAIL    |
| p95 latency (ms)       | 240.00   | 246.00 | +2.50%  | >= +5%       | >= +10%      | PASS    |
| throughput (req/s)     | 850.00   | 760.00 | -10.59% | >= +5%       | >= +10%      | FAIL    |
| error rate (%)         | 0.50     | 0.59   | +18.00% | >= +10%      | >= +25%      | HOLD    |
| peak memory (RSS) (MB) | 512.00   | 545.00 | +6.45%  | >= +6%       | >= +15%      | HOLD    |
+------------------------+----------+--------+---------+--------------+--------------+---------+
Gate verdict: FAIL (2 FAIL (limit 0), 2 HOLD (limit 1))
```

**Interpretation:** p50 latency (`+15.83%`) and throughput (`-10.59%`) both crossed their `FAIL` thresholds. Error rate and peak memory also sit in the `HOLD` band, exceeding `max_holds: 1`. The gate is red, exits `1`, and should block the change until the regression is fixed and rerun.

## Demo Mode Summary

Running `python3 harness/run_check.py` with no arguments evaluates all three scenarios and exits `0` as a smoke check:

```text
Demo summary:
+----------+---------+----------------+
| Scenario | Verdict | Gate exit code |
+----------+---------+----------------+
| pass     | PASS    | 0              |
| hold     | HOLD    | 2              |
| fail     | FAIL    | 1              |
+----------+---------+----------------+
```

Use `--scenario pass|hold|fail` in CI when the process exit code must reflect the gate verdict.
