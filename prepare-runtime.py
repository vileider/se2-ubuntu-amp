"""Build a private SpaceEngineers2 instance directory from the owner's Y51 downloads."""
import argparse
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import shutil
import stat
import subprocess
import sys
import tarfile
import tempfile
from urllib.request import Request, urlopen
import zipfile

PROJECT = Path(__file__).resolve().parent
SOURCE_HASH = "16566ffa06dd189b41b4835c48f1654b8ff4238b96923e28b4aac1bbb539b96d"
Y51_COMMIT = "8f2ccbe713f54ae894496ef34f2975dfa03a301f"
ENGINE_HASH = "1e20004a1f45ea650f667e34b09ae7446bbdc1dc53de3c6ff11bf8bb7f5c601a"
SDK = "mcr.microsoft.com/dotnet/sdk:10.0-noble@sha256:bef136a371963aaa46ec97882845ef6f54dec15728bb4b128b1c2a400ffbc9b4"
COMPAT_COMMIT = "f713880a05e1ffad2d6b489a6c1bc3c36103e030"
PANEL_ARCHIVE = "se2-standalone.zip"
IMPORT_READY = ".se2-import-ready"
RUNTIME_DIRS = ("Game2", "GameData", "VRage")
IMPORT_ITEMS = (*RUNTIME_DIRS, "Plugin", "pulsar", "native", "SE2-Licenses.txt", "se2-panel-v5.pyz")
MAX_MANIFEST = 16 << 20
MAX_RUNTIME = 32 << 30
NATIVE = [
    ("linux-dependencies", "v1.0.42", "se2-dependencies.tar.gz",
     "c71e5c1af5e65af5072f8c436624ab4b095765e88416eaa1ddfc050fdd04a341", "libSDL3.so.0"),
    ("linux-native-wrappers", "v1.0.66", "se2-native-wrappers.tar.gz",
     "20e73eb8cccd1e6fc00e58dafd040228855b1b74c3929d071f107390e4efd90a", "libVRage.Physics.Native.so"),
]


def verify(path, expected):
    with path.open("rb") as f:
        if hashlib.file_digest(f, "sha256").hexdigest() != expected:
            raise ValueError(f"Unexpected SHA-256 for {path.name}")


def extract_release(url, archive, expected, target):
    with urlopen(Request(url, headers={"User-Agent": "se2-ubuntu-amp"}), timeout=120) as src, archive.open("wb") as dst:
        shutil.copyfileobj(src, dst)
    verify(archive, expected)
    with tarfile.open(archive, "r:gz") as bundle:
        bundle.extractall(target, filter="data")


def prepare_sources(source_zip, target):
    subprocess.run(["git", "init", "-q", str(target)], check=True)
    if source_zip is None:
        subprocess.run(["git", "-C", str(target), "fetch", "--depth=1",
                        "https://github.com/yellow5111/SE2Online.git", Y51_COMMIT], check=True)
        subprocess.run(["git", "-C", str(target), "checkout", "--detach", Y51_COMMIT], check=True)
    else:
        # Keep the original three-argument invocation for hosts rebuilding 0.18.4.
        verify(source_zip, SOURCE_HASH)
        with zipfile.ZipFile(source_zip) as z:
            z.extractall(target)
    patch = PROJECT / "SE2-Linux.patch"
    # Upstream ships CRLF. Normalize just the three patched files before git apply.
    for line in patch.read_text(encoding="utf-8").splitlines():
        if line.startswith("--- a/"):
            p = target / line[6:]
            p.write_bytes(p.read_bytes().replace(b"\r\n", b"\n"))
    apply = ["git", "-c", "core.autocrlf=false", "apply"]
    subprocess.run([*apply, "--check", str(patch)], cwd=target, check=True)
    subprocess.run([*apply, str(patch)], cwd=target, check=True)


def verify_standalone(package):
    runtime = package / "runtime"
    verify(runtime / "Game2/SpaceEngineers2.dll", ENGINE_HASH)
    manifest = json.loads((package / "runtime-manifest.json").read_text(encoding="utf-8-sig"))
    if manifest["EngineVersion"] != "4.0.0.3169":
        raise ValueError("Expected engine version 4.0.0.3169")
    for entry in manifest["Files"]:
        name = entry["Path"].replace("\\", "/")
        if name.startswith(("runtime/Game2/", "runtime/GameData/", "runtime/VRage/")):
            path = (package / name).resolve()
            if not path.is_relative_to(runtime) or path.stat().st_size != entry["Bytes"]:
                raise ValueError(f"Invalid standalone file: {name}")
    return runtime


