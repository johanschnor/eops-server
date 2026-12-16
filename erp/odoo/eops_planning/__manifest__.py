{
    "name": "EOPS Energy Scheduling",
    "summary": "Move manufacturing orders to the hours with cheaper and greener electricity",
    "description": """
EOPS reads the planner's manufacturing orders, routings, bills of materials and work centers, sends them to the
company's own EOPS server and shows concrete suggestions: move this order to these hours, and save this much money
and CO2. Accept moves the order and replans its work orders. Day-ahead electricity prices and CO2 hour by hour for
Denmark, every EU price zone, Norway and Switzerland.

External service: the module only works with an EOPS server that the company runs itself (free, pip install
eops-server or a Docker image, see https://github.com/johanschnor/eops-server). No licence or activation key. Nothing is
sent until a manager ticks "Send data to my EOPS server" under EOPS Setup. Then the open manufacturing orders, their
operations, bills of materials, work centers, stock, open sales and purchase lines and the EOPS settings are sent to
that server, and nowhere else.
""",
    "version": "18.0.1.0.1",
    "category": "Manufacturing/Manufacturing",
    "author": "Johan Schnor",
    "support": "contact.offlist@gmail.com",
    "website": "https://github.com/johanschnor/eops-server",
    "license": "Other proprietary",
    "depends": ["mrp"],
    "external_dependencies": {"python": ["requests"]},
    "data": [
        "security/ir.model.access.csv",
        "views/mrp_views.xml",
        "views/eops_settings_views.xml",
        "views/eops_suggestion_views.xml",
        "views/menus.xml",
        "data/ir_cron.xml",
    ],
    "images": ["static/description/cover.png"],
    "installable": True,
    "application": False,
}
