"""Load scenarios from YAML files or from the bundled presets."""

from __future__ import annotations

from importlib import resources
from pathlib import Path

import yaml
from pydantic import ValidationError

from agentchaos.scenarios.schema import Scenario


class ScenarioError(ValueError):
    """The scenario file is missing, is not YAML, or fails validation."""


def preset_names() -> list[str]:
    presets = resources.files("agentchaos.scenarios") / "presets"
    return sorted(entry.name[: -len(".yaml")] for entry in presets.iterdir() if entry.name.endswith(".yaml"))


def load_scenario(name_or_path: str | Path) -> Scenario:
    """`name_or_path` is a preset name (`flaky-ticketing`) or a path to a YAML file."""
    path = Path(name_or_path)
    if path.is_file():
        source, text = str(path), path.read_text(encoding="utf-8")
    else:
        preset = resources.files("agentchaos.scenarios") / "presets" / f"{name_or_path}.yaml"
        if not preset.is_file():
            raise ScenarioError(
                f"No scenario file or preset named {str(name_or_path)!r}. "
                f"Presets: {', '.join(preset_names())}"
            )
        source, text = f"preset {name_or_path}", preset.read_text(encoding="utf-8")
    return parse_scenario(text, source=source)


def parse_scenario(text: str, *, source: str = "scenario") -> Scenario:
    try:
        data = yaml.safe_load(text)
    except yaml.YAMLError as exc:
        raise ScenarioError(f"{source}: not valid YAML: {exc}") from exc
    if not isinstance(data, dict):
        raise ScenarioError(f"{source}: expected a mapping at the top level")
    try:
        return Scenario.model_validate(data)
    except ValidationError as exc:
        problems = "; ".join(
            f"{'.'.join(str(part) for part in error['loc']) or 'scenario'}: {error['msg']}"
            for error in exc.errors()
        )
        raise ScenarioError(f"{source}: {problems}") from exc