def build(docker, src, game, project, property_name):
    subprocess.run([*docker, "run", "--rm", "--user", f"{os.getuid()}:{os.getgid()}",
                    "-e", "HOME=/tmp", "-e", "DOTNET_CLI_HOME=/tmp",
                    "-v", f"{src}:/src", "-v", f"{game}:/game:ro", "-w", "/src",
                    SDK, "dotnet", "build", project, "-c", "Release", f"-p:{property_name}=/game"], check=True)


def assemble(source, runtime, out, work, compile_plugin, *, move_game=False):
    shutil.copy2(PROJECT / "updates/se2-panel-v5.pyz", out / "se2-panel-v5.pyz")
    y51 = work / "y51"
    prepare_sources(source, y51)
    compile_plugin(y51, runtime / "Game2", "Y51_SE2Online/Y51_SE2Online.csproj", "SE2Bin")
    plugin = y51 / "Y51_SE2Online/bin/Release"
    (out / "Plugin").mkdir()
    for name in ("Y51_SE2Online.dll", "Y51_SE2Online.deps.json", "0Harmony.dll"):
        shutil.copy2(plugin / name, out / "Plugin" / name)
    shutil.copytree(plugin / "Content", out / "Plugin/Content")
    shutil.copy2(y51 / "LICENSE", out / "Plugin/LICENSE")
    compat = work / "linux-compat2"
    subprocess.run(["git", "init", "-q", str(compat)], check=True)
    subprocess.run(["git", "-C", str(compat), "fetch", "--depth=1",
                    "https://github.com/CometWorks/linux-compat2.git", COMPAT_COMMIT], check=True)
    subprocess.run(["git", "-C", str(compat), "checkout", "--detach", COMPAT_COMMIT], check=True)
    compile_plugin(compat, runtime / "Game2", "ClientPlugin/ClientPlugin.csproj", "Game2")

    pulsar = out / "pulsar"
    asset = "pulsar-v2.4.3-linux-x64.tar.gz"
    req = Request("https://api.github.com/repos/SpaceGT/Pulsar/releases/tags/v2.4.3",
                  headers={"User-Agent": "se2-ubuntu-amp"})
    with urlopen(req, timeout=30) as response:
        release = json.load(response)
    entry = next(a for a in release["assets"] if a["name"] == asset)
    digest = entry.get("digest") or ""
    if not digest.startswith("sha256:"):
        raise ValueError("GitHub did not supply a SHA-256 digest for the Pulsar release.")
    extract_release(entry["browser_download_url"], work / asset, digest[7:], pulsar)
    (pulsar / "Modern.bin").chmod(0o755)
    mod = pulsar / "Modern/Local/linux-compat"
    mod.mkdir(parents=True, exist_ok=True)
    shutil.copy2(compat / "ClientPlugin/bin/Release/net10.0/LinuxCompat.dll", mod / "plugin.dll")
    shutil.copy2(compat / "ClientPlugin/ClientPlugin.xml", mod / "plugin.xml")
    shutil.copy2(compat / "LICENSE", mod / "LICENSE")

    libs = out / "native/lib"
    libs.mkdir(parents=True)
    for repo, tag, name, sha, sentinel in NATIVE:
        extracted = work / repo
        extract_release(f"https://github.com/CometWorks/{repo}/releases/download/{tag}/{name}",
                        work / name, sha, extracted)
        matches = list(extracted.rglob(sentinel))
        if len(matches) != 1:
            raise ValueError(f"Expected one {sentinel} in {name}")
        shutil.copytree(matches[0].parent, libs, dirs_exist_ok=True, symlinks=True)
    for name in RUNTIME_DIRS:
        if move_game:
            (runtime / name).rename(out / name)
        else:
            shutil.copytree(runtime / name, out / name)
    shutil.copy2(runtime / "SE2-Licenses.txt", out / "SE2-Licenses.txt")


