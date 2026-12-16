from odoo import api, fields, models

from ..payload import AREAS

AREA_NAMES = {"DK1": "Denmark West (DK1)", "DK2": "Denmark East (DK2)", "DE": "Germany and Luxembourg", "NL": "Netherlands", "BE": "Belgium",
              "FR": "France", "AT": "Austria", "CH": "Switzerland", "PL": "Poland", "IT": "Northern Italy", "SE1": "Sweden: Luleå (SE1)",
              "SE2": "Sweden: Sundsvall (SE2)", "SE3": "Sweden: Stockholm (SE3)", "SE4": "Sweden: Malmö (SE4)", "NO1": "Norway: Oslo (NO1)",
              "NO2": "Norway: Kristiansand (NO2)", "NO3": "Norway: Trondheim (NO3)", "NO4": "Norway: Tromsø (NO4)", "NO5": "Norway: Bergen (NO5)",
              "FI": "Finland", "EE": "Estonia", "LV": "Latvia", "LT": "Lithuania", "ES": "Spain", "PT": "Portugal", "GR": "Greece",
              "CZ": "Czechia", "SK": "Slovakia", "HU": "Hungary", "SI": "Slovenia", "HR": "Croatia", "RO": "Romania", "BG": "Bulgaria",
              "IT-CNOR": "Italy: Centre-North", "IT-CSUD": "Italy: Centre-South", "IT-SUD": "Italy: South", "IT-CALA": "Italy: Calabria",
              "IT-SICI": "Italy: Sicily", "IT-SARD": "Italy: Sardinia", "IE": "Ireland and Northern Ireland"}


class EopsSettings(models.Model):
    """The planner's settings, one record per company: what no ERP holds (shifts, wages, the power contract) and the
    EOPS server to ask. Sent with every request in fabrik.json's shape, as the Business Central extension does."""
    _name = "eops.settings"
    _description = "EOPS Setup"
    _rec_name = "company_id"

    company_id = fields.Many2one("res.company", required=True, default=lambda self: self.env.company, ondelete="cascade")
    server_url = fields.Char("EOPS Server", help="The company's own EOPS server, e.g. https://eops.yourcompany.com")
    api_key = fields.Char("API Key", groups="mrp.group_mrp_manager", help="The key the server was set up with (EOPS_API_NOEGLE).")
    price_area = fields.Selection([(a, AREA_NAMES[a]) for a in AREAS], "Price Area", default="DK1", required=True,
                                  help="Decides the electricity prices, the CO2 and the time zone. Every EU price zone, Norway and Switzerland are here; "
                                       "only Ireland needs an ENTSO-E key on the server.")
    address = fields.Char("Factory Address (for the Grid Tariff)", help="Denmark only: the grid company and its tariff are found from the address.")
    tariff_level = fields.Char("Tariff Level", default="B lav")
    own_tariff = fields.Boolean("Own Grid Tariff", help="Outside Denmark: the grid tariff from your contract. Without it, no grid tariff is counted.")
    tariff_base = fields.Float("Grid Tariff Base per kWh", digits=(16, 4))
    tariff_period_ids = fields.One2many("eops.tariff.period", "settings_id", "Tariff Periods")
    priority = fields.Selection([("pris", "Price First"), ("co2", "CO2 First")], "Priority", default="pris", required=True)
    price_agreement = fields.Selection([("spot", "Spot Price"), ("fast", "Fixed Price")], "Power Contract", default="spot", required=True)
    fixed_price = fields.Float("Fixed Price per kWh", digits=(16, 4))
    shift_start = fields.Integer("Shift Start Hour", default=6)
    shift_end = fields.Integer("Shift End Hour", default=22)
    weekend_staffed = fields.Boolean("Weekend Staffed")
    hourly_wage = fields.Float("Hourly Wage")
    overtime_premium = fields.Float("Overtime Premium %", default=60)
    pallet_places = fields.Integer("Pallet Places")
    ship_hour = fields.Integer("Ship Hour", default=14)
    crew_per_hour = fields.Float("Crew per Hour")
    max_suggestions = fields.Integer("Max Suggestions", default=5)
    window_hours = fields.Integer("Window Hours", default=48, help="How far an order may be moved, in hours.")
    last_fetched = fields.Datetime("Last Fetched", readonly=True)
    last_message = fields.Char("Last Message", readonly=True)
    data_consent = fields.Boolean("Send data to my EOPS server", groups="mrp.group_mrp_manager",
        help="Allows the module to send the open manufacturing orders, operations, bills of materials, work centers, stock, "
             "open sales and purchase lines and these settings to the EOPS server above. Nothing is sent before this is ticked.")

    _sql_constraints = [("company_unique", "unique(company_id)", "There is one EOPS setup per company.")]

    @api.model
    def _get(self):
        rec = self.sudo().search([("company_id", "=", self.env.company.id)], limit=1)
        return rec or self.sudo().create({"company_id": self.env.company.id})

    @api.model
    def action_open(self):
        return {"type": "ir.actions.act_window", "res_model": "eops.settings", "res_id": self._get().id, "view_mode": "form", "target": "current"}

    def to_settings(self):
        """fabrik.json's shape, as the server reads it (lib/bcforslag.js)."""
        self.ensure_one()
        s = {"navn": self.company_id.name, "skift": {"hverdage": [self.shift_start, self.shift_end], "weekend": self.weekend_staffed},
             "afsendelse_kl": self.ship_hour, "prioritet": self.priority, "omraade": self.price_area, "tarifniveau": self.tariff_level or "",
             "maks": self.max_suggestions, "vindue_timer": self.window_hours,
             "prisaftale": {"type": "fast", "kr_pr_kwh": self.fixed_price} if self.price_agreement == "fast" else {"type": "spot"}}
        if self.hourly_wage > 0:
            s["loen"] = {"timeloen": self.hourly_wage, "tillaeg": self.overtime_premium / 100}
        if self.pallet_places > 0:
            s["lager"] = {"pallepladser": self.pallet_places}
        if self.crew_per_hour > 0:
            s["mandskab"] = self.crew_per_hour
        if self.address:
            s["adresse"] = self.address
        if self.own_tariff:
            periods = []
            for p in self.tariff_period_ids:
                months = None
                if p.from_month and p.to_month:
                    months = list(range(p.from_month, p.to_month + 1)) if p.from_month <= p.to_month else list(range(p.from_month, 13)) + list(range(1, p.to_month + 1))
                periods.append({"fra_kl": p.from_hour, "til_kl": p.to_hour, "tillaeg": p.surcharge, "hverdage": p.weekdays_only, **({"maaneder": months} if months else {})})
            s["egen_tarif"] = {"grundpris": self.tariff_base, "perioder": periods}
        return s


class EopsTariffPeriod(models.Model):
    """A surcharge in some hours, e.g. 17–21 on weekdays in winter. Hours are local to the factory; a period may run past midnight."""
    _name = "eops.tariff.period"
    _description = "EOPS Grid Tariff Period"
    _order = "from_hour"

    settings_id = fields.Many2one("eops.settings", required=True, ondelete="cascade")
    from_hour = fields.Integer("From Hour", required=True)
    to_hour = fields.Integer("To Hour", required=True)
    surcharge = fields.Float("Surcharge per kWh", digits=(16, 4))
    weekdays_only = fields.Boolean("Weekdays Only")
    from_month = fields.Integer("From Month", help="1–12. Empty = all year.")
    to_month = fields.Integer("To Month")
