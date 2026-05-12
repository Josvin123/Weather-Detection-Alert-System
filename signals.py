# core/signals.py

from core.models import AlertEvent
from core.utils.alerts import create_deliveries_for_event
from django.db.models.signals import post_save
from django.dispatch import receiver
from .models import WeatherObservation

@receiver(post_save, sender=WeatherObservation)
def observation_created(sender, instance, created, **kwargs):
    if created:
        print(f"New weather observation recorded at {instance.location.name} on {instance.observed_at}")

@receiver(post_save, sender=AlertEvent)
def spawn_deliveries(sender, instance, created, **kwargs):
    if created:
        create_deliveries_for_event(instance)

