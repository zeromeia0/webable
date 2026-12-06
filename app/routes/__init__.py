"""HTTP route modules. ``ALL_ROUTERS`` is included by ``app.main`` in this order."""

from app.routes import system
from app.routes import auth
from app.routes import dashboard
from app.routes import workspaces
from app.routes import reports
from app.routes import calculators
from app.routes import ai
from app.routes import entries
from app.routes import analysis
from app.routes import personal
from app.routes import net_worth
from app.routes import taxes
from app.routes import documents
from app.routes import import_export

ALL_ROUTERS = [
    system.router,
    auth.router,
    dashboard.router,
    workspaces.router,
    reports.router,
    calculators.router,
    ai.router,
    entries.router,
    analysis.router,
    personal.router,
    net_worth.router,
    taxes.router,
    documents.router,
    import_export.router,
]
