---
name: tlabtool-cinema-factory
description: >-
  Canonical workflow and creative standard (v13.0 Git-First Zero-Drift Cinema Prestige) for TLabtool bilingual
  (EN/VI) documentary production. Technical schemas, thresholds, and blacklists live in Git (`factory/`).
  Activate for any Tap_XX_*, Ep*, Share_Core_TLabtool, video script, Drive, or CI/CD task.
---

# TLabtool Cinema Factory Standard (v13.0 Git-First)

## 1. Single Source of Truth & Role Split
- **Factory Code & Technical Rules live in Git** (`trungyds16-coder/video_AI_tlabtool` & mirror `tlabtool-dev/video_AI_trungyds16`):
  - Thresholds, 13-item blacklist, trim rules, Drive IDs -> `factory/constants.py`
  - Manifest structure & types -> `factory/schema/episode.schema.json`
  - Enforcement -> `python -m factory.validator --fix --strict` (Pre-Flight) & `python -m factory.auditor` (Post-Render)
  - Reusable Colab tool -> `notebooks/TLabtool_Episode_Studio.ipynb`
- **Clear Role Split:**
  - **Gemini Web / Task:** Content ONLY — Gate 1 bilingual script, Gate 2 asset research/URLs, `episode.json` data, QC copy. NEVER rewrite factory `.py` scripts or make `>= 3` sequential Drive write calls (use `TLabtool_Episode_Studio.ipynb` or 1 `rclone` batch).
  - **Antigravity:** Engineering ONLY — maintain Git `factory/`, run `pytest` + local `factory.validator --fix --strict`, batch `rclone` syncs, and CI workflows.
- **Never** read `_Archive_Legacy` or `_backup_v1/`, and **never** combine `--drive-shared-with-me` with `--drive-root-folder-id`.

## 2. Clean 4-Part Episode Layout (Tap_23+)
```text
Tap_XX_Topic_Name/
├── episode.json        # Single manifest validated by episode.schema.json (zero per-episode .py shims!)
├── assets/             # All portraits, plates, maps, AI clips (*_nologo.mp4), local BGM/SFX/Foley
├── voice/
│   ├── en/             # s01_en.mp3, ... (+ optional timestamps_en.json)
│   └── vi/             # s01_vi.mp3, ... (+ optional timestamps_vi.json)
└── output/             # Rendered Full EN/VI, Full_Audio_VI.mp3, SRTs, Shorts/, QC_Contact_Sheet.jpg, AUDIT_REPORT_v11.md
```
*(Legacy `Tap_01`–`Tap_22` folders with `manifest.json`/`code/`/`images/` remain 100% supported via `factory/episode_adapter.py`.)*

## 3. Mandatory 6-Gate Workflow (Stop & Wait at Gates 1–3)
| Gate | Deliverable | Hard Stop / Pass Criterion |
| :--- | :--- | :--- |
| **Gate 1 — Script** | Complete EN/VI script built around **1 central psychological conflict**, alternating 18–25w atmospheric sentences with 4–8w punchlines, plus `1.5–2.5s` silence beats and `bgm_drop` climaxes. | **STOP** and wait for user approval. |
| **Gate 2 — Assets** | Check `BROLL_USAGE_LEDGER.json` (3-episode cooldown) and `Share_Core_TLabtool` first. Provide verified Pexels links/search URLs (never guessed IDs) + fill data dicts in `TLabtool_Episode_Studio.ipynb`. | **STOP** and wait for user confirmation in Drive. |
| **Gate 3 — Visuals & Demo** | Render maps (verified parchment/Natural Earth, never hardcoded polygons; `skip_lut: true` + `ink_bloom`), `doc_macro` scans (`skip_lut: true`), frameless 2.5D portraits (Zero-Gold-Border, rich backdrop, mandatory `credit`), crop ALL Gemini AI clips (`crop=1780:1001:0:0,scale=1920:1080` -> `*_nologo.mp4`), build prebuilt Intro EN/VI (`drift <= 1.5s`), output 1-page QC contact sheet + 45–85s demo. | **STOP** and wait for user approval. |
| **Gate 4 — Voice Sync** | Generate Studio **Orus** voices (no `edge-tts`/`gTTS` fallback) paired via `assemble_studio_voice_paired()` (`abs(dur_en - dur_vi) < 0.05s`) into `voice/en/` and `voice/vi/`. | Valid stereo MP3s + timestamps; `drift <= 1.5s`. |
| **Gate 5 — Pre-Flight & CI** | Run `python -m factory.validator --episode_dir <dir> --shared_core_dir <core> --fix --strict` -> **0 WARN \| 0 FAIL**. Print Self-Audit Sign-Off block, then dispatch `video_AI.yml` (split waves across both repos; never same episode on both). | Exit code `0` (`0 WARN \| 0 FAIL`). |
| **Gate 6 — Post-Render QC** | CI runs `factory.packager` + `factory.auditor` automatically and uploads `AUDIT_REPORT_v11.md` + `QC_Contact_Sheet.jpg`. Inspect contact sheet visually before YouTube `Public`. | `AUDIT_REPORT_v11.md = PASS` + human QC OK. |

## 4. Cinema Prestige & YouTube Essentials
- **Visual Craft:** Frameless `portrait_25d` + Split Editorial Side Panel, streaming `doc_macro` (`foley_paper_quill.mp3`), native `kinetic_quote`/`archival_callout`/`split_timeline`, Kodak 2383 LUT (skipped on maps/scans), zero gold rectangle frames, zero `#000000` empty text backgrounds, zero `-stream_loop -1` on video.
- **Audio Craft:** BBC Horizon `-16 LUFS` voice, BGM `2.5 kHz` vocal pocket, Oppenheimer Hard-Mute (`0.18s` ramp + `48 Hz` sub-bass), Universal Season 2+ Outro (`TLabtool_Cinema_Outro_Mute.mp4` + `bgm_outro_serene.mp3`) on Full 16:9 ONLY (never on Shorts/Trailers).
- **YouTube Guard:** Filter protected app names (`GeoSolver`, `CAD Math Studio`, `Click and See`, `Word Highlighter`, `FunClassroom`, `WebDesk`) on `TITLE` only (never `description`). Schedule: Full EN Sat 22:30 ICT, Shorts EN daily 22:00 ICT.

## 5. Mandatory AI Self-Audit Sign-Off (Print Before Drive Sync or CI)
```text
[TLABTOOL v13.0 ZERO-DRIFT SELF-AUDIT SIGN-OFF]
- Episode: <Tap_XX_Name> | Layout: <v2 | legacy> | Target CI Repo: <trungyds16-coder/video_AI_tlabtool | tlabtool-dev/video_AI_trungyds16>
- Gates: [G1: PASS] [G2: PASS] [G3: PASS] [G4: PASS] | Intro EN/VI drift <= 1.5s | Prebuilt Intro + Outro verified
- Validator: python -m factory.validator --episode_dir <dir> --shared_core_dir <core> --fix --strict -> 0 WARN | 0 FAIL
```
