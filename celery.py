# weather_platform/celery.py

import os
from celery import Celery

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "weather_platform.settings")

app = Celery("weather_platform")
app.config_from_object("django.conf:settings", namespace="CELERY")
app.autodiscover_tasks()

# Load settings from Django settings, using CELERY_ namespace
app.config_from_object("django.conf:settings", namespace="CELERY")

# Explicitly set result backend to Redis
app.conf.result_backend = "redis://localhost:6379/0"

# Auto-discover tasks from all installed apps
app.autodiscover_tasks()
