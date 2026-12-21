"""Sparse Mark of Silas trades from the public PoE2Economy currency table."""
from datetime import datetime, timezone
from html.parser import HTMLParser
from urllib.request import Request, urlopen


MARK = "mark-of-silas"
URL = "https://poe2economy.com/economy/conquerors-of-wraeclast/currency/"


class _CurrencyTable(HTMLParser):
    def __init__(self):
        super().__init__()
        self.source = None
        self.dates = set()
        self.rows = []

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "link" and attrs.get("rel") == "canonical":
            self.source = attrs.get("href")
        if attrs.get("data-price-age"):
            self.dates.add(attrs["data-price-age"])
        if tag == "tr" and attrs.get("data-name") == "mark of silas" and "data-row" in attrs:
            self.rows.append(attrs)


def parse_mark(html):
    table = _CurrencyTable()
    table.feed(html)
    table.close()
    if table.source != URL or len(table.rows) != 1 or len(table.dates) != 1:
        raise ValueError("Missing or ambiguous Mark of Silas quote.")
    row = table.rows[0]
    stamp = datetime.fromisoformat(table.dates.pop())
    volume = int(row["data-volume"])
    divine = float(row["data-divine"])
    if (not 0 < divine < 1e10 or volume <= 0 or stamp.tzinfo is None
            or not -300 <= (datetime.now(timezone.utc) - stamp).total_seconds() <= 86400):
        raise ValueError("Invalid or outdated Mark of Silas quote.")
    return dict(provider="PoE2Economy", as_of=stamp.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                volume=volume, divine=divine)


def fetch_mark():
    limit = 1024 * 1024
    with urlopen(Request(URL, headers={"User-Agent": "AtlasLedger/0.22.2"}), timeout=10) as response:
        body = response.read(limit + 1)
    if len(body) > limit:
        raise ValueError("Oversized currency table.")
    return parse_mark(body.decode("utf-8"))
