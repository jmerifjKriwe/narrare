"""Write only a validated, explicitly redacted projection of one local run."""

from __future__ import annotations

import hashlib
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import cast

from . import contract as c
from .validate import InvalidRecordError, has_secret, publish_label, read_checked, validate

published_dir = Path("docs/superpowers/reports/ai-eval/published")


class ExportWriteError(ValueError):
    """Stable failure for callers; never include underlying filesystem paths."""

    exit_code = 3


def export(
    record_path: Path,
    *,
    datasets_root: Path,
    publish_model: str | None = None,
    publish_facts: dict[str, str] | None = None,
    out_dir: Path = published_dir,
) -> Path:
    checked, raw = read_checked(record_path, datasets_root=datasets_root, channel="local")
    if checked.problems:
        problems = ", ".join(checked.problems)
        if has_secret(record_path.name) or any(p.startswith("secret:") for p in checked.problems):
            raise InvalidRecordError(problems)
        raise ValueError(f"{record_path.name}: {problems}")
    record = cast("c.RunRecord", raw)
    model = record["model"]
    facts = publish_facts or {}
    if facts.keys() - set(c.MODEL_FACTS[2:]):
        raise InvalidRecordError("invalid_label:model.<field>")
    labels = facts if publish_model is None else {**facts, "id": publish_model}
    for key, label in labels.items():
        if has_secret(label):
            raise InvalidRecordError(f"secret:model.{key}")
        if not publish_label(label):
            raise InvalidRecordError(f"invalid_label:model.{key}")
    projection: dict[str, object] = {
        key: value for key, value in record.items() if key not in ("note", "compatibility_key")
    }
    projection["model"] = {
        "provider_kind": model["provider_kind"],
        "id": publish_model or "sha256:" + hashlib.sha256(model["id"].encode()).hexdigest()[:12],
        "facts_sha256": c.model_facts_sha256(model),
        **facts,
    }
    for group in ("settings", "environment"):
        projection[group] = {k: v for k, v in record[group].items() if k != "origin"}
    projection["public_key"] = c.public_key(projection)
    result = validate(projection, datasets_root=datasets_root, channel="published")
    if result.problems:
        raise InvalidRecordError(", ".join(result.problems))
    target = out_dir / f"{record_path.stem}.public.json"
    try:
        out_dir.mkdir(parents=True, exist_ok=True)
        if target.is_symlink():
            raise ValueError(f"{record_path.name}: unsafe_output:$")
        # Replace the directory entry, never truncate an existing (possibly linked) file.
        with NamedTemporaryFile(dir=out_dir, delete_on_close=False) as stream:
            stream.write(c.canonical_json(projection))
            stream.close()
            Path(stream.name).replace(target)
        return target
    except OSError:
        raise ExportWriteError("export_write_failed") from None
