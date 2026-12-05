"""Build and publish compatible Y51 releases in the format already consumed by AMP v5/v6."""
import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from zipfile import ZIP_DEFLATED, ZipFile

from game_references import ENGINE, ENGINE_SHA, fetch_game, verify_engine

ROOT = Path(__file__).resolve().parents[1]
CHANNEL = ROOT / "updates" / f"stable-{ENGINE}.json"
SOURCE = "https://github.com/yellow5111/SE2Online.git"
FEED = "https://se2.online/version.php"
DLL = "Y51_SE2Online.dll"
ASSEMBLY = "Y51_SE2Online/Properties/AssemblyInfo.cs"
# Git tree/blob IDs from the initial Linux runtime. A DLL-only installer cannot update these.
INPUTS = {"Y51_SE2Online/Content": "73e6056a37038779e68aacb449e0756a62d18a2f",
          "Y51_SE2Online/Y51_SE2Online.csproj": "79eac2f75c910cc2259db6c6433b300559260fa6"}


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
            if git(target, "rev-parse", f"{commit}:{name}") != expected:
                raise ValueError(f"Y51 {version} changed {name}; a DLL-only update needs compatibility review")
        git(target, "checkout", "--quiet", "--detach", commit)
        return commit
    raise ValueError(f"No published source for server release {version} yet")


def build(version, output, game=None):
    number(version)
    with tempfile.TemporaryDirectory(prefix="amp-channel-") as tmp:
        work = Path(tmp)
        source = work / "source"
        commit = checkout(source, version)
        print(f"Building Y51 {version} at {commit}", flush=True)
        patch = ROOT / "SE2-Linux.patch"
        for line in patch.read_text().splitlines():
            if line.startswith("--- a/"):
                path = source / line[6:]
                path.write_bytes(path.read_bytes().replace(b"\r\n", b"\n"))
        git(source, "-c", "core.autocrlf=false", "apply", "--check", str(patch))
        git(source, "-c", "core.autocrlf=false", "apply", str(patch))
        if game is None:
            game = work / "Game2"
            fetch_game(game)
        verify_engine(game)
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
            bundle.write(source / "LICENSE", "LICENSE-Y51.txt")
        manifest = {"version": version, "engine_sha256": ENGINE_SHA,
                    "zip_sha256": sha256(archive.read_bytes()).hexdigest(),
                    "dll_sha256": sha256((plugin / DLL).read_bytes()).hexdigest(), "source_commit": commit}
        (output / "channel.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")


def promote(artifact, expected):
    """Only copy the two allowed outputs. Run in a fresh checkout after the unprivileged build."""
    manifest = json.loads((artifact / "channel.json").read_bytes())
    if manifest["version"] != expected or manifest["engine_sha256"] != ENGINE_SHA:
        raise ValueError("Release does not match the requested engine and version")
    if not re.fullmatch("[0-9a-f]{40}", manifest["source_commit"]):
        raise ValueError("Missing upstream commit")
    current = json.loads(CHANNEL.read_bytes())
    if number(expected) < number(current["version"]):
        raise ValueError("Refusing to downgrade the stable release")
    target = CHANNEL.parent / f"Y51-SE2Online-{expected}-AMP.zip"
    if number(expected) == number(current["version"]):
        if (manifest["source_commit"] != current.get("source_commit")
                or sha256(target.read_bytes()).hexdigest() != current["zip_sha256"]):
            raise ValueError("Published version or source has changed; refusing to overwrite")
        print(f"Y51 {expected} has already been published")
        return
    archive = artifact / "package.zip"
    if archive.stat().st_size > 32 << 20 or sha256(archive.read_bytes()).hexdigest() != manifest["zip_sha256"]:
        raise ValueError("Invalid release ZIP")
    with ZipFile(archive) as bundle:
        if sorted(bundle.namelist()) != sorted([DLL, "LICENSE-Y51.txt"]) or bundle.getinfo(DLL).file_size > 64 << 20:
            raise ValueError("Unexpected release contents")
        if sha256(bundle.read(DLL)).hexdigest() != manifest["dll_sha256"]:
            raise ValueError("Invalid Linux DLL")
    if target.exists():
        raise ValueError("Versioned package already exists")
    shutil.copyfile(archive, target)
    CHANNEL.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=["check", "build", "promote"])
    parser.add_argument("--version")
    parser.add_argument("--output", type=Path)
    parser.add_argument("--game", type=Path, help="Existing matching game assemblies for a local build")
    args = parser.parse_args()
    if args.action == "check":
        version = latest()
        current = json.loads(CHANNEL.read_bytes())["version"]
        needed = number(version) > number(current)
        print(f"Upstream server {version}; published AMP Linux package {current}; build required: {needed}")
        if os.environ.get("GITHUB_OUTPUT"):
            with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as out:
                print(f"version={version}\nneeded={str(needed).lower()}", file=out)
    elif args.action == "build":
        build(args.version, args.output.resolve(), args.game)
    else:
        promote(args.output, args.version)
