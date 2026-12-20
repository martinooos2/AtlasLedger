"""Shared layout names for recognition, sync, saved readings and valuation."""

SYNC_TABS = ("currency", "abyss", "ritual", "runes", "essence", "delirium")
ITEM_PANELS = ("inventory", *SYNC_TABS)
TAB_ORDER = ("currency", "tablets", *SYNC_TABS[1:], "standard", "quad")
