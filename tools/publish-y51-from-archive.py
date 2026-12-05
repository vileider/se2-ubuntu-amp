"""Publish a Y51 Linux plugin from a local Game2 DLL archive using Git and Docker."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

REPO = "https://github.com/vileider/se2-ubuntu-amp.git"
SDK = "mcr.microsoft.com/dotnet/sdk:10.0-noble@sha256:bef136a371963aaa46ec97882845ef6f54dec15728bb4b128b1c2a400ffbc9b4"
CHANNEL = "updates/stable-4.0.0.3169.json"
HAVOK_CHANNEL = "updates/stable-havok-4.0.0.3169.json"

# The container sees the archive and build scripts read-only. Git authentication
# and the checkout used for publication stay on the host.
BUILD = """set -eu
version="$1"
shift
missing=""
for package in python3 git; do
    if ! command -v "$package" >/dev/null; then missing="$missing $package"; fi
done
if [ "$#" -gt 0 ] && ! command -v g++ >/dev/null; then missing="$missing g++"; fi
if [ -n "$missing" ]; then
    apt-get update -qq
    DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends $missing
fi
mkdir -p /work/Game2
cp -r /inputs/release /work/release
cp /inputs/SE2-Linux.patch /work/SE2-Linux.patch
cp /inputs/update_plugin.py /work/update_plugin.py
cd /work
python3 - <<'PY'
import pathlib, shutil, tarfile
with tarfile.open('/inputs/game.tar.gz', 'r|gz') as archive:
    for entry in archive:
        path = pathlib.PurePosixPath(entry.name)
        if entry.isdir() and not path.parts:
            continue
        if (not entry.isreg() or len(path.parts) != 1 or path.suffix.lower() != '.dll'
                or chr(92) in entry.name):
            raise ValueError(f'Unexpected entry in the Game2 archive: {entry.name!r}')
        with archive.extractfile(entry) as src, (pathlib.Path('Game2') / path.name).open('xb') as dst:
            shutil.copyfileobj(src, dst)
PY
python3 release/channel.py build --version "$version" --game /work/Game2 --output /candidate "$@"
"""


def run(*args, cwd=None):
    subprocess.run(args, cwd=cwd, check=True)


def git(repo, *args):
    return subprocess.check_output(["git", *args], cwd=repo).strip()


def build(repo, archive, version, candidate, havok=False):
    mounts = [(archive, "/inputs/game.tar.gz"), (repo / "release", "/inputs/release"),
              (repo / "SE2-Linux.patch", "/inputs/SE2-Linux.patch"),
              (repo / "update_plugin.py", "/inputs/update_plugin.py")]
    options = []
    for source, target in mounts:
        options.extend(["-v", f"{source}:{target}:ro"])
    run("docker", "run", "--rm", "--platform", "linux/amd64", *options,
        "-v", f"{candidate}:/candidate", SDK, "bash", "-ec", BUILD, "--", version,
        *(["--havok"] if havok else []))


def publish(repo, candidate, version, havok=False):
    variant = "-Havok" if havok else ""
    channel = HAVOK_CHANNEL if havok else CHANNEL
    package = f"updates/Y51-SE2Online-{version}{variant}-AMP.zip"
    run("git", "pull", "--ff-only", "origin", "main", cwd=repo)
    run(sys.executable, "release/channel.py", "promote", "--version", version,
        "--output", str(candidate), cwd=repo)
    run(sys.executable, "-m", "unittest", "test_update_plugin", cwd=repo)
    run("git", "add", "--", channel, package, cwd=repo)
    if git(repo, "diff", "--cached", "--name-only"):
        run("git", "commit", "-m", f"Publish compatible Y51 {version}{variant} for AMP", cwd=repo)
        run("git", "push", "origin", "HEAD:refs/heads/main", cwd=repo)
    run("git", "fetch", "--quiet", "origin", "main", cwd=repo)
    manifest = json.loads(git(repo, "show", f"FETCH_HEAD:{channel}"))
    remote_zip = subprocess.check_output(["git", "show", f"FETCH_HEAD:{package}"], cwd=repo)
    if (manifest != json.loads((repo / channel).read_bytes()) or manifest["version"] != version
            or hashlib.sha256(remote_zip).hexdigest() != manifest["zip_sha256"]):
        raise ValueError("Remote release failed verification; check the stable channel")
    print(f"Verified Y51 {version} in the AMP channel. Source: {manifest['source_commit']}", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("version")
    parser.add_argument("archive", type=Path)
    parser.add_argument("--havok", action="store_true", help="Publish the paired Linux Havok release")
    args = parser.parse_args()
    if not re.fullmatch(r"(?:0|[1-9][0-9]*)(?:\.(?:0|[1-9][0-9]*)){2}", args.version):
        parser.error("Expected a three-part release version")
    archive = args.archive.resolve(strict=True)
    if not archive.is_file():
        parser.error("Expected a Game2 DLL archive")
    if not shutil.which("git") or not shutil.which("docker"):
        parser.error("Git and Docker with Linux containers are required on this computer")
    with tempfile.TemporaryDirectory(prefix="y51-local-") as tmp:
        repo = Path(tmp) / "publisher"
        candidate = Path(tmp) / "candidate"
        candidate.mkdir()
        run("git", "-c", "core.autocrlf=false", "clone", "--quiet", "--depth", "1",
            "--branch", "main", REPO, str(repo))
        channel = repo / (HAVOK_CHANNEL if args.havok else CHANNEL)
        release = json.loads(channel.read_bytes()) if channel.exists() else None
        current = tuple(map(int, release["version"].split("."))) if release else ()
        wanted = tuple(map(int, args.version.split(".")))
        if current >= wanted:
            print(f"AMP currently publishes Y51 {release['version']}.")
            if current > wanted:
                raise ValueError("Refusing to downgrade the stable channel")
            run(sys.executable, "-m", "unittest", "test_update_plugin", cwd=repo)
            return
        run("git", "var", "GIT_AUTHOR_IDENT", cwd=repo)
        run("git", "var", "GIT_COMMITTER_IDENT", cwd=repo)
        run(sys.executable, "-m", "unittest", "discover", "-s", "release", cwd=repo)
        build(repo, archive, args.version, candidate, args.havok)
        try:
            publish(repo, candidate, args.version, args.havok)
        except Exception:
            saved = Path(tempfile.mkdtemp(prefix="y51-built-"))
            for name in ("package.zip", "channel.json"):
                shutil.copyfile(candidate / name, saved / name)
            print(f"Built candidate retained at {saved}", file=sys.stderr)
            raise


if __name__ == "__main__":
    main()
