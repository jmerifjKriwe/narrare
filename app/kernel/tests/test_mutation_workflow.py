"""Contracts for the monthly mutation workflow and its mutmut sandbox."""

from __future__ import annotations

import fnmatch
import json
import os
import shutil
import subprocess
import tomllib
from pathlib import Path
from typing import Any, cast

import yaml  # pyright: ignore[reportMissingTypeStubs]

ROOT = Path(__file__).resolve().parents[3]
MUTATION = ROOT / ".github" / "workflows" / "mutation.yml"
ROTATION = ROOT / ".github" / "mutation-rotation.json"
REQUIRED_SANDBOX_PATHS = (
    "e2e/",
    "package.json",
    "pnpm-lock.yaml",
    "pnpm-workspace.yaml",
    "web/package.json",
    "video/package.json",
    "video/src/",
    "THIRD-PARTY-NOTICES.md",
)


def _load_yaml(path: Path) -> dict[str, Any]:
    data: Any = yaml.load(
        path.read_text(encoding="utf-8"),
        Loader=yaml.BaseLoader,  # noqa: S506 — scalars, lists and maps only
    )
    assert isinstance(data, dict), f"{path.name} is not a mapping"
    return cast("dict[str, Any]", data)


def _steps(job: dict[str, Any]) -> list[dict[str, Any]]:
    steps: Any = job.get("steps", [])
    assert isinstance(steps, list), "steps is not a list"
    return cast("list[dict[str, Any]]", steps)


def _step(workflow: dict[str, Any], job_id: str, name: str) -> dict[str, Any]:
    for step in _steps(workflow["jobs"][job_id]):
        if step.get("name") == name:
            return step
    raise AssertionError(f"no step named {name!r} in job {job_id!r}")


def _kernel_production_files() -> list[str]:
    excluded = {"tests", "testing", "__pycache__"}
    files: list[str] = []
    for path in sorted((ROOT / "app" / "kernel").rglob("*.py")):
        rel = path.relative_to(ROOT)
        if excluded & set(rel.parts):
            continue
        files.append(rel.as_posix())
    return files


def _mutmut_config() -> dict[str, Any]:
    config = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    tool = cast("dict[str, Any]", config["tool"])
    return cast("dict[str, Any]", tool["mutmut"])


def _selected_for_mutation(path: str) -> bool:
    config = _mutmut_config()
    included = any(
        fnmatch.fnmatch(path, pattern) for pattern in cast("list[str]", config["only_mutate"])
    )
    ignored = any(
        fnmatch.fnmatch(path, pattern) for pattern in cast("list[str]", config["do_not_mutate"])
    )
    return included and not ignored


def _write_fake_uv(bin_dir: Path) -> None:
    bin_dir.mkdir()
    uv = bin_dir / "uv"
    uv.write_text(
        '#!/usr/bin/env bash\nprintf \'%s\\n\' "$UV_STUB_OUTPUT"\nexit "$UV_STUB_EXIT"\n',
        encoding="utf-8",
    )
    uv.chmod(0o755)


def _run_script(
    script: str,
    tmp_path: Path,
    *,
    cwd: Path | None = None,
    env: dict[str, str] | None = None,
) -> subprocess.CompletedProcess[str]:
    bash = shutil.which("bash")
    assert bash is not None, "bash is required to run a workflow step"
    return subprocess.run(  # noqa: S603  # nosec  # fixed argv, trusted workflow script
        [bash, "-e", "-c", script],
        cwd=tmp_path if cwd is None else cwd,
        env={**os.environ, **(env or {})},
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )


def _run_with_fake_uv(
    step: dict[str, Any],
    tmp_path: Path,
    *,
    output: str,
    exit_code: int,
    extra_env: dict[str, str] | None = None,
) -> tuple[subprocess.CompletedProcess[str], dict[str, str]]:
    bin_dir = tmp_path / "bin"
    _write_fake_uv(bin_dir)
    github_output = tmp_path / "github-output"
    github_output.write_text("", encoding="utf-8")
    summary = tmp_path / "summary"
    summary.write_text("", encoding="utf-8")
    env = {
        "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
        "UV_STUB_OUTPUT": output,
        "UV_STUB_EXIT": str(exit_code),
        "GITHUB_OUTPUT": str(github_output),
        "GITHUB_STEP_SUMMARY": str(summary),
        **(extra_env or {}),
    }
    completed = _run_script(str(step["run"]), tmp_path, env=env)
    outputs: dict[str, str] = {}
    for line in github_output.read_text(encoding="utf-8").splitlines():
        if "=" in line:
            key, value = line.split("=", 1)
            outputs[key] = value
    return completed, outputs


