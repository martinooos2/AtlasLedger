"""On-demand poe.ninja prices for socketables, Heart of the Well and stash tabs."""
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

from .abyss import _ROWS as _ABYSS_ROWS
from .augments import GAZES, SHARED_ART
from .conquerors import CONQUEROR_IDS, SIGNETS
from .fragments import BREACH_ROWS, EXPEDITION_ROWS, ROWS as _FRAGMENT_ROWS
from .mark_price import MARK, fetch_mark
from .price_pack import with_defaults
from .reader import GEM_IDS
from .special import _slots


LEAGUE = "Conquerors of Wraeclast"
GROUPS = ("Runes", "SoulCores", "Idols")
ESSENCE_GROUPS = ("Essences",)
ESSENCE_ITEMS = {key: "Essences" for _, _, _, key in _slots("essence") if key}
ESSENCE_ITEMS.update({"essence-of-" + name: "Essences" for name in
                      ("delirium", "horror", "hysteria", "insanity", "the-abyss", "the-breach")})
DROP_GROUPS = ("UncutGems", "Forgemarks", "Fragments")
DROP_ITEMS = {key: "UncutGems" for key in GEM_IDS} | {
    key: "Fragments" if key in SIGNETS else "Forgemarks" for key in CONQUEROR_IDS if key != MARK
}
_RUNE_PAIRS = {frozenset(pair) for pair in SHARED_ART.items()}
ABYSS_GROUPS = ("Abyss", "Ritual", "Fragments")
ABYSS_ITEMS = {key: ("Ritual" if key.startswith("omen-") else
                     "Fragments" if key == "kulemaks-invitation" else "Abyss")
               for _, slots in _ABYSS_ROWS for _, key in slots}
FRAGMENT_GROUPS = ("Fragments", "Breach")
FRAGMENT_ITEMS = {key: "Breach" if key in {"breach-splinter", "breachstone"} else "Fragments"
                  for _, slots in _FRAGMENT_ROWS for _, key in slots}
BREACH_ITEMS = {key: "Fragments" if key == "breachlord-sac" else "Breach"
                for _, slots in BREACH_ROWS for _, key in slots}
# A single pair of requests covers both pages, including their shared slots.
FRAGMENT_AND_BREACH = FRAGMENT_ITEMS | BREACH_ITEMS
CATALYST_IDS = BREACH_ITEMS.keys() - FRAGMENT_ITEMS.keys()
EXPEDITION_GROUPS = ("Expedition", "Verisium", "Fragments")
EXPEDITION_ITEMS = {key: ("Fragments" if key in FRAGMENT_ITEMS else
                          "Expedition" if key == "expedition-logbook" or key.endswith(("-saga", "-flux"))
                          else "Verisium") for _, slots in EXPEDITION_ROWS for _, key in slots}
# Some items in the Fragments feed retain their original mechanic's category.
_CATEGORIES = {"call-of-the-shadows": "Ritual", "simulacrum": "Delirium",
               "simulacrum-splinter": "Delirium"}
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
    req = Request(url, headers={"Accept": "application/json", "User-Agent": "AtlasLedger/0.22.3"})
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
    """Keep traded socketables with a verified identity and a Divine/Chaos cross-rate."""
    art = defaultdict(set)
    candidates = {}
    exchanges = []
    groups = (*GROUPS, "Abyss") if "Abyss" in sheets and not GAZES.isdisjoint(catalog) else GROUPS
    for group in groups:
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
        for line in sheet["lines"]:
            key = line["id"]
            price = line.get("primaryValue")
            # Only the four Gazes are socketables in the Abyss feed. Bones and
            # other Abyss items use the separate stash prices with no cutoff.
            if (group == "Abyss") != (key in GAZES):
                continue
            if (key not in catalog or key not in images or not _positive(price)
                    or not _positive(line.get("volumePrimaryValue"))):
                continue
            # Compare before rounding for display. A stack worth 2.997c is below 3c.
            chaos = Decimal(str(price)) * Decimal(str(exchange))
            if key in candidates:
                raise ValueError("Duplicate socketable quote.")
            candidates[key] = (group, images[key], chaos)
    # Kalguuran stash positions disambiguate these three exact pairs. Keep
    # their distinct quotes, but reject a third ID sharing either image.
    quotes = {}
    verified = set()
    for key, (group, url, chaos) in candidates.items():
        if len(art[url]) == 1 or (group == "Runes" and frozenset(art[url]) in _RUNE_PAIRS):
            quotes[key] = chaos
            verified.add(group)
    for group in groups:
        if group not in verified:
            raise ValueError(f"No usable prices for {group}.")
    return dict(provider="poe.ninja", league=LEAGUE, minimum_chaos=MINIMUM_CHAOS,
                as_of=datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                chaos_per_divine=exchanges[0],
                chaos={k: float(v) for k, v in quotes.items()},
                minimums={k: int((MINIMUM_CHAOS/v).to_integral_value(rounding=ROUND_CEILING))
                          for k, v in quotes.items()})


