import os
from pathlib import Path
from dotenv import load_dotenv

load_dotenv()

BACKEND_DIR = Path(__file__).resolve().parent.parent
ROOT_DIR = BACKEND_DIR.parent.parent

DATA_DIR = Path(os.getenv("DATA_DIR", ROOT_DIR / "data")).resolve()
SANDBOX_DIR = Path(os.getenv("SANDBOX_DIR", ROOT_DIR / "sandbox")).resolve()
CHECKPOINT_DB = Path(os.getenv("CHECKPOINT_DB", BACKEND_DIR / "checkpoints.sqlite")).resolve()

OPENROUTER_API_KEY = os.getenv("OPENROUTER_API_KEY", "")
OPENROUTER_CHAT_MODEL = os.getenv("OPENROUTER_CHAT_MODEL", "anthropic/claude-sonnet-4")
OPENROUTER_BASE_URL = os.getenv("OPENROUTER_BASE_URL", "https://openrouter.ai/api/v1")

for p in (SANDBOX_DIR, SANDBOX_DIR / "pending", SANDBOX_DIR / "applied"):
    p.mkdir(parents=True, exist_ok=True)
