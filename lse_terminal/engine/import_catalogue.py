"""Join the customer archive and SDK catalogues used by Workspace and chat."""
from . import lse_global_import as archive
from . import lse_import, macro_import
from .lse_import import _bound


def build(client, sdk_meta, userdata):
    notices = []
    directory = archive.inventory(client, notices=notices)
    info = {}
    groups = []

    def add_group(title, records):
        if records:
            groups.append([title, list(records)])
            info.update(records)

    add_group("Market history", {
        "market:" + row["dataset"]: {**row, "kind": "market"}
        for row in directory["markets"]
    })
    try:
        macro = macro_import.inventory(client, usage=directory["usage"])
    except archive.GlobalProblem as exc:
        if exc.status not in (403, 404, 429, 502, 503):
            raise
        notices.append(f"Economic data: {exc.message}")
        macro = []
    add_group("Economic data", {
        row["dataset"]: {**row, "kind": "macro",
                         "products": [{"id": "series", "name": "Series", "timeframes": []}]}
        for row in macro
    })
    legacy = lse_import.import_meta(sdk_meta, userdata)
    calendar = "economic_calendar" in sdk_meta.get("reference", [])
    if calendar:
        groups.append(["Calendar", ["economic_calendar"]])
    references = {}
    for row in directory["reference"]:
        category = row.get("category") or "Reference data"
        group = str(category).replace("_", " ").strip().capitalize()
        references.setdefault(group, {})["reference:" + row["dataset"]] = {
            **row, "kind": "reference",
            "products": [{"id": "reference", "name": "Reference records", "timeframes": []}],
        }
    for group, records in references.items():
        add_group(group, records)
    # These SDK series and quote pairs have their own symbols and history.
    # For example BTC/USD and BTCUSDT have different quote currencies.
    if legacy["datasets"]:
        groups.append(["Terminal symbols", legacy["datasets"]])
    datasets = [ds for _, ids in groups for ds in ids]
    return {
        "meta": {**legacy, "datasets": datasets, "dataset_info": info, "groups": groups,
                 "catalogue_notice": " ".join(notices), "plan_earliest": directory["earliest"],
                 "plan_history_years": archive.FREE_HISTORY_YEARS if directory["earliest"] else None,
                 "archive_products": {"economic_calendar": ["events"]} if calendar else {}},
        "usage": directory["usage"], "reference": [],
    }


def legacy_range(selection, usage):
    """Bind even older clients' open-ended SDK reads to the verified account."""
    earliest = archive.free_earliest(usage)
    if earliest:
        start = _bound(selection.start)
        if (start and start.date().isoformat() < earliest or
                selection.end and _bound(selection.end).date().isoformat() < earliest):
            raise archive.history_problem(earliest, free=True)
        if start is None:
            return selection.model_copy(update={"start": earliest})
    return selection
