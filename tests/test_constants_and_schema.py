"""Unit tests for canonical constants, JSON Schema, CI workflows, and Colab Studio notebook."""

from __future__ import annotations

import ast
import json
import os
import shutil
import subprocess
import sys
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
        "allow_missing_intro": True,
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
                "bgm_drop_s_en": 12.0,
                "bgm_drop_s_vi": 12.5,
                "bgm_swell_en": {"start_s": 5.0, "peak_s": 7.0, "hold_end_s": 9.0, "end_s": 11.5, "gain": 1.9},
                "visual_beats": [
                    {
                        "type": "archival_callout",
                        "file": "plate.jpg",
                        "skip_lut": True,
                        "transition": "dissolve",
                        "max_slow": 2.0,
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
    assert 'rclone copy "gdrive:" tools/' not in wf_text
    assert "rm -rf work/shared_core/00_TLabtool_Cinema_Factory_v7" in wf_text
    assert "enable_whisper_align" in wf_text
    assert "eval rclone" not in wf_text

    ci_text = CI_TEST_PATH.read_text(encoding="utf-8")
    assert "pytest" in ci_text


def test_all_staged_shims_resolve_factory_via_repo_root(tmp_path: Path):
    staged = tmp_path / "shared_core" / "00_TLabtool_Cinema_Factory_v7"
    staged.mkdir(parents=True)
    cli_shims = (
        "preflight_check.py",
        "postrender_audit.py",
        "multiplatform_packager.py",
        "sync_share_core_selective.py",
        "render_episode_v7_template.py",
        "remaster_s1_universal_v7.py",
        "stitch_season_marathon.py",
    )
    env = os.environ.copy()
    env.pop("PYTHONPATH", None)
    env["TLABTOOL_REPO_ROOT"] = str(REPO_ROOT)

    for name in cli_shims:
        dst = staged / name
        shutil.copy2(REPO_ROOT / "scripts" / name, dst)
        res = subprocess.run(
            [sys.executable, str(dst), "--help"],
            cwd=str(tmp_path),
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        assert res.returncode == 0, f"Staged shim {name} failed: {res.stderr}"

    # Module shim whisper_aligner.py must also import cleanly from staged dir
    wa_dst = staged / "whisper_aligner.py"
    shutil.copy2(REPO_ROOT / "scripts" / "whisper_aligner.py", wa_dst)
    res_wa = subprocess.run(
        [sys.executable, "-c", f"import sys; sys.path.insert(0, r'{staged}'); import whisper_aligner; assert callable(whisper_aligner.write_srt)"],
        cwd=str(tmp_path),
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    assert res_wa.returncode == 0, f"Staged whisper_aligner.py failed: {res_wa.stderr}"


def test_remaster_and_marathon_use_shared_constants_and_no_popen_deadlock():
    from factory import marathon, remaster_s1

    assert remaster_s1.BLACKLIST == set(C.BLACKLIST_ASSETS)
    assert remaster_s1.MIN_TRIM_RULES == dict(C.MIN_TRIM_RULES)
    assert marathon.OUTRO_DURATION_S == C.OUTRO_DEFAULT_DUR_S
    s3 = marathon.SEASON_CATALOG["season_3"]
    assert s3["output_prefix"] == "TLabtool_Season3_Complete_The_Code_Of_Life"
    assert s3["folder_root_id"]
    assert len(s3["episodes"]) == 5
    assert [e["key"] for e in s3["episodes"]] == [
        "Ep18_Pasteur",
        "Ep19_Darwin",
        "Ep20_Mendel",
        "Ep21_Morgan",
        "Ep22_Franklin",
    ]
    for mod_name in ("renderer.py", "remaster_s1.py"):
        src = (REPO_ROOT / "factory" / mod_name).read_text(encoding="utf-8")
        tree = ast.parse(src)
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "Popen":
                for kw in node.keywords:
                    if kw.arg == "stderr":
                        assert "PIPE" not in ast.unparse(kw.value), f"Deadlock risk: Popen(stderr=PIPE) in {mod_name}"
