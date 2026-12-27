"""Check tracked paths, local Markdown links and offline artifacts before release."""

from hashlib import sha256
from pathlib import Path
import re
import subprocess
from urllib.parse import unquote, urlsplit
from zipfile import ZipFile


ROOT = Path(__file__).resolve().parents[1]
DENIED_DIRS = {"build", "dist", "data", "reports", "exports", "captures", "screenshots",
               "results", "artifacts", "recordings", ".venv", "__pycache__", "node_modules"}
DENIED_EXT = {".env", ".db", ".sqlite", ".sqlite3", ".log", ".pem", ".key", ".p12",
              ".jks", ".keystore", ".dpapi", ".pfx", ".pulselab", ".apk", ".aab",
              ".exe", ".dll", ".csv", ".mp4", ".trace", ".perfetto-trace"}
SOURCES = {
    "licenses/android/libadb-android-3.1.1-source.zip":
        "8cdb9b909991ab96da211b293175357345c9d727a22221f36b8d573da7bb1de8",
    "licenses/android/spake2-java-2.2.1-source.zip":
        "b264089ea2ae60511987d1d5616c5cc9ae26d97bbb0d3858ea610fbc4b9c862b",
    "android/deps/libadb-sources.jar": "db7a5ace384ea64d44be01fe28574f1aaccde97f1336e67e35f56fa7ad998b9c",
}


def files():
    if (ROOT / ".git").exists():
        raw = subprocess.check_output(["git", "ls-files", "-z"], cwd=ROOT)
        return set(raw.decode("utf-8").strip("\0").split("\0"))
    return {p.relative_to(ROOT).as_posix() for p in ROOT.rglob("*")
            if p.is_file() and not DENIED_DIRS.intersection(p.relative_to(ROOT).parts)}


def main():
    paths = files()
    artifacts = dict(SOURCES)
    for line in (ROOT / "android/deps/checksums.txt").read_text().splitlines():
        digest, name = line.split("  ")
        if not re.fullmatch(r"[a-z0-9_-]+\.(aar|jar)", name):
            raise ValueError("Invalid dependency path")
        artifacts["android/deps/" + name] = digest
    errors = []
    for name in sorted(paths):
        path = ROOT / name
        parts = Path(name.lower()).parts
        if (path.is_symlink() or not path.is_file() or DENIED_DIRS.intersection(parts)
                or path.suffix.lower() in DENIED_EXT or path.name.lower().startswith((".env", "adbkey"))
                or (path.suffix.lower() in {".zip", ".jar", ".aar"} and name not in artifacts)):
            errors.append("Disallowed or missing file: " + name)
            continue
        if path.suffix != ".md":
            continue
        for target in re.findall(r"\]\(([^)\n]+)\)", path.read_text(encoding="utf-8")):
            link = urlsplit(target.strip("<>"))
            if link.scheme or link.netloc or not link.path:
                continue
            dest = (path.parent / unquote(link.path)).resolve()
            try:
                relative = dest.relative_to(ROOT).as_posix()
            except ValueError:
                relative = ""
            if relative not in paths and not any(p.startswith(relative + "/") for p in paths):
                errors.append(name + " missing target: " + target)
    for name, digest in artifacts.items():
        if name not in paths or sha256((ROOT / name).read_bytes()).hexdigest() != digest:
            errors.append("Missing or changed dependency: " + name)
            continue
        with ZipFile(ROOT / name) as archive:
            if archive.testzip():
                errors.append("Corrupt archive: " + name)
    if errors:
        raise SystemExit("\n".join(errors))
    print(len(paths), "source files, local Markdown links and", len(artifacts), "archives checked")


if __name__ == "__main__":
    main()
