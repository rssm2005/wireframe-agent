import os
from pathlib import Path
from dotenv import load_dotenv

# Load .env from backend/ or project root ONLY (never load credentials from .env.example)
_project_root = Path(__file__).resolve().parent
_env_path = _project_root / ".env"
if not _env_path.exists():
    _env_path = _project_root.parent / ".env"
LOADED_ENV_PATH = None

if _env_path.exists():
    load_dotenv(_env_path, override=False)
    LOADED_ENV_PATH = str(_env_path)
else:
    print(f"⚠️  No .env file found at {_env_path}. Using process environment variables only.")

# SAP S/4HANA ADT Configuration
SAP_HOST = os.getenv("SAP_HOST", "").strip()
SAP_PORT = os.getenv("SAP_PORT", "443").strip()
SAP_CLIENT = os.getenv("SAP_CLIENT", "100").strip()
SAP_USER = os.getenv("SAP_USER", "").strip()
SAP_PASSWORD = os.getenv("SAP_PASSWORD", "")
SAP_BEARER_TOKEN = os.getenv("SAP_BEARER_TOKEN", "").strip()
VERIFY_SSL = os.getenv("VERIFY_SSL", "true").strip().lower() not in ("0", "false", "no")
SAP_BASE_URL = os.getenv("SAP_BASE_URL", "").strip()
ADT_DDL_SOURCE_PATH = os.getenv(
    "ADT_DDL_SOURCE_PATH",
    "/sap/bc/adt/ddic/ddl/sources/{name}/source/main",
).strip()
# Legacy OData service name (no longer required for ADT)
SAP_SERVICE = os.getenv("SAP_SERVICE", "").strip()

# SAP S/4HANA CDS Consumption View Configuration
S4HANA_BASE_URL = os.getenv("S4HANA_BASE_URL")
S4HANA_CLIENT = os.getenv("S4HANA_CLIENT", "100")
S4HANA_USERNAME = os.getenv("S4HANA_USERNAME")
S4HANA_PASSWORD = os.getenv("S4HANA_PASSWORD")
S4HANA_OAUTH_TOKEN_URL = os.getenv("S4HANA_OAUTH_TOKEN_URL")
S4HANA_OAUTH_CLIENT_ID = os.getenv("S4HANA_OAUTH_CLIENT_ID")
S4HANA_OAUTH_CLIENT_SECRET = os.getenv("S4HANA_OAUTH_CLIENT_SECRET")
S4HANA_CATALOG_SERVICE = os.getenv("S4HANA_CATALOG_SERVICE", "/sap/opu/odata/IWFND/CATALOGSERVICE;v=2")
S4HANA_ADT_ENABLED = os.getenv("S4HANA_ADT_ENABLED", "false").lower() in ("1", "true", "yes")
# Data source switch: "mock" (default synthetic demo model) | "live" (actual SAP S/4HANA CDS)
CDS_DATA_SOURCE = os.getenv("CDS_DATA_SOURCE", "mock").strip().lower()

# SAP Analytics Cloud Configuration
SAC_API_URL = os.getenv("SAC_API_URL")
SAC_OAUTH_TOKEN_URL = os.getenv("SAC_OAUTH_TOKEN_URL")
SAC_CLIENT_ID = os.getenv("SAC_CLIENT_ID")
SAC_CLIENT_SECRET = os.getenv("SAC_CLIENT_SECRET")
SAC_TEMPLATE_STORY_ID = os.getenv("SAC_TEMPLATE_STORY_ID")

# LLM Configuration
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY")
GEMINI_API_KEY_2 = os.getenv("GEMINI_API_KEY_2") or os.getenv("GEMINI_API_KEY_SECONDARY")
GEMINI_PRIMARY_MODEL = (os.getenv("GEMINI_PRIMARY_MODEL", "gemini-3.5-flash-lite") or "gemini-3.5-flash-lite").strip()
GEMINI_SECONDARY_MODEL = (os.getenv("GEMINI_SECONDARY_MODEL", "gemini-3.1-flash-lite") or "gemini-3.1-flash-lite").strip()
KPI_LLM_DEADLINE_SECONDS = float(os.getenv("KPI_LLM_DEADLINE_SECONDS", "45"))
CHART_LLM_DEADLINE_SECONDS = float(os.getenv("CHART_LLM_DEADLINE_SECONDS", "45"))
FILTER_LLM_DEADLINE_SECONDS = float(os.getenv("FILTER_LLM_DEADLINE_SECONDS", "20"))
MIN_LLM_REQUEST_TIMEOUT_SECONDS = float(os.getenv("MIN_LLM_REQUEST_TIMEOUT_SECONDS", "5.0"))
GROQ_API_KEY = os.getenv("GROQ_API_KEY")
OPENROUTER_API_KEY = os.getenv("OPENROUTER_API_KEY")
GROQ_MODEL = os.getenv("GROQ_MODEL", "llama-3.3-70b-versatile")
OPENROUTER_MODEL = os.getenv("OPENROUTER_MODEL", "meta-llama/llama-3.3-70b-instruct:free")

# Optional legacy overrides (if explicitly set, takes precedence over dynamic discovery)
PRIMARY_PROVIDER = os.getenv("PRIMARY_PROVIDER")
PRIMARY_MODEL = os.getenv("PRIMARY_MODEL")
SECONDARY_PROVIDER = os.getenv("SECONDARY_PROVIDER")
SECONDARY_MODEL = os.getenv("SECONDARY_MODEL")
THIRD_PROVIDER = os.getenv("THIRD_PROVIDER")
THIRD_MODEL = os.getenv("THIRD_MODEL")
FOURTH_PROVIDER = os.getenv("FOURTH_PROVIDER")
FOURTH_MODEL = os.getenv("FOURTH_MODEL")

# API Security Configuration (CORS allowlist & optional Bearer/X-API-Key authentication)
ALLOWED_ORIGINS = [
    origin.strip()
    for origin in os.getenv(
        "ALLOWED_ORIGINS",
        "http://localhost:5173,http://127.0.0.1:5173",
    ).split(",")
    if origin.strip()
]
SAVED_DASHBOARDS_DIR = os.getenv("SAVED_DASHBOARDS_DIR", "").strip() or str(_project_root / "saved_dashboards")
API_AUTH_TOKEN = os.getenv("API_AUTH_TOKEN", "").strip()
LLM_SEND_SAMPLE_ROWS = False  # Hard-disabled: actual SAP rows are never sent to external LLMs.
