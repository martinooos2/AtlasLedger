"""Conqueror crafting currency, Sevira's Signets and the Mark of Silas."""

SIGNETS = frozenset({"seviras-first-signet", "seviras-second-signet", "seviras-third-signet"})
BLOODVIALS = frozenset({
    "bloodvial-of-komaki", "bloodvial-of-eldra", "bloodvial-of-rithva", "bloodvial-of-sevira",
})
CONQUEROR_IDS = SIGNETS | BLOODVIALS | frozenset({
    "mark-of-silas",
    # Sanguar Resin, Thread and Oil retain their original exchange IDs.
    "crimson-copper", "crimson-leather", "crimson-silver",
    "crimson-iron", "sanguine-iron", "sovereign-iron",
    "scarlet-hide", "incurable-hide", "undying-hide",
    "vermilion-gold", "auric-gold", "eternal-gold",
    "raw-bloodstone",
})


def verify_vial(engine, cell):
    # The vials have nearly identical red bodies. A scaled stack counter
    # can obscure the stopper and confuse the generic lookalike resolver.
    match, confidence = engine._match_cell(cell, linear=True)
    if match is not None and match.id in BLOODVIALS and confidence >= .90:
        return match, confidence
    return None, None


def verify_conquerors(reader, grid, items):
    """Distinguish Bloodvials and count individual Signets in the inventory."""
    h, w = grid.shape[:2]
    for item in items:
        if item["id"] in SIGNETS:
            # A counter cannot confirm a weak art match for a single ring.
            if (item.get("confidence") or 0.) < .90:
                item.update(id=None, name="Unknown", quantity=None, pending=True,
                            review_reason="Check Signet artwork")
            else:
                item.update(quantity=1, pending=False)
            continue
        vial = item["id"] in BLOODVIALS
        if not vial and not (item.get("ignored") and item["name"] == "Jewellery"):
            continue
        r, c = item["row"], item["col"]
        cell = grid[round(r*h/5):round((r+1)*h/5), round(c*w/12):round((c+1)*w/12)]
        if vial:
            match, score = verify_vial(reader._reader, cell)
            if match is not None:
                item.update(id=match.id, name=match.name, confidence=round(float(score), 4))
            continue
        # Only override an exclusion for a close match to an actual signet.
        match, score = reader._reader._match_cell(cell, linear=True)
        if match is not None and match.id in SIGNETS and score >= .90:
            item.pop("ignored")
            item.update(id=match.id, name=match.name, confidence=round(float(score), 4),
                        pending=False, quantity=1)
