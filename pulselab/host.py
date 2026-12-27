"""Desktop host paths. Finder launches apps without the user's shell PATH."""
import os
from pathlib import Path
import shutil
import sys


def platform_name():
    return {"darwin": "macos", "win32": "windows"}.get(sys.platform, "other")


def default_home():
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "PulseLab"
    return Path(os.environ.get("LOCALAPPDATA") or Path.home()) / "PulseLab"


def base_dir(root):
    if not getattr(sys, "frozen", False):
        return root
    folder = Path(sys.executable).resolve().parent
    if sys.platform == "darwin" and folder.parts[-2:] == ("Contents", "MacOS"):
        return folder.parents[2]  # Parent of PulseLab.app
    return folder


def adb_path(base):
    windows = sys.platform == "win32"
    binary = "adb.exe" if windows else "adb"
    candidates = [os.getenv("PULSELAB_ADB")]
    if sys.platform == "darwin":
        # Do not execute a sibling of the app from e.g. the Downloads directory.
        roots = [default_home()]
    else:
        roots = [Path(base)]
    for root in roots:
        try:
            configured = Path((root / "adb-path.txt").read_text(encoding="utf-8-sig").strip())
            if configured.is_absolute() and configured.name.lower() == binary:
                candidates.append(configured)
        except (OSError, ValueError):
            pass
        candidates.extend((root / "platform-tools" / binary, root / binary))
    for env in ("ANDROID_HOME", "ANDROID_SDK_ROOT"):
        if os.getenv(env):
            candidates.append(Path(os.environ[env]) / "platform-tools" / binary)
    if sys.platform == "darwin":
        candidates.extend((Path.home() / "Library/Android/sdk/platform-tools/adb",
                           "/opt/homebrew/bin/adb", "/usr/local/bin/adb"))
    elif windows and os.getenv("LOCALAPPDATA"):
        candidates.append(Path(os.environ["LOCALAPPDATA"]) / "Android/sdk/platform-tools/adb.exe")
    candidates.append(shutil.which(binary))
    for path in candidates:
        if path and Path(path).is_file() and (windows or os.access(path, os.X_OK)):
            return str(path)
    return "adb"