def archive_path(name):
    name = name.replace("\\", "/")
    path = PurePosixPath(name)
    if path.is_absolute() or not path.parts or ".." in path.parts or ":" in name:
        raise ValueError(f"Unsafe archive path: {name}")
    return path


def extract_standalone(archive, package):
    with zipfile.ZipFile(archive) as bundle:
        files = {}
        for entry in bundle.infolist():
            name = archive_path(entry.filename)
            if entry.filename.endswith(("/", "\\")):
                continue
            if name in files or stat.S_ISLNK(entry.external_attr >> 16):
                raise ValueError(f"Duplicate path or symbolic link in standalone ZIP: {name}")
            files[name] = entry

        manifests = [name for name in files
                     if name.name == "runtime-manifest.json" and len(name.parts) <= 2]
        if len(manifests) != 1:
            raise ValueError("Expected one runtime-manifest.json at the ZIP root or in its top-level folder.")
        manifest_name = manifests[0]
        manifest_entry = files[manifest_name]
        if manifest_entry.file_size > MAX_MANIFEST:
            raise ValueError("The standalone runtime manifest is too large.")
        manifest_data = bundle.read(manifest_entry)
        manifest = json.loads(manifest_data.decode("utf-8-sig"))
        if manifest["EngineVersion"] != "4.0.0.3169":
            raise ValueError("This template requires the SE2 4.0.0.3169 standalone runtime.")
        selected = {}
        for entry in manifest["Files"]:
            name = archive_path(entry["Path"])
            if name.parts[0] != "runtime" or len(name.parts) < 2:
                continue
            if name.parts[1] not in RUNTIME_DIRS and name != PurePosixPath("runtime/SE2-Licenses.txt"):
                continue
            member = files.get(manifest_name.parent / name)
            if name in selected or member is None or member.file_size != entry["Bytes"]:
                raise ValueError(f"Missing, duplicate or wrong size in standalone ZIP: {name}")
            selected[name] = member

        for required in ("runtime/Game2/SpaceEngineers2.dll", "runtime/SE2-Licenses.txt"):
            if PurePosixPath(required) not in selected:
                raise ValueError(f"Missing standalone manifest entry: {required}")
        size = sum(entry.file_size for entry in selected.values())
        if size > MAX_RUNTIME:
            raise ValueError("The extracted standalone runtime exceeds 32 GiB.")
        if shutil.disk_usage(package.parent).free < size + (1 << 30):
            raise ValueError("Free disk space for the extracted game files and 1 GiB of build files.")

        package.mkdir()
        (package / "runtime-manifest.json").write_bytes(manifest_data)
        for name, entry in selected.items():
            target = package.joinpath(*name.parts)
            target.parent.mkdir(parents=True, exist_ok=True)
            with bundle.open(entry) as src, target.open("xb") as dst:
                shutil.copyfileobj(src, dst, length=1 << 20)
    return verify_standalone(package)


def build_in_panel(work, src, game, project, property_name):
    dotnet = Path("/opt/se2-amp/dotnet/dotnet")
    if not dotnet.is_file():
        dotnet = shutil.which("dotnet")
        if dotnet is None:
            raise ValueError("The SE2 panel image must include the .NET 10 SDK.")
    home = work / "dotnet-home"
    home.mkdir(exist_ok=True)
    env = dict(os.environ, HOME=str(home), DOTNET_CLI_HOME=str(home),
               DOTNET_CLI_TELEMETRY_OPTOUT="1", DOTNET_NOLOGO="1")
    subprocess.run([str(dotnet), "build", project, "-c", "Release",
                    f"-p:{property_name}={game}"], env=env, cwd=src, check=True)


def exists(path):
    return path.exists() or path.is_symlink()


def same_launcher(path, reference):
    return (not path.is_symlink() and path.is_file()
            and path.stat().st_size == reference.stat().st_size
            and path.read_bytes() == reference.read_bytes())


