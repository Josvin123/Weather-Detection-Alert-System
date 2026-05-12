# core/models.py

from django.db import models
from django.contrib.auth.models import User
from django.utils import timezone

class Location(models.Model):
    COASTAL = "coastal"
    HARBOR = "harbor"
    OFFSHORE = "offshore"
    TYPE_CHOICES = [
        (COASTAL, "Coastal zone"),
        (HARBOR, "Harbor"),
        (OFFSHORE, "Offshore grid"),
    ]

    name = models.CharField(max_length=120)
    type = models.CharField(max_length=20, choices=TYPE_CHOICES, default=COASTAL)
    latitude = models.FloatField()
    longitude = models.FloatField()
    timezone = models.CharField(max_length=64, default="Asia/Kolkata")

    def __str__(self):
        return f"{self.name} ({self.type})"

class WeatherObservation(models.Model):
    location = models.ForeignKey(Location, on_delete=models.CASCADE)
    observed_at = models.DateTimeField(default=timezone.now)

    # Unified core metrics
    temperature_c = models.FloatField(null=True, blank=True)       # °C
    wind_speed = models.FloatField(null=True, blank=True)          # m/s
    wind_gust = models.FloatField(null=True, blank=True)           # m/s
    wind_direction = models.IntegerField(null=True, blank=True)    # degrees
    wave_height = models.FloatField(null=True, blank=True)         # meters
    wave_period = models.FloatField(null=True, blank=True)         # seconds
    precipitation_rate = models.FloatField(null=True, blank=True)  # mm/hr
    visibility = models.FloatField(null=True, blank=True)          # km
    pressure = models.FloatField(null=True, blank=True)            # hPa
    lightning_distance_km = models.FloatField(null=True, blank=True)

    # Metadata
    source = models.CharField(max_length=64, default="manual")
    quality_flag = models.CharField(max_length=16, default="ok")

    class Meta:
        indexes = [models.Index(fields=["location", "observed_at"])]

    def __str__(self):
        return f"{self.location.name} {self.temperature_c or '--'}°C ({self.source})"

class HazardThreshold(models.Model):
    ADVISORY = "advisory"
    WARNING = "warning"
    DANGER = "danger"
    LEVEL_CHOICES = [
        (ADVISORY, "Advisory"),
        (WARNING, "Warning"),
        (DANGER, "Danger"),
    ]

    name = models.CharField(max_length=120)
    metric = models.CharField(max_length=64)    # e.g., wind_speed, wave_height
    level = models.CharField(max_length=16, choices=LEVEL_CHOICES)
    min_value = models.FloatField(null=True, blank=True)
    max_value = models.FloatField(null=True, blank=True)
    duration_minutes = models.IntegerField(default=0)
    notes = models.TextField(blank=True)
    locale = models.CharField(max_length=16, default="ml")  # language

    def __str__(self):
        return f"{self.name} [{self.metric}:{self.level}]"


class AlertEvent(models.Model):
    uid = models.CharField(max_length=64, unique=True)
    location = models.ForeignKey(Location, on_delete=models.CASCADE)
    starts_at = models.DateTimeField()
    ends_at = models.DateTimeField(null=True, blank=True)
    severity = models.CharField(max_length=16)  # advisory/warning/danger
    risk_score = models.FloatField(default=0.0)
    rule_hits = models.JSONField(default=list)
    ml_explainer = models.JSONField(default=dict)
    status = models.CharField(max_length=16, default="active")  # active/resolved
    created_by = models.CharField(max_length=64, default="system")

    class Meta:
        indexes = [models.Index(fields=["location", "starts_at", "severity"])]


class AlertDelivery(models.Model):
    alert_event = models.ForeignKey("AlertEvent", on_delete=models.CASCADE, related_name="deliveries")
    recipient_type = models.CharField(max_length=16)  # fisher/nominee
    channel = models.CharField(max_length=16)         # sms/whatsapp/voice
    address = models.CharField(max_length=64)         # phone

    sent_at = models.DateTimeField(null=True, blank=True)

    DELIVERY_STATUS_CHOICES = [
        ("pending", "Pending"),
        ("sent", "Sent"),
        ("delivered", "Delivered"),
        ("failed", "Failed"),
    ]
    delivery_status = models.CharField(max_length=16, choices=DELIVERY_STATUS_CHOICES, default="pending")

    sid = models.CharField(max_length=64, blank=True, null=True)  # Twilio SID
    retries = models.IntegerField(default=0)
    error_code = models.CharField(max_length=64, blank=True)
    error_message = models.TextField(blank=True)

    created_at = models.DateTimeField(default=timezone.now, editable=False)
    updated_at = models.DateTimeField(auto_now=True)


class ModelRun(models.Model):
    model_name = models.CharField(max_length=64)
    version = models.CharField(max_length=32)
    run_at = models.DateTimeField(auto_now_add=True)
    training_window = models.CharField(max_length=64)  # e.g., "30d"
    metrics = models.JSONField(default=dict)
    drift_indicators = models.JSONField(default=dict)


class DashboardSettings(models.Model):
    location = models.ForeignKey(Location, null=True, blank=True, on_delete=models.SET_NULL)
    threshold = models.FloatField(default=30.0)
    interval = models.IntegerField(default=5)
    min_severity = models.CharField(
        max_length=16,
        choices=[("advisory", "Advisory"), ("warning", "Warning"), ("danger", "Danger")],
        default="warning"
    )


class FisherProfile(models.Model):
    user = models.OneToOneField(User, on_delete=models.CASCADE, related_name="fisher_profile", null=True, blank=True)
    name = models.CharField(max_length=120)
    phone = models.CharField(max_length=20, blank=True)

    # Optional extra fields
    language = models.CharField(max_length=16, default="ml")
    vessel_id = models.CharField(max_length=64, blank=True)
    home_harbor = models.ForeignKey(Location, on_delete=models.SET_NULL, null=True, blank=True)
    preferred_channels = models.JSONField(default=list)  # ["sms","whatsapp","voice"]
    consent_flags = models.JSONField(default=dict)       # {"alerts": true, "share_location": false}

    # Nominee info (either inline or via separate Nominee model)
    nominee_name = models.CharField(max_length=100, blank=True, null=True)
    nominee_phone = models.CharField(max_length=20, blank=True, null=True)

    def __str__(self):
        return f"{self.name} ({self.phone})"


class Nominee(models.Model):
    fisher = models.ForeignKey("core.FisherProfile", on_delete=models.CASCADE, related_name="nominees")
    name = models.CharField(max_length=120)
    relation = models.CharField(max_length=64)
    phone = models.CharField(max_length=20)
    whatsapp_opt_in = models.BooleanField(default=True)
    language = models.CharField(max_length=16, default="ml")
    preferred_channel = models.CharField(
        max_length=16,
        choices=[("sms", "SMS"), ("whatsapp", "WhatsApp"), ("voice", "Voice")],
        default="sms"
    )
    consent_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"{self.name} ({self.phone})"

class Delivery(models.Model):
    fisher = models.ForeignKey("core.FisherProfile", on_delete=models.CASCADE, related_name="deliveries")
    recipient_type = models.CharField(max_length=32, choices=[("fisher", "Fisher"), ("nominee", "Nominee")])
    channel = models.CharField(max_length=16, choices=[("sms", "SMS"), ("whatsapp", "WhatsApp"), ("voice", "Voice")])
    address = models.CharField(max_length=64)  # phone number or WhatsApp ID
    delivery_status = models.CharField(max_length=32, default="pending")  # sent, failed, delivered
    sent_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"{self.recipient_type} via {self.channel} ({self.address})"

