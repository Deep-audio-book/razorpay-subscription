"""
Central config loader.
Real values Lambda Environment Variables-la irunthu varum.
Intha file-la secrets / real values ezhutha koodathu.
_require("...")-kulla variable-oda PEYAR mattum irukkanum.
"""
import os

# Local testing-ku mattum (.env file). Lambda-la dotenv illana skip aagum.
try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass


def _require(key):
    value = os.environ.get(key)
    if not value:
        raise RuntimeError(f"Missing required environment variable: {key}")
    return value


# ── Database ─────────────────────────────────────────────
RDS_HOST    = _require("RDS_HOST")
DB_USER     = _require("DB_USER")
DB_PASSWORD = _require("DB_PASSWORD")
DB_NAME     = _require("DB_NAME")

# ── Razorpay API keys ────────────────────────────────────
RZP_TEST_KEY_ID     = _require("RZP_TEST_KEY_ID")
RZP_TEST_KEY_SECRET = _require("RZP_TEST_KEY_SECRET")
RZP_LIVE_KEY_ID     = _require("RZP_LIVE_KEY_ID")
RZP_LIVE_KEY_SECRET = _require("RZP_LIVE_KEY_SECRET")

# ── Razorpay webhook secrets (Dashboard -> Webhooks-la neenga set panradhu) ──
# API key secret-um webhook secret-um VERA VERA.
RZP_WEBHOOK_SECRET_LIVE = os.environ.get("RZP_WEBHOOK_SECRET_LIVE", "")
RZP_WEBHOOK_SECRET_TEST = os.environ.get("RZP_WEBHOOK_SECRET_TEST", "")

# true na startRazorpaySubscription-la payment signature mandatory
REQUIRE_SUB_SIGNATURE = os.environ.get("REQUIRE_SUB_SIGNATURE", "true").lower() == "true"

# ── External APIs ────────────────────────────────────────
PROFILE_API_URL = os.environ.get(
    "PROFILE_API_URL",
    "https://yxsssitk9a.execute-api.ap-south-1.amazonaws.com/deepaudiobooks-v1/server",
)

# ── Plan IDs (fallback mattum; total_count normally planmaster.plan_duration-la irundhu varum) ──
QUARTERLY_PLANS = set(
    filter(None, os.environ.get("QUARTERLY_PLAN_IDS", "").split(","))
)
MONTHLY_PLANS = set(
    filter(None, os.environ.get("MONTHLY_PLAN_IDS", "").split(","))
)

# ── Rental / Audio ───────────────────────────────────────
DEFAULT_RENT_DAYS = int(os.environ.get("DEFAULT_RENT_DAYS", "7"))
AUDIO_BUCKET      = os.environ.get("AUDIO_BUCKET", "")            # S3 bucket (private)
AUDIO_URL_TTL     = int(os.environ.get("AUDIO_URL_TTL", "600"))   # seconds (10 min)


def get_razorpay_keys(staging):
    """staging=True na test keys, illana live keys."""
    if staging:
        return RZP_TEST_KEY_ID, RZP_TEST_KEY_SECRET
    return RZP_LIVE_KEY_ID, RZP_LIVE_KEY_SECRET