def finish_import(root, ready):
    from service import check_files

    launcher = IMPORT_ITEMS[-1]
    for name in IMPORT_ITEMS:
        src, dst = ready / name, root / name
        if exists(src) and exists(dst) and name == launcher and same_launcher(dst, src):
            continue
        if exists(src) == exists(dst):
            raise ValueError(f"Cannot resume standalone import. Check {dst} and {src} in AMP File Manager.")
    for name in IMPORT_ITEMS:
        src, dst = ready / name, root / name
        if exists(src):
            if name == launcher and exists(dst):
                src.unlink()
            else:
                src.rename(dst)
    check_files(root)
    ready.rmdir()
    print("SE2 standalone runtime imported successfully.", flush=True)


def import_from_panel(root):
    import fcntl
    from service import check_files

    root.mkdir(parents=True, exist_ok=True)
    state = root / "state"
    state.mkdir(exist_ok=True)
    ready = root / IMPORT_READY
    launcher = IMPORT_ITEMS[-1]
    with (state / ".amp.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if exists(ready):
            if ready.is_symlink() or not ready.is_dir():
                raise ValueError(f"Invalid standalone import directory: {ready}")
            finish_import(root, ready)
            return
        try:
            check_files(root)
        except ValueError:
            pass
        else:
            print("SE2 runtime is already installed.", flush=True)
            return

        archive = root / PANEL_ARCHIVE
        if not archive.is_file() or archive.is_symlink():
            raise ValueError(f"In AMP File Manager, upload {PANEL_ARCHIVE} to SpaceEngineers2, then click Update.")
        for name in IMPORT_ITEMS:
            path = root / name
            if exists(path) and not (name == launcher and same_launcher(path, PROJECT / "updates" / launcher)):
                raise ValueError(f"Existing runtime file blocks the import: {path}")

        with tempfile.TemporaryDirectory(prefix=".se2-build-", dir=root) as tmp:
            work = Path(tmp)
            print("Extracting and checking the SE2 standalone runtime.", flush=True)
            runtime = extract_standalone(archive, work / "package")
            out = work / "instance"
            out.mkdir()
            assemble(None, runtime, out, work, lambda *args: build_in_panel(work, *args), move_game=True)
            check_files(out)
            out.rename(ready)
        finish_import(root, ready)


def stage(source, standalone, dest, docker):
    if dest.exists() or dest.is_symlink():
        raise ValueError(f"Destination already exists: {dest}")
    if dest.is_relative_to(PROJECT) or dest.is_relative_to(standalone):
        raise ValueError("Choose a new destination outside the checkout and the standalone download.")
    runtime = verify_standalone(standalone)
    dest.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="se2-build-", dir=dest.parent) as tmp:
        work = Path(tmp)
        out = work / "instance"
        out.mkdir()
        assemble(source, runtime, out, work, lambda *args: build(docker, *args))
        subprocess.run([*docker, "run", "--rm", "--network", "none", "--user", f"{os.getuid()}:{os.getgid()}",
                        "--entrypoint", "/usr/bin/python3", "-v", f"{out}:/instance:ro", "-w", "/instance",
                        "local/se2-y51-amp:0.18.4-r2", "-B", "/instance/se2-panel-v5.pyz", "--check"], check=True)
        out.rename(dest)
    print(f"Prepared {dest}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    if sys.argv[1:2] == ["--import-archive"]:
        parser.add_argument("--import-archive", type=Path, metavar="INSTANCE", required=True)
        args = parser.parse_args()
        try:
            import_from_panel(args.import_archive.resolve())
        except (OSError, ValueError, KeyError, TypeError, zipfile.BadZipFile, subprocess.CalledProcessError) as error:
            parser.exit(1, f"SE2 standalone import: {error}\n")
        return
    parser.add_argument("source_zip", type=Path, nargs="?",
                        help="Legacy build only: supply the original 0.18.4 source ZIP to build 0.18.4")
    parser.add_argument("standalone", type=Path, help="Extracted standalone.1 directory containing runtime/")
    parser.add_argument("destination", type=Path, help="New private instance directory outside this repository")
    parser.add_argument("--sudo-docker", action="store_true", help="Run only the Docker commands using sudo")
    args = parser.parse_args()
    stage(args.source_zip.resolve() if args.source_zip else None, args.standalone.resolve(), args.destination.resolve(),
          ["sudo", "docker"] if args.sudo_docker else ["docker"])


if __name__ == "__main__":
    main()
