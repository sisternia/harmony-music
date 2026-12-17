"""Domain FastAPI routers for Harmony Auralis Cover Studio."""

from .billing_admin import build_billing_admin_router
from .coach_shares import build_coach_shares_router
from .compositions import build_compositions_router
from .context import AppContext, attachment
from .explore import build_explore_router
from .midi_adaptive import build_midi_adaptive_router
from .projects import build_projects_router
from .songscriptions import build_songscriptions_router
from .takes import build_takes_router

__all__ = [
    "AppContext",
    "attachment",
    "build_billing_admin_router",
    "build_coach_shares_router",
    "build_compositions_router",
    "build_explore_router",
    "build_midi_adaptive_router",
    "build_projects_router",
    "build_songscriptions_router",
    "build_takes_router",
]

