# core/views.py

import json
import uuid

from core.utils import check_alerts, current_risk_for_location
from core.utils.alerts import fmt

from django.conf import settings
from django.contrib import messages
from django.contrib.auth import authenticate, login, logout
from django.contrib.auth.decorators import login_required
from django.contrib.auth.models import User
from django.contrib.auth.forms import UserCreationForm
from django.http import HttpResponse, JsonResponse
from django.shortcuts import render, redirect
from django.template.loader import render_to_string
from django.utils import timezone

from django_celery_beat.models import PeriodicTask, IntervalSchedule

from rest_framework import viewsets, status
from rest_framework.decorators import api_view
from rest_framework.response import Response

from .models import (
    Location, WeatherObservation, HazardThreshold, FisherProfile,Nominee,
    AlertEvent, AlertDelivery, ModelRun, DashboardSettings, Delivery
)
from .serializers import (
    LocationSerializer, WeatherObservationSerializer, HazardThresholdSerializer,
    FisherProfileSerializer, AlertEventSerializer, ModelRunSerializer
)
from .tasks import orchestrate_alert_for_location

from twilio.rest import Client


class LocationViewSet(viewsets.ModelViewSet):
    queryset = Location.objects.all()
    serializer_class = LocationSerializer


class ObservationViewSet(viewsets.ModelViewSet):
    queryset = WeatherObservation.objects.all()
    serializer_class = WeatherObservationSerializer

    def create(self, request, *args, **kwargs):
        resp = super().create(request, *args, **kwargs)
        loc_id = resp.data.get("location")
        orchestrate_alert_for_location.delay(loc_id)
        return resp


class HazardThresholdViewSet(viewsets.ModelViewSet):
    queryset = HazardThreshold.objects.all()
    serializer_class = HazardThresholdSerializer


class FisherProfileViewSet(viewsets.ModelViewSet):
    queryset = FisherProfile.objects.all()
    serializer_class = FisherProfileSerializer


@api_view(["GET"])
def risk_now(request, location_id: int):
    data = current_risk_for_location(location_id)
    if "text/html" in request.headers.get("Accept", ""):
        html = render_to_string("pwa/partials/risk_panel.html", {"risk": data})
        return Response(html, content_type="text/html")
    return Response(data)


@api_view(["GET"])
def alerts_list(request):
    qs = AlertEvent.objects.order_by("-starts_at")[:100]
    ser = AlertEventSerializer(qs, many=True)
    return Response(ser.data)


@api_view(["POST"])
def alerts_trigger(request):
    location_id = request.data.get("location_id")
    severity = request.data.get("severity")
    if not (location_id and severity):
        return Response({"detail": "location_id and severity required"}, status=status.HTTP_400_BAD_REQUEST)

    loc = Location.objects.get(id=location_id)
    uid = str(uuid.uuid4())
    now = timezone.now()
    ae = AlertEvent.objects.create(
        uid=uid, location=loc, starts_at=now, severity=severity, risk_score=1.0,
        rule_hits=[{"manual": True}], ml_explainer={"manual": True}, created_by="admin"
    )

    # ✅ Only trigger deliveries if severity is warning or danger
    if severity in ["warning", "danger"]:
        fisher = FisherProfile.objects.filter(home_harbor=loc).first()
        if fisher:
            create_alert_deliveries(ae, fisher)

    orchestrate_alert_for_location.delay(location_id, force_alert_uid=uid)
    return Response({"uid": uid, "status": "queued"})


@api_view(["POST"])
def profiles_create(request):
    ser = FisherProfileSerializer(data=request.data)
    ser.is_valid(raise_exception=True)
    fisher = ser.save()
    return Response({"id": fisher.id, "status": "created"})


@api_view(["GET"])
def models_status(request):
    qs = ModelRun.objects.order_by("-run_at")[:20]
    ser = ModelRunSerializer(qs, many=True)
    return Response(ser.data)


