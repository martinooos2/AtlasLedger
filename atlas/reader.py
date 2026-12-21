"""Single-image adapter for the offline TrueDiv currency and stack reader.

The caller supplies image bytes. This module has no game, capture or web hooks
and never keeps a copy of the input image. Rows and columns start at zero.
"""

from contextlib import contextmanager, nullcontext
from dataclasses import replace
from io import BytesIO
import json
import math
from pathlib import Path
from threading import Lock
from time import perf_counter

# TrueDiv configures numerical-library thread limits before NumPy loads.
from vendor.truediv import layout
from vendor.truediv.contracts import CatalogItem, DetectedItem, GridRect
from vendor.truediv.local_catalog import LocalCatalog
from vendor.truediv.roman import read_level
from vendor.truediv.vision import InventoryReader, VisionConfig
import cv2
import numpy as np
from PIL import Image, UnidentifiedImageError
from .grouping import group_gear
from .augments import SHARED_ART, SHARED_IDS
from .ignore import mark_ignored
from .liquids import verify_liquids
from .essence_colour import verify_essences
from .conquerors import verify_conquerors
from . import review_images


MAX_IMAGE_BYTES = 32 * 1024 * 1024
GEM_IDS = ("uncut-skill-gem-20", "uncut-spirit-gem-20")
MAX_PIXELS = 40_000_000
MAX_SIDE = 10_000
_POSITIONS = tuple((r, c) for r in range(5) for c in range(12))
_GRID_MISSING = (
    "Could not find the 12 × 5 character inventory. Open it in the hideout, "
    "move the cursor away and use an original-size screenshot of the game window "
    "or a crop including the whole inventory grid."
)


def _bgr(image: Image.Image) -> np.ndarray:
    return np.ascontiguousarray(np.asarray(image.convert("RGB"))[:, :, ::-1])


def _divider_fit(gray, sizes, count, flank, min_visible):
    # Score possible starts against all internal dividers, allowing gaps for gear.
    length = gray.shape[1]
    strength = np.zeros(length, dtype=np.float32)
    center = gray[:, flank:-flank]
    outside = np.maximum(gray[:, :-2 * flank], gray[:, 2 * flank:])
    strength[flank:-flank] = (center - outside >= 12).mean(axis=0)
    # A softly weighted neighbour allows half-pixel spacing and rounding.
    neighbours = np.maximum(np.roll(strength, 1), np.roll(strength, -1))
    strength = np.maximum(strength, 0.65 * neighbours)
    starts = np.arange(length - sizes.min() + 1)
    edges = sizes[:, None] * np.arange(1, count) / count
    pos = edges[:, None, :] + starts[None, :, None]
    values = np.interp(pos, np.arange(length), strength)
    scores = values.mean(axis=2)
    scores[(values >= 0.32).sum(axis=2) < min_visible] = -1
    scores[starts[None, :] + sizes[:, None] > length] = -1
    best = scores.argmax(axis=1)
    return best, scores[np.arange(len(sizes)), best]


