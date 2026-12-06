"""
TLabtool Cinema Factory — Canonical Single Source of Truth Constants.

All Pre-Flight (`validator.py`), Renderer (`renderer.py`), Packager (`packager.py`),
and Post-Render Audit (`auditor.py`) thresholds, blacklists, trim rules, geometry specs,
and Google Drive asset IDs MUST be imported from this module.
"""

from __future__ import annotations

FACTORY_VERSION = "13.0.0"
FACTORY_DISPLAY_LABEL = "v13.0 Git-First Zero-Drift Cinema Prestige"

# ---------------------------------------------------------------------------
# Video Geometry & Frame Rate
# ---------------------------------------------------------------------------
FULL_WIDTH = 1920
FULL_HEIGHT = 1080
DRAFT_WIDTH = 1280
DRAFT_HEIGHT = 720
LETTERBOX_BAR_PX = 54
DRAFT_LETTERBOX_BAR_PX = 36

TARGET_FPS = 24
FPS_MIN = 23.9
FPS_MAX = 24.1

# ---------------------------------------------------------------------------
# Vertical Shorts / Reels Geometry & Duration
# ---------------------------------------------------------------------------
SHORT_WIDTH = 1080
SHORT_HEIGHT = 1920
DRAFT_SHORT_WIDTH = 720
DRAFT_SHORT_HEIGHT = 1280
SHORT_MIN_WIDTH = 540
SHORT_MIN_HEIGHT = 960
SHORT_MIN_DUR_S = 5.0
SHORT_DEFAULT_MAX_DUR_S = 58.0
SHORT_YT_CAP_S = 60.5
SHORT_REELS_MAX_DUR_S = 89.5

# ---------------------------------------------------------------------------
# Audio & Mastering Standards
# ---------------------------------------------------------------------------
AUDIO_CHANNELS = 2
AUDIO_MIN_SAMPLE_RATE = 44100
VOICE_LUFS = -16.0
FOLEY_DEFAULT_LUFS = -25.0
OUTRO_DEFAULT_DUR_S = 24.0
DEFAULT_ACT_XFADE_S = 0.85

# ---------------------------------------------------------------------------
# Zero-Drift Timing & Sync Thresholds (Shared: Validator <-> Renderer <-> Auditor)
# ---------------------------------------------------------------------------
# Pre-built intro EN vs VI drift: fail early in Pre-Flight BEFORE 2h CI render!
INTRO_DRIFT_WARN_S = 0.5
INTRO_DRIFT_FAIL_S = 1.5
# Auto-pad tolerance inside renderer.py so rendered EN & VI scenes stay locked
INTRO_SYNC_TOLERANCE_S = 0.15
SCENE_SYNC_TOLERANCE_S = 0.20

# Per-scene EN vs VI voice track drift
VOICE_DRIFT_WARN_S = 1.5
VOICE_DRIFT_FAIL_S = 5.0

# Final EN vs VI full-video duration drift (Post-Render Audit & Packager mux)
FINAL_AV_DRIFT_MAX_S = 2.0

# Shared Visual Master 1x reuse threshold
SHARED_VISUAL_DRIFT_MAX_S = 0.08

# Beat timing & duration guards
BEAT_MIN_GAP_S = 2.0
BEAT_MIN_MAX_DUR_S = 2.0
BEAT_SCENE_END_MARGIN_S = 1.5
VIDEO_BEAT_MIN_DUR_S = 1.5
PURE_VIDEO_BUFFER_S = 2.0
TRANS_INK_BLOOM_S = 1.05
TRANS_DISSOLVE_S = 0.65

# ---------------------------------------------------------------------------
# Post-Render Anomaly Detection Thresholds
# ---------------------------------------------------------------------------
SILENCE_DETECT_MIN_S = 6.0
SILENCE_DETECT_DB = -50.0
BLACK_DETECT_MIN_S = 3.0
BLACK_DETECT_PIX_TH = 0.05
ANOMALY_EDGE_MARGIN_S = 5.0

# ---------------------------------------------------------------------------
# Asset Quality, Cinema Craft & Structural Guardrails
# ---------------------------------------------------------------------------
VIDEO_EXTS = frozenset({".mp4", ".mov", ".mkv", ".webm", ".avi"})
IMAGE_EXTS = frozenset({".jpg", ".jpeg", ".png", ".webp", ".bmp", ".tif", ".tiff"})
AUDIO_EXTS = frozenset({".mp3", ".wav", ".m4a", ".aac", ".flac", ".ogg"})

