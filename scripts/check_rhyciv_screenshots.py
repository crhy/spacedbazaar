#!/usr/bin/env python3
"""Gate for crhy/spacedbazaar#17: the rhYciv catalog entry must carry a real
gameplay screenshot set.

Fails (exit non-zero) unless io.github.crhy.rhYciv has at least 5 screenshot
entries and every pin verifies on its own: the pinned commit exists in this
repository, the screenshot file exists in that commit, and the recorded sha256
matches the bytes at that commit. Pins may sit on different commits. The
working-tree captures must still exist, match their recorded sha256, decode as
PNGs of at least 1200x800, and differ pairwise (pixel-diff mean >= 0.02).
"""

import hashlib
import itertools
import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CATALOG = ROOT / "catalog" / "crhy-flatpaks.json"
APP_ID = "io.github.crhy.rhYciv"
URL_RE = re.compile(
    r"^https://raw\.githubusercontent\.com/crhy/spacedbazaar/([0-9a-f]{40})/screenshots/([^/]+\.png)$"
)
MIN_WIDTH, MIN_HEIGHT = 1200, 800
MIN_DIFF = 0.02
MIN_ENTRIES = 5


class PinError(RuntimeError):
    """One screenshot pin failed its own verification."""


def fail(msg: str) -> None:
    print(f"FAIL: {msg}")
    sys.exit(1)


def _git(*args: str) -> bytes:
    result = subprocess.run(
        ["git", "-C", str(ROOT), *args], capture_output=True, check=False
    )
    if result.returncode != 0:
        detail = result.stderr.decode("utf-8", "replace").strip()
        raise PinError(detail or f"git {' '.join(args)} failed")
    return result.stdout


def verify_pin(shot: dict) -> None:
    """Verify one screenshot pin on its own.

    The pinned commit must exist in this repository, the file must exist in
    that commit under screenshots/, and the recorded sha256 must match the
    bytes at that commit. Pins on different commits are fine: each pin is its
    own promise.
    """
    match = URL_RE.match(shot.get("url", ""))
    if not match:
        raise PinError(f"unexpected screenshot url: {shot.get('url')!r}")
    commit, name = match.groups()
    try:
        _git("cat-file", "-e", f"{commit}^{{commit}}")
    except PinError as error:
        raise PinError(f"pinned commit {commit} does not exist: {error}") from error
    blob = f"{commit}:screenshots/{name}"
    try:
        _git("cat-file", "-e", blob)
    except PinError as error:
        raise PinError(f"screenshots/{name} is not in commit {commit}: {error}") from error
    digest = hashlib.sha256(_git("cat-file", "-p", blob)).hexdigest()
    if digest != shot.get("sha256"):
        raise PinError(
            f"screenshots/{name} at {commit} hashes to {digest}, "
            f"but the catalog records {shot.get('sha256')}"
        )


def main() -> None:
    try:
        from PIL import Image
    except ImportError:
        fail("Pillow (PIL) is required to run this check")

    catalog = json.loads(CATALOG.read_text(encoding="utf-8"))
    app = next(
        (a for a in catalog.get("apps", []) if a.get("id") == APP_ID),
        None,
    )
    if app is None:
        fail(f"no {APP_ID} entry in {CATALOG.name}")

    shots = app.get("screenshots", [])
    if len(shots) < MIN_ENTRIES:
        fail(f"{APP_ID} has {len(shots)} screenshots, need at least {MIN_ENTRIES}")

    for shot in shots:
        try:
            verify_pin(shot)
        except PinError as error:
            fail(str(error))

    arrays = {}
    for shot in shots:
        name = URL_RE.match(shot["url"]).group(2)
        path = ROOT / "screenshots" / name
        if not path.is_file():
            fail(f"screenshots/{name} referenced by the catalog does not exist")
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        if digest != shot.get("sha256"):
            fail(f"sha256 of screenshots/{name} does not match the catalog entry")
        try:
            with Image.open(path) as image:
                if image.format != "PNG":
                    fail(f"screenshots/{name} is a {image.format}, not a PNG")
                if image.width < MIN_WIDTH or image.height < MIN_HEIGHT:
                    fail(
                        f"screenshots/{name} is {image.width}x{image.height}, "
                        f"need at least {MIN_WIDTH}x{MIN_HEIGHT}"
                    )
                rgb = image.convert("RGB")
                arrays[name] = rgb
        except Exception as error:  # noqa: BLE001
            fail(f"screenshots/{name} does not decode as a PNG: {error}")

    for a, b in itertools.combinations(shots, 2):
        na = URL_RE.match(a["url"]).group(2)
        nb = URL_RE.match(b["url"]).group(2)
        img_a, img_b = arrays[na], arrays[nb]
        # Compare on the common canvas: the set may mix capture resolutions
        # (the 2026-09 main-menu shot is 1440x900, the rest 1600x900), and a
        # near-duplicate must be caught whatever the dimensions.
        cw = min(img_a.width, img_b.width)
        ch = min(img_a.height, img_b.height)
        if img_a.size != (cw, ch):
            img_a = img_a.resize((cw, ch))
        if img_b.size != (cw, ch):
            img_b = img_b.resize((cw, ch))
        ia, ib = img_a.load(), img_b.load()
        total = 0
        samples = 0
        for y in range(ch):
            for x in range(0, cw, 4):  # sampled pixel-diff mean
                pa, pb = ia[x, y], ib[x, y]
                total += abs(pa[0] - pb[0]) + abs(pa[1] - pb[1]) + abs(pa[2] - pb[2])
                samples += 3
        diff = total / (samples * 255.0)
        if diff < MIN_DIFF:
            fail(
                f"screenshots/{na} and screenshots/{nb} are near-duplicates "
                f"(pixel-diff mean {diff:.4f} < {MIN_DIFF})"
            )

    print(f"OK: {APP_ID} has {len(shots)} screenshots, every pin verified on its own "
          f"(commit exists, file in commit, checksum fits), all distinct, "
          f"valid PNGs >= {MIN_WIDTH}x{MIN_HEIGHT}")


if __name__ == "__main__":
    main()