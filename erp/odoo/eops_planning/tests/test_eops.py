# Runs inside Odoo:  odoo-bin -d <test db> -i eops_planning --test-enable --test-tags eops_planning --stop-after-init
# The EOPS server is faked: requests.post returns one suggestion that moves the order a day later.
from datetime import timedelta
from unittest.mock import patch

from odoo import fields
from odoo.exceptions import UserError
from odoo.tests import TransactionCase, tagged


class FakeResponse:
    def __init__(self, status, body):
        self.status_code, self._body = status, body

    def json(self):
        return self._body


@tagged("post_install", "-at_install", "eops_planning")
class TestEops(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        env = cls.env
        cls.wc = env["mrp.workcenter"].create({"name": "Sprøjtestøbning", "code": "L1", "eops_running_kw": 282, "eops_base_kw": 30, "eops_operators": 0.25})
        cls.granulat = env["product.product"].create({"name": "PP-granulat", "default_code": "R-PP", "is_storable": True})
        cls.kasse = env["product.product"].create({"name": "Fiskekasse", "default_code": "A", "is_storable": True})
        cls.bom = env["mrp.bom"].create({
            "product_tmpl_id": cls.kasse.product_tmpl_id.id, "product_qty": 1, "type": "normal",
            "bom_line_ids": [(0, 0, {"product_id": cls.granulat.id, "product_qty": 3.2})],
            "operation_ids": [(0, 0, {"name": "Støbning", "workcenter_id": cls.wc.id, "time_mode": "manual", "time_cycle_manual": 1, "eops_kwh_per_unit": 4.2})],
        })
        cls.mo = env["mrp.production"].create({"product_id": cls.kasse.id, "product_qty": 600, "bom_id": cls.bom.id,
                                               "date_start": fields.Datetime.now() + timedelta(days=1)})
        cls.mo.action_confirm()
        cls.settings = env["eops.settings"]._get()
        cls.settings.write({"server_url": "https://eops.test", "api_key": "x" * 40, "price_area": "DK1", "data_consent": True})

    def test_collect_and_payload(self):
        data = self.env["eops.suggestion"]._collect(self.settings)
        from ..payload import build_payload
        body = build_payload(data, self.settings.to_settings())
        self.assertIn(self.mo.name, [o["number"] for o in body["productionOrders"]])
        self.assertIn(4.2, [r.get("kwhPerUnit") for r in body["routingLines"] if r["routingNumber"] == "A"])
        self.assertEqual(body["indstillinger"]["linjer"]["L1"]["kw_i_drift"], 282)
        self.assertEqual(body["typer"], ["flyt", "byt"])

    def _answer(self, new_start):
        iso = new_start.strftime("%Y-%m-%dT%H:%M:%SZ")
        return {"status": "ok", "forslag": [{"nr": 1, "type": "flyt", "sparer_kr": 612, "sparer_co2_kg": 16, "gyldig_alene": True, "begrundelse": "Billigere strøm",
                                             "ændringer": [{"produktionsordre": self.mo.name, "varenavn": "Fiskekasse", "linje": "L1", "ny_start": iso,
                                                            "oprindelig_start": iso, "fra": "nu", "til": "senere"}]}]}

    def test_fetch_accept_and_reject(self):
        new_start = self.mo.date_start + timedelta(days=1)
        with patch("odoo.addons.eops_planning.models.eops_suggestion.requests.post", return_value=FakeResponse(200, self._answer(new_start))) as post:
            self.env["eops.suggestion"]._fetch(self.settings)
        self.assertEqual(post.call_args.kwargs["headers"]["Authorization"], "Bearer " + "x" * 40)
        # The server needs no licence.
        self.assertEqual(post.call_args.kwargs["headers"]["X-EOPS-Client"], "odoo")
        s = self.env["eops.suggestion"].search([("status", "=", "open"), ("production_name", "=", self.mo.name)])
        self.assertEqual(len(s), 1)
        self.assertEqual(s.production_id, self.mo)
        s.action_accept()
        self.assertEqual(s.status, "accepted")
        self.assertGreaterEqual(self.mo.date_start, new_start - timedelta(minutes=1))
        with self.assertRaises(UserError):
            s.action_accept()

    def test_rejected_is_not_suggested_again(self):
        new_start = self.mo.date_start + timedelta(days=2)
        with patch("odoo.addons.eops_planning.models.eops_suggestion.requests.post", return_value=FakeResponse(200, self._answer(new_start))):
            self.env["eops.suggestion"]._fetch(self.settings)
            self.env["eops.suggestion"].search([("status", "=", "open")]).action_reject()
            self.env["eops.suggestion"]._fetch(self.settings)
        self.assertFalse(self.env["eops.suggestion"].search([("status", "=", "open"), ("production_name", "=", self.mo.name)]))

    def test_server_error_is_shown(self):
        with patch("odoo.addons.eops_planning.models.eops_suggestion.requests.post", return_value=FakeResponse(401, {"status": "fejl", "besked": "Forkert API-nøgle."})):
            with self.assertRaises(UserError) as e:
                self.env["eops.suggestion"]._fetch(self.settings)
        self.assertIn("API", str(e.exception))

    def test_nothing_is_sent_without_consent(self):
        self.settings.data_consent = False
        with patch("odoo.addons.eops_planning.models.eops_suggestion.requests.post") as post:
            with self.assertRaises(UserError) as e:
                self.env["eops.suggestion"]._fetch(self.settings)
        post.assert_not_called()
        self.assertRegex(str(e.exception), "Send data to my EOPS server|Send data til min EOPS-server")

    def test_get_suggestions_button_with_no_selection(self):
        # The list header button calls action_fetch with the selected ids (none); it must not crash on that.
        from odoo.api import call_kw
        new_start = self.mo.date_start + timedelta(days=1)
        with patch("odoo.addons.eops_planning.models.eops_suggestion.requests.post", return_value=FakeResponse(200, self._answer(new_start))):
            action = call_kw(self.env["eops.suggestion"], "action_fetch", [[]], {})
        self.assertEqual(action["tag"], "display_notification")
