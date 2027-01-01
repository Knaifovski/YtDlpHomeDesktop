#!/usr/bin/env python3
"""Download pinned runtime binaries into desktop/vendor for the current platform.

Usage:
    python desktop/fetch_vendor.py [--force]
    python desktop/fetch_vendor.py --platform windows-x64 --force

The vendor directory is ignored by git; binaries are bundled by PyInstaller.
"""

from __future__ import annotations

import argparse
import hashlib
import platform
import shutil
import sys
import tempfile
import urllib.request
import zipfile
from pathlib import Path

VERSION_YTDLP = "2026.12.12"
VERSION_DENO = "2.9.8"
FFMPEG_TAG = "b6.0"
GITHUB = "https://github.com"

VENDOR_DIR = Path(__file__).resolve().parent / "vendor"

SPECS: dict[str, dict[str, dict[str, str]]] = {
    "macos-arm64": {
        "yt-dlp": {
            "url": f"{GITHUB}/yt-dlp/yt-dlp/releases/download/{VERSION_YTDLP}/yt-dlp_macos",
            "name": "yt-dlp",
        },
        "ffmpeg": {
            "url": f"{GITHUB}/eugeneware/ffmpeg-static/releases/download/{FFMPEG_TAG}/ffmpeg-darwin-arm64",
            "name": "ffmpeg",
        },
        "ffprobe": {
            "url": f"{GITHUB}/eugeneware/ffmpeg-static/releases/download/{FFMPEG_TAG}/ffprobe-darwin-arm64",
            "name": "ffprobe",
        },
        "deno": {
            "url": f"{GITHUB}/denoland/deno/releases/download/v{VERSION_DENO}/deno-aarch64-apple-darwin.zip",
            "member": "deno",
            "name": "deno",
        },
    },
    "windows-x64": {
        "yt-dlp": {
            "url": f"{GITHUB}/yt-dlp/yt-dlp/releases/download/{VERSION_YTDLP}/yt-dlp.exe",
            "name": "yt-dlp.exe",
        },
        "ffmpeg": {
            "url": f"{GITHUB}/eugeneware/ffmpeg-static/releases/download/{FFMPEG_TAG}/ffmpeg-win32-x64",
            "name": "ffmpeg.exe",
        },
        "ffprobe": {
            "url": f"{GITHUB}/eugeneware/ffmpeg-static/releases/download/{FFMPEG_TAG}/ffprobe-win32-x64",
            "name": "ffprobe.exe",
        },
        "deno": {
            "url": f"{GITHUB}/denoland/deno/releases/download/v{VERSION_DENO}/deno-x86_64-pc-windows-msvc.zip",
            "member": "deno.exe",
            "name": "deno.exe",
        },
    },
}

# SHA-256 checksums of the release assets (downloaded files, before unzipping).
CHECKSUMS: dict[tuple[str, str], str] = {
    ("macos-arm64", "yt-dlp"): "1f5896e8d8f6a29c97ce1b9831923284cbe852d086a52b9d7286065e5bbed619",
    ("macos-arm64", "ffmpeg"): "a90e3db6a3fd35f6074b013f948b1aa45b31c6375489d39e572bea3f18336584",
    ("macos-arm64", "ffprobe"): "bb2db6f5d8cef919da12fbf592119a987202a8c060a886f3cab091f9cab90b64",
    ("macos-arm64", "deno"): "9f0bf660393da2eaff044cdc7444cb08c73f235849b61d224d825a194ce7c98e",
    ("windows-x64", "yt-dlp.exe"): "4ecf269cf8d492df9a1e5c8b52658a2b531bb18cb7739045229707fa3d8c76b6",
    ("windows-x64", "ffmpeg.exe"): "e9fd5e711debab9d680955fc1e38a2c1160fd280b144476cc3f62bc43ef49db1",
    ("windows-x64", "ffprobe.exe"): "139f8420bcb2f29fcd5734e29d686289df826cadce5d2b7b5f56d0000ea9a951",
    ("windows-x64", "deno.exe"): "cba84b26e0df5ae7f74fc66b86a95b866872a86292ebd84fa1e959927edd93bf",
}


def detect_platform() -> str:
    system = platform.system().lower()
    machine = platform.machine().lower()
    if system == "darwin" and machine in ("arm64", "aarch64"):
        return "macos-arm64"
    if system == "windows" and machine in ("amd64", "x86_64"):
        return "windows-x64"
    raise SystemExit(
        f"Unsupported platform: {system}/{machine}. "
        "Supported: macOS arm64, Windows x64."
    )


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _download(url: str, target: Path) -> None:
    request = urllib.request.Request(url, headers={"User-Agent": "YtDlpHomeDesktop-build"})
    with urllib.request.urlopen(request, timeout=120) as response, target.open("wb") as out:
        shutil.copyfileobj(response, out)


def fetch(platform_key: str, force: bool = False) -> int:
    if platform_key not in SPECS:
        raise SystemExit(f"Unknown platform: {platform_key}")
    VENDOR_DIR.mkdir(parents=True, exist_ok=True)
    specs = SPECS[platform_key]
    for item, spec in specs.items():
        target = VENDOR_DIR / spec["name"]
        if target.exists() and not force:
            print(f"[skip] {target.name} already exists")
            continue
        with tempfile.TemporaryDirectory(prefix="ytdlp-vendor-") as tmp:
            tmp_dir = Path(tmp)
            downloaded = tmp_dir / spec["name"]
            print(f"[get]  {item}: {spec['url']}")
            _download(spec["url"], downloaded)
            checksum = _sha256(downloaded)
            expected = CHECKSUMS.get((platform_key, target.name))
            if expected and checksum != expected:
                raise SystemExit(
                    f"Checksum mismatch for {target.name}: "
                    f"expected {expected}, got {checksum}"
                )
            if not expected:
                print(f"[warn] no pinned checksum for {target.name}: {checksum}")
            if "member" in spec:
                with zipfile.ZipFile(downloaded) as archive:
                    member_names = archive.namelist()
                    member = spec["member"]
                    if member not in member_names:
                        candidates = [n for n in member_names if Path(n).name == member]
                        if not candidates:
                            raise SystemExit(
                                f"{member} not found in archive: {member_names}"
                            )
                        member = candidates[0]
                    with archive.open(member) as source, target.open("wb") as out:
                        shutil.copyfileobj(source, out)
            else:
                shutil.copyfile(downloaded, target)
            if not target.name.endswith(".exe") or platform_key != "windows-x64":
                if platform_key == "macos-arm64":
                    target.chmod(0o755)
            print(f"[ok]   {target.name} sha256={checksum}")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--platform", default=None, help="macos-arm64 or windows-x64")
    parser.add_argument("--force", action="store_true", help="re-download existing files")
    args = parser.parse_args()
    platform_key = args.platform or detect_platform()
    return fetch(platform_key, force=args.force)


if __name__ == "__main__":
    raise SystemExit(main())
