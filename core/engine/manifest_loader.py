import importlib.util
import os
import re
from dataclasses import dataclass
from pathlib import Path
from types import ModuleType

import yaml

from core.schemas.event import IDENTIFIER
from core.schemas.manifest import UseCaseManifest

DEFAULT_PACKS_DIR = Path(__file__).resolve().parents[2] / "packs"


# A loaded use case: validated manifest, prompts and optional rules module.
@dataclass(frozen=True)
class Pack:
    manifest: UseCaseManifest
    system_prompt: str
    extraction_prompt: str | None
    workflow: ModuleType | None = None


# Read packs/<id>/, validate it and apply per-deployment model overrides.
def load_pack(use_case_id: str, packs_dir: Path | str | None = None) -> Pack:
    if not re.match(IDENTIFIER, use_case_id):
        raise ValueError(f"invalid use_case_id: {use_case_id!r}")
    root = Path(packs_dir or os.getenv("PACKS_DIR") or DEFAULT_PACKS_DIR) / use_case_id
    manifest = UseCaseManifest.model_validate(yaml.safe_load((root / "manifest.yaml").read_text()))
    if manifest.use_case_id != use_case_id:
        raise ValueError(f"manifest id {manifest.use_case_id!r} does not match folder {use_case_id!r}")

    # Deployment-level model overrides (e.g. regional inference profile ids).
    overrides = {
        field: os.environ[env]
        for field, env in (
            ("primary_model_id", "PRIMARY_MODEL_ID"),
            ("extraction_model_id", "EXTRACTION_MODEL_ID"),
        )
        if os.getenv(env)
    }
    if overrides:
        manifest = manifest.model_copy(update={"model": manifest.model.model_copy(update=overrides)})

    def inside(relative: str) -> Path:
        path = (root / relative).resolve()
        if not path.is_relative_to(root.resolve()):
            raise ValueError(f"path escapes the pack: {relative}")
        return path

    def read(relative: str) -> str:
        return inside(relative).read_text()

    workflow = None
    if manifest.workflow:
        spec = importlib.util.spec_from_file_location(f"pack_{use_case_id}_workflow", inside(manifest.workflow))
        workflow = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(workflow)

    return Pack(
        manifest=manifest,
        workflow=workflow,
        system_prompt=read(manifest.system_prompt),
        extraction_prompt=read(manifest.extraction_prompt) if manifest.extraction_prompt else None,
    )