def _outputs(path: Path) -> dict[str, str]:
    if not path.exists():
        return {}
    outputs: dict[str, str] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        if "=" in line:
            key, value = line.split("=", 1)
            outputs[key] = value
    return outputs


def test_mutmut_selects_every_production_kernel_file() -> None:
    missing = [path for path in _kernel_production_files() if not _selected_for_mutation(path)]
    assert missing == []


def test_mutmut_still_excludes_kernel_tests_and_testing_infrastructure() -> None:
    for path in (
        "app/kernel/tests/test_catalog.py",
        "app/kernel/db/tests/test_migrations.py",
        "app/kernel/testing/fixtures.py",
    ):
        assert not _selected_for_mutation(path)


def test_mutmut_sandbox_copies_paths_the_selected_tests_open() -> None:
    copied = cast("list[str]", _mutmut_config()["also_copy"])
    for required in REQUIRED_SANDBOX_PATHS:
        assert required in copied, f"mutmut also_copy misses {required}"
    for entry in copied:
        assert (ROOT / entry).exists(), f"mutmut also_copy names a missing path: {entry}"


def test_mutmut_also_copy_order_creates_parent_directories(tmp_path: Path) -> None:
    sandbox = tmp_path / "sandbox"
    sandbox.mkdir()
    for entry in cast("list[str]", _mutmut_config()["also_copy"]):
        source = ROOT / entry
        destination = sandbox / entry
        if source.is_dir():
            destination.mkdir(parents=True, exist_ok=True)
        else:
            assert destination.parent.is_dir(), (
                f"mutmut copy2 would fail: {entry} comes before its parent directory"
            )
            destination.touch()


def test_mutmut_selection_skips_source_scanners_on_instrumented_sources() -> None:
    config = _mutmut_config()
    selection = cast("list[str]", config["pytest_add_cli_args_test_selection"])
    for test_file in (
        "app/kernel/tests/test_user_scoping_rule.py",
        "app/kernel/tests/test_import_boundaries.py",
    ):
        assert f"--deselect={test_file}" in selection
    assert not config.get("pytest_add_cli_args_stats_run")


def test_pick_slice_step_accepts_the_current_kernel_tree(tmp_path: Path) -> None:
    workflow = _load_yaml(MUTATION)
    step = _step(workflow, "mutation", "Pick this month's slice")
    env_file = tmp_path / "github-env"
    env_file.write_text("", encoding="utf-8")
    output = tmp_path / "github-output"
    output.write_text("", encoding="utf-8")
    summary = tmp_path / "summary"
    summary.write_text("", encoding="utf-8")
    completed = _run_script(
        str(step["run"]),
        tmp_path,
        cwd=ROOT,
        env={
            "REQUESTED_SLICE": "",
            "GITHUB_ENV": str(env_file),
            "GITHUB_OUTPUT": str(output),
            "GITHUB_STEP_SUMMARY": str(summary),
        },
    )
    assert completed.returncode == 0, completed.stdout + completed.stderr
    assert _outputs(output) == {"picked": "true"}
    exported = _outputs(env_file)
    assert exported["SLICE_NAME"]
    assert exported["SLICE_PATTERNS"]
    assert exported["SLICE_GREP"]


def test_rotation_slices_are_nonempty_and_fit_the_job_budget() -> None:
    rotation = json.loads(ROTATION.read_text(encoding="utf-8"))
    assert rotation
    assert [slice_["name"] for slice_ in rotation] == list(
        dict.fromkeys(slice_["name"] for slice_ in rotation)
    )
    for slice_ in rotation:
        assert slice_["mutants"] > 0, slice_["name"]
        assert 0 < slice_["predicted_minutes"] <= 40, slice_["name"]


