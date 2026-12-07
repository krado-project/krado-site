#!/usr/bin/env python3
"""Build the krado website from src/ and static/ into a fresh dist/.

Use python3 -I build.py --draft for an offline preview; see README.md for
optional, independently reviewed release packing inputs.
"""

import argparse
from contextlib import contextmanager
import hashlib
import html
import json
import math
import os
from pathlib import Path
import re
import shutil
import stat
import sys
import tempfile

HERE = Path(__file__).resolve().parent
SRC = HERE / "src"
DIST = HERE / "dist"
PRODUCTS = {"core": ("krado", "Core"), "lite": ("krado-lite", "Lite")}
SHA256 = re.compile(r"[0-9a-f]{64}")
HASH_LINE = re.compile(r"([0-9a-f]{64})  ([A-Za-z0-9][A-Za-z0-9._+-]{0,199})")
BUILDER_ID = re.compile(r"[a-z0-9][a-z0-9._-]{0,63}")
VERSION = re.compile(r"[0-9]+\.[0-9]+\.[0-9]+(?:-[0-9A-Za-z.-]+)?(?:\+[0-9A-Za-z.-]+)?")
MAX_METADATA = 1 << 20
SLH_SIGNATURE_BYTES = 29_792
# platform -> (operating system, archive extension, architecture, which computer it is for)
PLATFORMS = {
    "linux-x86_64-v3": ("linux", "tar.gz", "x86-64 v3",
                        "faster; needs AVX2: most PCs since 2015 (Intel Core 4th gen or newer, AMD Ryzen)"),
    "linux-x86_64-generic": ("linux", "tar.gz", "x86-64 generic",
                             "any 64-bit Intel or AMD processor; take it if unsure"),
    "linux-aarch64": ("linux", "tar.gz", "arm64 (aarch64)",
                      "64-bit ARM, e.g. a Raspberry Pi 4 or 5 with a 64-bit system"),
    "windows-x86_64-v3": ("windows", "zip", "x86-64 v3",
                          "faster; needs AVX2: most PCs since 2015 (Intel Core 4th gen or newer, AMD Ryzen)"),
    "windows-x86_64-generic": ("windows", "zip", "x86-64 generic",
                               "any 64-bit Intel or AMD processor; take it if unsure"),
}
# The operating-system switch (CSS only: the site allows no scripts). The radio buttons must
# come before the sections they control; `{{OS_SWITCH}}` draws their labels.
OS_RADIOS = (
    '<input type="radio" name="os" id="os-linux" class="os-radio" checked>'
    '<input type="radio" name="os" id="os-windows" class="os-radio">'
)
OS_SWITCH = (
    '<div class="os-switch"><span class="muted">system</span>'
    '<label for="os-linux">linux</label><label for="os-windows">windows</label></div>'
)

# Parameters of the public devnet (edit here when it is restarted).
NET = {
    "host": "PUBLICATION_REQUIRED_PUBLIC_NODE_HOST",
    "tor": "127.0.0.1:9050",
    "p2p": "PUBLICATION_REQUIRED_P2P_PORT",
    "rpc": "PUBLICATION_REQUIRED_RPC_PORT",
    "fingerprint": "PUBLICATION_REQUIRED_RPC_TLS_FINGERPRINT",
    "overlay": "PUBLICATION_REQUIRED_OVERLAY_PORT",
    "overlay_host": "PUBLICATION_REQUIRED_OVERLAY_HOST",
    "genesis_time": "PUBLICATION_REQUIRED_GENESIS_TIME",
    "difficulty": "PUBLICATION_REQUIRED_INITIAL_DIFFICULTY",
}

PAGES = [("index", "about"), ("start", "start"), ("download", "download"), ("tech", "tech"), ("compare", "compare")]
FOOT = "krado (XKD). Unaudited software; devnet and testnet coins have no value."

# 5-row bitmaps; '#' is a lit lattice node.
GLYPHS = {
    "K": ["#..#", "#.#.", "##..", "#.#.", "#..#"],
    "R": ["###.", "#..#", "###.", "#.#.", "#..#"],
    "A": [".##.", "#..#", "####", "#..#", "#..#"],
    "D": ["###.", "#..#", "#..#", "#..#", "###."],
    "O": [".##.", "#..#", "#..#", "#..#", ".##."],
}


