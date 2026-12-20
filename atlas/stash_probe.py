"""Small foreground probe for the English stash title, independent of tab layout."""
import numpy as np
from PIL import Image

from .tabs import stash_header


def header_box(token):
    """Client coordinates of the plaque centre and its lower rim, above the tabs."""
    return tuple(round(p * token.height / 1440) for p in (370, 72, 516, 120))


def is_open(image: Image.Image) -> bool:
    """Check the plaque, rim, and title strokes without reading the full panel."""
    with image.resize((146, 48), Image.Resampling.BILINEAR) as patch:
        rgb = np.asarray(patch)
    if not stash_header(*rgb[8:38].mean(axis=(0, 1))):
        return False
    # Other menus can also have a gold plaque. Look for an inset title with
    # clear side margins and dark vertical strokes on the T and both legs of H.
    green = rgb[:, :, 1]
    text = green[14:31]
    light = text.mean()
    if green[42:].mean() > light * .45:
        return False
    columns = text.mean(axis=0)
    if min(columns[4:24].min(), columns[123:142].min()) < light * .8:
        return False
    if (text[:, 29:47] < light * .7).mean() < .08:
        return False
    return all(columns[x-5:x+6].min() < light * .72 for x in (53, 98, 111))
