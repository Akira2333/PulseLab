"""Build distributable assets from the three verified binaries and tracked documentation."""
from hashlib import sha256
from pathlib import Path
from posixpath import dirname, join, normpath
import re
import shutil
import subprocess
from urllib.parse import quote, unquote, urlsplit
from zipfile import ZipFile, ZIP_DEFLATED

ROOT = Path(__file__).resolve().parents[1]
DIST = ROOT / "dist"
FILES = ("README.md", "README.en.md", "CHANGELOG.md", "LICENSE", "THIRD_PARTY_NOTICES.md",
         "VERSION", "android/README.md", "tools/ios_worker.py", "tools/ios_metrics.py", "tools/ios_setup.ps1",
         "examples/apple-presentations/PulseLabFrames.swift", "examples/apple-presentations/README.md")
BINARIES = ("PulseLab.exe", "PulseLab-CLI.exe", "PulseLab.apk")


def docs(name, included, version):
    """Direct links to source files absent from the portable build to the exact tag."""
    def link(match):
        url = urlsplit(match[1])
        if url.scheme or url.netloc or not url.path:
            return match[0]
        dest = normpath(join(dirname(name), unquote(url.path)))
        if dest in included or any(path.startswith(dest + "/") for path in included):
            return match[0]
        kind = "tree" if url.path.endswith("/") else "blob"
        fragment = "#" + url.fragment if url.fragment else ""
        return f"](https://github.com/Akira2333/PulseLab/{kind}/v{version}/{quote(dest)}{fragment})"
    return re.sub(r"\]\(([^)\n]+)\)", link, (ROOT / name).read_text(encoding="utf-8"))


def main():
    version = (ROOT / "VERSION").read_text().strip()
    if not re.fullmatch(r"\d+\.\d+\.\d+", version):
        raise ValueError("Invalid version")
    subprocess.run(["git", "ls-files", "--error-unmatch", *FILES], cwd=ROOT,
                   stdout=subprocess.DEVNULL, check=True)
    tracked = subprocess.check_output(["git", "ls-files", "-z", "--", "docs", "licenses"], cwd=ROOT)
    included = set(FILES) | set(tracked.decode().strip("\0").split("\0"))
    prefix = "PulseLab-" + version
    dest = DIST / "release"
    dest.mkdir(exist_ok=True)
    windows = dest / f"{prefix}-windows-x64.zip"
    android = dest / f"{prefix}-android.apk"
    with ZipFile(windows, "w", compression=ZIP_DEFLATED) as archive:
        for name in BINARIES:
            archive.write(DIST / name, prefix + "/" + name)
        for name in sorted(included):
            if (ROOT / name).is_symlink():
                raise ValueError(name)
            if name.endswith(".md"):
                archive.writestr(prefix + "/" + name, docs(name, included, version))
            else:
                archive.write(ROOT / name, prefix + "/" + name)
        archive.writestr(prefix + "/SOURCE.txt",
                         f"https://github.com/Akira2333/PulseLab/tree/v{version}\n"
                         f"https://github.com/Akira2333/PulseLab/archive/refs/tags/v{version}.zip\n"
                         "See THIRD_PARTY_NOTICES.md and licenses/android/NOTICE.md.\n")
    shutil.copyfile(DIST / "PulseLab.apk", android)
    with ZipFile(windows) as archive:
        if archive.testzip() or archive.read(prefix + "/PulseLab.apk") != android.read_bytes():
            raise ValueError("Archive integrity check failed")
    sums = "".join(f"{sha256(p.read_bytes()).hexdigest()}  {p.name}\n" for p in (windows, android))
    (dest / "SHA256SUMS.txt").write_text(sums, encoding="ascii", newline="\n")
    print(sums, end="")


if __name__ == "__main__":
    main()