def lattice(cls, width, word="KRADO", gap=2, pad=2):
    """The word drawn with lit nodes and edges, centred on a dotted lattice `width` nodes wide."""
    rows = [[] for _ in range(5)]
    for i, ch in enumerate(word):
        for r in range(5):
            if i:
                rows[r].extend("." * gap)
            rows[r].extend(GLYPHS[ch][r])
    left = (width - len(rows[0])) // 2
    right = width - len(rows[0]) - left
    grid = [["."] * width for _ in range(pad)]
    grid += [["."] * left + row + ["."] * right for row in rows]
    grid += [["."] * width for _ in range(pad)]
    out = []
    for row in grid:
        line, lit = [], False
        for i, cell in enumerate(row):
            on = cell == "#"
            joined = on and i + 1 < len(row) and row[i + 1] == "#"
            if on and not lit:
                line.append("<b>")
            if not on and lit:
                line.append("</b>")
            lit = on
            line.append(("+" + ("-" if joined else " ")) if on else "· ")
        if lit:
            line.append("</b>")
        out.append("".join(line).rstrip())
    return '<pre class="lattice %s" aria-hidden="true">%s</pre>' % (cls, "\n".join(out))


def emission():
    """Block reward at the start of each year (spec 05 §5.7), as a horizontal bar chart."""
    supply, rate, tail = 2.0 ** 64 / 1e12, 2.0 ** -19, 0.6  # XKD
    blocks_per_year = 365 * 24 * 30
    rows = []
    for year in range(11):
        remain = supply * (1 - rate) ** (blocks_per_year * year)
        reward = remain * rate
        if reward < tail:
            # after the curve meets the tail the reward stays 0.6 XKD
            cross = (supply * rate / tail)
            years_to_tail = math.log(cross) / -math.log(1 - rate) / blocks_per_year
            issued = supply - tail / rate + tail * blocks_per_year * (year - years_to_tail)
            reward = tail
        else:
            issued = supply - remain
        rows.append((year, reward, issued / 1e6))
    top = rows[0][1]
    lines = ["year  reward per block                         XKD    issued"]
    for year, r, g in rows:
        bar = "\u2588" * max(1, round(r / top * 36))
        lines.append("%4d  <b>%-36s</b> %5.2f  %5.1f M" % (year, bar, r, g))
    lines.append("      then 0.6 XKD per block, forever")
    return ('<pre class="chart" role="img" aria-label="Block reward falls from 35 XKD to 0.6 XKD'
            ' over about eight years">%s</pre>' % "\n".join(lines))


def require(condition, message):
    if not condition:
        raise ValueError(message)


@contextmanager
def regular_file(path):
    # The operator owns the private staging tree. Do not follow links or block on FIFOs.
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as file:
        require(stat.S_ISREG(os.fstat(file.fileno()).st_mode), "input is not a regular file")
        yield file


def checked_directory(path):
    require(path.is_dir() and not path.is_symlink(), "missing or symlinked staging directory")
    return path


def read_bytes(path, limit):
    with regular_file(path) as file:
        data = file.read(limit + 1)
    require(0 < len(data) <= limit, "empty or oversized release metadata")
    return data


def json_object(data):
    def unique(pairs):
        result = {}
        for key, value in pairs:
            require(key not in result, "duplicate JSON field")
            result[key] = value
        return result
    return json.loads(data.decode("utf-8"), object_pairs_hook=unique)


def matches(pattern, value):
    return isinstance(value, str) and pattern.fullmatch(value) is not None


def check_pin(data, expected, label):
    require(matches(SHA256, expected) and hashlib.sha256(data).hexdigest() == expected,
            f"{label} does not match its approved SHA-256")


def checksum_entries(data):
    lines = data.decode("ascii").split("\n")
    require(lines.pop() == "" and lines, "SHA256SUMS must be nonempty and LF-terminated")
    entries = {}
    for line in lines:
        match = HASH_LINE.fullmatch(line)
        require(match is not None, "invalid SHA256SUMS entry")
        digest, name = match.groups()
        require(name not in entries and "-dirty" not in name, "duplicate or dirty SHA256SUMS entry")
        entries[name] = digest
    return entries


def copy_archive(source, destination, expected):
    # Hash precisely the bytes written to the private output, not a second read of staging.
    digest = hashlib.sha256()
    size = 0
    with regular_file(source) as src, destination.open("xb") as dst:
        for chunk in iter(lambda: src.read(1 << 20), b""):
            dst.write(chunk)
            digest.update(chunk)
            size += len(chunk)
    require(size and digest.hexdigest() == expected, "archive bytes do not match SHA256SUMS")
    return size


