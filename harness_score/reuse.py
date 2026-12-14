"""Independent same-unit reuse accounting, outside outcome ranking."""

from decimal import ROUND_CEILING, Decimal

from .core import array, boolean, digest, fields, index, number, require, sha
from .usage import MONEY, OPERATING, RESOURCES


def reuse(data):
    """Compute window savings and break-even uses only with preserved independent work."""
    fields(data, ("schema", "unit", "source_sha256", "build", "upkeep", "idle",
                  "idle_included", "uses"))
    unit = data["unit"]
    require(data["schema"] == "reuse/v1" and unit in RESOURCES, "Invalid reuse schema or unit")
    sha(data["source_sha256"])
    integer = unit not in (*MONEY, OPERATING) and not unit.endswith("_seconds")
    for field in ("build", "upkeep", "idle"):
        number(data[field], integer=integer, nullable=True)
    included = data["idle_included"]
    if included is not None:
        boolean(included)
        require(not included or not data["idle"], "Idle exposure would be charged twice")
    result = {"unit": unit, "input_sha256": digest(data), "gross_saved": None, "net_saved": None,
              "leverage": None, "paid_back": None, "break_even_uses": None, "uses": None,
              "first_strict_saving": None, "net_at_acceptances": None, "status": "unpriced"}
    uses = data["uses"]
    if uses is None:
        return result
    index(array(uses, empty=True), "id")
    result["uses"] = len(uses)
    complete = bool(uses) and included is not None
    for entry in uses:
        fields(entry, ("id", "independent", "quality_preserved", "reference", "candidate"))
        for key in ("independent", "quality_preserved"):
            if entry[key] is not None:
                boolean(entry[key])
            complete &= entry[key] is True
        for key in ("reference", "candidate"):
            complete &= number(entry[key], integer=integer, nullable=True) is not None
    idle = 0 if included else data["idle"]
    if not complete or None in (data["build"], data["upkeep"], idle):
        return result
    gross = sum(Decimal(str(u["reference"])) - Decimal(str(u["candidate"])) for u in uses)
    fixed = Decimal(str(data["build"])) + Decimal(str(data["upkeep"]))
    extra = Decimal(str(idle))
    net = gross - fixed - extra
    result.update(status="measured", gross_saved=float(gross), net_saved=float(net),
                  paid_back=net >= 0, leverage=float((gross - extra) / fixed) if fixed else None)
    result["net_at_acceptances"] = {
        str(n): float(n * gross / len(uses) - fixed - extra) for n in (1, 10, 100, 1000)}
    if gross > 0:
        count = (fixed + extra) * len(uses) / gross
        result["break_even_uses"] = int(count.to_integral_value(rounding=ROUND_CEILING))
        result["first_strict_saving"] = int(count) + 1
    return result