def _padded_grid(frame):
    """Find a full 12 × 5 grid with up to a cell of total border on each axis."""
    h, w = frame.shape[:2]
    aspect = layout.INVENTORY_RECT.width / layout.INVENTORY_RECT.height
    first = max(288, math.ceil(w * 12 / 13), round(h * aspect * 5 / 6))
    last = min(w, round(h * aspect))
    if first > last:
        return None
    widths = np.arange(first, last + 1)
    heights = np.rint(widths / aspect).astype(int)
    gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY).astype(np.int16)
    flank = max(1, round(w / 210))
    left, xscore = _divider_fit(gray, widths, 12, flank, 8)
    top, yscore = _divider_fit(gray.T, heights, 5, flank, 3)
    scores = xscore + yscore
    scores[(xscore < 0.31) | (yscore < 0.31)] = -1
    best = int(scores.argmax())
    if scores[best] < 0:
        return None
    # Dividers have thickness. Prefer a validated game size when it fits
    # almost as well as a competing edge one or two pixels away.
    for height in (1080, 1440, 2160):
        native = layout.grid_rect_for(height * 16 // 9, height)
        index = native.width - first
        if (0 <= index < len(widths) and abs(index - best) <= 2
                and scores[index] >= scores[best] * 0.94):
            best = index
            break
    x, y = int(left[best]), int(top[best])
    width, height = int(widths[best]), int(heights[best])
    crop = frame[y:y + height, x:x + width]
    if layout.inventory_is_open(crop):
        return GridRect(x, y, width, height), crop
    return None


def _grid(image: Image.Image) -> tuple[GridRect, np.ndarray]:
    """Align the right-hand grid, then check its dividers on both axes."""
    w, h = image.size
    if h >= 120 and w <= 3000 and 1.99 <= w / h <= 2.62:
        # Ultrawide windows have a similar shape. Verify the grid itself.
        frame = _bgr(image)
        tight = abs(w - h * 12 / 5) <= max(4, w * 0.01) and layout.inventory_is_open(frame)
        if tight and layout.stack_counts_validated(frame):
            return GridRect(0, 0, w, h), frame
        aligned = _padded_grid(frame)
        # A true 12:5 crop can be one pixel taller than the scaled game
        # rectangle. Preserve its final row unless there is a real border.
        if aligned is not None and (not tight or w - aligned[0].width > 2
                                    or h - aligned[0].height > 2):
            return aligned
        if tight:
            return GridRect(0, 0, w, h), frame

    if h < 480 or w < h:
        raise ValueError(_GRID_MISSING)
    rect = layout.grid_rect_for(w, h)
    margin = layout.grid_horizontal_margin(rect, w)
    x, y = rect.left, rect.top
    padded = _bgr(image.crop((x - margin, y, x + rect.width + margin, y + rect.height)))
    shift = layout.inventory_horizontal_shift(padded, margin)
    left = margin + shift
    crop = padded[:, left : left + rect.width]
    if not layout.inventory_is_open(crop):
        raise ValueError(_GRID_MISSING)
    return replace(rect, left=x + shift), crop


@contextmanager
def open_frame(payload: bytes | Image.Image):
    """Borrow an in-memory game frame or decode an uploaded screenshot."""
    in_memory = isinstance(payload, Image.Image)
    if not in_memory and len(payload) > MAX_IMAGE_BYTES:
        raise ValueError("Choose a PNG or JPEG up to 32 MiB.")
    try:
        source = nullcontext(payload) if in_memory else Image.open(BytesIO(payload), formats=("PNG", "JPEG"))
        with source as image:
            w, h = image.size
            if max(w, h) > MAX_SIDE or w * h > MAX_PIXELS:
                raise ValueError("The maximum image size is 40 megapixels and 10,000 pixels per side.")
            if getattr(image, "is_animated", False):
                raise ValueError("Choose a single screenshot, without animation.")
            yield image
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError, SyntaxError) as exc:
        raise ValueError("Use a readable PNG or JPEG screenshot.") from exc


def _decode(payload: bytes | Image.Image) -> tuple[int, int, GridRect, np.ndarray]:
    with open_frame(payload) as image:
        w, h = image.size
        rect, bgr = _grid(image)
    return w, h, rect, bgr


def _item(item: DetectedItem) -> dict:
    # The upstream engine sometimes reports a fallback count of one for
    # unrecognized art. It must not be added to a session as a known drop.
    confidence = float(item.confidence)
    return {
        "row": int(item.row),
        "col": int(item.col),
        "id": item.item_id,
        "name": item.name or "Unknown",
        "quantity": int(item.quantity) if item.confirmed else None,
        "confidence": round(confidence, 4) if math.isfinite(confidence) else None,
        "pending": not item.confirmed,
    }


def _gem_art(tile):
    normalized = cv2.resize(tile, (70, 70), interpolation=cv2.INTER_AREA)
    return cv2.GaussianBlur(normalized, (5, 5), .9)