def pack_release(product, inventory_path, out):
    """Pack only explicitly approved bytes; this is not a signature verifier."""
    root = checked_directory(inventory_path.parent.absolute())
    require(not root.resolve().is_relative_to(HERE), "release inventory must be outside the site tree")
    inventory = json_object(read_bytes(root / inventory_path.name, MAX_METADATA))
    require(isinstance(inventory, dict) and set(inventory) == {
        "schema", "product", "identity", "manifest_sha256", "archives", "attestations",
    } and type(inventory["schema"]) is int and inventory["schema"] == 1
        and inventory["product"] == product, "invalid inventory schema or product")

    identity = inventory["identity"]
    require(isinstance(identity, dict) and set(identity) == {"tag", "commit", "version"}
            and isinstance(identity["tag"], str) and 1 <= len(identity["tag"].encode("utf-8")) <= 256
            and all(ord(ch) >= 32 and ord(ch) != 127 for ch in identity["tag"])
            and matches(re.compile(r"[0-9a-f]{40}|[0-9a-f]{64}"), identity["commit"])
            and matches(VERSION, identity["version"]) and len(identity["version"]) <= 96,
            "invalid approved release identity")
    manifest = read_bytes(root / "SHA256SUMS", MAX_METADATA)
    check_pin(manifest, inventory["manifest_sha256"], "SHA256SUMS")
    entries = checksum_entries(manifest)
    descriptor = read_bytes(root / "RELEASE.json", 4096)
    check_pin(descriptor, entries.get("RELEASE.json"), "RELEASE.json")
    require(json_object(descriptor) == identity, "release descriptor does not match the approved identity")

    prefix = f'{PRODUCTS[product][0]}-{identity["version"]}-{identity["commit"][:10]}-'
    source_name = prefix + "source.tar.gz"
    require([name for name in entries if name.endswith("-source.tar.gz")] == [source_name],
            "SHA256SUMS does not name this product's source archive")
    allowed = {prefix + platform + "." + info[1]: platform for platform, info in PLATFORMS.items()}
    allowed[source_name] = "source"
    archives = inventory["archives"]
    require(isinstance(archives, list) and 0 < len(archives) <= len(allowed)
            and all(isinstance(name, str) and name in allowed and name in entries for name in archives)
            and len(set(archives)) == len(archives), "invalid, duplicate or unlisted archive selection")
    attestations = inventory["attestations"]
    require(isinstance(attestations, list) and 1 <= len(attestations) <= 128,
            "expected the approved dual-signature records")

    out.mkdir(parents=True)
    (out / "SHA256SUMS").write_bytes(manifest)
    (out / "RELEASE.json").write_bytes(descriptor)
    signature_root = checked_directory(root / "signatures")
    signatures = []
    for number, record in enumerate(attestations, 1):
        require(isinstance(record, dict) and set(record) == {"builder", "ed25519_sha256", "slh_dsa_sha256"}
                and matches(BUILDER_ID, record["builder"]), "invalid dual-signature record")
        slot = str(number)
        source = checked_directory(signature_root / slot)
        target = out / "signatures" / slot
        target.mkdir(parents=True)
        builder = record["builder"]
        slh_name = f"SHA256SUMS.{builder}.slh"
        ssh = read_bytes(source / "SHA256SUMS.sig", 8192)
        slh = read_bytes(source / slh_name, SLH_SIGNATURE_BYTES)
        require(len(slh) == SLH_SIGNATURE_BYTES, "incorrect SLH-DSA signature size")
        check_pin(ssh, record["ed25519_sha256"], "Ed25519 signature")
        check_pin(slh, record["slh_dsa_sha256"], "SLH-DSA signature")
        (target / "SHA256SUMS.sig").write_bytes(ssh)
        (target / slh_name).write_bytes(slh)
        signatures.append((slot, builder, slh_name))

    files = []
    for name in allowed:
        if name in archives:
            size = copy_archive(root / name, out / name, entries[name])
            files.append((name, size, allowed[name]))
    return product, identity, files, signatures


def downloads_html(releases):
    if not releases:
        return '<p class="muted">No verified downloads are available.</p>'
    out = []
    for product, identity, files, signatures in releases:
        base = f"downloads/{product}/"
        title = PRODUCTS[product][1]
        out.append('<div class="release"><h3>%s <span class="muted">%s · %s</span></h3>'
                   % (title, html.escape(identity["tag"]), identity["commit"]))
        out.append(f'<p>Release files: <a href="{base}SHA256SUMS">SHA256SUMS</a> · '
                   f'<a href="{base}RELEASE.json">RELEASE.json</a></p>')
        out.append("<ul>")
        for slot, builder, slh_name in signatures:
            url = f"{base}signatures/{slot}/"
            out.append(f'<li>Signature record {slot} ({builder}): '
                       f'<a href="{url}SHA256SUMS.sig">Ed25519</a> · '
                       f'<a href="{url}{slh_name}">SLH-DSA</a></li>')
        out.append("</ul>")
        for system in ("linux", "windows", "source"):
            cards = []
            for name, size, platform in files:
                os_name, _, label, detail = PLATFORMS.get(platform, ("source", "tar.gz", "source", ""))
                if os_name == system:
                    cards.append(
                        '<a class="file" href="%s%s"><span class="what">%s</span><span class="name">%s</span>'
                        '<span class="detail">%s</span><span class="size">%.1f MB</span></a>'
                        % (base, html.escape(name), html.escape(label), html.escape(name),
                           html.escape(detail), size / 1e6)
                    )
            if cards:
                css = "files" if system == "source" else f"files os-{system}"
                out.append(f'<div class="{css}">{"".join(cards)}</div>')
            elif system != "source":
                out.append(f'<p class="muted os-{system}">No {title} archives for this system.</p>')
        out.append("</div>")
    return "\n".join(out)


