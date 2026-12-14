"""Which sidebar group an instrument of the LSE catalogue is listed under."""
import re

# An equity index that only screens on volatility ("S&P 500 Low Volatility") is an index, not a volatility index.
_SCREENED = re.compile(r"\b(?:low|min|minimum|managed|target|targeted)\b", re.IGNORECASE)


def display_category(category: str, name: str) -> str:
    """The group a row is listed under. The catalogue files VIX.IDX in its own volatility dataset but VXN.IDX
    "US Tech 100 Volatility", GVZ.IDX "Gold Volatility", OVX.IDX "Oil Volatility" and SPJGBVRT.IDX
    "Japan Bond Volatility" with the indices; they are listed with VIX under Volatility, where a user looks for
    them. Only the group changes: a chart asks its candles by symbol alone, and the dataset stays the catalogue's."""
    name = (name or "").strip()
    if category == "Indices" and name.endswith("Volatility") and not _SCREENED.search(name):
        return "Volatility"
    return category