@login_required
def dashboard(request):
    settings, _ = DashboardSettings.objects.get_or_create(id=1)
    locations = Location.objects.all()
    latest_obs = WeatherObservation.objects.order_by("-observed_at").first()

    alerts = check_alerts(latest_obs)
    risk = current_risk_for_location(settings.location.id) if settings.location else None

    levels = {"advisory": 0, "warning": 0, "danger": 0}
    metric_levels = {
        "temperature": {"advisory": 0, "warning": 0, "danger": 0},
        "wind_speed": {"advisory": 0, "warning": 0, "danger": 0},
        "wave_height": {"advisory": 0, "warning": 0, "danger": 0},
        "visibility": {"advisory": 0, "warning": 0, "danger": 0},
        "lightning_distance_km": {"advisory": 0, "warning": 0, "danger": 0},
        "rainfall": {"advisory": 0, "warning": 0, "danger": 0},
    }

    for a in alerts:
        levels[a["level"]] += 1
        if a["metric"] in metric_levels:
            metric_levels[a["metric"]][a["level"]] += 1

    fisher = FisherProfile.objects.filter(user=request.user).first()
    nominees = fisher.nominees.all() if fisher else []

    return render(request, "pwa/weather_dashboard.html", {
        "settings": settings,
        "locations": locations,
        "location": settings.location.name if settings.location else "None",
        "alerts": alerts,
        "risk": risk,
        "alert_counts": levels,
        "metric_counts": metric_levels,
        "threshold": settings.threshold,
        "interval": settings.interval,
        "fisher": fisher,
        "nominees": nominees,   # ✅ pass nominees to template
    })


@login_required
def user_profile(request):
    fisher = FisherProfile.objects.filter(user=request.user).first()

    if request.method == "POST":
        name = request.POST.get("fisherman_name")
        phone = request.POST.get("fisherman_phone")
        channels = request.POST.getlist("preferred_channels")  # ✅ multiple checkboxes

        if fisher:
            fisher.name = name
            fisher.phone = phone
            fisher.preferred_channels = channels
            fisher.save()
        else:
            FisherProfile.objects.create(
                user=request.user,
                name=name,
                phone=phone,
                preferred_channels=channels
            )

        messages.success(request, "Profile updated successfully!")
        return redirect("dashboard")

    return render(request, "pwa/user_profile.html", {"fisher": fisher})


@login_required
def add_nominee(request):
    if request.method == "POST":
        fisher = FisherProfile.objects.filter(user=request.user).first()
        if fisher:
            Nominee.objects.create(
                fisher=fisher,
                name=request.POST.get("nominee_name"),
                relation=request.POST.get("nominee_relation"),
                phone=request.POST.get("nominee_phone"),
                preferred_channel=request.POST.get("preferred_channel"),
            )
            messages.success(request, "Nominee added successfully!")
    return redirect("dashboard")


@login_required
def edit_nominee(request, nominee_id):
    nominee = Nominee.objects.get(id=nominee_id, fisher__user=request.user)
    if request.method == "POST":
        nominee.name = request.POST.get("nominee_name")
        nominee.relation = request.POST.get("nominee_relation")
        nominee.phone = request.POST.get("nominee_phone")
        nominee.preferred_channel = request.POST.get("preferred_channel")
        nominee.save()
        messages.success(request, "Nominee updated successfully!")
        return redirect("dashboard")
    return render(request, "pwa/edit_nominee.html", {"nominee": nominee})


@login_required
def delete_nominee(request, nominee_id):
    nominee = Nominee.objects.get(id=nominee_id, fisher__user=request.user)
    nominee.delete()
    messages.success(request, "Nominee deleted successfully!")
    return redirect("dashboard")


def index(request):
    return HttpResponse("Weather Platform core app is running.")

def user_login(request):
    if request.method == "POST":
        username = request.POST.get("username")
        password = request.POST.get("password")
        user = authenticate(request, username=username, password=password)
        if user:
            login(request, user)
            return redirect("dashboard")
        else:
            messages.error(request, "Invalid credentials")
    return render(request, "pwa/login.html")