def read(page, releases, net_ready):
    if page == "start" and not net_ready:
        return {"title": "Get started with krado", "description": "Network setup status for krado."}, """
<section class="first">
<p class="cmd"><b>$</b> krado start</p>
<h1>Get started</h1>
<p>Network setup instructions are not available here yet. Use only separately authenticated
network parameters, endpoints and TLS pins for the intended network.</p>
<div class="next"><a href="download.html">Download status</a></div>
</section>
"""
    text = (SRC / (page + ".html")).read_text(encoding="utf-8")
    head, body = text.split("\n---\n", 1)
    meta = dict(line.split(": ", 1) for line in head.strip().splitlines())
    body = body.replace("{{LATTICE}}", lattice("wide", 40) + lattice("narrow", 30, gap=1, pad=1))
    body = body.replace("{{EMISSION}}", emission())
    body = body.replace("{{OS_RADIOS}}", OS_RADIOS).replace("{{OS_SWITCH}}", OS_SWITCH)
    if net_ready:
        for k, v in NET.items():
            body = body.replace("{{NET:%s}}" % k, html.escape(v))
    require("{{NET:" not in body, "unresolved network settings in page")
    if "{{DOWNLOADS}}" in body:
        body = body.replace("{{DOWNLOADS}}", downloads_html(releases))
    return meta, body


def render(page, releases, net_ready):
    meta, body = read(page, releases, net_ready)
    href = lambda p: "./" if p == "index" else p + ".html"
    nav = "".join(
        '<a href="%s"%s>%s</a>' % (href(p), ' aria-current="page"' if p == page else "", label)
        for p, label in PAGES
    )
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{html.escape(meta["title"])}</title>
<meta name="description" content="{html.escape(meta["description"])}">
<link rel="stylesheet" href="style.css">
<link rel="icon" href="favicon.svg" type="image/svg+xml">
</head>
<body>
<a class="skip" href="#main">Skip to content</a>
<div class="page">
<header class="bar"><a class="brand" href="./">krado</a><nav aria-label="Main">{nav}</nav></header>
<main id="main">
{body.strip()}
</main>
<footer>{FOOT}</footer>
</div>
</body>
</html>
"""


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--draft", action="store_true", help="allow an offline preview without network settings")
    parser.add_argument("--core-release", type=Path, help="private reviewed Core inventory")
    parser.add_argument("--lite-release", type=Path, help="private reviewed Lite inventory")
    args = parser.parse_args()
    net_ready = all(value and not value.startswith("PUBLICATION_REQUIRED_") for value in NET.values())
    if not net_ready and not args.draft:
        parser.error("approved endpoints, TLS pin and launch parameters are missing; use --draft for offline review")
    if os.path.lexists(DIST):
        parser.error("dist already exists; move it aside before building")

    releases = []
    with tempfile.TemporaryDirectory(prefix=".build-", dir=HERE) as tmp:
        out = Path(tmp) / "dist"
        out.mkdir()
        for product, path in (("core", args.core_release), ("lite", args.lite_release)):
            if path is not None:
                try:
                    releases.append(pack_release(product, path, out / "downloads" / product))
                except OSError as exc:
                    raise ValueError(f"{PRODUCTS[product][1]} packing I/O error: {exc.strerror}") from None
                except (ValueError, RecursionError) as exc:
                    raise ValueError(f"{PRODUCTS[product][1]} inventory rejected: {exc}") from None
        for name in ("style.css", "favicon.svg"):
            shutil.copyfile(HERE / "static" / name, out / name)
        for page, _ in PAGES:
            (out / (page + ".html")).write_text(render(page, releases, net_ready), encoding="utf-8")
        require(not os.path.lexists(DIST), "dist appeared while building; leaving it untouched")
        out.rename(DIST)
    print("Built dist/ with %d reviewed release set(s); no signature authentication was performed."
          % len(releases))


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError) as error:
        sys.exit(f"build.py: {error}")
