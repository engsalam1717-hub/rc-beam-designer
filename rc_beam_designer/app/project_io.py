"""Save and open project files (JSON, extension .rcbeam)."""

from __future__ import annotations

import copy
import json
import os
from dataclasses import asdict, astuple, dataclass, field, fields
from pathlib import Path
from typing import Any

from rc_beam_designer.integrations.model_check import LoadInfo, SeismicDirection
from rc_beam_designer.models.beam import (
    BeamDemands,
    BeamModel,
    BeamType,
    BeamZone,
    DesignSettings,
    LegRule,
    MaterialProps,
    ProjectMeta,
    RebarRule,
    ReinforcementLayout,
    SectionGeometry,
    StationResult,
)

FORMAT = "rc-beam-designer"
VERSION = 1
EXTENSION = ".rcbeam"


class ProjectFileError(RuntimeError):
    pass


@dataclass
class ProjectData:
    meta: ProjectMeta = field(default_factory=ProjectMeta)
    settings: DesignSettings = field(default_factory=DesignSettings)
    beams: list[BeamModel] = field(default_factory=list)
    combos: list[str] = field(default_factory=list)
    model_file: str = ""
    types: list[BeamType] = field(default_factory=list)
    loads: LoadInfo | None = None  # None: imported before the program kept them


def _build(cls: type, data: dict[str, Any]) -> Any:
    known = {f.name for f in fields(cls)}
    return cls(**{k: v for k, v in data.items() if k in known})


def _beam_to_dict(beam: BeamModel) -> dict[str, Any]:
    data = {f.name: getattr(beam, f.name) for f in fields(beam) if f.name != "stations"}
    for name in ("geometry", "materials", "demands", "imported_materials"):
        data[name] = asdict(data[name]) if data[name] else None
    data["zones"] = [asdict(z) for z in beam.zones]
    data["stations"] = [list(astuple(s)) for s in beam.stations]  # rows, to keep the file small
    return data


def _beam_from_dict(data: dict[str, Any]) -> BeamModel:
    data = dict(data)
    data["geometry"] = _build(SectionGeometry, data["geometry"])
    data["materials"] = _build(MaterialProps, data["materials"])
    imported = data.get("imported_materials")
    data["imported_materials"] = _build(MaterialProps, imported) if imported else copy.copy(data["materials"])
    data["demands"] = _build(BeamDemands, data["demands"])
    data["stations"] = [StationResult(*row) for row in data["stations"]]
    data["zones"] = [
        BeamZone(z["name"], _build(BeamDemands, z["demands"]), _build(ReinforcementLayout, z["reinforcement"]))
        for z in data["zones"]
    ]
    data["start_m"], data["end_m"] = tuple(data["start_m"]), tuple(data["end_m"])
    return _build(BeamModel, data)


def _settings(data: dict[str, Any]) -> DesignSettings:
    settings = _build(DesignSettings, data)
    if "rules" in data:
        settings.rules = [_build(RebarRule, rule) for rule in data["rules"]]
    if "leg_rules" in data:
        settings.leg_rules = [_build(LegRule, rule) for rule in data["leg_rules"]]
    return settings


def _loads(data: dict[str, Any] | None) -> LoadInfo | None:
    if not data:
        return None
    info = _build(LoadInfo, data)
    info.seismic = [_build(SeismicDirection, d) for d in info.seismic]
    return info


def save(path: Path, project: ProjectData) -> None:
    content = {
        "format": FORMAT,
        "version": VERSION,
        "meta": asdict(project.meta),
        "settings": asdict(project.settings),
        "combos": project.combos,
        "model_file": project.model_file,
        "types": [asdict(t) for t in project.types],
        "loads": asdict(project.loads) if project.loads else None,
        "beams": [_beam_to_dict(b) for b in project.beams],
    }
    # Write beside the target first, so a failure cannot damage the old file.
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(json.dumps(content, ensure_ascii=False), encoding="utf-8")
    os.replace(temporary, path)


def load(path: Path) -> ProjectData:
    try:
        content = json.loads(path.read_text(encoding="utf-8"))
        if content["format"] != FORMAT:
            raise ProjectFileError("This is not an RC Beam Designer project.")
        if content["version"] > VERSION:
            raise ProjectFileError("This project was saved by a newer version of the program.")
        return ProjectData(
            meta=_build(ProjectMeta, content["meta"]),
            settings=_settings(content["settings"]),
            beams=[_beam_from_dict(b) for b in content["beams"]],
            combos=list(content["combos"]),
            model_file=content["model_file"],
            types=[_build(BeamType, t) for t in content.get("types", [])],
            loads=_loads(content.get("loads")),
        )
    except (ValueError, KeyError, TypeError, IndexError) as exc:
        raise ProjectFileError(f"The project file is damaged or not valid: {exc}") from exc


def save_types(path: Path, types: list[BeamType]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps([asdict(t) for t in types], ensure_ascii=False, indent=1), encoding="utf-8")


def load_types(path: Path) -> list[BeamType]:
    """The saved table, or an empty one if there is none."""
    if not path.exists():
        return []
    try:
        return [_build(BeamType, t) for t in json.loads(path.read_text(encoding="utf-8"))]
    except (ValueError, TypeError) as exc:
        raise ProjectFileError(f"The saved beam types are not valid: {exc}") from exc
