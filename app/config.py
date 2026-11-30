"""All configuration in one place, read from the environment."""
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = Path(os.environ.get("RESQOS_DATA", ROOT / "data"))
WEB_DIST = Path(os.environ.get("RESQOS_WEB_DIST", ROOT / "web" / "dist"))

# AI backend. Preferred: Vertex AI with the runtime's Google Cloud credentials (no key).
# Set GOOGLE_CLOUD_PROJECT to enable it. GEMINI_API_KEY is only an alternative for local use.
GCP_PROJECT = os.environ.get("GOOGLE_CLOUD_PROJECT", "").strip()
LIVE_LOCATION = os.environ.get("RESQOS_LIVE_LOCATION", "asia-south1")
TEXT_LOCATION = os.environ.get("RESQOS_TEXT_LOCATION", "global")
GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY", "").strip()
LIVE_MODEL = os.environ.get("RESQOS_LIVE_MODEL", "gemini-3.8-live")
TEXT_MODEL = os.environ.get("RESQOS_TEXT_MODEL", "gemini-3.8-flash")
# tried in order when a model is overloaded
TEXT_MODELS = [TEXT_MODEL] + [m for m in os.environ.get("RESQOS_TEXT_FALLBACKS", "gemini-3.5-flash").split(",") if m and m != TEXT_MODEL]
SOURCES_URL = os.environ.get("RESQOS_SOURCES_URL", "http://127.0.0.1:8081")

# Optional separate speed for the ride to hospital (simulated fleet); empty = same as the fleet default
TRANSPORT_TIME_SCALE = float(os.environ.get("RESQOS_TRANSPORT_TIME_SCALE", "0") or 0) or None

# Seconds after the crew shares the camera at which the assistant speaks unprompted about what it sees
VISION_MOMENTS_S = [int(x) for x in os.environ.get("RESQOS_VISION_MOMENTS_S", "20,60").split(",") if x.strip()]

# Patient camera clip (set by the operator; empty means no clip configured)
CAM_YOUTUBE_ID = os.environ.get("CAM_YOUTUBE_ID", "").strip()
CAM_START = int(os.environ.get("CAM_START", "0") or 0)
CAM_END = int(os.environ.get("CAM_END", "0") or 0)

# Landmark matching radius: how close two landmarks must be to support one spot
CLUSTER_RADIUS_M = float(os.environ.get("RESQOS_CLUSTER_RADIUS_M", "1500"))
MAX_CANDIDATES = int(os.environ.get("RESQOS_MAX_CANDIDATES", "5"))


def use_vertex() -> bool:
    return bool(GCP_PROJECT)


def key_set() -> bool:
    """True when an AI backend is configured (Vertex AI project, or an API key)."""
    return use_vertex() or bool(GEMINI_API_KEY)


def backend() -> str:
    return "vertex" if use_vertex() else ("api key" if GEMINI_API_KEY else "none")