def test_mutation_job_skips_report_guard_and_upload_when_pick_fails() -> None:
    workflow = _load_yaml(MUTATION)
    report = _step(workflow, "mutation", "Collect the mutation report")
    guard = _step(workflow, "mutation", "Guard")
    upload = _step(workflow, "mutation", "Upload the mutation report")
    assert "always()" in str(report.get("if"))
    assert "steps.pick.outputs.picked == 'true'" in str(report.get("if"))
    assert "steps.report.outputs.ready == 'true'" in str(guard.get("if"))
    assert "steps.report.outputs.ready == 'true'" in str(upload.get("if"))


def test_run_slice_failure_prints_earlier_log_context(tmp_path: Path) -> None:
    workflow = _load_yaml(MUTATION)
    step = _step(workflow, "mutation", "Run the slice")
    lines = [f"line {index:02d}" for index in range(2, 39)]
    output = "\n".join(["FIRST-DIAGNOSTIC", *lines, "LAST-DIAGNOSTIC"])
    completed, _ = _run_with_fake_uv(
        step,
        tmp_path,
        output=output,
        exit_code=2,
        extra_env={"SLICE_PATTERNS": "app.kernel.canon*"},
    )
    assert completed.returncode != 0
    combined = completed.stdout + completed.stderr
    assert "FIRST-DIAGNOSTIC" in combined
    assert "LAST-DIAGNOSTIC" in combined


def test_no_mutant_probe_accepts_the_nothing_matches_assert_and_marks_ready(
    tmp_path: Path,
) -> None:
    workflow = _load_yaml(MUTATION)
    step = _step(workflow, "untested", "Copy and generate, without testing a mutant")
    completed, outputs = _run_with_fake_uv(
        step,
        tmp_path,
        output="AssertionError: Filtered for specific mutants, but nothing matches",
        exit_code=1,
    )
    assert completed.returncode == 0, completed.stdout + completed.stderr
    assert outputs == {"ready": "true"}


def test_no_mutant_probe_rejects_a_statistics_failure(tmp_path: Path) -> None:
    workflow = _load_yaml(MUTATION)
    step = _step(workflow, "untested", "Copy and generate, without testing a mutant")
    completed, outputs = _run_with_fake_uv(
        step,
        tmp_path,
        output="failed to collect stats. runner returned 1",
        exit_code=1,
    )
    assert completed.returncode != 0
    combined = completed.stdout + completed.stderr
    assert "failed to collect stats" in combined
    assert "ready" not in outputs


def test_untested_followers_skip_until_the_previous_step_is_ready() -> None:
    workflow = _load_yaml(MUTATION)
    mapping = _step(workflow, "untested", "Map of functions without tests")
    upload = _step(workflow, "untested", "Upload the no-tests map")
    assert "always()" in str(mapping.get("if"))
    assert "steps.probe.outputs.ready == 'true'" in str(mapping.get("if"))
    assert "always()" in str(upload.get("if"))
    assert "steps.map.outputs.ready == 'true'" in str(upload.get("if"))


def test_map_step_reports_estimates_failure_output(tmp_path: Path) -> None:
    workflow = _load_yaml(MUTATION)
    step = _step(workflow, "untested", "Map of functions without tests")
    completed, outputs = _run_with_fake_uv(
        step,
        tmp_path,
        output="MUTMUT-STATS-ERROR",
        exit_code=2,
    )
    assert completed.returncode != 0
    combined = completed.stdout + completed.stderr
    assert "MUTMUT-STATS-ERROR" in combined
    assert "ready" not in outputs


def test_map_step_writes_the_map_and_marks_ready(tmp_path: Path) -> None:
    workflow = _load_yaml(MUTATION)
    step = _step(workflow, "untested", "Map of functions without tests")
    completed, outputs = _run_with_fake_uv(
        step,
        tmp_path,
        output=(
            "<no tests> app.kernel.canon.x_example__mutmut_1\n"
            "<no tests> app.kernel.canon.x_example__mutmut_2\n"
            "<no tests> app.kernel.canon.x_other__mutmut_1"
        ),
        exit_code=0,
    )
    assert completed.returncode == 0, completed.stdout + completed.stderr
    assert outputs == {"ready": "true"}
    assert (tmp_path / "no-tests.txt").read_text(encoding="utf-8").splitlines() == [
        "functions without tests: 2",
        "canon: 2",
    ]
