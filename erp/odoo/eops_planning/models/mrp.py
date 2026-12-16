from odoo import fields, models


class MrpWorkcenter(models.Model):
    """The energy facts Odoo has no field for, per work center. Running kW is enough to start; the meter corrects it."""
    _inherit = "mrp.workcenter"

    eops_running_kw = fields.Float("Running kW", help="How many kW the work center uses while it runs. An estimate is enough to start.")
    eops_base_kw = fields.Float("Base Load (kW)", help="The part of the running kW that does not depend on the product: cooling, robot, compressed air.")
    eops_operators = fields.Float("Operators per Running Hour", help="How many operators the work center needs per running hour.")
    eops_min_run_hours = fields.Integer("Minimum Run Time (Hours)", help="For furnaces, extruders and reactors: once started, it runs at least this many hours in a row. 0 = no limit.")
    eops_min_rest_hours = fields.Integer("Minimum Rest (Hours)", help="Once stopped, it stays off at least this many hours before it starts again. 0 = no limit.")


class MrpRoutingWorkcenter(models.Model):
    """kWh per unit of this product on this work center: an operation is exactly "this product on this machine"."""
    _inherit = "mrp.routing.workcenter"

    eops_kwh_per_unit = fields.Float("kWh per Unit", digits=(16, 5),
                                     help="How many kWh this operation uses per unit on this work center. Leave empty and EOPS estimates it "
                                          "from the work center's running kW and the duration.")
    eops_setup_kwh = fields.Float("Setup kWh", help="How many kWh a setup of this operation uses, for example heating a mould.")