def user_register(request):
    if request.method == "POST":
        form = UserCreationForm(request.POST)
        if form.is_valid():
            form.save()
            messages.success(request, "Account created! Please login.")
            return redirect("login")
    else:
        form = UserCreationForm()
    return render(request, "pwa/register.html", {"form": form})

def user_logout(request):
    logout(request)
    return redirect("login")


def weather_data(request):
    settings = DashboardSettings.objects.first()
    loc = None
    if settings and settings.location_id:
        try:
            loc = Location.objects.get(id=settings.location_id)
        except Location.DoesNotExist:
            loc = None

    if not loc:
        return JsonResponse({
            "labels": [],
            "datasets": [],
            "wind": 0, "wind_status": "No data",
            "wave": 0, "wave_status": "No data",
            "rainfall": 0, "rain_status": "No data",
            "temperature": 0, "temp_status": "No data",
            "visibility": 0, "visibility_status": "No data",
            "lightning": 0, "lightning_status": "No data",
        })

    records = WeatherObservation.objects.filter(location=loc).order_by("observed_at")

    labels = [r.observed_at.strftime("%H:%M") for r in records]

    api_data = [(r.temperature_c or 0) if r.source == "api" else None for r in records]
    stub_data = [(r.temperature_c or 0) if r.source == "stub" else None for r in records]

    for r in records:
        if r.source == "api":
            api_data.append(r.temperature_c or 0)
        else:
            api_data.append(0)  # fill with 0 if not API
        if r.source == "stub":
            stub_data.append(r.temperature_c or 0)
        else:
            stub_data.append(0)  # fill with 0 if not Stub

    data = {
        "labels": labels,
        "datasets": [
            {"label": "Temperature (°C)", "data": [r.temperature_c or 0 for r in records]},
            {"label": "Wind Speed (m/s)", "data": [r.wind_speed or 0 for r in records]},
            {"label": "Wave Height (m)", "data": [r.wave_height or 0 for r in records]},
            {"label": "Rainfall (mm)", "data": [r.precipitation_rate or 0 for r in records]},
            {"label": "Visibility (km)", "data": [r.visibility or 0 for r in records]},
            {"label": "Lightning Distance (km)", "data": [r.lightning_distance_km or 0 for r in records]},
        ],
    }

    latest = records.last()
    if latest:
        data.update({
            "wind": round(latest.wind_speed or 0, 2),
            "wind_status": "Safe for small boats" if (latest.wind_speed or 0) < 10 else "High wind risk",

            "wave": latest.wave_height or 0,
            "wave_status": "Moderate conditions" if (latest.wave_height or 0) < 2 else "Dangerous waves",

            "rainfall": latest.precipitation_rate or 0,
            "rain_status": "Heavy showers expected" if (latest.precipitation_rate or 0) > 10 else "Light rain",

            "temperature": latest.temperature_c or 0,
            "temp_status": "High heat risk" if (latest.temperature_c or 0) > 30 else "Comfortable",

            "visibility": latest.visibility or 0,
            "visibility_status": "Clear" if (latest.visibility or 0) > 5 else "Low visibility",

            "lightning": latest.lightning_distance_km if latest.lightning_distance_km is not None else "--",
            "lightning_status": (
                "Safe distance" if latest.lightning_distance_km and latest.lightning_distance_km > 10
                else "Lightning nearby" if latest.lightning_distance_km is not None
                else "No data"
            ),

            "last_updated": latest.observed_at.strftime("%Y-%m-%d %H:%M") if latest else "--"
        })
    else:
        data.update({
            "wind": 0, "wind_status": "No data",
            "wave": 0, "wave_status": "No data",
            "rainfall": 0, "rain_status": "No data",
            "temperature": 0, "temp_status": "No data",
            "visibility": 0, "visibility_status": "No data",
            "lightning": "--", "lightning_status": "No data",
            "last_updated": "--",
        })

    return JsonResponse(data)


