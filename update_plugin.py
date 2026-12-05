"""Install a checksummed Y51 release in an already prepared AMP runtime."""
from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path
import re
import shutil
import sys
from tempfile import TemporaryDirectory
from urllib.error import HTTPError
from urllib.request import urlopen
from zipfile import BadZipFile, ZipFile


UPDATES = "https://raw.githubusercontent.com/vileider/se2-ubuntu-amp/main/updates"
CHANNEL = "stable-4.0.0.3169.json"
HAVOK_CHANNEL = "stable-havok-4.0.0.3169.json"
DLL = "Y51_SE2Online.dll"
HAVOK = "libY51.Havok.Linux.so"
LICENSE = "LICENSE-Y51.txt"


def fetch(url, limit):
    with urlopen(url, timeout=30) as response:
        data = response.read(limit + 1)
    if len(data) > limit:
        raise ValueError("Download exceeds the plugin update size limit")
    return data


def read_channel(download=fetch):
    try:
        release = json.loads(download(f"{UPDATES}/{HAVOK_CHANNEL}", 8192))
    except HTTPError as exc:
        if exc.code != 404:
            raise
        return json.loads(download(f"{UPDATES}/{CHANNEL}", 8192))
    if "havok_sha256" not in release:
        raise ValueError("The Havok channel must include its Linux bridge")
    return release


def selected_component_hash(path, expected):
    return path.is_file() and sha256(path.read_bytes()).hexdigest() == expected


def read_package(data, release):
    if sha256(data).hexdigest() != release["zip_sha256"]:
        raise ValueError("Plugin ZIP checksum mismatch")
    components = {DLL: ("dll_sha256", 64 << 20)}
    if "havok_sha256" in release:
        components[HAVOK] = ("havok_sha256", 4 << 20)
    files = {}
    with ZipFile(BytesIO(data)) as archive:
        if sorted(archive.namelist()) != sorted([LICENSE, *components]):
            raise ValueError("Unexpected plugin package contents")
        for name, (key, limit) in components.items():
            if archive.getinfo(name).file_size > limit:
                raise ValueError(f"{name} exceeds the update size limit")
            binary = archive.read(name)
            if sha256(binary).hexdigest() != release[key]:
                raise ValueError(f"{name} checksum mismatch")
            files[name] = binary
    return files


def install(plugin, files):
    backup = plugin.with_suffix(".dll.previous")
    with TemporaryDirectory(dir=plugin.parent) as tmp:
        work = Path(tmp)
        new = work / "new"
        previous = work / "old"
        if plugin.is_symlink():
            previous.symlink_to(os.readlink(plugin))
        else:
            shutil.copy2(plugin, previous)

        if HAVOK not in files:
            new.write_bytes(files[DLL])
            shutil.copymode(plugin, new)
            os.replace(previous, backup)
            os.replace(new, plugin)
            return

        # Put both binaries in one immutable generation. AMP still opens the
        # original DLL path, and one rename switches the pair for the next start.
        releases = plugin.parent / ".y51-releases"
        if releases.is_symlink():
            raise ValueError("The Y51 release directory must not be a symbolic link")
        releases.mkdir(exist_ok=True)
        staged = work / "release"
        staged.mkdir()
        for name, binary in files.items():
            (staged / name).write_bytes(binary)
        shutil.copymode(plugin, staged / DLL)
        generation = releases / work.name
        new.symlink_to((generation / DLL).relative_to(plugin.parent))
        os.rename(staged, generation)
        try:
            os.replace(previous, backup)
            os.replace(new, plugin)
        except OSError:
            shutil.rmtree(generation)
            raise


def update(root, release, download=fetch):
    plugin = root / "Plugin" / DLL
    engine = root / "Game2/SpaceEngineers2.dll"
    if sha256(engine.read_bytes()).hexdigest() != release["engine_sha256"]:
        raise ValueError("The installed SE2 engine does not match this plugin update")
    version = release["version"]
    if not isinstance(version, str) or not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", version):
        raise ValueError("Invalid Y51 release version")
    paired = "havok_sha256" in release
    ready = selected_component_hash(plugin, release["dll_sha256"])
    if paired and ready:
        bridge = plugin.resolve(strict=True).with_name(HAVOK)
        ready = plugin.is_symlink() and selected_component_hash(bridge, release["havok_sha256"])
    if ready:
        return f"Y51 {version} is already installed"
    variant = "-Havok" if paired else ""
    package = download(f"{UPDATES}/Y51-SE2Online-{version}{variant}-AMP.zip", 32 << 20)
    install(plugin, read_package(package, release))
    suffix = " with the Linux Havok bridge" if paired else ""
    return f"Installed Y51 {version}{suffix}. Previous release: {plugin.with_suffix('.dll.previous').name}"


def main(root):
    import fcntl
    if not (root / "Plugin" / DLL).is_file():
        raise ValueError("Prepare the SE2 runtime before updating the plugin")
    state = root / "state"
    state.mkdir(exist_ok=True)
    with (state / ".amp.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise ValueError("The game or an update is running. Stop the game and retry.") from None
        print(update(root, read_channel()))


if __name__ == "__main__":
    try:
        main(Path(sys.argv[1]))
    except (OSError, BadZipFile, ValueError, KeyError) as exc:
        sys.exit(f"SE2 AMP update failed: {exc}")
