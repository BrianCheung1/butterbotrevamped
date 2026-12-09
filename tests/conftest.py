import os
import sys
from pathlib import Path

# Some modules read these at import time; give them harmless values for tests.
os.environ.setdefault("DEV_GUILD_ID", "1")
os.environ.setdefault("OWNER_ID", "1")

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.chdir(ROOT)  # cog discovery walks "cogs" relative to the working directory