def alerts_summary(request):
    warning = AlertEvent.objects.filter(severity="warning").count()
    danger = AlertEvent.objects.filter(severity="danger").count()
    safe = AlertEvent.objects.filter(severity="safe").count()
    return JsonResponse({
        "labels": ["Warning", "Danger", "Safe"],
        "counts": [warning, danger, safe]
    })

def create_alert_deliveries(alert_event, fisher):
    # Fisherman delivery
    AlertDelivery.objects.create(
        alert_event=alert_event,
        recipient_type="fisher",
        channel=fisher.preferred_channels[0] if fisher.preferred_channels else "sms",
        address=fisher.phone,
        status="pending"
    )

    # Nominee deliveries
    for nominee in fisher.nominees.all():
        AlertDelivery.objects.create(
            alert_event=alert_event,
            recipient_type="nominee",
            channel=nominee.preferred_channel,   # ✅ use nominee’s choice
            address=nominee.phone,
            status="pending"
        )


def orchestrate_alert_for_location(location, force_alert_uid=None):
    settings = DashboardSettings.objects.first()
    threshold = settings.threshold if settings else 30.0

    latest = WeatherObservation.objects.filter(location__id=location).order_by("-observed_at").first()
    if latest and latest.temperature_c and latest.temperature_c >= threshold:
        alert_event = AlertEvent.objects.create(
            uid=force_alert_uid or str(uuid.uuid4()),
            location=latest.location,
            severity="danger",   # could also be "warning" depending on your rules
            risk_score=95,
            starts_at=timezone.now(),
            created_by="system"
        )

        # ✅ Only trigger deliveries if severity is warning or danger
        if alert_event.severity in ["warning", "danger"]:
            fisher = FisherProfile.objects.filter(home_harbor=latest.location).first()
            if fisher:
                create_alert_deliveries(alert_event, fisher)


def update_settings(request):
    settings, _ = DashboardSettings.objects.get_or_create(id=1)
    if request.method == "POST":
        settings.threshold = float(request.POST.get("threshold", settings.threshold))
        settings.interval = int(request.POST.get("interval", settings.interval))
        settings.min_severity = request.POST.get("min_severity", settings.min_severity)

        loc_id = request.POST.get("location_id")
        if loc_id:
            try:
                settings.location = Location.objects.get(id=loc_id)
            except Location.DoesNotExist:
                settings.location = None

        settings.save()

        # Update Celery Beat schedule dynamically
        schedule, _ = IntervalSchedule.objects.get_or_create(
            every=settings.interval,
            period=IntervalSchedule.MINUTES
        )

        # Use settings.location.id if available
        args = []
        if settings.location:
            args = [settings.location.id]

        # Weather fetch task
        PeriodicTask.objects.update_or_create(
            name="fetch-weather-task",
            defaults={
                "interval": schedule,
                "task": "core.tasks.fetch_weather",
                "args": json.dumps(args),
                "description": f"Fetch weather every {settings.interval} minutes"
            }
        )

        # ✅ Alert delivery processor task
        PeriodicTask.objects.update_or_create(
            name="process-alert-deliveries-task",
            defaults={
                "interval": schedule,
                "task": "core.tasks.process_alert_deliveries",
                "description": f"Process alert deliveries every {settings.interval} minutes"
            }
        )

        messages.success(
            request,
            f"Settings updated: Location {settings.location.name if settings.location else 'None'}, "
            f"Threshold {settings.threshold}°C, Interval {settings.interval} min"
            f"Min Severity {settings.min_severity.capitalize()}"
        )
        return redirect("dashboard")


