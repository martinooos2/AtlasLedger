"""Install pinned TrueDiv templates and optional exchange icons."""
import argparse
import hashlib
import json
from pathlib import Path
import tempfile
import urllib.parse
import urllib.request
import zipfile

ROOT = Path(__file__).resolve().parent
REV = '14c9541ee6a0291dd43a368b8eb852f5bd30670a'
URL = f'https://codeload.github.com/NatanB4/truediv/zip/{REV}'
MANIFEST = ROOT / "templates.sha256.json"
SUPPLEMENT = ROOT / "supplemental-templates.json"
FORGEMARKS = ROOT / "forgemark-templates.json"


def install_icons(manifest, local_icons=None, *, idols=False, fragments=False, conquerors=False):
    """Verify cached icons first. Supplying a local folder prevents all downloads."""
    ninja = idols or fragments or conquerors
    host = "assets.poe.ninja" if ninja else "web.poecdn.com"
    prefix = "/poe2/items/soulcore/" if idols else "/gen/image/"
    if fragments:
        prefix = ("/poe2/items/mapfragment/", "/poe2/items/stackablecurrency/")
    if conquerors:
        prefix = ("/poe2/items/pinnaclekeystackable/", "/poe2/items/stackablecurrency/")
    suffix = ".webp" if ninja else ".png"
    limit = 512 * 1024
    directory = ROOT / "data" / "supplement"
    for key, info in manifest.items():
        if not key.isascii() or not key.replace("-", "").isalnum():
            raise ValueError("Invalid icon ID.")
        name, url = info["file"], info["url"]
        parts = urllib.parse.urlsplit(url)
        if (parts.scheme != "https" or parts.netloc != host
                or not parts.path.startswith(prefix) or parts.query or parts.fragment
                or name != parts.path.split("/")[-1] or Path(name).name != name
                or not name.endswith(suffix)):
            raise ValueError(f"Invalid icon URL for {key}")
        dest = (directory / (key + suffix)).resolve()
        if not dest.is_relative_to(directory):
            raise ValueError("Invalid icon path.")
        # Some CDN PNGs were re-encoded with identical pixels. Accept only pinned files.
        digests = (info["sha256"], info.get("alternate_sha256"))
        if (dest.is_file() and dest.stat().st_size <= limit
                and hashlib.sha256(dest.read_bytes()).hexdigest() in digests):
            continue
        if local_icons is not None:
            with (Path(local_icons) / name).open("rb") as source:
                data = source.read(limit + 1)
        else:
            request = urllib.request.Request(url)
            if ninja:
                request.add_header("User-Agent", "AtlasLedger/0.22.3")
                request.add_header("Accept", "image/webp")
                request.add_header("Referer", "https://poe.ninja/")
            with urllib.request.urlopen(request, timeout=30) as source:
                data = source.read(limit + 1)
        if len(data) > limit or hashlib.sha256(data).hexdigest() not in digests:
            raise ValueError(f"Icon checksum failed for {key}")
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(data)
    print(f"Verified {len(manifest)} templates for {'Conquerors' if conquerors else host}.")


def install_forgemarks(local_icons=None):
    icons = json.loads(FORGEMARKS.read_text(encoding="utf-8"))
    for ninja in (False, True):
        subset = {k: v for k, v in icons.items() if v["file"].endswith(".webp") == ninja}
        install_icons(subset, local_icons, conquerors=ninja)


def install_supplement(source):
    """Include official icons which were missing from the exchange cache."""
    for key, info in json.loads(SUPPLEMENT.read_text(encoding="utf-8")).items():
        if "url" in info:
            continue
        if not key.isascii() or not key.replace("-", "").isalnum():
            raise ValueError("Invalid catalogue ID.")
        name = info["file"]
        cache = info.get("cache", "official_money")
        if cache not in ("official_money", "bases") or Path(name).name != name:
            raise ValueError(f"Invalid cached icon for {key}")
        icon = source.getinfo(f'truediv-{REV}/seed/data/cache/.cache/{cache}/icons/{name}')
        if icon.file_size > 512 * 1024:
            raise ValueError(f"Oversized icon {name}")
        data = source.read(icon)
        if hashlib.sha256(data).hexdigest() != info['sha256']:
            raise ValueError(f"Icon checksum failed for {key}")
        dest = (ROOT / "data" / "supplement" / (key + ".png")).resolve()
        if not dest.is_relative_to(ROOT / 'data'):
            raise ValueError("Invalid supplement path.")
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(data)


def install(archive):
    with zipfile.ZipFile(archive) as source:
        for name, digest in json.loads(MANIFEST.read_text(encoding="utf-8")).items():
            dest = (ROOT / name).resolve()
            if not dest.is_relative_to(ROOT / 'data') or '..' in name:
                raise ValueError(f'Unexpected path {name}')
            entry = source.getinfo(f'truediv-{REV}/{name}')
            if entry.file_size > 16 * 1024 * 1024:
                raise ValueError(f'Oversized template {name}')
            contents = source.read(entry)
            if hashlib.sha256(contents).hexdigest() != digest:
                raise ValueError(f'Template checksum failed for {name}')
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(contents)
        install_supplement(source)
    print("Recognition templates ready.")


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('archive', nargs='?', type=Path)
    parser.add_argument('--forgemarks', action='store_true',
                        help='Fetch pinned Conqueror icons from the game CDN and poe.ninja.')
    parser.add_argument('--forgemark-dir', type=Path, metavar='FOLDER',
                        help='Use the original CDN filenames from a local folder instead of downloading icons.')
    parser.add_argument('--idols', action='store_true', help='Fetch additional pinned idol icons from poe.ninja.')
    parser.add_argument('--idol-dir', type=Path, metavar='FOLDER', help='Use cached poe.ninja idol icons.')
    parser.add_argument('--fragments', action='store_true', help='Fetch missing pinned fragment icons from poe.ninja.')
    parser.add_argument('--fragment-dir', type=Path, metavar='FOLDER', help='Use cached poe.ninja fragment icons.')
    parser.add_argument('--jewels', action='store_true', help='Fetch pinned unique jewel icons from the game CDN.')
    parser.add_argument('--jewel-dir', type=Path, metavar='FOLDER', help='Use cached unique jewel icons.')
    args = parser.parse_args()
    if args.archive:
        install(args.archive)
    else:
        print("Retrieving pinned TrueDiv templates from GitHub for local use.")
        with tempfile.TemporaryFile() as tmp, urllib.request.urlopen(URL, timeout=100) as response:
            while chunk := response.read(1024 * 256):
                if tmp.tell() + len(chunk) > 250 * 1024 * 1024:
                    raise ValueError('Source archive exceeds size limit')
                tmp.write(chunk)
            tmp.seek(0)
            install(tmp)
    if args.forgemarks or args.forgemark_dir is not None:
        install_forgemarks(args.forgemark_dir)
    extra = json.loads(SUPPLEMENT.read_text(encoding="utf-8"))
    if args.idols or args.idol_dir is not None:
        install_icons({k: v for k, v in extra.items() if "url" in v and k.endswith("-idol")},
                      args.idol_dir, idols=True)
    if args.fragments or args.fragment_dir is not None:
        install_icons({k: v for k, v in extra.items() if "url" in v and v["category"] == "Fragments"},
                      args.fragment_dir, fragments=True)
    if args.jewels or args.jewel_dir is not None:
        install_icons({k: v for k, v in extra.items() if "url" in v and v["category"] == "Unique Jewels"},
                      args.jewel_dir)
