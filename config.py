"""
config.py
---------
Central configuration for CampusConnect.

All tunables live here so every engine imports from one place.
In production, override SECRET_KEY via an environment variable or a .env file.
"""

import os
import pathlib

ROOT = pathlib.Path(__file__).resolve().parent

# Load .env automatically so secrets and keys apply consistently across all
# processes (P0-P6 and standalone uvicorn).
try:
    from dotenv import load_dotenv
    load_dotenv(ROOT / ".env")
except ImportError:
    pass

# ---------------------------------------------------------------------------
# Paths
# ---------------------------------------------------------------------------

DB_PATH     = ROOT / "data" / "campus.db"
STORAGE_DIR = ROOT / "data" / "storage"
SPOOL_DIR   = ROOT / "data" / "spool"
INDEX_DIR   = ROOT / "data" / "index"

# ---------------------------------------------------------------------------
# Web / session
# ---------------------------------------------------------------------------
# SECURITY: change this to a long random string before any real deployment.
# Generate one with: python -c "import secrets; print(secrets.token_hex(32))"
SECRET_KEY = os.environ.get(
    "CAMPUSCONNECT_SECRET",
    "dev-only-insecure-key-change-before-deploy",
)

SESSION_MAX_AGE = 60 * 60 * 8   # 8 hours in seconds

# ---------------------------------------------------------------------------
# Upload limits
# ---------------------------------------------------------------------------
MAX_UPLOAD_BYTES  = 20 * 1024 * 1024   # 20 MB
MAX_PAGES_EXTRACT = 100

# ---------------------------------------------------------------------------
# IPC
# ---------------------------------------------------------------------------
IPC_SECRET = os.environ.get("CAMPUSCONNECT_IPC_SECRET", "campusconnect-ipc")
