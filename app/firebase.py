from pathlib import Path
import firebase_admin
from firebase_admin import credentials
from app.core import settings

BASE_DIR = Path(__file__).resolve().parent.parent

def init_firebase() -> None:
    if firebase_admin._apps:
        return
    key_path = Path(settings.SERVICE_ACCOUNT_KEY_PATH)
    if not key_path.is_absolute():
        key_path = BASE_DIR / key_path
    if not key_path.is_file():
        raise RuntimeError(f"Firebase service account key not found at: {key_path}")
    cred = credentials.Certificate(str(key_path))
    firebase_admin.initialize_app(cred)