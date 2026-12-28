from __future__ import annotations

import json

import pytest

from scripts import e2e_shard_audit
from scripts.e2e_shard_audit import Leg


def _leg(
    capability: str,
    shard: int,
    total: int,
    duration: int,
    *,
    run_id: int = 1,
) -> Leg:
    return Leg(
        capability=capability,
        shard=shard,
        total=total,
        duration_seconds=duration,
        run_id=run_id,
    )


def _job(
    name: str,
    *,
    conclusion: str = "success",
    started: str = "2026-12-28T11:00:00Z",
    completed: str = "2026-12-28T11:05:00Z",
) -> dict[str, object]:
    return {
        "name": name,
        "conclusion": conclusion,
        "started_at": started,
        "completed_at": completed,
    }


def test_parse_job_reads_successful_sharded_leg_duration() -> None:
    leg = e2e_shard_audit.parse_job(
        _job(
            "e2e-suites (knowledge, 2, 2) / e2e",
            started="2026-12-28T11:00:00Z",
            completed="2026-12-28T11:02:35Z",
        ),
        run_id=42,
    )

    assert leg == Leg(
        capability="knowledge",
        shard=2,
        total=2,
        duration_seconds=155,
        run_id=42,
    )


def test_parse_job_ignores_failed_legacy_and_non_e2e_jobs() -> None:
    assert (
        e2e_shard_audit.parse_job(
            _job("e2e-suites (knowledge, 1, 2) / e2e", conclusion="failure"), 1
        )
        is None
    )
    assert e2e_shard_audit.parse_job(_job("e2e-suites (knowledge) / e2e"), 1) is None
    assert e2e_shard_audit.parse_job(_job("tests / tests"), 1) is None


def test_parse_job_rejects_invalid_shard_tuples() -> None:
    with pytest.raises(e2e_shard_audit.AuditError, match="invalid shard tuple"):
        e2e_shard_audit.parse_job(_job("e2e-suites (knowledge, 3, 2) / e2e"), 1)


def test_summarize_uses_only_the_latest_observed_shard_total() -> None:
    legs = [
        _leg("knowledge", 1, 1, 230, run_id=1),
        _leg("knowledge", 1, 2, 100, run_id=2),
        _leg("knowledge", 2, 2, 110, run_id=2),
    ]

    stats = e2e_shard_audit.summarize(legs)

    assert [(item.total, item.shard, item.runs) for item in stats] == [
        (2, 1, 1),
        (2, 2, 1),
    ]


def test_audit_is_clean_for_balanced_policy_rows() -> None:
    legs = [
        _leg("writing", 1, 4, 240, run_id=3),
        _leg("writing", 2, 4, 245, run_id=3),
        _leg("writing", 3, 4, 250, run_id=3),
        _leg("writing", 4, 4, 255, run_id=3),
        _leg("knowledge", 1, 2, 140, run_id=3),
        _leg("knowledge", 2, 2, 150, run_id=3),
        _leg("settings", 1, 1, 150, run_id=3),
    ]

    result = e2e_shard_audit.audit(legs, {"writing": 4, "knowledge": 2})

    assert result.findings == ()
    report = e2e_shard_audit.format_report(result)
    assert "No findings." in report
    assert "with more than 0:30 spread" in report


def test_audit_flags_imbalanced_shards_and_reports_both_medians() -> None:
    legs = [
        _leg("writing", 1, 4, 200, run_id=1),
        _leg("writing", 1, 4, 210, run_id=2),
        _leg("writing", 2, 4, 270, run_id=1),
        _leg("writing", 2, 4, 280, run_id=2),
        _leg("writing", 3, 4, 220, run_id=1),
        _leg("writing", 4, 4, 220, run_id=1),
    ]

    result = e2e_shard_audit.audit(legs, {"writing": 4})

    assert result.findings == (
        "`writing` shards are imbalanced: shard 2/4 median 4:35 vs shard 1/4 "
        "median 3:25 (1.34x; threshold 1.25x).",
    )


def test_audit_ignores_a_ratio_without_a_meaningful_spread() -> None:
    legs = [
        _leg("writing", 1, 4, 60),
        _leg("writing", 2, 4, 90),
        _leg("writing", 3, 4, 70),
        _leg("writing", 4, 4, 70),
    ]

    result = e2e_shard_audit.audit(legs, {"writing": 4})

    assert result.findings == ()


def test_audit_flags_slow_sharded_leg_even_when_balanced() -> None:
    legs = [
        _leg("writing", 1, 4, 310),
        _leg("writing", 2, 4, 315),
        _leg("writing", 3, 4, 320),
        _leg("writing", 4, 4, 325),
    ]

    result = e2e_shard_audit.audit(legs, {"writing": 4})

    assert len(result.findings) == 1
    assert "slowest leg median 5:25 exceeds the 5:00 sharded ceiling" in result.findings[0]


