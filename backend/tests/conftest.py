import os
import sys
from pathlib import Path

# Backend modules import each other as top-level names (`from users import User`).
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

# Never a real secret - just enough for auth.py to sign/verify test tokens.
os.environ.setdefault("JWT_SECRET_KEY", "test-secret-key-not-for-real-use")
