"""Resolve signed SE2PL releases approved for the AMP Linux runtime."""
import base64
import binascii
from hashlib import sha256
import io
import json
from pathlib import Path
import subprocess
import tempfile
from urllib.error import URLError
from urllib.request import Request, urlopen
import zipfile


CATALOG = "https://se2pl.dev/api/plugins"
# SubjectPublicKeyInfo embedded in the official SE2 Plugin Loader 1.0.8.
PUBLIC_KEY = base64.b64decode(
    "MFkwEwYHKoZIzj0CAQYIKoZIzj0DAQcDQgAEBR91ygyKUlLB1BfQF7ynaHbRXJ+8KaqP"
    "fbUrtTJPfCNx256V3FKBZ5QR5/yPgmtgu6J4LPXKIZru3OKBqvnuEQ=="
)
ENGINE_SHA256 = "1e20004a1f45ea650f667e34b09ae7446bbdc1dc53de3c6ff11bf8bb7f5c601a"
APPROVED = {
    "se2shipyard": (
        "1.0.1", "SE2Shipyard.dll", "00e5a6db7bc0cb6423a197b77fced8f4239cc9ae",
        "7240644b53e05c830636458a339374ea7cc2301d40aec2ae220aae4ef9b84829",
    ),
}


def verify_signature(payload, header):
    try:
        raw = base64.b64decode(header or "", validate=True)
    except (ValueError, binascii.Error):
        raw = b""
    if len(raw) != 64:
        raise ValueError("SE2PL: brak prawidłowego podpisu katalogu.")

    # SE2PL sends IEEE P1363 r||s; OpenSSL's ECDSA verifier requires DER.
    def integer(value):
        value = value.lstrip(b"\0") or b"\0"
        if value[0] & 0x80:
            value = b"\0" + value
        return bytes((2, len(value))) + value

    integers = integer(raw[:32]) + integer(raw[32:])
    with tempfile.TemporaryDirectory(prefix="se2pl-catalog-") as directory:
        key, signature = (Path(directory) / name for name in ("key.der", "signature.der"))
        key.write_bytes(PUBLIC_KEY)
        signature.write_bytes(bytes((0x30, len(integers))) + integers)
        try:
            result = subprocess.run(
                ["openssl", "dgst", "-sha256", "-keyform", "DER", "-verify", str(key),
                 "-signature", str(signature)], input=payload, capture_output=True, timeout=5,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise ValueError("SE2PL: nie można zweryfikować podpisu przez OpenSSL.") from exc
    if result.returncode:
        raise ValueError("SE2PL: niezgodny podpis katalogu.")


def catalog():
    request = Request(CATALOG, headers={"User-Agent": "se2-ubuntu-amp/addons", "Accept": "application/json"})
    try:
        with urlopen(request, timeout=10) as response:
            if response.geturl() != CATALOG:
                raise ValueError("SE2PL: nieoczekiwane przekierowanie katalogu.")
            payload = response.read(1024 * 1024 + 1)
            signature = response.headers.get("X-Catalog-Signature")
    except (URLError, OSError) as exc:
        raise ValueError(f"SE2PL: nie można pobrać katalogu: {exc}") from exc
    if len(payload) > 1024 * 1024:
        raise ValueError("SE2PL: katalog jest za duży.")
    verify_signature(payload, signature)
    return json.loads(payload)["plugins"]


def release(slug, entries):
    if slug == "se2online":
        raise ValueError("SE2 Online jest częścią serwera. Zaktualizuj go przez Status → Update.")
    if slug not in APPROVED:
        raise ValueError(f"SE2PL {slug}: brak wersji sprawdzonej na dedykowanym serwerze Linux.")
    version, dll, commit, digest = APPROVED[slug]
    url = f"https://se2pl.dev/api/download/{slug}/{version}"
    matches = [entry for entry in entries if entry.get("id") == slug]
    if len(matches) != 1:
        raise ValueError(f"SE2PL {slug}: brak jednoznacznego wpisu w podpisanym katalogu.")
    entry = matches[0]
    if tuple(entry.get(field) for field in ("version", "main", "commit", "sha256", "download")) != (
        version, dll, commit, digest, url,
    ):
        raise ValueError(f"SE2PL {slug}: wydanie w katalogu wymaga ponownego testu na Linuxie.")
    return {"name": entry["name"], "version": version, "dll": dll, "sha256": digest, "download": url}


def archive_files(data, manifest):
    if sha256(data).hexdigest() != manifest["sha256"]:
        raise ValueError("SE2PL: niezgodna suma SHA-256 paczki.")
    dll = manifest["dll"]
    stem = Path(dll).stem
    names = {dll, stem + ".deps.json", "0Harmony.dll"}
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        entries = archive.infolist()
        allowed = names | {stem + ".pdb"}
        if (len(entries) != len(set(archive.namelist())) or not names <= set(archive.namelist()) <= allowed
                or sum(entry.file_size for entry in entries) > 8 * 1024 * 1024):
            raise ValueError("SE2PL: paczka nie ma oczekiwanej struktury.")
        return {name: archive.read(name) for name in sorted(names - {dll}) + [dll]}


def install(path, manifest, fetch, atomic):
    archive = path.with_name("package.zip")
    data = archive.read_bytes() if archive.is_file() else b""
    downloaded = sha256(data).hexdigest() != manifest["sha256"]
    if downloaded:
        data = fetch(manifest["download"])
    for name, binary in archive_files(data, manifest).items():
        target = path.with_name(name)
        if not target.is_file() or target.read_bytes() != binary:
            atomic(target, binary)
    if downloaded:
        atomic(archive, data)