def test_audit_flags_an_unsharded_suite_over_the_split_threshold() -> None:
    assert e2e_shard_audit.audit([_leg("chat", 1, 1, 210)], {}).findings == ()

    result = e2e_shard_audit.audit([_leg("chat", 1, 1, 211)], {})

    assert len(result.findings) == 1
    assert "`chat` median 3:31 exceeds the 3:30 unsharded split threshold" in result.findings[0]


def test_audit_flags_policy_drift_and_missing_shards() -> None:
    mismatch = e2e_shard_audit.audit([_leg("knowledge", 1, 1, 100)], {"knowledge": 2})
    assert mismatch.findings == (
        "`knowledge` runs 1 shard(s), but SHARD_COUNTS expects 2; update the policy or the matrix.",
    )

    missing = e2e_shard_audit.audit(
        [_leg("knowledge", 1, 2, 100)],
        {"knowledge": 2},
    )
    assert missing.findings == ("`knowledge` has no successful recent leg for shard(s) 2.",)


def test_audit_flags_a_configured_suite_with_no_successful_legs() -> None:
    legs = [
        _leg("writing", 1, 4, 240),
        _leg("writing", 2, 4, 245),
        _leg("writing", 3, 4, 250),
        _leg("writing", 4, 4, 255),
    ]

    result = e2e_shard_audit.audit(legs, {"writing": 4, "knowledge": 2})

    assert result.findings == (
        "`knowledge` has no successful recent leg for any of its 2 configured shards.",
    )


def test_audit_preserves_fractional_medians_for_threshold_comparisons() -> None:
    unsharded = [_leg("chat", 1, 1, 210, run_id=1), _leg("chat", 1, 1, 211, run_id=2)]
    result = e2e_shard_audit.audit(unsharded, {})

    assert len(result.findings) == 1
    assert "median 3:31 exceeds the 3:30 unsharded split threshold" in result.findings[0]


def test_fetch_legs_reads_jobs_for_each_run_through_the_injected_api() -> None:
    calls: list[str] = []

    def fake_api(endpoint: str) -> object:
        calls.append(endpoint)
        if "/workflows/nightly.yml/runs" in endpoint:
            return {"workflow_runs": [{"id": 11}, {"id": 10}]}
        if endpoint.endswith("/runs/11/jobs?per_page=100&page=1"):
            return {
                "jobs": [
                    _job(
                        "e2e-suites (knowledge, 1, 2) / e2e",
                        started="2026-12-28T11:00:00Z",
                        completed="2026-12-28T11:01:30Z",
                    ),
                    _job("tests / tests"),
                ]
            }
        if endpoint.endswith("/runs/10/jobs?per_page=100&page=1"):
            return {"jobs": []}
        raise AssertionError(f"unexpected endpoint: {endpoint}")

    legs = e2e_shard_audit.fetch_legs("owner/repo", api=fake_api, run_limit=2)

    assert legs == [_leg("knowledge", 1, 2, 90, run_id=11)]
    assert calls[0] == (
        "repos/owner/repo/actions/workflows/nightly.yml/runs"
        "?event=schedule&status=completed&per_page=2"
    )


def test_fetch_legs_fails_when_no_legs_are_found() -> None:
    def fake_api(endpoint: str) -> object:
        if "/workflows/nightly.yml/runs" in endpoint:
            return {"workflow_runs": [{"id": 11}]}
        return {"jobs": []}

    with pytest.raises(e2e_shard_audit.AuditError, match="no successful sharded E2E legs"):
        e2e_shard_audit.fetch_legs("owner/repo", api=fake_api)


def test_main_json_contract_and_errors(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    legs = [
        _leg("knowledge", 1, 2, 100),
        _leg("knowledge", 2, 2, 300),
        _leg("writing", 1, 4, 200),
        _leg("writing", 2, 4, 210),
        _leg("writing", 3, 4, 220),
        _leg("writing", 4, 4, 230),
    ]
    seen: dict[str, object] = {}

    def fake_fetch(repo: str, *, run_limit: int = 20) -> list[Leg]:
        seen["repo"] = repo
        seen["run_limit"] = run_limit
        return legs

    monkeypatch.setattr(e2e_shard_audit, "fetch_legs", fake_fetch)
    monkeypatch.delenv("GH_REPO", raising=False)

    assert e2e_shard_audit.main(["--repo", "owner/repo", "--runs", "7", "--json"]) == 0
    captured = capsys.readouterr()
    payload = json.loads(captured.out)
    assert seen == {"repo": "owner/repo", "run_limit": 7}
    assert payload["findings"] == [
        "`knowledge` shards are imbalanced: shard 2/2 median 5:00 vs shard 1/2 "
        "median 1:40 (3.00x; threshold 1.25x)."
    ]
    assert "| knowledge | 2/2 | 1 | 5:00 | 5:00 |" in payload["report"]

    assert e2e_shard_audit.main(["--json"]) == 2
    assert "GH_REPO is not set" in capsys.readouterr().err
