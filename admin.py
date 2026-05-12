# core/admin.py

from django.contrib import admin
from .models import (
    Location, WeatherObservation, HazardThreshold, FisherProfile, Nominee,
    AlertEvent, AlertDelivery, ModelRun
)
admin.site.register(Location)
admin.site.register(WeatherObservation)
admin.site.register(HazardThreshold)
admin.site.register(FisherProfile)
admin.site.register(Nominee)
admin.site.register(AlertEvent)
admin.site.register(AlertDelivery)
admin.site.register(ModelRun)
