"""Build and publish compatible Y51 releases for AMP."""
import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import sys
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from zipfile import ZIP_DEFLATED, ZipFile

from game_references import ENGINE, ENGINE_SHA, fetch_game, verify_engine

# The standalone updater validates the same archive before either publishing
# or installing it, including the exact set of files and both component hashes.
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from update_plugin import HAVOK, LICENSE, read_package

CHANNEL = ROOT / "updates" / f"stable-{ENGINE}.json"
HAVOK_CHANNEL = ROOT / "updates" / f"stable-havok-{ENGINE}.json"
HAVOK_SOURCE = ROOT / "release" / "havok"
HAVOK_VERSION = "0.18.14"
HAVOK_COMMIT = "f014bc27a3401f2252497be2d947536dd4a5463c"
NATIVE_LINUX_VERSION = (0, 18, 15)
HAVOK_PHYSICS_SHA = "23666dfa0b08e4786393b4bbbf856b37d7c43bfc828420c3b57b802f478f457a"
SOURCE = "https://github.com/yellow5111/SE2Online.git"
FEED = "https://se2.online/version.php"
DLL = "Y51_SE2Online.dll"
ASSEMBLY = "Y51_SE2Online/Properties/AssemblyInfo.cs"
# Git tree/blob IDs from the initial Linux runtime. A DLL-only installer cannot update these.
INPUTS = {
    "Y51_SE2Online/Content": {"73e6056a37038779e68aacb449e0756a62d18a2f"},
    # 0.18.15 excludes side-build directories and optionally compiles the author's build seal.
    "Y51_SE2Online/Y51_SE2Online.csproj": {
        "79eac2f75c910cc2259db6c6433b300559260fa6", "c47827b140ac315efeef601e688bb73a6f05aa3a",
    },
}


def number(version):
    if not isinstance(version, str) or not re.fullmatch(r"(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)", version):
        raise ValueError(f"Invalid release version: {version!r}")
    return tuple(map(int, version.split(".")))


def release_json(url):
    request = Request(url, headers={"User-Agent": "SE2-AMP publisher", "Cache-Control": "no-cache"})
    with urlopen(request, timeout=30) as response:
        return json.loads(response.read(65537))


def github_release():
    # Release announcements accompany changes to the plugin's assembly version on main.
    url = f"https://api.github.com/repos/yellow5111/SE2Online/commits?sha=main&path={ASSEMBLY}&per_page=1"
    commits = release_json(url)
    message = commits[0]["commit"]["message"] if commits else ""
    version = re.match(r"Version ([0-9]+\.[0-9]+\.[0-9]+):", message)
    engine = re.search(r"^For SE2 ([0-9.]+) \(server runtime ([0-9.]+)\)\.", message, re.MULTILINE)
    if not version or not engine or engine[1] != engine[2]:
        raise ValueError("The latest upstream assembly change does not identify a dedicated server release")
    print(f"Using the upstream release announcement at {commits[0]['sha']}")
    return {"version": version[1], "engine": engine[2]}


def latest():
    try:
        package = release_json(FEED)["server"]
    except HTTPError as exc:
        if exc.code != 403:
            raise
        print("Y51 update feed returned HTTP 403; checking the author's GitHub release announcement")
        package = github_release()
    version = package["version"]
    number(version)
    if package.get("engine") != ENGINE:
        raise ValueError(f"Y51 {version} requires engine {package.get('engine')}; the AMP channel targets {ENGINE}")
    return version


def git(repo, *args):
    return subprocess.check_output(["git", "-C", str(repo), *args], text=True).strip()


def checkout(target, version):
    # Follow release version changes, even when main already contains work on the following version.
    subprocess.run(["git", "-c", "core.autocrlf=false", "clone", "--quiet", "--no-checkout",
                    "--filter=blob:none", SOURCE, str(target)], check=True)
    declaration = f'[assembly: AssemblyInformationalVersion("{version}")]'
    changes = git(target, "log", "--first-parent", "--format=%H", "origin/main", "--", ASSEMBLY).splitlines()
    for index, commit in enumerate(changes):
        if declaration not in git(target, "show", f"{commit}:{ASSEMBLY}").splitlines():
            continue
        if index + 1 < len(changes) and declaration in git(target, "show", f"{changes[index + 1]}:{ASSEMBLY}").splitlines():
            continue  # Metadata changed after the version bump.
        for name, expected in INPUTS.items():
            if git(target, "rev-parse", f"{commit}:{name}") not in expected:
                raise ValueError(f"Y51 {version} changed {name}; a DLL-only update needs compatibility review")
        git(target, "checkout", "--quiet", "--detach", commit)
        return commit
    raise ValueError(f"No published source for server release {version} yet")


def apply_patch(source, patch):
    for line in patch.read_text(encoding="utf-8").splitlines():
        if line.startswith("--- a/"):
            path = source / line[6:]
            path.write_bytes(path.read_bytes().replace(b"\r\n", b"\n"))
    git(source, "-c", "core.autocrlf=false", "apply", "--check", str(patch))
    git(source, "-c", "core.autocrlf=false", "apply", str(patch))