ELASTIC_TYPES = frozenset({
    "image",
    "portrait_25d",
    "manuscript_25d",
    "title_card",
    "kinetic_quote",
    "archival_callout",
    "split_timeline",
})

BEAT_TYPES = frozenset({
    "video",
    "image",
    "portrait_25d",
    "manuscript_25d",
    "title_card",
    "kinetic_quote",
    "archival_callout",
    "split_timeline",
})

TRANSITION_TYPES = frozenset({"dissolve", "ink_bloom", "cut", "fade"})

# Canonical 13-item banned asset list
BLACKLIST_ASSETS = frozenset({
    "broll_forge_fire.mp4",
    "broll_leaf_droplets_macro.mp4",
    "broll_finch_bird_slowmo.mp4",
    "broll_forest_stream_rocks_4k_dup.mp4",
    "broll_rain_city_street.mp4",
    "03_spacetime_mesh_3d.mp4",
    "04_prime_constellation_3d.mp4",
    "05_platonic_symmetry_3d.mp4",
    "sim_s3_02_dna_photo51_xray_matchcut.mp4",
    "16_dna_double_helix_3d.mp4",
    "18_tree_of_life_evolution_3d.mp4",
    "foley_space_bigbang_drone.mp3",
    "foley_electric_hum.mp3",
})

MIN_TRIM_RULES = {
    "broll_earth_night_iss.mp4": 7.0,
}

GENERIC_MOOD_KEYWORDS = (
    "rain",
    "candle",
    "ocean_waves",
    "mist",
    "forest_road",
    "foggy",
    "clouds_timelapse",
    "waterfall",
    "frost",
)

LOOP_SUBFOLDERS = ("01_Loops_3D_24fps", "Shared_Cinema_Loops")

BESPOKE_3D_STOCK = frozenset({
    "broll_dna_helix_blue_3d.mp4",
    "broll_dna_particles_blue_3d.mp4",
    "broll_dna_replication_3d.mp4",
    "broll_bacteria_3d_tracking.mp4",
})

MAX_3D_LOOP_CLIPS = 2
MAX_3D_LOOP_DUR_S = 15.0
MAX_GENERIC_BROLL_RATIO = 0.35
MAX_STATIC_IMG_REPEATS_RECOMMENDED = 3
MAX_STATIC_IMG_REPEATS_HARD = 4
BROLL_COOLDOWN_EPISODES = 3

MIN_ENTRYPOINT_BYTES = 50
MIN_IMAGE_MAX_SIDE_PX = 250
MIN_IMAGE_NARROW_SIDE_PX = 500
MIN_VIDEO_HARD_W = 640
MIN_VIDEO_HARD_H = 360
MIN_VIDEO_HD_W = 1280
MIN_VIDEO_HD_H = 720

# ---------------------------------------------------------------------------
# Canonical Google Drive Media IDs & Default Asset Names
# ---------------------------------------------------------------------------
SHARE_CORE_FOLDER_ID = "1jvfBX7efEKBHl2ckzwqs6DedorKPb26h"
FACTORY_V7_FOLDER_ID = "1kB7mKG6025KeBpi4v8LxmPyekbwb10sw"
OUTRO_FOLDER_ID = "1ChzRf3cmZ7Nm7wRhH9M6eEtk9Zd7CeSs"
SHARED_LOOPS_FOLDER_ID = "1Cz8COjcfY6DjQoF604okVhVoqQy2bJlp"
BROLL_LEDGER_FILE_ID = "1nXVz5a9JyDrcfXdUaDy54tGUXPIXH_lL"
SEASON_III_FOLDER_ID = "1AAkgdYE7FByO--zJs6DS7C7f0lrBYlsp"
TLABTOOL_VIDEO_AI_FOLDER_ID = "1UaJ3sgPj0U49wpDsh0CIrD2kqnSuuA_i"
TRUNGYDS_VIDEO_AI_FOLDER_ID = "1QPUtHIHpRZk0S3UTJ0frepyD3WkPDjvw"

DEFAULT_LUT_FILE = "tlabtool_warm_obsidian_35mm.cube"
DEFAULT_OUTRO_VIDEO = "TLabtool_Cinema_Outro_Mute.mp4"
DEFAULT_OUTRO_BGM = "bgm_outro_serene.mp3"
DEFAULT_QUILL_SFX = "foley_paper_quill.mp3"
