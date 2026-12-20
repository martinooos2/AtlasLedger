"""On-demand PoE 2 socketable quotes and a separate unique jewel reference."""
from collections import defaultdict
from datetime import datetime, timezone
from decimal import Decimal, ROUND_CEILING
import json
import math
from threading import Lock
from urllib.error import URLError
from urllib.parse import quote
from urllib.request import Request, urlopen
from http.client import HTTPException


LEAGUE = "Conquerors of Wraeclast"
GROUPS = ("Runes", "SoulCores", "Idols")
ENDPOINT = "https://poe.ninja/poe2/api/economy/exchange/current/overview"
JEWELS = "https://poe.ninja/poe2/api/economy/stash/current/item/overview"
HEART = "heart-of-the-well-unidentified"
MINIMUM_CHAOS = 3
_LIMIT = 2 * 1024 * 1024
_refreshing = Lock()


def _positive(value):
    return type(value) in (float, int) and 0 < value < 1e10 and math.isfinite(value)


def _get(group):
    endpoint = JEWELS if group == "UniqueJewels" else ENDPOINT
    url = f"{endpoint}?league={quote(LEAGUE)}&type={group}"
    req = Request(url, headers={"Accept": "application/json", "User-Agent": "AtlasLedger/0.13"})
    with urlopen(req, timeout=12) as res:
        body = res.read(_LIMIT + 1)
    if len(body) > _LIMIT:
        raise ValueError("Oversized exchange reply.")
    return json.loads(body)


def heart_reference(sheet):
    """poe.ninja currently publishes one generic, uncorrupted Diamond price."""
    core = sheet["core"]
    conversion = core["rates"]["chaos"]
    if core["primary"] != "divine" or not _positive(conversion):
        raise ValueError("No current Chaos rate.")
    matches = [i for i in sheet["lines"] if i.get("name") == "Heart of the Well"
               and i.get("detailsId") == "heart-of-the-well-diamond" and i.get("baseType") == "Diamond"
               and i.get("corrupted") is False and not i.get("variant") and "identified" not in i]
    if (len(matches) != 1 or not _positive(matches[0].get("primaryValue"))
            or not _positive(matches[0].get("listingCount"))):
        raise ValueError("No unambiguous Heart of the Well reference.")
    divine = matches[0]["primaryValue"]
    return dict(id=HEART, provider="poe.ninja", scope="generic", divine=divine,
                chaos=float(Decimal(str(divine)) * Decimal(str(conversion))),
                as_of=datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"))


def parse_quotes(sheets, catalog):
    """Keep only traded catalogue IDs with unique art and a Divine/Chaos cross-rate."""
    art = defaultdict(set)
    candidates = {}
    exchanges = []
    for group in GROUPS:
        sheet = sheets[group]
        core = sheet["core"]
        exchange = core["rates"]["chaos"]
        if core["primary"] != "divine" or not _positive(exchange):
            raise ValueError("No current Chaos rate.")
        exchanges.append(exchange)
        images = {}
        for item in sheet["items"]:
            key, url = item["id"], item.get("image")
            if isinstance(url, str) and url:
                images[key] = url
                art[url].add(key)
        before = len(candidates)
        for line in sheet["lines"]:
            key = line["id"]
            price = line.get("primaryValue")
            if (key not in catalog or key not in images or not _positive(price)
                    or not _positive(line.get("volumePrimaryValue"))):
                continue
            # Compare before rounding for display. A stack worth 2.997c is below 3c.
            chaos = Decimal(str(price)) * Decimal(str(exchange))
            if key in candidates:
                raise ValueError("Duplicate socketable quote.")
            candidates[key] = (images[key], chaos)
        if len(candidates) == before:
            raise ValueError(f"No usable prices for {group}.")
    quotes = {k: v for k, (url, v) in candidates.items() if len(art[url]) == 1}
    if not quotes:
        raise ValueError("No verified socketable prices.")
    return dict(provider="poe.ninja", league=LEAGUE, minimum_chaos=MINIMUM_CHAOS,
                as_of=datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                chaos_per_divine=exchanges[0],
                chaos={k: float(v) for k, v in quotes.items()},
                minimums={k: int((MINIMUM_CHAOS/v).to_integral_value(rounding=ROUND_CEILING))
                          for k, v in quotes.items()})


def market_data(data):
    """Overlay the separate cache without changing any saved non-socket rates."""
    market = data.read("market", None)
    sockets = data.read("socket_prices", None)
    if not sockets or sockets.get("league") != LEAGUE or (market and market.get("title") != LEAGUE):
        return market
    if not market:
        market = dict(provider="poe.ninja", title=LEAGUE, as_of=sockets["as_of"], rates={})
    market["rates"].setdefault("chaos", 1 / sockets["chaos_per_divine"])
    market["sockets"] = sockets
    return market


def refresh(data, catalog):
    if not _refreshing.acquire(blocking=False):
        raise ValueError("Socket prices are already refreshing.")
    try:
        base = data.read("market", None)
        if base and base.get("title") != LEAGUE:
            raise ValueError("This price feed is for " + LEAGUE + " only.")
        try:
            sheets = {group: _get(group) for group in GROUPS}
            new = parse_quotes(sheets, catalog)
        except (URLError, OSError, HTTPException, ValueError, KeyError, TypeError,
                AttributeError, ArithmeticError, RecursionError) as exc:
            raise ValueError("Could not verify all three poe.ninja feeds. Saved prices are unchanged.") from exc
        # A missing jewel reference should never invalidate the exchange feeds.
        if HEART in catalog:
            try:
                new["heart"] = heart_reference(_get("UniqueJewels"))
            except (URLError, OSError, HTTPException, ValueError, KeyError, TypeError,
                    AttributeError, ArithmeticError, RecursionError):
                old = data.read("socket_prices", {})
                if old.get("league") == LEAGUE and old.get("heart"):
                    new["heart"] = old["heart"]
                new["heart_unavailable"] = True
        # Fetch outside the ledger lock. Publish all three groups atomically.
        data.put("socket_prices", new)
        return market_data(data)
    finally:
        _refreshing.release()
