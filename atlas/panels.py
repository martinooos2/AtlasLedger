"""Shared layout names for recognition, sync, saved readings and valuation."""

SYNC_TABS = ("currency", "fragments", "abyss", "ritual", "runes", "essence", "delirium",
             "breach", "expedition")
ITEM_PANELS = ("inventory", *SYNC_TABS)
TAB_ORDER = (*SYNC_TABS[:2], "tablets", *SYNC_TABS[2:], "standard", "quad")
