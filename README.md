# TLabtool Cinema Factory (v13.0 Git-First Industrial Assembly Line)

Single Source of Truth for TLabtool bilingual (EN/VI) documentary video rendering, validation, multi-platform packaging (16:9 Full EN/VI + 9:16 Shorts), and automated post-render auditing.

## Architecture (4 Pillars)

1. **Git as Single Source of Truth (`factory/`):**
   - Production CI (`.github/workflows/video_AI.yml`) runs pinned Git code (`python3 -m factory.*`) and pinned Kodak 2383 LUT (`factory/assets/tlabtool_warm_obsidian_35mm.cube`). It **never** pulls `.py` scripts from Google Drive.
   - Clean 4-part episode layout for `Tap_23+` (`episode.json`, `assets/`, `voice/{en,vi}/`, `output/`) with zero per-episode Python shims.
   - Full backward compatibility for `Tap_01`–`Tap_22` (`manifest.json`, `images/`, `code/`, `remaster_config.json`, Season Marathons) via `factory/episode_adapter.py` and `scripts/*.py`.
2. **Unified Thresholds & Automated Smoke Test (`factory/constants.py` + `ci_test.yml`):**
   - Pre-Flight (`validator.py`), Renderer (`renderer.py`), Packager (`packager.py`), and Post-Render Audit (`auditor.py`) import all limits from `factory/constants.py`.
   - Pre-Flight fails fast (`< 5s`) if prebuilt EN/VI intro drift exceeds `1.5s`; Renderer auto-locks every intro & scene to `slot_dur = max(dur_en, dur_vi)`.
   - Every push runs `ci_test.yml` (`pytest` unit tests + real FFmpeg synthetic E2E smoke test).
3. **Executable Schema & Slim Docs (`factory/schema/episode.schema.json` + `docs/`):**
   - Technical rules are enforced by JSON Schema + `factory.validator`, keeping `docs/SKILL.md` and `docs/GEMINI.md` concise and drift-free.
4. **One Permanent Studio Notebook (`notebooks/TLabtool_Episode_Studio.ipynb`):**
   - Reusable Colab studio for asset staging, Gemini logo cropping, paired voice sync, QC contact sheets, and pinned Git Pre-Flight validation.

## Quick Commands

```bash
# Strict Pre-Flight validation (local / Colab before CI)
python -m factory.validator --episode_dir path/to/Tap_23 --shared_core_dir path/to/Share_Core --fix --strict

# Render episode (supports both episode.json and legacy manifest.json)
python -m factory.renderer --episode_dir path/to/Tap_23 --share_core_dir path/to/Share_Core --draft

# Multi-platform package (Full VI mux + 9:16 Shorts)
python -m factory.packager --episode_dir path/to/Tap_23 --mode full_en_vi_shorts --shorts_count 3

# Post-render audit
python -m factory.auditor --output_dir path/to/Tap_23/output --episode_name Tap_23

# Run full unit + real FFmpeg E2E smoke test suite
pytest -v
```
