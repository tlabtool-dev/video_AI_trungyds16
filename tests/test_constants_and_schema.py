"""Unit tests for canonical constants, JSON Schema, CI workflows, and Colab Studio notebook."""

from __future__ import annotations

import ast
import json
from pathlib import Path

from jsonschema import Draft202012Validator
import pytest

from factory import constants as C
from factory.episode_adapter import PACKAGE_ASSETS_DIR

REPO_ROOT = Path(__file__).resolve().parent.parent
SCHEMA_PATH = REPO_ROOT / "factory" / "schema" / "episode.schema.json"
TEMPLATE_PATH = REPO_ROOT / "templates" / "episode.template.json"
NOTEBOOK_PATH = REPO_ROOT / "notebooks" / "TLabtool_Episode_Studio.ipynb"
WORKFLOW_PATH = REPO_ROOT / ".github" / "workflows" / "video_AI.yml"
CI_TEST_PATH = REPO_ROOT / ".github" / "workflows" / "ci_test.yml"


def _load_validator() -> Draft202012Validator:
    schema = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
    Draft202012Validator.check_schema(schema)
    return Draft202012Validator(schema)


def test_constants_invariants_and_pinned_lut():
    assert len(C.BLACKLIST_ASSETS) == 13
    assert C.INTRO_DRIFT_WARN_S < C.INTRO_DRIFT_FAIL_S <= C.FINAL_AV_DRIFT_MAX_S
    assert C.VOICE_DRIFT_WARN_S < C.VOICE_DRIFT_FAIL_S
    assert C.INTRO_SYNC_TOLERANCE_S < C.INTRO_DRIFT_WARN_S
    assert C.SCENE_SYNC_TOLERANCE_S < C.FINAL_AV_DRIFT_MAX_S
    lut = PACKAGE_ASSETS_DIR / C.DEFAULT_LUT_FILE
    assert lut.is_file() and lut.stat().st_size > 100_000


def test_template_manifest_passes_schema():
    validator = _load_validator()
    tpl = json.loads(TEMPLATE_PATH.read_text(encoding="utf-8"))
    errors = list(validator.iter_errors(tpl))
    assert errors == []


def test_schema_accepts_tap21_legacy_style_fields():
    validator = _load_validator()
    sample = {
        "episode_id": "Tap_21_Thomas_Hunt_Morgan",
        "season": "Season_III",
        "version": "12.1-cinema-director-lock",
        "outro": {"video_file": C.DEFAULT_OUTRO_VIDEO, "bgm_file": C.DEFAULT_OUTRO_BGM, "duration_s": 24.0},
        "scenes": [
            {
                "id": "s00",
                "is_prebuilt_intro": True,
                "file_en": "ep21_intro_en.mp4",
                "file_vi": "ep21_intro_vi.mp4",
            },
            {
                "id": "s01",
                "bgm": "bgm_test.mp3",
                "foley_lufs": -31.0,
                "visual_beats": [
                    {
                        "type": "archival_callout",
                        "file": "plate.jpg",
                        "skip_lut": True,
                        "transition": "dissolve",
                        "callouts": [
                            {"x": 0.36, "y": 0.72, "ty": 0.36, "label_en": "Bottles", "label_vi": "Chai"}
                        ],
                        "sfx_cues": [
                            {"file": "foley_train.mp3", "offset_s": 0.6, "vol_db": -4.5, "dur_s": 4.5, "trim_start_s": 2.0}
                        ],
                    }
                ],
            },
        ],
    }
    assert list(validator.iter_errors(sample)) == []


@pytest.mark.parametrize(
    "mutator",
    [
        lambda d: d.pop("episode_id"),
        lambda d: d["scenes"].clear(),
        lambda d: d["scenes"][0].pop("file_vi"),
        lambda d: d["scenes"][1].pop("bgm"),
        lambda d: d["scenes"][1]["visual_beats"][0].update({"type": "hologram_99d"}),
        lambda d: d["scenes"][1]["visual_beats"][0].update({"transition": "star_wipe"}),
        lambda d: d["scenes"][1]["visual_beats"][0].update({"max_dur_s": 1.0}),
        lambda d: d["scenes"][1]["visual_beats"][0].update({"start_s_en": -3.0}),
    ],
)
def test_schema_rejects_invalid_manifests(mutator):
    validator = _load_validator()
    tpl = json.loads(TEMPLATE_PATH.read_text(encoding="utf-8"))
    mutator(tpl)
    errors = list(validator.iter_errors(tpl))
    assert len(errors) >= 1


def test_colab_studio_notebook_valid_and_parseable():
    nb = json.loads(NOTEBOOK_PATH.read_text(encoding="utf-8"))
    assert nb["nbformat"] == 4
    code_cells = [c for c in nb["cells"] if c["cell_type"] == "code"]
    assert len(code_cells) >= 5
    for cell in code_cells:
        src = "".join(cell["source"])
        ast.parse(src)


def test_workflows_are_git_first_and_valid():
    wf_text = WORKFLOW_PATH.read_text(encoding="utf-8")
    assert "python3 -m factory.validator" in wf_text
    assert "python3 -m factory.renderer" in wf_text
    assert "python3 -m factory.packager" in wf_text
    assert '"factory.auditor"' in wf_text or "python3 -m factory.auditor" in wf_text
    assert "FACTORY_V7_FOLDER_ID" not in wf_text
    assert "rclone copy \"gdrive:\" tools/" not in wf_text

    ci_text = CI_TEST_PATH.read_text(encoding="utf-8")
    assert "pytest" in ci_text
