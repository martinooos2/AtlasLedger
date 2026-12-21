"""Public quotes shipped alongside the source, separate from writable player data."""
from copy import deepcopy
from pathlib import Path


PRICE_DIR = Path(__file__).resolve().parent / "price_seeds"
PUBLIC_PRICES = ("market", "socket_prices", "abyss_prices", "fragment_prices",
                 "expedition_prices", "drop_prices", "essence_prices")


def with_defaults(market, defaults):
    """Fill gaps only after resolving all of the profile's overlapping feeds."""
    if not defaults or (market and market.get("title") != defaults["title"]):
        return market
    # The pack is loaded once and shared across profile changes. Never edit it.
    result = deepcopy(defaults)
    if not market:
        return result

    rates = market.get("rates", {})
    result["rates"].update(rates)
    # Both the UI and wealth sessions give socket quotes priority over base
    # rates. Don't let a bundled quote shadow a saved per-item rate.
    sockets = result.get("sockets")
    if sockets:
        for item in rates.keys() & sockets["chaos"].keys():
            del sockets["chaos"][item]
            del sockets["minimums"][item]
        if (sockets.get("heart") or {}).get("id") in rates:
            sockets.pop("heart")
        saved = market.get("sockets", {})
        for key in ("chaos", "minimums"):
            sockets[key].update(saved.get(key, {}))
        sockets.update({k: v for k, v in saved.items() if k not in ("chaos", "minimums")})
    elif "sockets" in market:
        result["sockets"] = market["sockets"]

    result.update({k: v for k, v in market.items() if k not in ("rates", "sockets")})
    if "as_of" in defaults:
        result["bundled_as_of"] = defaults["as_of"]
    return result
