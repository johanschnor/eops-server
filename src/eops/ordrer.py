"""Customer orders from the ERP's open sales lines, and each product's demand from them.
An order: { id, kunde, vare, antal, leveringsdag (plan day 0–13), ordredato ("YYYY-MM-DD"), prioritet }."""
from __future__ import annotations


def behov_fra_ordrer(products, orders, leveringer=None, days: int = 14) -> dict:
    """Demand per product per day from the orders (shipped on their delivery day, or on leveringer[id]; None = not shipped)."""
    demand = {p["number"]: [0] * days for p in products}
    for o in orders:
        d = leveringer.get(o["id"]) if leveringer is not None else o["leveringsdag"]
        if d is None or d < 0 or d >= days or o["vare"] not in demand:
            continue
        demand[o["vare"]][d] += o["antal"]
    return demand


def med_ordrer(factory: dict, leveringer=None) -> dict:
    """The factory with each product's demand from its orders."""
    if not factory.get("ordrer"):
        return factory
    days = max(h["day"] for h in factory["hours"]) + 1
    demand = behov_fra_ordrer(factory["products"], factory["ordrer"], leveringer, days)
    return {**factory, "products": [{**p, "demand": demand.get(p["number"])} for p in factory["products"]]}


def ordrer_fra_salgslinjer(lines, day_of, product_of=lambda x: x, kundeprioritet=None) -> list:
    """Orders from the ERP's open sales lines ({ orderNumber, customer, itemNumber, outstanding, shipmentDate, orderDate }).
    day_of(date) → plan day or None; product_of(itemNumber) → the plan's product number or None."""
    kundeprioritet = kundeprioritet or {}
    seen: dict = {}
    out = []
    for l in lines or []:
        vare, d = product_of(l.get("itemNumber")), day_of(l.get("shipmentDate"))
        if vare is None or d is None or not ((l.get("outstanding") or 0) > 0):
            continue
        n = seen.get(l.get("orderNumber"), 0) + 1
        seen[l.get("orderNumber")] = n
        out.append({"id": f"{l['orderNumber']}-{n}" if n > 1 else str(l.get("orderNumber")), "kunde": l.get("customer") or "ukendt", "vare": vare,
                    "antal": l["outstanding"], "leveringsdag": d, "ordredato": str(l.get("orderDate") or l.get("shipmentDate") or "")[:10],
                    "prioritet": kundeprioritet.get(l.get("customer"), 0)})
    return out