@login_required
def send_current_status(request, fisher_id):
    fisher = FisherProfile.objects.get(id=fisher_id)
    client = Client(settings.TWILIO_ACCOUNT_SID, settings.TWILIO_AUTH_TOKEN)

    # Get dashboard location + latest observation
    settings_obj, _ = DashboardSettings.objects.get_or_create(id=1)
    latest_obs = WeatherObservation.objects.order_by("-observed_at").first()

    # Build risk summary using your check_alerts utility
    alerts = check_alerts(latest_obs)

    # Emoji mapping for metrics
    emoji_map = {
        "temperature": "🌡️",
        "wind_speed": "🌬️",
        "wave_height": "🌊",
        "visibility": "👁️",
        "lightning_distance_km": "⚡",
        "rainfall": "🌧️",
    }

    # Sort alerts by severity importance and pick top 3
    severity_order = {"danger": 3, "warning": 2, "advisory": 1}
    top_alerts = sorted(alerts, key=lambda a: severity_order[a["level"]], reverse=True)[:3]

    risk_summary = "\n".join([
        f"{emoji_map.get(a['metric'], '')} {a['name']} → {a['level'].capitalize()}"
        for a in top_alerts
    ])

    # Overall risk level
    risk_level = current_risk_for_location(settings_obj.location.id) if settings_obj.location else {"state": "N/A"}
    severity_state = risk_level["state"].lower() if isinstance(risk_level, dict) else str(risk_level).lower()

    # Severity display + bilingual action tips
    severity_map = {
        "danger": ("🔴 Danger", "Stay in harbor, do not sail.", "ഹാർബറിൽ തന്നെ തുടരുക, കടലിൽ പോകരുത്."),
        "warning": ("🟠 Warning", "Be cautious, check conditions before sailing.", "ജാഗ്രത പാലിക്കുക, പുറപ്പെടുന്നതിന് മുമ്പ് കാലാവസ്ഥ പരിശോധിക്കുക."),
        "advisory": ("🟢 Advisory", "Safe to proceed, but stay alert.", "പുറപ്പെടാം, പക്ഷേ ജാഗ്രത പാലിക്കുക."),
    }
    severity_display, action_tip_en, action_tip_ml = severity_map.get(severity_state, ("Unknown", "", ""))

    # Timestamp
    timestamp = timezone.localtime(timezone.now()).strftime("%d %b %Y, %H:%M %p")

    # Final message
    message_text = f"""
🌦 *Weather Update*

Latest conditions for your safety
_നിങ്ങളുടെ സുരക്ഷയ്ക്കായി പുതിയ കാലാവസ്ഥ_

Location: {settings_obj.location.name if settings_obj.location else 'Unknown'}
Overall Severity: {severity_display}

⚠️ *Key Risks*:
Most important factors to watch
_ശ്രദ്ധിക്കേണ്ട പ്രധാന അപകടങ്ങൾ_
{risk_summary or 'No major risks right now'}

👉 *Action Tip*:
{action_tip_en}
_{action_tip_ml}_

🕒 Updated at {timestamp}
    """

    # Pick fisher's primary channel (first in list, fallback to sms)
    fisher_channel = fisher.preferred_channels[0] if fisher.preferred_channels else "sms"

    # Send to fisherman
    msg = client.messages.create(
        body=message_text,
        from_=f"whatsapp:{settings.TWILIO_WHATSAPP_NUMBER}" if fisher_channel == "whatsapp" else settings.TWILIO_SMS_NUMBER,
        to=f"whatsapp:{fisher.phone}" if fisher_channel == "whatsapp" else fisher.phone
    )
    Delivery.objects.create(
        fisher=fisher,
        recipient_type="fisher",
        channel=fisher_channel,
        address=fisher.phone,
        delivery_status="sent",
        sent_at=timezone.now()
    )

    # Send to nominees (they have a single preferred_channel field)
    for nominee in fisher.nominees.all():
        msg = client.messages.create(
            body=message_text,
            from_=f"whatsapp:{settings.TWILIO_WHATSAPP_NUMBER}" if nominee.preferred_channel == "whatsapp" else settings.TWILIO_SMS_NUMBER,
            to=f"whatsapp:{nominee.phone}" if nominee.preferred_channel == "whatsapp" else nominee.phone
        )
        Delivery.objects.create(
            fisher=fisher,
            recipient_type="nominee",
            channel=nominee.preferred_channel,
            address=nominee.phone,
            delivery_status="sent",
            sent_at=timezone.now()
        )

    return JsonResponse({"status": "sent"})

