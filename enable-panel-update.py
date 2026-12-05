"""Enable the Y51 Update button on an existing Docker instance owned by this AMP user."""
import argparse
from contextlib import ExitStack
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import time


# AMP stores these stage types as integers when it serializes an instance.
FETCH_URL_TYPES = ("FetchURL", 1)
EXECUTABLE_TYPES = ("Executable", 8)

SETTING = re.compile(rb"^App\.UpdateSources=([^\r\n]*)", re.MULTILINE)
LEGACY_UPDATER = ("https://raw.githubusercontent.com/vileider/se2-ubuntu-amp/"
                  "9eb1cd5dd5ede09b8b016adaf180557329def263/update_plugin.py")


def setting(data):
    matches = list(SETTING.finditer(data))
    if len(matches) != 1:
        raise ValueError("Expected exactly one App.UpdateSources setting")
    return matches[0]


def planned_stages(current, stages):
    if not isinstance(current, list) or not all(isinstance(stage, dict) for stage in current):
        raise ValueError("Expected an array of AMP update stages")
    legacy_download = {**stages[0], "UpdateSourceData": LEGACY_UPDATER}
    if not current or current in (stages[:2], [legacy_download, stages[1]]):
        return stages

    # AMP versions can serialize extra fields. Identify the managed downloader
    # by its repository and destination, and preserve all unrelated stages.
    upstream = re.compile(
        r"https://raw[.]githubusercontent[.]com/vileider/se2-ubuntu-amp/"
        r"(?:main|[0-9a-f]{40})/update_plugin[.]py"
    )
    downloads = [
        index for index, stage in enumerate(current)
        if stage.get("UpdateSource") in FETCH_URL_TYPES
        and stage.get("UpdateSourceArgs") == "update_plugin.py"
        and upstream.fullmatch(str(stage.get("UpdateSourceData", "")))
    ]
    runners = [
        index for index, stage in enumerate(current)
        if stage.get("UpdateSource") in EXECUTABLE_TYPES
        and re.search(r"\bupdate_plugin[.]py\b", str(stage.get("UpdateSourceArgs", "")))
        and (
            stage.get("UpdateStageName") == stages[1]["UpdateStageName"]
            or stage.get("UpdateSourceData") in ("/usr/bin/python3", "/bin/python3", "python3")
        )
    ]
    if len(downloads) != 1 or len(runners) != 1 or downloads[0] >= runners[0]:
        raise ValueError("Could not identify one managed Y51 downloader followed by its installer; preserving update stages")
    index = downloads[0]
    result = current.copy()
    result[index] = {**current[index], **{
        key: stages[0][key]
        for key in ("UpdateSourceData", "OverwriteExistingFiles", "SkipOnFailure")
    }}
    return result


def needs_change(data, stages):
    current = json.loads(setting(data)[1])
    return current != planned_stages(current, stages)


def install(cfg, stages):
    data = cfg.read_bytes()
    entry = setting(data)
    current = json.loads(entry[1])
    updated = planned_stages(current, stages)
    if updated == current:
        return
    start, end = entry.span(1)
    encoded = json.dumps(updated, separators=(",", ":")).encode()
    with TemporaryDirectory(dir=cfg.parent) as tmp:
        new = Path(tmp) / cfg.name
        shutil.copy2(cfg, new)
        new.write_bytes(data[:start] + encoded + data[end:])
        backup = cfg.with_name(f"{cfg.name}.before-y51-{time.time_ns()}")
        shutil.copy2(cfg, backup)
        new.replace(cfg)
    print(f"Saved previous configuration: {backup}", flush=True)


def running(container):
    names = subprocess.check_output(
        ["docker", "ps", "--filter", f"name=^/{re.escape(container)}$", "--format", "{{.Names}}"],
        text=True)
    return container in names.splitlines()


def main(instance):
    import fcntl
    if not re.fullmatch(r"[A-Za-z0-9_-]+", instance):
        raise ValueError("Invalid instance name")
    directory = Path.home() / ".ampdata/instances" / instance
    cfg = directory / "GenericModule.kvp"
    game = directory / "SpaceEngineers2"
    if cfg.stat().st_uid != os.geteuid() or not (game / "Game2/SpaceEngineers2.dll").is_file():
        raise ValueError("Run as the AMP account that owns this prepared SE2 instance")
    stages = json.loads(Path(__file__).with_name("y51-se2updates.json").read_bytes())
    if [s["UpdateSource"] for s in stages] != ["FetchURL", "Executable", "FetchURL", "Executable", "Executable"]:
        raise ValueError("Expected the Y51 and SE2 add-on update stages")

    container = f"AMP_{instance}"
    was_running = running(container)
    if needs_change(cfg.read_bytes(), stages):
        with ExitStack() as cleanup:
            with (game / "state/.amp.lock").open("a") as lock:
                try:
                    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                except BlockingIOError:
                    raise ValueError("Stop the game in AMP and wait for its final save, then retry") from None
                if was_running:
                    subprocess.run(["ampinstmgr", "-q", instance], check=True)
                if running(container):
                    raise ValueError("The instance container is still running")
                if was_running:
                    # Also restore the instance if writing the configuration fails.
                    cleanup.callback(subprocess.run, ["ampinstmgr", "-s", instance], check=True)
                install(cfg, stages)

    if was_running:
        entry = subprocess.check_output(
            ["docker", "exec", container, "grep", "^App[.]UpdateSources=", "/AMP/GenericModule.kvp"])
    else:
        entry = cfg.read_bytes()
    if needs_change(entry, stages):
        raise ValueError("The container did not load the updated Y51 stage")
    print("SE2_UPDATE_STAGES_OK (" + ("container" if was_running else "offline instance") + ")")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("instance")
    try:
        main(parser.parse_args().instance)
    except (OSError, KeyError, ValueError, subprocess.CalledProcessError) as exc:
        sys.exit(f"SE2 AMP: {exc}")
