import logging
from datetime import datetime, timedelta, timezone

import requests

from odoo import _, api, fields, models
from odoo.exceptions import UserError

from ..payload import MOVABLE, build_payload, to_utc

_logger = logging.getLogger(__name__)


def naive_utc(value):
    """An ISO time from the server as Odoo stores datetimes: naive UTC."""
    dt = to_utc(value)
    return dt.replace(tzinfo=None) if dt else False


class EopsSuggestion(models.Model):
    """One row per manufacturing order in a suggestion. A swap has two rows with the same number; they are accepted or
    rejected together. Suggestion no. 2 is calculated with no. 1 taken."""
    _name = "eops.suggestion"
    _description = "EOPS Move Suggestion"
    _order = "batch desc, nr, id"

    company_id = fields.Many2one("res.company", required=True, default=lambda self: self.env.company)
    batch = fields.Datetime("Fetched", required=True, index=True)
    nr = fields.Integer("No.", required=True)
    kind = fields.Selection([("flyt", "Move"), ("byt", "Swap"), ("del", "Split")], "Kind", required=True)
    production_id = fields.Many2one("mrp.production", "Manufacturing Order", ondelete="cascade")
    production_name = fields.Char("Order", required=True)
    product_name = fields.Char("Product")
    workcenter = fields.Char("Work Center")
    from_text = fields.Char("Now")
    to_text = fields.Char("Suggested")
    old_start = fields.Datetime("Current Start")
    new_start = fields.Datetime("New Start", required=True)
    new_end = fields.Datetime("New End")
    currency_id = fields.Many2one("res.currency", default=lambda self: self.env.company.currency_id)
    saving = fields.Monetary("Saving", currency_field="currency_id", help="What the suggestion saves in power, wages and stock.")
    co2_saving = fields.Float("CO2 Saving (kg)")
    valid_alone = fields.Boolean("Valid Alone", help="Whether the suggestion also holds if it is taken without the ones before it.")
    reason = fields.Char("Reason", help="The price and CO2 of the power before and after.")
    description = fields.Char("Description")
    status = fields.Selection([("open", "Open"), ("accepted", "Accepted"), ("rejected", "Rejected")], default="open", required=True, index=True)
    handled_at = fields.Datetime("Handled At", readonly=True)
    message = fields.Char("Message", readonly=True)

    # -- Fetch -------------------------------------------------------------------------------------------------

    # Not @api.model: the list header button sends the selected ids (often none), and an @api.model method
    # cannot take them ("takes 1 positional argument but 2 were given").
    def action_fetch(self):
        self = self.browse()
        settings = self.env["eops.settings"]._get()
        result = self._fetch(settings)
        return {"type": "ir.actions.client", "tag": "display_notification",
                "params": {"title": _("EOPS"), "message": result, "type": "success", "sticky": False, "next": {"type": "ir.actions.client", "tag": "reload"}}}

    @api.model
    def _cron_fetch(self):
        for settings in self.env["eops.settings"].sudo().search([]):
            try:
                # The daily fetch has no user: the texts come in the company's language.
                self.with_company(settings.company_id).with_context(lang=settings.company_id.partner_id.lang)._fetch(settings)
            except Exception as err:  # noqa: BLE001  one company's error must not stop the others
                _logger.warning("EOPS: daily fetch for %s failed: %s", settings.company_id.name, err)
                settings.write({"last_message": str(err)[:250]})

    def _fetch(self, settings):
        settings = settings.sudo()
        if not settings.server_url or not settings.api_key:
            raise UserError(_("Set the EOPS server and its API key under Manufacturing > Configuration > EOPS Setup."))
        if not settings.data_consent:
            raise UserError(_("Tick \"Send data to my EOPS server\" under Manufacturing > Configuration > EOPS Setup first. "
                              "Nothing is sent to the server before that."))
        payload = build_payload(self._collect(settings), settings.to_settings())
        if not payload["productionOrders"]:
            raise UserError(_("There are no draft, confirmed or started manufacturing orders to move."))
        try:
            r = requests.post(settings.server_url.rstrip("/") + "/api/bc/flytteforslag", json=payload, timeout=180,
                              headers={"Authorization": "Bearer " + settings.api_key, "X-EOPS-Client": "odoo"})
        except requests.RequestException as err:
            raise UserError(_("The EOPS server did not answer: %s", err)) from err
        try:
            answer = r.json()
        except ValueError as err:
            raise UserError(_("The EOPS server answered HTTP %s without JSON.", r.status_code)) from err
        if r.status_code >= 400 or answer.get("status") != "ok":
            message = answer.get("besked") or answer.get("status") or f"HTTP {r.status_code}"
            settings.write({"last_fetched": fields.Datetime.now(), "last_message": message[:250]})
            raise UserError(_("EOPS: %s", message))
        return self._store(settings, answer)

    def _store(self, settings, answer):
        """Replace the open suggestions with the new ones; rejected moves are not suggested again."""
        company = settings.company_id
        self.search([("company_id", "=", company.id), ("status", "=", "open")]).unlink()
        rejected = {(r.production_name, r.new_start) for r in self.search([("company_id", "=", company.id), ("status", "=", "rejected")])}
        productions = {p.name: p for p in self.env["mrp.production"].search([("company_id", "=", company.id), ("state", "in", ("draft", "confirmed", "progress"))])}
        batch, count, saving, co2 = fields.Datetime.now(), 0, 0, 0
        for f in answer.get("forslag", []):
            changes = f.get("ændringer") or []
            if any((c.get("produktionsordre"), naive_utc(c.get("ny_start"))) in rejected for c in changes):
                continue
            count += 1
            saving += f.get("sparer_kr") or 0
            co2 += f.get("sparer_co2_kg") or 0
            for c in changes:
                prod = productions.get(c.get("produktionsordre"))
                self.create({
                    "company_id": company.id, "batch": batch, "nr": f["nr"], "kind": f.get("type") or "flyt",
                    "production_id": prod.id if prod else False, "production_name": c.get("produktionsordre") or "",
                    "product_name": c.get("varenavn"), "workcenter": c.get("linje"), "from_text": c.get("fra"), "to_text": c.get("til"),
                    "old_start": naive_utc(c.get("oprindelig_start")), "new_start": naive_utc(c.get("ny_start")), "new_end": naive_utc(c.get("ny_slut")),
                    "currency_id": company.currency_id.id, "saving": f.get("sparer_kr") or 0, "co2_saving": f.get("sparer_co2_kg") or 0,
                    "valid_alone": bool(f.get("gyldig_alene")), "reason": (f.get("begrundelse") or "")[:250], "description": (f.get("beskrivelse") or "")[:250],
                })
        message = _("%(n)s suggestions fetched. They save %(kr)s %(cur)s and %(co2)s kg CO2 in total.", n=count, kr=round(saving), cur=company.currency_id.name, co2=round(co2))
        settings.write({"last_fetched": batch, "last_message": message})
        return message

    # -- Accept and reject ---------------------------------------------------------------------------------------

    def _group(self):
        """All rows of the suggestions the selected rows belong to."""
        return self.search([("company_id", "in", self.company_id.ids), ("batch", "in", self.mapped("batch")), ("nr", "in", self.mapped("nr"))]).filtered(
            lambda r: any(r.batch == s.batch and r.nr == s.nr for s in self))

    def action_accept(self):
        rows = self._group()
        if any(r.status != "open" for r in rows):
            raise UserError(_("Only open suggestions can be accepted."))
        if any(r.kind == "del" for r in rows):
            raise UserError(_("A split needs a new manufacturing order. Split the order yourself."))
        for r in rows:
            if not r.production_id:
                raise UserError(_("Order %s no longer exists. Fetch suggestions again.", r.production_name))
            if r.production_id.state not in MOVABLE:
                raise UserError(_("Order %s has started and is not moved automatically.", r.production_name))
        for r in rows:
            r._move()
        rows.write({"status": "accepted", "handled_at": fields.Datetime.now(), "message": _("Moved")})
        return True

    def _move(self):
        """Moves the order to its new start. A planned order is unplanned by Odoo when its start changes, so it is planned
        again from the new start; Odoo then places the work orders in the work centers' calendars."""
        mo = self.production_id
        was_planned = mo.is_planned
        delta = self.new_start - mo.date_start
        vals = {"date_start": self.new_start}
        if mo.date_finished and not was_planned:
            vals["date_finished"] = mo.date_finished + delta
        mo.write(vals)
        if was_planned:
            mo.button_plan()
        mo.message_post(body=_("Moved by EOPS to start %(start)s: %(reason)s", start=fields.Datetime.context_timestamp(self, self.new_start).strftime("%Y-%m-%d %H:%M"), reason=self.reason or ""))

    def action_reject(self):
        rows = self._group()
        rows.filtered(lambda r: r.status == "open").write({"status": "rejected", "handled_at": fields.Datetime.now()})
        return True

    # -- Reading Odoo --------------------------------------------------------------------------------------------

    def _collect(self, settings):
        """The plain data payload.build_payload reads: the active manufacturing orders, their products' BOMs and
        operations, the components, the work centers, open sales and purchases, and the last 30 days' time logs."""
        env, company = self.env, settings.company_id
        Production = env["mrp.production"].with_company(company)
        productions = Production.search([("company_id", "=", company.id), ("state", "in", ("draft", "confirmed", "progress"))])
        made = productions.product_id
        if "sale.order.line" in env:
            made |= env["sale.order.line"].search([("company_id", "=", company.id), ("state", "=", "sale"), ("product_id.bom_ids", "!=", False)]).product_id
        boms = env["mrp.bom"]._bom_find(made, company_id=company.id, bom_type="normal")
        components = env["product.product"]
        for bom in boms.values():
            components |= bom.bom_line_ids.product_id
        products = made | components

        wc = env["mrp.workcenter"].search([("company_id", "in", (company.id, False))])
        orderpoints = {}
        for op in env["stock.warehouse.orderpoint"].search([("company_id", "=", company.id), ("product_id", "in", products.ids)]):
            orderpoints[op.product_id.id] = orderpoints.get(op.product_id.id, 0) + op.product_min_qty

        def lead(p):
            if p in made:  # manufacturing lead time: the field has moved between Odoo versions
                return getattr(p, "produce_delay", 0) or None
            return p.seller_ids[:1].delay or None

        data = {
            "company": company.name, "currency": company.currency_id.name, "lang": env.lang or company.partner_id.lang or "en_US",
            "products": [{"id": p.id, "code": p.default_code or "", "name": p.display_name, "qty_available": p.qty_available,
                          "standard_price": p.standard_price, "made": p in boms and bool(boms[p]), "safety_stock": orderpoints.get(p.id),
                          "lead_days": lead(p), "min_qty": 0} for p in products],
            "boms": [], "workcenters": [], "productions": [], "sale_lines": [], "purchase_lines": [], "productivity": [],
        }
        # Odoo's rate only if it has one: without rates it converts 1:1, so the server uses the ECB's rate instead.
        eur = env.ref("base.EUR", raise_if_not_found=False)
        rates = env["res.currency.rate"].sudo().search_count([("currency_id", "in", (eur | company.currency_id).ids), ("company_id", "in", (company.id, False))]) if eur else 0
        if eur and company.currency_id != eur and rates:
            data["eur_rate"] = env["res.currency"]._get_conversion_rate(eur, company.currency_id, company, fields.Date.today())

        for product, bom in boms.items():
            if not bom:
                continue
            per = bom.product_uom_id._compute_quantity(bom.product_qty, product.uom_id) or 1
            ops = []
            for op in bom.operation_ids:
                w = op.workcenter_id
                capacity = w._get_capacity(product) or 1
                ops.append({"sequence": op.sequence, "workcenter_id": w.id,
                            "minutes_per_unit": op.time_cycle * 100.0 / (w.time_efficiency or 100) / capacity,
                            "setup_minutes": w._get_expected_duration(product),
                            "kwh_per_unit": op.eops_kwh_per_unit, "setup_kwh": op.eops_setup_kwh})
            lines = [{"product_id": l.product_id.id, "qty_per_unit": l.product_uom_id._compute_quantity(l.product_qty, l.product_id.uom_id) / per}
                     for l in bom.bom_line_ids]
            data["boms"].append({"product_id": product.id, "operations": ops, "lines": lines})

        data["workcenters"] = [{"id": w.id, "code": w.code or "", "name": w.name, "running_kw": w.eops_running_kw, "base_kw": w.eops_base_kw,
                                "operators": w.eops_operators, "min_run_hours": w.eops_min_run_hours, "min_rest_hours": w.eops_min_rest_hours} for w in wc]
        for mo in productions:
            data["productions"].append({
                "name": mo.name, "product_id": mo.product_id.id, "qty": mo.product_qty, "state": mo.state,
                "date_start": mo.date_start, "date_finished": mo.date_finished, "date_deadline": mo.date_deadline,
                "workorders": [{"workcenter_id": w.workcenter_id.id, "sequence": w.operation_id.sequence or 10, "date_start": w.date_start,
                                "date_finished": w.date_finished, "setup_minutes": 0, "minutes": w.duration_expected} for w in mo.workorder_ids],
            })
        if "sale.order.line" in env:
            for l in env["sale.order.line"].search([("company_id", "=", company.id), ("state", "=", "sale"), ("product_id", "in", products.ids)]):
                qty = l.product_uom._compute_quantity(l.product_uom_qty - l.qty_delivered, l.product_id.uom_id)
                if qty > 0:
                    data["sale_lines"].append({"order": l.order_id.name, "customer": l.order_id.partner_id.name, "product_id": l.product_id.id, "qty": qty,
                                               "date": l.order_id.commitment_date or l.order_id.expected_date})
        if "purchase.order.line" in env:
            for l in env["purchase.order.line"].search([("company_id", "=", company.id), ("state", "=", "purchase"), ("product_id", "in", products.ids)]):
                qty = l.product_uom._compute_quantity(l.product_qty - l.qty_received, l.product_id.uom_id)
                if qty > 0:
                    data["purchase_lines"].append({"order": l.order_id.name, "vendor": l.partner_id.name, "product_id": l.product_id.id, "qty": qty, "date": l.date_planned})
        since = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(days=30)
        for t in env["mrp.workcenter.productivity"].search([("company_id", "=", company.id), ("date_start", ">=", since), ("date_end", "!=", False),
                                                            ("loss_type", "in", ("productive", "performance"))]):
            data["productivity"].append({"workcenter_id": t.workcenter_id.id, "product_id": t.workorder_id.product_id.id or False,
                                         "date_start": t.date_start, "date_end": t.date_end, "qty": 0})
        return data
