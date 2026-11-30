import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
try:
    from dotenv import load_dotenv
    load_dotenv(ROOT / ".env")
except Exception:
    pass

GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "").strip()
GEMINI_MODEL = (os.getenv("GEMINI_MODEL") or "gemini-2.5-flash").strip() or "gemini-2.5-flash"
OCM_API_KEY = os.getenv("OCM_API_KEY", "").strip()
GOOGLE_ROUTES_API_KEY = os.getenv("GOOGLE_ROUTES_API_KEY", "").strip()
OSRM_URL = (os.getenv("OSRM_URL") or "https://router.project-osrm.org").strip().rstrip("/") or "https://router.project-osrm.org"
OVERPASS_URL = (os.getenv("OVERPASS_URL") or "https://overpass-api.de/api/interpreter").strip()
OVERPASS_ENABLED = os.getenv("OVERPASS_ENABLED", "true").strip().lower() not in ("0", "false", "no")
DEFAULT_CORRIDOR_KM = float(os.getenv("DEFAULT_CORRIDOR_KM", "15") or 15)
DEFAULT_RESERVE_PCT = float(os.getenv("DEFAULT_RESERVE_PCT", "10") or 10)
SECRET = (os.getenv("APP_SECRET") or "dev-secret-change-me").strip() or "dev-secret-change-me"
GOOGLE_SA = os.getenv("GOOGLE_SERVICE_ACCOUNT_JSON", "").strip()
DB_PATH = (os.getenv("DB_PATH") or str(ROOT / "namplug.db")).strip() or str(ROOT / "namplug.db")
PLATFORM_FEE = 0.08
UA = {"User-Agent": "ChargeSethu-EV-Marketplace/2.0 (contact: team@chargesethu.example)"}