def _verify_hearts(grid, items, jewel, template):
    """The same jewel artwork appears on both identified and unidentified drops."""
    h, w = grid.shape[:2]
    for item in items:
        if item.get("ignored") or item["id"] not in (None, jewel.id):
            continue
        r, c = item["row"], item["col"]
        cell = grid[round(r*h/5):round((r+1)*h/5), round(c*w/12):round((c+1)*w/12)]
        art = _gem_art(cell)
        # A red background can cause the general reader to reject this icon.
        # Check its centre independently, allowing a few pixels of grid offset.
        score = float(cv2.matchTemplate(art, template, cv2.TM_CCOEFF_NORMED).max())
        if score < .90 and item["id"] != jewel.id:
            continue
        # Both opposite corners are transparent on the native icon. Require
        # a dark red slot in both, excluding hover effects and the art itself.
        red = cv2.inRange(art, (0, 0, 25), (16, 16, 70))
        if score >= .90 and all((corner > 0).mean() >= .75
                                for corner in (red[5:15, 5:15], red[-15:-5, -15:-5])):
            item.update(id=jewel.id, name=jewel.name, quantity=1, pending=False, confidence=round(score, 4))
            item.pop("review_reason", None)
            item.pop("count_uncertain", None)
        else:
            item.update(id=None, name="Unknown", quantity=None, pending=True,
                        review_reason="Check Heart of the Well artwork and identification")


def _gem_match(reader, cell):
    # A large numeral can obscure the icon. Compare the upper artwork
    # separately and reject ambiguous matches between the two types.
    art = _gem_art(cell)[:49]
    matches = sorted((float(cv2.matchTemplate(art, template, cv2.TM_CCOEFF_NORMED).max()), key)
                     for key, template in reader._gem_templates.items())
    if not matches or matches[-1][0] < .84 or (len(matches) > 1 and matches[-1][0] - matches[-2][0] < .04):
        return None, None
    score, key = matches[-1]
    return reader._catalog.get(key), score


def verify_xx_gem(reader, cell):
    if read_level(cell, strict=True, intact=True) != 20:
        return None, None
    return _gem_match(reader, cell)


def _verify_gems(reader, grid, items):
    """Uncut gems reuse the same art across levels and carry no stack count."""
    h, w = grid.shape[:2]
    for item in items:
        if item["id"] is not None and item["id"] not in GEM_IDS:
            continue
        r, c = item["row"], item["col"]
        cell = grid[round(r*h/5):round((r+1)*h/5), round(c*w/12):round((c+1)*w/12)]
        level = read_level(cell, strict=True, intact=True)
        if item["id"] in GEM_IDS:
            # Never keep a generic art match when the numeral is unclear.
            item.update(id=None, name="Unknown", quantity=None, pending=True)
        if level is None:
            continue
        gem, score = _gem_match(reader, cell)
        if gem is None:
            continue
        if level == 20:
            item.update(id=gem.id, name=gem.name, quantity=1, pending=False, confidence=round(score, 4))
        else:
            label = "Spirit gem" if gem.id == "uncut-spirit-gem-20" else "Skill gem"
            item.update(name=label, ignored=True, pending=False, quantity=None)


class AtlasCatalog(LocalCatalog):
    """Extend the recognition library without modifying TrueDiv's price cache."""

    def __init__(self, data: Path):
        super().__init__(data / "cache")
        self.extra = {}
        # All three tiers use the same art. TrueDiv reads the numeral separately.
        transmute = super().get("transmute")
        key = "greater-orb-of-transmutation"
        if transmute and not super().get(key):
            self.extra[key] = CatalogItem(key, "Greater Orb of Transmutation", transmute.category,
                                          transmute.icon_path, 0., 0.)
        for filename in ("supplemental-templates.json", "forgemark-templates.json"):
            manifest = data.parent / filename
            if not manifest.is_file():
                continue
            for key, info in json.loads(manifest.read_text(encoding="utf-8")).items():
                suffix = ".webp" if info.get("file", "").endswith(".webp") else ".png"
                path = data / "supplement" / (key + suffix)
                if path.is_file() and not super().get(key):
                    self.extra[key] = CatalogItem(key, info["name"], info["category"], path, 0., 0.)

    def items(self):
        return [*super().items(), *self.extra.values()]

    def get(self, item_id):
        return self.extra.get(item_id) or super().get(item_id)


