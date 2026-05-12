# core/tasks.py

import os
import requests
import uuid

from celery import shared_task
from django.utils import timezone
from django.db import transaction
from django.conf import settings

from core.models import Location, WeatherObservation, FisherProfile, AlertEvent, AlertDelivery
from .utils.risk import current_risk_for_location
from .utils.comms import send_sms, send_whatsapp, fisher_alert_text_ml, nominee_alert_text

from twilio.rest import Client

# Load API key from .env via settings
API_KEY = os.getenv("WEATHER_API_KEY") or getattr(settings, "WEATHER_API_KEY", None)
BASE_URL = "https://api.weatherapi.com/v1/current.json"  # using WeatherAPI consistently

@shared_task
def add(x, y):
    return x + y


@shared_task
def fetch_weather(location_id):
    """
    Fetch current weather for a given location ID and save into WeatherObservation.
    """
    loc = Location.objects.get(id=location_id)
    url = f"{BASE_URL}?key={API_KEY}&q={loc.name}"
    try:
        response = requests.get(url, timeout=10)
        if response.status_code == 200:
            data = response.json()
            temp = data["current"]["temp_c"]
            wind_speed = data["current"].get("wind_kph", 0) / 3.6
            wind_dir = data["current"].get("wind_degree")
            gust = data["current"].get("gust_kph", 0) / 3.6
            pressure = data["current"].get("pressure_mb")
            precip = data["current"].get("precip_mm", 0)
            visibility = data["current"].get("vis_km", 0)

            WeatherObservation.objects.create(
                location=loc,
                observed_at=timezone.now(),
                temperature_c=temp,
                wind_speed=wind_speed,
                wind_gust=gust,
                wind_direction=wind_dir,
                precipitation_rate=precip,
                pressure=pressure,
                visibility=visibility,
                source="api",
            )
            print(f"Fetched weather for {loc.name}: {temp}°C (API)")
            return temp
        else:
            print(f"Weather API error: {response.status_code} {response.text}")
    except Exception as e:
        print(f"Weather fetch failed: {e}")

    # Fallback stub
    fake_temp = 27.5
    WeatherObservation.objects.create(
        location=loc,
        observed_at=timezone.now(),
        temperature_c=fake_temp,
        source="stub",
    )
    print(f"Returning fallback weather for {loc.name}: {fake_temp}°C (Stub)")
    return fake_temp


@shared_task(bind=True, max_retries=3, default_retry_delay=30)
def orchestrate_alert_for_location(self, location_id, force_alert_uid=None):
    """
    Evaluate risk for a location and trigger alerts if thresholds are exceeded.
    """
    loc = Location.objects.get(id=location_id)
    risk = current_risk_for_location(location_id)

    if risk["state"] in ("warning", "danger") or force_alert_uid:
        uid = force_alert_uid or str(uuid.uuid4())
        with transaction.atomic():
            ae, created = AlertEvent.objects.get_or_create(
                uid=uid,
                defaults={
                    "location": loc,
                    "starts_at": timezone.now(),
                    "severity": risk["state"],
                    "risk_score": risk["score"],
                    "rule_hits": risk["factors"],
                    "ml_explainer": {"note": "baseline-rule"},
                    "created_by": "system",
                }
            )

        # Deliver alerts to fishers
        fishers = FisherProfile.objects.filter(home_harbor=loc)
        for fisher in fishers:
            text_fisher = fisher_alert_text_ml(loc.name, ae.severity, ae.rule_hits)
            channels = fisher.preferred_channels or ["sms", "whatsapp"]

            if "sms" in channels and fisher.phone:
                res = send_sms(fisher.phone, text_fisher)
                AlertDelivery.objects.create(
                    alert_event=ae, recipient_type="fisher", channel="sms",
                    address=fisher.phone,
                    sent_at=timezone.now() if res.get("status") == "sent" else None,
                    delivery_status=res.get("status"),
                    error_code=str(res.get("code") or res.get("error") or "")
                )

            if "whatsapp" in channels and fisher.phone:
                res = send_whatsapp(fisher.phone, text_fisher)
                AlertDelivery.objects.create(
                    alert_event=ae, recipient_type="fisher", channel="whatsapp",
                    address=fisher.phone,
                    sent_at=timezone.now() if res.get("status") == "sent" else None,
                    delivery_status=res.get("status"),
                    error_code=str(res.get("code") or res.get("error") or "")
                )

            # Nominee flow
            for nominee in fisher.nominees.all():
                text_nominee = nominee_alert_text(loc.name, ae.severity)
                if nominee.whatsapp_opt_in:
                    res = send_whatsapp(nominee.phone, text_nominee)
                    AlertDelivery.objects.create(
                        alert_event=ae, recipient_type="nominee", channel="whatsapp",
                        address=nominee.phone,
                        sent_at=timezone.now() if res.get("status") == "sent" else None,
                        delivery_status=res.get("status"),
                        error_code=str(res.get("code") or res.get("error") or "")
                    )
                else:
                    res = send_sms(nominee.phone, text_nominee)
                    AlertDelivery.objects.create(
                        alert_event=ae, recipient_type="nominee", channel="sms",
                        address=nominee.phone,
                        sent_at=timezone.now() if res.get("status") == "sent" else None,
                        delivery_status=res.get("status"),
                        error_code=str(res.get("code") or res.get("error") or "")
                    )

        return {"alert_uid": ae.uid, "severity": ae.severity, "delivered_to": fishers.count()}

    return {"status": "no_alert", "state": risk["state"], "score": risk["score"]}

# Placeholder send functions (replace with Twilio/WhatsApp/Voice API calls)

def send_sms(phone, message):
    print(f"SMS to {phone}: {message}")

def send_whatsapp(phone, message):
    print(f"WhatsApp to {phone}: {message}")

def send_voice(phone, message):
    print(f"Voice call to {phone}: {message}")

@shared_task
def process_alert_deliveries():
    client = Client(settings.TWILIO_ACCOUNT_SID, settings.TWILIO_AUTH_TOKEN)

    for delivery in AlertDelivery.objects.filter(delivery_status="pending"):
        message_text = f"⚠️ Alert: {delivery.alert_event.severity.upper()} at {delivery.alert_event.location.name}"

        try:
            if delivery.channel == "sms":
                msg = client.messages.create(
                    body=message_text,
                    from_=settings.TWILIO_SMS_NUMBER,
                    to=delivery.address
                )
                delivery.sid = msg.sid

            elif delivery.channel == "whatsapp":
                msg = client.messages.create(
                    body=message_text,
                    from_=f"whatsapp:{settings.TWILIO_WHATSAPP_NUMBER}",
                    to=f"whatsapp:{delivery.address}"
                )
                delivery.sid = msg.sid

            elif delivery.channel == "voice":
                call = client.calls.create(
                    twiml=f"<Response><Say>{message_text}</Say></Response>",
                    from_=settings.TWILIO_VOICE_NUMBER,
                    to=delivery.address
                )
                delivery.sid = call.sid

            delivery.delivery_status = "sent"
        except Exception as e:
            delivery.delivery_status = "failed"
            delivery.sid = str(e)[:60]  # optional: log error snippet

        delivery.save()

