"""ADB (Android Debug Bridge) utilities for accessing photos on Android devices."""
import asyncio
import hashlib
import shutil
import tempfile
from pathlib import Path
from typing import Dict, List, Optional, Tuple

# Common adb locations on macOS
_ADB_CANDIDATES = [
    "adb",
    "/opt/homebrew/bin/adb",
    "/usr/local/bin/adb",
    str(Path.home() / "Library/Android/sdk/platform-tools/adb"),
    "/usr/bin/adb",
]

# Extensions to look for on the device
_PHOTO_EXTS = (
    ".jpg", ".jpeg", ".png", ".webp",
    ".gif", ".bmp", ".tiff", ".tif",
    ".heic", ".heif",
)

# Shell find expression that matches all photo extensions (case-insensitive via -o)
_FIND_EXPR = " -o ".join(f"-iname '*{ext}'" for ext in _PHOTO_EXTS)
_FIND_CMD = "find {dir} -type f \\( {expr} \\) 2>/dev/null"


def find_adb() -> Optional[str]:
    """Return the path to the adb executable, or None if not found."""
    for candidate in _ADB_CANDIDATES:
        resolved = shutil.which(candidate) or (candidate if Path(candidate).exists() else None)
        if resolved:
            return resolved
    return None


async def _run(*args: str, timeout: int = 30) -> Tuple[int, str, str]:
    """Run an adb command, return (returncode, stdout, stderr)."""
    adb = find_adb()
    if not adb:
        return -1, "", "adb non trovato. Installa Android SDK platform-tools o esegui: brew install android-platform-tools"

    proc = await asyncio.create_subprocess_exec(
        adb, *args,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    try:
        stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout=timeout)
        return proc.returncode, stdout.decode("utf-8", errors="replace"), stderr.decode("utf-8", errors="replace")
    except asyncio.TimeoutError:
        proc.kill()
        await proc.communicate()
        return -1, "", f"Timeout dopo {timeout}s"


async def get_devices() -> List[Dict]:
    """Return a list of connected ADB devices as {serial, state, model}."""
    rc, out, _ = await _run("devices", "-l")
    if rc != 0:
        return []

    devices: List[Dict] = []
    for line in out.splitlines()[1:]:
        line = line.strip()
        if not line or line.startswith("*"):
            continue
        parts = line.split()
        if len(parts) >= 2 and parts[1] == "device":
            info: Dict = {"serial": parts[0], "state": "device"}
            # Extract model from -l output (model:Pixel_6 device:oriole ...)
            for part in parts[2:]:
                if part.startswith("model:"):
                    info["model"] = part[6:].replace("_", " ")
            devices.append(info)
    return devices


async def is_device_connected() -> bool:
    devices = await get_devices()
    return len(devices) > 0


async def list_photos(remote_dir: str = "/sdcard/DCIM") -> List[str]:
    """List all photo files under remote_dir on the connected device."""
    cmd = _FIND_CMD.format(dir=remote_dir, expr=_FIND_EXPR)
    rc, out, _ = await _run("shell", cmd, timeout=120)
    if rc != 0:
        return []
    paths = [line.strip() for line in out.splitlines() if line.strip()]
    return paths


async def pull_to_temp(remote_path: str) -> Optional[Path]:
    """
    Pull a single file from the device to a unique temp file.
    Caller is responsible for deleting the returned path.
    """
    suffix = Path(remote_path).suffix or ".jpg"
    tmp = Path(tempfile.mktemp(suffix=suffix))
    rc, _, err = await _run("pull", remote_path, str(tmp), timeout=60)
    if rc == 0 and tmp.exists():
        return tmp
    tmp.unlink(missing_ok=True)
    return None


async def delete_file(remote_path: str) -> bool:
    """Delete a file on the connected Android device, then refresh the MediaStore."""
    rc, _, _ = await _run("shell", "rm", "-f", remote_path, timeout=30)
    if rc == 0:
        # Tell Android's MediaStore to rescan so Gallery/Photos apps update immediately
        await _run(
            "shell", "am", "broadcast",
            "-a", "android.intent.action.MEDIA_SCANNER_SCAN_FILE",
            "-d", f"file://{remote_path}",
            timeout=15,
        )
    return rc == 0


async def mkdir_p(remote_dir: str) -> bool:
    """Create a directory (and parents) on the connected device."""
    rc, _, _ = await _run("shell", "mkdir", "-p", remote_dir, timeout=15)
    return rc == 0


async def move_file(src: str, dst: str) -> bool:
    """Move src to dst on the connected device."""
    rc, _, _ = await _run("shell", "mv", src, dst, timeout=60)
    return rc == 0


async def copy_file(src: str, dst: str) -> bool:
    """Copy src to dst on the connected device, preserving timestamps."""
    rc, _, _ = await _run("shell", "cp", "-p", src, dst, timeout=60)
    return rc == 0


async def pull_to_cache(remote_path: str, cache_dir: Path) -> Optional[Path]:
    """
    Pull a file into cache_dir, mirroring the remote directory structure.
    Returns the local cached path, or None on failure.
    """
    # Strip leading slash and use as relative path inside cache_dir
    rel = remote_path.lstrip("/")
    local = cache_dir / rel
    if local.exists():
        return local  # already cached

    local.parent.mkdir(parents=True, exist_ok=True)
    rc, _, _ = await _run("pull", remote_path, str(local), timeout=60)
    if rc == 0 and local.exists():
        return local
    local.unlink(missing_ok=True)
    return None