class Reader:
    """Load templates once and reuse exact cell matches between screenshots."""

    def __init__(self, root: Path):
        data = Path(root) / "data"
        digits = data / "digits"
        cache = data / "cache"
        if not (cache / "catalog.json").is_file() or any(
            not (digits / f"{n}.png").is_file() for n in range(10)
        ):
            raise FileNotFoundError("The local item catalogue or digit templates are missing. Run setup again.")
        self._catalog = AtlasCatalog(data)
        items = self._catalog.items()
        if not items or not any(item.icon_path.is_file() for item in items):
            raise FileNotFoundError("No item icons were found in the local catalogue. Run setup again.")
        self._reader = InventoryReader(
            self._catalog, VisionConfig(digits_dir=digits, digit_exemplars=digits / "exemplars.npz")
        )
        # Add aliases after building the vision index. Duplicate templates
        # would create ties for an icon that only its fixed slot can resolve.
        for key, source in SHARED_ART.items():
            template = self._catalog.get(source)
            if template and not self._catalog.get(key):
                name = "Ancient Rune of " + key.removeprefix("ancient-rune-of-").title()
                self._catalog.extra[key] = replace(template, id=key, name=name)
        self._gem_templates = {}
        self._heart = self._catalog.get("heart-of-the-well-unidentified")
        if self._heart:
            with Image.open(self._heart.icon_path) as source:
                rgba = source.convert("RGBA")
                icon = Image.new("RGB", rgba.size, (43, 2, 2))
                icon.paste(rgba, mask=rgba.getchannel("A"))
                self._heart_template = _gem_art(_bgr(icon))[6:-6, 6:-6].copy()
        for key in GEM_IDS:
            gem = self._catalog.get(key)
            if not gem:
                continue
            with Image.open(gem.icon_path) as source:
                rgba = source.convert("RGBA")
                icon = Image.new("RGB", rgba.size, (1, 1, 29))
                icon.paste(rgba, mask=rgba.getchannel("A"))
                self._gem_templates[key] = _gem_art(_bgr(icon))[8:44, 8:62].copy()
        self._lock = Lock()

    def catalog(self) -> list[dict]:
        return [
            {"id": item.id, "name": item.name}
            for item in sorted(self._catalog.items(), key=lambda item: (item.name.casefold(), item.id))
        ]

    def read(self, image_bytes: bytes | Image.Image, *, learning=None, previews=None) -> dict:
        start = perf_counter()
        with self._lock:
            width, height, rect, bgr = _decode(image_bytes)
            # read_positions also uses TrueDiv's cache for unchanged cells.
            result = self._reader.read_positions(bgr, replace(rect, left=0, top=0), _POSITIONS)
            items = [_item(item) for item in result.items]
            verify_liquids(self, bgr, items)
            verify_essences(self, bgr, items)
            if self._gem_templates:
                _verify_gems(self, bgr, items)
            items = group_gear(bgr, items)
            mark_ignored(bgr, items)
            verify_conquerors(self, bgr, items)
            if learning or previews is not None:
                h, w = bgr.shape[:2]

                def crop(item):
                    r, c = item["row"], item["col"]
                    bottom = r + item.get("span_rows", 1)
                    right = c + item.get("span_cols", 1)
                    return bgr[round(r*h/5):round(bottom*h/5), round(c*w/12):round(right*w/12)]

                if previews is not None:
                    review_images.collect(previews, items, crop)
                if learning:
                    learning.annotate("inventory", items, crop, self._reader)
                    # Learning can resolve the icon but cannot supply a missing level.
                    _verify_gems(self, bgr, [i for i in items if i.get("learned") and i["id"] in GEM_IDS])
            for item in items:
                if item["id"] in SHARED_IDS:
                    item.update(id=None, name="Unknown", quantity=None, pending=True,
                                review_reason="Two Ancient Runes share this icon. Check the item name.")
            if self._heart:
                # Even a learned icon cannot establish the identification state.
                _verify_hearts(bgr, items, self._heart, self._heart_template)
        return {
            "width": width,
            "height": height,
            "elapsed_ms": round((perf_counter() - start) * 1000, 2),
            "validated": layout.stack_counts_validated(bgr),
            "rect": {"left": rect.left, "top": rect.top, "width": rect.width, "height": rect.height},
            "items": [i for i in items if not i.get("ignored")],
            "ignored": [i for i in items if i.get("ignored")],
        }
