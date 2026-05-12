# weather_platform/urls.py

from django.contrib import admin
from django.urls import path, include
from django.shortcuts import redirect
from core.views import (
    LocationViewSet, ObservationViewSet, HazardThresholdViewSet,
    FisherProfileViewSet, risk_now, alerts_list, alerts_trigger,
    profiles_create, models_status,
    weather_data, alerts_summary, update_settings, dashboard,
)
from rest_framework.routers import DefaultRouter

router = DefaultRouter()
router.register(r"locations", LocationViewSet, basename="location")
router.register(r"observations", ObservationViewSet, basename="observations")
router.register(r"thresholds", HazardThresholdViewSet, basename="thresholds")
router.register(r"profiles", FisherProfileViewSet, basename="profiles")

urlpatterns = [
    path("admin/", admin.site.urls),
    path("alerts-summary/", alerts_summary, name="alerts_summary"),
    path("api/", include(router.urls)),
    path("api/risk/<int:location_id>/now/", risk_now),
    path("api/alerts/", alerts_list),
    path("api/alerts/trigger/", alerts_trigger),
    path("api/profiles/create/", profiles_create),
    path("api/models/status/", models_status),
    path("weather-data/", weather_data, name="weather_data"),
    path("dashboard/", dashboard, name="dashboard"),          # ✅ single dashboard route
    path("update-settings/", update_settings, name="update_settings"),
    path("", lambda request: redirect("login")),   # root → login
    path("", include("core.urls")),  # PWA views   # # your app routes
]
