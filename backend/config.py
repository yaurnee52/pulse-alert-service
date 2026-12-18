from pathlib import Path
import os
import secrets
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[1]
load_dotenv(ROOT / ".env")
DB = Path(os.getenv("SQLITE_PATH", ROOT / "pulse.db"))
DATABASE_URL = os.getenv("DATABASE_URL", "")
ADMIN = os.getenv("ADMIN_KEY") or secrets.token_urlsafe(24)
INGEST = os.getenv("INGEST_KEY") or secrets.token_urlsafe(24)
BOT = os.getenv("BOT_TOKEN", "")
SOURCE = os.getenv("SOURCE_URL", "")
TOKEN = os.getenv("SOURCE_TOKEN", "")
