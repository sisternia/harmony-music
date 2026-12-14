from django.conf import settings
from django.contrib import admin
from django.db import connection
from django.http import JsonResponse
from django.urls import include, path
from rest_framework import permissions

from drf_yasg import openapi
from drf_yasg.views import get_schema_view

from apps.roles_permissions.permissions import IsAdminRole
from config.observability import accounts_observability_status


schema_view = get_schema_view(
    openapi.Info(
        title="Harmony Auralis Accounts API",
        default_version="v1",
        description="API Documentation",
    ),
    public=bool(settings.DEBUG),
    permission_classes=[permissions.AllowAny if settings.DEBUG else IsAdminRole],
)


def home(request):
    return JsonResponse(
        {
            "message": "Harmony Auralis Accounts API",
            "version": "v1",
            "docs": {
                "swagger": "/swagger/",
                "redoc": "/redoc/",
            },
        }
    )


def healthz(request):
    db_ok = True
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1")
            cursor.fetchone()
    except Exception:
        db_ok = False
    return JsonResponse(
        {
            "status": "ok" if db_ok else "degraded",
            "service": "accounts",
            "database": "ok" if db_ok else "error",
            "observability": accounts_observability_status(),
        },
        status=200 if db_ok else 503,
    )


urlpatterns = [
    path("", home),
    path("healthz", healthz, name="healthz"),
    path("healthz/", healthz, name="healthz-slash"),

    path("admin/", admin.site.urls),

    path(
        "swagger/",
        schema_view.with_ui("swagger", cache_timeout=0),
        name="schema-swagger-ui",
    ),

    path(
        "redoc/",
        schema_view.with_ui("redoc", cache_timeout=0),
        name="schema-redoc",
    ),

    path(
        "api/accounts/",
        include("apps.accounts.urls"),
    ),

    path(
        "api/roles-permissions/",
        include("apps.roles_permissions.urls"),
    ),
]
