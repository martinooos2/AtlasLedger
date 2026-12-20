"""Shared layout names for recognition, sync, saved readings and valuation."""

RUNE_NAMES = {"runes": "Runes", "kalguuran": "Kalguuran Runes", "soulcores": "Soul Cores",
              "idols": "Idols", "ancient": "Ancient Augments"}
RUNE_PAGES = tuple(RUNE_NAMES)
SYNC_TABS = ("currency", "fragments", "abyss", "ritual", *RUNE_PAGES, "gems", "essence", "delirium",
             "breach", "expedition")
ITEM_PANELS = ("inventory", *SYNC_TABS)
TAB_ORDER = (*SYNC_TABS[:2], "tablets", *SYNC_TABS[2:], "standard", "quad")
