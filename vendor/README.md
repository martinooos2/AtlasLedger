# TrueDiv recognition code

Atlas Ledger incorporates a subset of [TrueDiv 1.1.18 by NatanB4 and contributors](https://github.com/NatanB4/truediv/tree/14c9541ee6a0291dd43a368b8eb852f5bd30670a/truediv), commit `14c9541ee6a0291dd43a368b8eb852f5bd30670a`. TrueDiv is distributed under [GPL-3.0-or-later](../LICENSE). Atlas Ledger retains the additional [OpenCV and Intel IPP-ICV permission](../LICENSE-EXCEPTION). This software is provided without warranty.

## Changes on 20 December 2026

Copied the inventory reader, digit and icon recognition, inventory geometry, contracts, offline catalogue and their Python dependencies to `vendor/truediv`. Changed imports in `digits.py`, `layout.py`, `stack_choice.py`, `stack_glyphs.py` and `vision.py` to resolve within the vendored package and use the offline `local_catalog` module. The recognition algorithms are unchanged. The separate [Atlas Ledger adapter](../atlas/reader.py) supplies local data paths and a single user-selected image. The original background screen polling, automatic keypresses, price servers and game interaction code are excluded.

## Separate data

The upstream recognition inputs include an item catalogue, item icons and digit examples. Path of Exile game names and artwork belong to Grinding Gear Games. The software license does not convey redistribution rights for those assets. Check the [upstream third-party notices](https://github.com/NatanB4/truediv/blob/14c9541ee6a0291dd43a368b8eb852f5bd30670a/overlay/THIRD_PARTY.md) before redistribution.