def build_havok(source, game, work, version, commit):
    modern = number(version) >= NATIVE_LINUX_VERSION
    if not modern and (version, commit) != (HAVOK_VERSION, HAVOK_COMMIT):
        raise ValueError("The Linux Havok port has only been validated for its pinned Y51 source")
    if sha256((game / "VRage.Physics.Native.dll").read_bytes()).hexdigest() != HAVOK_PHYSICS_SHA:
        raise ValueError("The physics library does not match the verified Linux Havok build")
    apply_patch(source, HAVOK_SOURCE / ("amp-linux.patch" if modern else "managed.patch"))
    shutil.copyfile(HAVOK_SOURCE / "LinuxHavokBridge.cs",
                    source / "Y51_SE2Online/Y51_SE2Online/KeenNetcode/LinuxHavokBridge.cs")
    bridge = work / HAVOK
    subprocess.run(["g++", "-std=c++17", "-Wall", "-Wextra", "-Werror", "-O2", "-fPIC", "-shared",
                    str(HAVOK_SOURCE / "bridge.cpp"), "-ldl", "-o", str(bridge)], check=True)
    return bridge


def build(version, output, game=None, havok=False):
    number(version)
    with tempfile.TemporaryDirectory(prefix="amp-channel-") as tmp:
        work = Path(tmp)
        source = work / "source"
        commit = checkout(source, version)
        print(f"Building Y51 {version} at {commit}", flush=True)
        patch = ROOT / ("release/amp-linux.patch" if number(version) >= NATIVE_LINUX_VERSION else "SE2-Linux.patch")
        apply_patch(source, patch)
        if game is None:
            game = work / "Game2"
            fetch_game(game)
        verify_engine(game)
        bridge = build_havok(source, game, work, version, commit) if havok else None
        project = source / "Y51_SE2Online/Y51_SE2Online.csproj"
        subprocess.run(["dotnet", "build", str(project), "-c", "Release", f"-p:SE2Bin={game.resolve()}",
                        "-p:ContinuousIntegrationBuild=true", "--verbosity", "quiet"], check=True)
        plugin = project.parent / "bin/Release"
        # The AMP launcher JITs the game IL on Linux. The shipped ReadyToRun images target Windows.
        subprocess.run(["dotnet", "run", "--project", str(ROOT / "release/smoke/Smoke.csproj"),
                        "-c", "Release", "--", str(plugin), str(game.resolve()), version],
                       env={**os.environ, "COMPlus_ReadyToRun": "0"}, check=True)
        output.mkdir(parents=True, exist_ok=True)
        archive = output / "package.zip"
        with ZipFile(archive, "w", ZIP_DEFLATED) as bundle:
            bundle.write(plugin / DLL, DLL)
            bundle.write(source / "LICENSE", LICENSE)
            if bridge is not None:
                bundle.write(bridge, HAVOK)
        manifest = {"version": version, "engine_sha256": ENGINE_SHA,
                    "zip_sha256": sha256(archive.read_bytes()).hexdigest(),
                    "dll_sha256": sha256((plugin / DLL).read_bytes()).hexdigest(), "source_commit": commit}
        if bridge is not None:
            manifest["havok_sha256"] = sha256(bridge.read_bytes()).hexdigest()
        (output / "channel.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")


def promote(artifact, expected):
    """Only copy the two allowed outputs. Run in a fresh checkout after the unprivileged build."""
    manifest = json.loads((artifact / "channel.json").read_bytes())
    if manifest["version"] != expected or manifest["engine_sha256"] != ENGINE_SHA:
        raise ValueError("Release does not match the requested engine and version")
    if not re.fullmatch("[0-9a-f]{40}", manifest["source_commit"]):
        raise ValueError("Missing upstream commit")
    havok = "havok_sha256" in manifest
    if (havok and number(expected) < NATIVE_LINUX_VERSION
            and (expected, manifest["source_commit"]) != (HAVOK_VERSION, HAVOK_COMMIT)):
        raise ValueError("The Havok candidate does not match its pinned source")
    channel = HAVOK_CHANNEL if havok else CHANNEL
    current = json.loads(channel.read_bytes()) if channel.exists() else None
    if current and number(expected) < number(current["version"]):
        raise ValueError("Refusing to downgrade the stable release")
    variant = "-Havok" if havok else ""
    target = channel.parent / f"Y51-SE2Online-{expected}{variant}-AMP.zip"
    if current and number(expected) == number(current["version"]):
        if (manifest["source_commit"] != current.get("source_commit")
                or sha256(target.read_bytes()).hexdigest() != current["zip_sha256"]):
            raise ValueError("Published version or source has changed; refusing to overwrite")
        print(f"Y51 {expected} has already been published")
        return
    archive = artifact / "package.zip"
    if archive.stat().st_size > 32 << 20:
        raise ValueError("Invalid release ZIP")
    read_package(archive.read_bytes(), manifest)
    if target.exists():
        raise ValueError("Versioned package already exists")
    shutil.copyfile(archive, target)
    channel.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=["check", "build", "promote"])
    parser.add_argument("--version")
    parser.add_argument("--output", type=Path)
    parser.add_argument("--game", type=Path, help="Existing matching game assemblies for a local build")
    parser.add_argument("--havok", action="store_true", help="Build the paired Linux Havok release")
    args = parser.parse_args()
    if args.action == "check":
        version = latest()
        variants = []
        for name, path in (("standard", CHANNEL), ("havok", HAVOK_CHANNEL)):
            current = json.loads(path.read_bytes())["version"]
            if number(version) > number(current):
                variants.append({"variant": name})
            print(f"Upstream server {version}; published {name} package {current}")
        if os.environ.get("GITHUB_OUTPUT"):
            with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as out:
                print(f"version={version}\nneeded={str(bool(variants)).lower()}\nvariants={json.dumps(variants)}", file=out)
    elif args.action == "build":
        build(args.version, args.output.resolve(), args.game, args.havok)
    else:
        promote(args.output, args.version)
