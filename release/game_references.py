"""Read the compiler inputs from the fixed, public Y51 runtime without fetching game content."""
import hashlib
from pathlib import Path
import shutil
import tempfile
from urllib.error import URLError
from urllib.request import Request, urlopen
from zipfile import ZipFile


ENGINE = "4.0.0.3169"
ENGINE_SHA = "1e20004a1f45ea650f667e34b09ae7446bbdc1dc53de3c6ff11bf8bb7f5c601a"
ARCHIVE_PATH = f"updates/Y51_SE2Online-DedicatedRuntime-{ENGINE}-win-x64.zip"
RUNTIME_HOSTS = ("https://se2-online.yellow51.dev", "https://se2.online")
ARCHIVE_SIZE = 7357079452
# Game2 root DLL entries and the ZIP64 central directory. Each byte range has its own digest.
RANGES = (
    (94534397, 304946313, "2573e338fa0a338121022beb770e3cca22537393c3b4a8ba9d4ebeda209ae483"),
    (7350746154, 6333298, "74a6b79417f15207a7a51580c42336a230319215a8f9130fe1be2477b89c8abc"),
)


def open_range(start, end):
    expected = f"bytes {start}-{end}/{ARCHIVE_SIZE}"
    errors = []
    for host in RUNTIME_HOSTS:
        request = Request(f"{host}/{ARCHIVE_PATH}", headers={
            "Range": f"bytes={start}-{end}", "User-Agent": "SE2-AMP publisher", "Accept-Encoding": "identity",
        })
        try:
            response = urlopen(request, timeout=120)
        except URLError as exc:
            errors.append(f"{host}: {exc}")
            continue
        received = response.headers.get("Content-Range")
        if response.status == 206 and received == expected:
            return response
        errors.append(f"{host}: HTTP {response.status}, Content-Range={received!r}, "
                      f"Content-Type={response.headers.get('Content-Type')!r}, "
                      f"Content-Length={response.headers.get('Content-Length')!r}")
        response.close()
    raise ValueError(f"Could not fetch pinned runtime range {expected}: " + "; ".join(errors))


def fetch_game(directory):
    directory.mkdir()
    with tempfile.TemporaryFile() as archive:
        for start, size, digest in RANGES:
            end = start + size - 1
            with open_range(start, end) as response:
                archive.seek(start)
                remaining = size
                actual = hashlib.sha256()
                while remaining:
                    block = response.read(min(1 << 20, remaining))
                    if not block:
                        raise EOFError("Incomplete engine download")
                    archive.write(block)
                    actual.update(block)
                    remaining -= len(block)
                if actual.hexdigest() != digest or response.read(1):
                    raise ValueError("Game runtime range failed integrity verification")
        with ZipFile(archive) as bundle:
            for member in bundle.infolist():
                path = Path(member.filename)
                if path.parent.as_posix() == "runtime/Game2" and path.suffix.lower() == ".dll":
                    with bundle.open(member) as source, (directory / path.name).open("xb") as dest:
                        shutil.copyfileobj(source, dest)
    verify_engine(directory)


def verify_engine(directory):
    with (directory / "SpaceEngineers2.dll").open("rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != ENGINE_SHA:
            raise ValueError("Incompatible Space Engineers 2 engine")
