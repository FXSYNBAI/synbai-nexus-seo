"""Small, HTTPS-only update channel for the Windows desktop package."""

from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import sys
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

from synbai_nexus import __version__

APP_ID = "com.synbai.nexus"
CHANNEL = "stable"
DEFAULT_UPDATE_MANIFEST_URL = "https://fxsynbai.eu/download/update-manifest.json"
MAX_MANIFEST_BYTES = 1_000_000
MAX_INSTALLER_BYTES = 1_000_000_000


class _HttpsRedirects(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not newurl.lower().startswith("https://"):
            raise urllib.error.URLError("Update server redirected away from HTTPS")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _opener() -> urllib.request.OpenerDirector:
    return urllib.request.build_opener(_HttpsRedirects())


def _user_root() -> Path:
    configured = os.getenv("SYNBAI_USER_DATA_ROOT")
    if configured:
        return Path(configured).expanduser().resolve()
    local = os.getenv("LOCALAPPDATA")
    return (Path(local) if local else Path.home() / "AppData" / "Local") / "SYNBAI Nexus"


def _settings_path() -> Path:
    return _user_root() / "settings.json"


def get_settings() -> dict[str, Any]:
    defaults: dict[str, Any] = {
        "auto_update": True,
        "update_manifest_url": (os.getenv("SYNBAI_UPDATE_MANIFEST_URL") or DEFAULT_UPDATE_MANIFEST_URL).strip(),
    }
    try:
        stored = json.loads(_settings_path().read_text(encoding="utf-8"))
        if isinstance(stored, dict):
            if isinstance(stored.get("auto_update"), bool):
                defaults["auto_update"] = stored["auto_update"]
            if isinstance(stored.get("update_manifest_url"), str) and stored["update_manifest_url"].strip():
                defaults["update_manifest_url"] = stored["update_manifest_url"].strip()
    except (OSError, json.JSONDecodeError):
        pass
    # A release build can pin its feed; local settings cannot silently replace it.
    pinned = os.getenv("SYNBAI_UPDATE_MANIFEST_URL", "").strip()
    if pinned:
        defaults["update_manifest_url"] = pinned
    return defaults


def save_settings(*, auto_update: bool, update_manifest_url: str | None = None) -> dict[str, Any]:
    current = get_settings()
    pinned = os.getenv("SYNBAI_UPDATE_MANIFEST_URL", "").strip()
    url = pinned or (update_manifest_url if update_manifest_url is not None else current["update_manifest_url"])
    url = str(url).strip()
    if url and not url.lower().startswith("https://"):
        raise ValueError("Update feed URL must use HTTPS")
    if len(url) > 2048:
        raise ValueError("Update feed URL is too long")
    value = {"auto_update": bool(auto_update), "update_manifest_url": url}
    path = _settings_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(".json.tmp")
    temp.write_text(json.dumps(value, indent=2), encoding="utf-8")
    temp.replace(path)
    return {**value, "update_url_pinned_by_build": bool(pinned)}


def _version_tuple(value: str) -> tuple[int, int, int, int]:
    """Accept SemVer-style X.Y.Z and Windows release X.Y.Z.BUILD; compare on four numeric fields."""
    if not re.fullmatch(r"\d+\.\d+\.\d+(?:\.\d+)?", value):
        raise ValueError("Update version must use MAJOR.MINOR.PATCH or MAJOR.MINOR.PATCH.BUILD format")
    parts = [int(part) for part in value.split(".")]
    if len(parts) == 3:
        parts.append(0)
    return tuple(parts)


def _validate_manifest(raw: Any) -> dict[str, Any]:
    if not isinstance(raw, dict) or raw.get("app_id") != APP_ID:
        raise ValueError("Update manifest is for a different application")
    if raw.get("channel") != CHANNEL:
        raise ValueError("Update manifest channel does not match this installation")
    version = raw.get("version")
    _version_tuple(version if isinstance(version, str) else "")
    package = raw.get("installer")
    if not isinstance(package, dict):
        raise ValueError("Update manifest is missing the installer package")
    url = package.get("url")
    digest = package.get("sha256")
    if not isinstance(url, str) or not url.lower().startswith("https://"):
        raise ValueError("Installer URL must use HTTPS")
    if not isinstance(digest, str) or not re.fullmatch(r"[a-fA-F0-9]{64}", digest):
        raise ValueError("Installer SHA-256 is missing or invalid")
    return {
        "app_id": APP_ID,
        "channel": CHANNEL,
        "version": version,
        "installer": {"url": url, "sha256": digest.lower()},
        "release_notes": str(raw.get("release_notes", ""))[:8000],
    }


def check_for_update() -> dict[str, Any]:
    settings = get_settings()
    url = settings["update_manifest_url"]
    if not url:
        return {
            "configured": False,
            "current_version": __version__,
            "channel": CHANNEL,
            "auto_update": settings["auto_update"],
            "message": "Update feed has not been configured for this release.",
        }
    if not url.lower().startswith("https://"):
        return {"configured": False, "current_version": __version__, "channel": CHANNEL,
                "auto_update": settings["auto_update"], "message": "Update feed URL must use HTTPS."}
    try:
        request = urllib.request.Request(url, headers={"Accept": "application/json", "User-Agent": f"SYNBAI-Nexus/{__version__}"})
        with _opener().open(request, timeout=12) as response:
            content = response.read(MAX_MANIFEST_BYTES + 1)
        if len(content) > MAX_MANIFEST_BYTES:
            raise ValueError("Update manifest exceeds the size limit")
        manifest = _validate_manifest(json.loads(content.decode("utf-8")))
        available = _version_tuple(manifest["version"]) > _version_tuple(__version__)
        return {
            "configured": True,
            "current_version": __version__,
            "channel": CHANNEL,
            "auto_update": settings["auto_update"],
            "update_available": available,
            "latest_version": manifest["version"],
            "release_notes": manifest["release_notes"],
            "manifest": manifest if available else None,
            "message": (f"Version {manifest['version']} is available." if available else "SYNBAI Nexus is up to date."),
        }
    except Exception as exc:
        return {"configured": True, "current_version": __version__, "channel": CHANNEL,
                "auto_update": settings["auto_update"], "update_available": False,
                "message": f"Could not check updates: {type(exc).__name__}: {exc}"}


def download_verified_installer(manifest: dict[str, Any]) -> Path:
    manifest = _validate_manifest(manifest)
    version = manifest["version"]
    root = _user_root() / "updates"
    root.mkdir(parents=True, exist_ok=True)
    destination = root / f"SYNBAI-Nexus-Setup-{version}.exe"
    digest = hashlib.sha256()
    if destination.is_file():
        with destination.open("rb") as existing:
            for chunk in iter(lambda: existing.read(1024 * 1024), b""):
                digest.update(chunk)
        if digest.hexdigest() == manifest["installer"]["sha256"]:
            return destination
        destination.unlink()
    temp = destination.with_suffix(".exe.part")
    request = urllib.request.Request(manifest["installer"]["url"], headers={"User-Agent": f"SYNBAI-Nexus/{__version__}"})
    size = 0
    try:
        with _opener().open(request, timeout=60) as response, temp.open("wb") as output:
            while chunk := response.read(1024 * 1024):
                size += len(chunk)
                if size > MAX_INSTALLER_BYTES:
                    raise ValueError("Installer exceeds the 1 GB download limit")
                digest.update(chunk)
                output.write(chunk)
        if size == 0 or digest.hexdigest() != manifest["installer"]["sha256"]:
            raise ValueError("Downloaded installer SHA-256 verification failed")
        temp.replace(destination)
        return destination
    except Exception:
        temp.unlink(missing_ok=True)
        raise


def launch_installer(installer: Path) -> None:
    if os.getenv("SYNBAI_DESKTOP") != "1":
        raise RuntimeError("Updates can only be installed by the Windows desktop app")
    if not installer.is_file() or installer.suffix.lower() != ".exe":
        raise ValueError("Verified installer file was not found")
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    subprocess.Popen(
        [str(installer), "/SILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/SP-"],
        cwd=str(installer.parent), close_fds=True, creationflags=flags,
    )
