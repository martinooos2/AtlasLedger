"""Collapse connected equipment artwork into a single pending review entry."""
import numpy as np


def _bridge(strip: np.ndarray) -> float:
    """Artwork crossing a seam as a fraction of the length of the divider."""
    # A thin border can be seen through the gaps in an item's art. A bright
    # divider along essentially the whole seam is evidence of distinct items.
    mid = strip.shape[1] // 2
    flank = mid // 2
    band = strip[:, flank:-flank]
    contrast = band - np.maximum(strip[:, :-2*flank], strip[:, 2*flank:])
    if (contrast > 11).mean(axis=0).max() >= 0.8:
        return 0.0
    # The red and blue occupied-cell backgrounds are both below this luminance.
    # Require ink continuously across both sides, not just at the center line.
    return float((band.min(axis=1) > 18).mean())


def group_gear(grid: np.ndarray, items: list[dict]) -> list[dict]:
    """Group only complete, two-column footprints with strong crossing art.

    The input is the reader's aligned 12 x 5 BGR grid. Confirmed items and
    pending entries with an identity or quantity always retain their own row.
    """
    cells = {(i["row"], i["col"]) for i in items
             if i.get("pending") and i.get("id") is None and i.get("quantity") is None
             and i.get("span_rows", 1) == i.get("span_cols", 1) == 1}
    h, w = grid.shape[:2]
    size = min(w / 12, h / 5)
    if len(cells) < 4 or size < 28:
        return list(items)

    # Work in mean channel intensity so a saturated red background cannot
    # masquerade as foreground art. Scale the strip by cell size, not screen width.
    gray = grid.mean(axis=2, dtype=np.float32)
    radius = max(4, 2 * round(size / 24))
    inset = max(2, round(size * .07))
    neighbors = {cell: {} for cell in cells}
    for r, c in cells:
        x0, x1 = round(c * w / 12), round((c + 1) * w / 12)
        y0, y1 = round(r * h / 5), round((r + 1) * h / 5)
        for other in ((r, c+1), (r+1, c)):
            if other not in cells:
                continue
            if other[0] == r:
                band = gray[y0+inset:y1-inset, x1-radius:x1+radius+1]
            else:
                band = gray[y1-radius:y1+radius+1, x0+inset:x1-inset].T
            strength = _bridge(band)
            if strength >= 0.03:
                neighbors[r, c][other] = neighbors[other][r, c] = strength

    covered = set()
    groups = {}
    while cells:
        todo = [cells.pop()]
        component = set(todo)
        while todo:
            for adjacent in neighbors[todo.pop()]:
                if adjacent in cells:
                    component.add(adjacent)
                    cells.remove(adjacent)
                    todo.append(adjacent)

        rows, cols = zip(*component)
        height = max(rows) - min(rows) + 1
        width = max(cols) - min(cols) + 1
        if width != 2 or height not in (2, 3, 4) or len(component) != height * width:
            continue
        # A few threads of artwork can connect a corner of a helmet. Require
        # additional, substantial evidence elsewhere along both axes.
        links = [(a, b, v) for a in component for b, v in neighbors[a].items() if a < b]
        solid = [(a, b) for a, b, v in links if v >= .10]
        if (len(solid) < height or max(v for _, _, v in links) < .25
                or not any(a[0] != b[0] for a, b in solid)
                or not any(a[1] != b[1] for a, b in solid)):
            continue
        groups[min(component)] = (height, width)
        covered.update(component)

    merged = []
    for item in items:
        pos = item["row"], item["col"]
        if pos in groups:
            nrows, ncols = groups[pos]
            merged.append(dict(item, span_rows=nrows, span_cols=ncols, confidence=None))
        elif pos not in covered:
            merged.append(item)
    return merged