def _stash_quotes(sheets, catalog, groups, eligible):
    """Keep only traded, known items in their expected exchange feeds."""
    rates = {}
    for group in groups:
        sheet = sheets[group]
        core = sheet["core"]
        if core["primary"] != "divine" or not _positive(core["rates"]["chaos"]):
            raise ValueError("Invalid exchange unit.")
        expected = {i["id"] for i in sheet["items"]
                    if eligible.get(i["id"]) == group and i["id"] in catalog
                    and i.get("category") == _CATEGORIES.get(i["id"], group)}
        before = len(rates)
        for line in sheet["lines"]:
            key = line["id"]
            if key not in expected or not _positive(line.get("volumePrimaryValue")):
                continue
            if key in rates or not _positive(line.get("primaryValue")):
                raise ValueError(f"Ambiguous {group} price.")
            rates[key] = line["primaryValue"]
        if len(rates) == before:
            raise ValueError(f"No usable prices for {group}.")
    return dict(provider="poe.ninja", league=LEAGUE, rates=rates,
                chaos_per_divine=sheets[groups[0]]["core"]["rates"]["chaos"],
                as_of=datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"))


def parse_abyss(sheets, catalog):
    return _stash_quotes(sheets, catalog, ABYSS_GROUPS, ABYSS_ITEMS)


def parse_fragments(sheets, catalog):
    cache = _stash_quotes(sheets, catalog, FRAGMENT_GROUPS, FRAGMENT_AND_BREACH)
    if not CATALYST_IDS.isdisjoint(catalog) and CATALYST_IDS.isdisjoint(cache["rates"]):
        raise ValueError("Missing Breach catalyst prices.")
    return cache


def parse_expedition(sheets, catalog):
    return _stash_quotes(sheets, catalog, EXPEDITION_GROUPS, EXPEDITION_ITEMS)


def parse_essences(sheets, catalog):
    return _stash_quotes(sheets, catalog, ESSENCE_GROUPS, ESSENCE_ITEMS)


def parse_drops(sheets, catalog):
    cache = _stash_quotes(sheets, catalog, DROP_GROUPS, DROP_ITEMS)
    if not set(GEM_IDS).issubset(cache["rates"]):
        raise ValueError("Both level 20 gem prices are required.")
    return cache


def market_data(data):
    """Overlay same-league quotes in memory. Leave custom and base prices on disk intact."""
    market = data.read("market", None)
    if market and market.get("title") != LEAGUE:
        return market
    newest = {}
    for key, file, eligible in (("sockets", "socket_prices", None), ("abyss", "abyss_prices", ABYSS_ITEMS),
                                ("fragments", "fragment_prices", FRAGMENT_AND_BREACH),
                                ("expedition", "expedition_prices", EXPEDITION_ITEMS),
                                ("essence", "essence_prices", ESSENCE_ITEMS),
                                ("drops", "drop_prices", DROP_ITEMS)):
        cache = data.read(file, None)
        if not cache or cache.get("league") != LEAGUE:
            continue
        if not market:
            market = dict(provider="poe.ninja", title=LEAGUE, as_of=cache["as_of"], rates={})
        market["rates"].setdefault("chaos", 1 / cache["chaos_per_divine"])
        if eligible is not None:
            rates = {k: v for k, v in cache["rates"].items() if k in eligible and _positive(v)}
            # Invitations and Triskelions can appear on multiple pages.
            # Apply the newest quote to each stack regardless of tab order.
            for item, rate in rates.items():
                if cache["as_of"] >= newest.get(item, ""):
                    market["rates"][item] = rate
                    newest[item] = cache["as_of"]
            if key == "drops":
                mark = cache.get("mark")
                if mark and _positive(mark.get("divine")):
                    market["rates"][MARK] = mark["divine"]
                market[key] = dict(as_of=cache["as_of"], count=len(rates) + int(bool(mark)),
                                   mark=mark, mark_unavailable=cache.get("mark_unavailable", False))
            elif key == "fragments":
                market[key] = dict(as_of=cache["as_of"], count=len(rates.keys() & FRAGMENT_ITEMS.keys()))
                if not CATALYST_IDS.isdisjoint(rates):
                    market["breach"] = dict(as_of=cache["as_of"], count=len(rates.keys() & BREACH_ITEMS.keys()))
            else:
                market[key] = dict(as_of=cache["as_of"], count=len(rates))
        else:
            market[key] = cache
    return with_defaults(market, data.price_defaults)


def refresh_abyss(data, catalog):
    return _refresh_stash(data, catalog, "abyss_prices", ABYSS_GROUPS, parse_abyss)


def refresh_fragments(data, catalog):
    return _refresh_stash(data, catalog, "fragment_prices", FRAGMENT_GROUPS, parse_fragments)


def refresh_expedition(data, catalog):
    return _refresh_stash(data, catalog, "expedition_prices", EXPEDITION_GROUPS, parse_expedition)


def refresh_essences(data, catalog):
    def parse(sheets, catalog):
        fresh = parse_essences(sheets, catalog)
        old = data.read("essence_prices", {})
        known = (data.price_defaults or {}).get("rates", {}).keys() & ESSENCE_ITEMS.keys()
        if old.get("league") == LEAGUE:
            known.update(old.get("rates", {}).keys() & ESSENCE_ITEMS.keys())
        if (known & set(catalog)) - fresh["rates"].keys():
            raise ValueError("Incomplete Essence price list.")
        return fresh
    return _refresh_stash(data, catalog, "essence_prices", ESSENCE_GROUPS, parse)


def refresh_drops(data, catalog):
    def parse(sheets, catalog):
        fresh = parse_drops(sheets, catalog)
        # The exchange overview often omits this rare drop. A missing
        # reference must never block the two gems or the other currencies.
        if MARK in catalog:
            try:
                fresh["mark"] = fetch_mark()
            except (OSError, HTTPException, ValueError, KeyError, TypeError, ArithmeticError, RecursionError):
                old = data.read("drop_prices", {})
                if old.get("league") == LEAGUE and old.get("mark"):
                    fresh["mark"] = old["mark"]
                elif mark := (data.price_defaults or {}).get("drops", {}).get("mark"):
                    fresh["mark"] = mark
                fresh["mark_unavailable"] = True
        return fresh
    return _refresh_stash(data, catalog, "drop_prices", DROP_GROUPS, parse)


def _refresh_stash(data, catalog, file, groups, parse):
    """Only replace the tab's cache once every required feed has been verified."""
    if not _refreshing.acquire(blocking=False):
        raise ValueError("Prices are already refreshing.")
    try:
        base = data.read("market", None)
        if base and base.get("title") != LEAGUE:
            raise ValueError("This price feed is for " + LEAGUE + " only.")
        previous = data.read(file, {})
        # A pre-Catalysts cache can be upgraded immediately.
        old_cache = (file == "fragment_prices" and not CATALYST_IDS.isdisjoint(catalog)
                     and CATALYST_IDS.isdisjoint(previous.get("rates", {})))
        if previous.get("league") == LEAGUE and previous.get("rates") and not old_cache:
            last = datetime.fromisoformat(previous["as_of"])
            if 0 <= (datetime.now(timezone.utc) - last).total_seconds() < 600:
                return market_data(data)
        try:
            new = parse({group: _get(group) for group in groups}, catalog)
        except (URLError, OSError, HTTPException, ValueError, KeyError, TypeError,
                AttributeError, ArithmeticError, RecursionError) as exc:
            raise ValueError(f"Could not verify the {groups[0]} price feeds. Saved prices are unchanged.") from exc
        data.put(file, new)
        return market_data(data)
    finally:
        _refreshing.release()


def refresh(data, catalog):
    if not _refreshing.acquire(blocking=False):
        raise ValueError("Socket prices are already refreshing.")
    try:
        base = data.read("market", None)
        if base and base.get("title") != LEAGUE:
            raise ValueError("This price feed is for " + LEAGUE + " only.")
        try:
            sheets = {group: _get(group) for group in GROUPS}
            if not GAZES.isdisjoint(catalog):
                sheets["Abyss"] = _get("Abyss")
            new = parse_quotes(sheets, catalog)
        except (URLError, OSError, HTTPException, ValueError, KeyError, TypeError,
                AttributeError, ArithmeticError, RecursionError) as exc:
            raise ValueError("Could not verify the socketable price feeds. Saved prices are unchanged.") from exc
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
        # Fetch outside the ledger lock. Publish all required groups atomically.
        data.put("socket_prices", new)
        return market_data(data)
    finally:
        _refreshing.release()
