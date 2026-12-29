"""Install the public data snapshots outside the repository. No third-party code is run."""
import hashlib
from pathlib import Path
import sys
import tempfile
from urllib.request import urlopen

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.poe2brain import DATABASE, FILTER, BRAIN_SHA, FILTER_SHA

SOURCES = (
    (DATABASE, BRAIN_SHA, "https://raw.githubusercontent.com/lifan-builds/poe2brain/2aa82d160839643521a53375e90ae59f2e63acc2/data/poe2.sqlite"),
    (FILTER, FILTER_SHA, "https://raw.githubusercontent.com/NeverSinkDev/NeverSink-Filter-for-PoE2/1060872099223f442448b5769f0685e58861c1e3/NeverSink%27s%20filter%202%20-%202-SEMI-STRICT.filter"),
)


def install(dest, digest, url, local=None):
    if dest.exists():
        if hashlib.sha256(dest.read_bytes()).hexdigest() != digest:
            raise ValueError(f"Different file exists: {dest}. Back it up first.")
        return
    dest.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
        target = Path(tmp) / dest.name
        sha = hashlib.sha256()
        with (Path(local).open("rb") if local else urlopen(url, timeout=90)) as stream, target.open("xb") as out:
            while chunk := stream.read(1024*1024):
                if out.tell() + len(chunk) > 100_000_000:
                    raise ValueError("Unexpected size")
                sha.update(chunk)
                out.write(chunk)
        if sha.hexdigest() != digest:
            raise ValueError(f"Unexpected data for {dest.name}")
        target.replace(dest)


if __name__ == "__main__":
    if len(sys.argv) not in (1, 3):
        raise SystemExit("setup_integrations.py [local-sqlite local-filter]")
    for index, source in enumerate(SOURCES):
        install(*source, local=sys.argv[index+1] if len(sys.argv) == 3 else None)
        print("Verified", source[0].name)
