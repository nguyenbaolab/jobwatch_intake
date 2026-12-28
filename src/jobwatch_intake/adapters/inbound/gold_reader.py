"""Layer: adapters.inbound.
Role: Read a directory of gold-label files into GoldLabel objects, reporting every bad file.
Depends on: the standard library, pydantic, domain, and the inbound DTO.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

from pydantic import ValidationError

from jobwatch_intake.adapters.inbound.dto import GoldLabelFileDTO
from jobwatch_intake.domain.gold_label import GoldLabel, InvalidGoldLabel


class GoldReadError(Exception):
    """The label directory cannot be scored. The command stops."""


@dataclass(frozen=True)
class LabelCheck:
    files: int
    labels: tuple[GoldLabel, ...]
    errors: tuple[str, ...]  # one per bad file


def check_gold_labels(directory: Path) -> LabelCheck:
    if not directory.is_dir():
        raise GoldReadError(f"Label directory does not exist: {directory}")
    paths = sorted(directory.glob("*.json"))
    labels: list[GoldLabel] = []
    errors: list[str] = []
    for path in paths:
        try:
            labels.append(_read_one(path))
        except GoldReadError as exc:
            errors.append(str(exc))
    return LabelCheck(len(paths), tuple(labels), tuple(errors))


def read_gold_labels(directory: Path) -> list[GoldLabel]:
    """Every label, or GoldReadError naming every bad file. A partial set is never scored."""
    check = check_gold_labels(directory)
    if check.errors:
        raise GoldReadError("\n".join(check.errors))
    return list(check.labels)


def _read_one(path: Path) -> GoldLabel:
    try:
        # utf-8-sig: some Windows editors start the file with a byte order mark.
        text = path.read_text(encoding="utf-8-sig")
    except (OSError, UnicodeDecodeError) as exc:
        raise GoldReadError(f"Could not read {path}: {exc}") from exc
    try:
        payload = json.loads(text)
    except (json.JSONDecodeError, RecursionError) as exc:
        raise GoldReadError(f"Invalid JSON in {path.name}: {exc}") from exc
    if isinstance(payload, dict):
        # The line that lets an editor check the file against schemas/gold_label.schema.json.
        payload.pop("$schema", None)
    try:
        label = GoldLabelFileDTO.model_validate(payload).to_domain()
    except ValidationError as exc:
        raise GoldReadError(f"Invalid gold label {path.name}: {_shape(exc)}") from exc
    except InvalidGoldLabel as exc:
        raise GoldReadError(f"Invalid gold label {path.name}: {exc}") from exc
    # The file name is the job_id, so two files can never label the same posting.
    if path.stem != label.job_id:
        raise GoldReadError(
            f"{path.name}: file name is '{path.stem}' but job_id is '{label.job_id}'"
        )
    return label


def _shape(exc: ValidationError) -> str:
    parts: list[str] = []
    for err in exc.errors():
        field = ".".join(str(part) for part in err["loc"]) or "(whole file)"
        parts.append(f"{field}: {err['msg']}")
    return "; ".join(parts)
