"""Domain FastAPI routers for Harmony Auralis Cover Studio."""

from .academy import build_academy_router
from .billing_admin import build_billing_admin_router
from .coach_shares import build_coach_shares_router
from .context import AppContext, attachment
from .midi_adaptive import build_midi_adaptive_router
from .projects import build_projects_router
from .songscriptions import build_songscriptions_router
from .takes import build_takes_router

__all__ = [
    "AppContext",
    "attachment",
    "build_academy_router",
    "build_billing_admin_router",
    "build_coach_shares_router",
    "build_midi_adaptive_router",
    "build_projects_router",
    "build_songscriptions_router",
    "build_takes_router",
]

