"""Short-lived inventory change detection for an open, foreground stash."""
from vendor.truediv import layout
import cv2
import numpy as np


QUIET_SECONDS = 1.0


def grid_box(token):
    rect = layout.grid_rect_for(token.width, token.height)
    margin = layout.grid_horizontal_margin(rect, token.width)
    return (rect.left - margin, rect.top, rect.left + rect.width + margin, rect.top + rect.height)


def thumbnail(grid, token):
    """Check the grid before using it as a reference or a closing snapshot."""
    rect = layout.grid_rect_for(token.width, token.height)
    margin = layout.grid_horizontal_margin(rect, token.width)
    bgr = cv2.cvtColor(np.asarray(grid), cv2.COLOR_RGB2BGR)
    start = margin + layout.inventory_horizontal_shift(bgr, margin)
    cells = bgr[:, start:start + rect.width]
    if not layout.inventory_is_open(cells):
        return None
    gray = cv2.cvtColor(cells, cv2.COLOR_BGR2GRAY)
    # Compare cell interiors. Ignore dividers and animated edge highlights.
    small = cv2.resize(gray, (12 * 24, 5 * 24), interpolation=cv2.INTER_AREA)
    return small.reshape(5, 24, 12, 24)[:, 2:-2, :, 2:-2]


def _different(a, b):
    # A single changed stack digit can affect only a few pixels in one cell.
    delta = np.abs(a.astype(np.int16) - b)
    return (delta > 48).sum(axis=(1, 3)).max() >= 5


class StashWatch:
    """Owned by the polling thread. Retain at most one unsaved grid crop."""
    def __init__(self):
        self.pending = None
        self.reset()

    def reset(self):
        self.context = None
        self.reference = None
        self.changed_at = None
        if self.pending is not None:
            self.pending.close()
            self.pending = None

    def seed(self, token, generation, sample):
        self.reset()
        self.context = (token, generation)
        self.reference = sample

    def observe(self, grid, token, now):
        sample = thumbnail(grid, token)
        if sample is None:
            return False
        if _different(sample, self.reference):
            self.reference = sample
            self.changed_at = now
            if self.pending is not None:
                self.pending.close()
            self.pending = grid.copy()
        return self.pending is not None and now - self.changed_at >= QUIET_SECONDS

    def saved(self):
        self.pending.close()
        self.pending = None
        self.changed_at = None


def unloaded(before, after):
    """Ignore hovering, glowing borders and additions without a removal."""
    def slots(panel):
        return {(i["row"], i["col"]): i for key in ("items", "ignored")
                for i in panel.get(key, []) if "row" in i and "col" in i}

    remaining = slots(after)
    for cell, old in slots(before).items():
        new = remaining.get(cell)
        if new is None:
            return True
        if (old.get("id") and old["id"] == new.get("id")
                and not old.get("pending") and not new.get("pending")
                and old.get("quantity") and new.get("quantity")
                and new["quantity"] < old["quantity"]):
            return True
    return False
