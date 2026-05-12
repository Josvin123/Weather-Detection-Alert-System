# core/serializers.py

from rest_framework import serializers
from .models import (
    Location, WeatherObservation, HazardThreshold, FisherProfile,
    Nominee, AlertEvent, AlertDelivery, ModelRun
)

class LocationSerializer(serializers.ModelSerializer):
    class Meta:
        model = Location
        fields = "__all__"

class WeatherObservationSerializer(serializers.ModelSerializer):
    class Meta:
        model = WeatherObservation
        fields = "__all__"

class HazardThresholdSerializer(serializers.ModelSerializer):
    class Meta:
        model = HazardThreshold
        fields = "__all__"

class NomineeSerializer(serializers.ModelSerializer):
    class Meta:
        model = Nominee
        fields = ["name", "relation", "phone", "whatsapp_opt_in", "language"]

class FisherProfileSerializer(serializers.ModelSerializer):
    nominees = NomineeSerializer(many=True, required=False)
    class Meta:
        model = FisherProfile
        fields = ["id","name","language","vessel_id","home_harbor","preferred_channels","consent_flags","phone","nominees"]

    def create(self, validated_data):
        nominees_data = validated_data.pop("nominees", [])
        fisher = FisherProfile.objects.create(**validated_data)
        for nd in nominees_data:
            Nominee.objects.create(fisher=fisher, **nd)
        return fisher

class AlertEventSerializer(serializers.ModelSerializer):
    class Meta:
        model = AlertEvent
        fields = "__all__"

class AlertDeliverySerializer(serializers.ModelSerializer):
    class Meta:
        model = AlertDelivery
        fields = "__all__"

class ModelRunSerializer(serializers.ModelSerializer):
    class Meta:
        model = ModelRun
        fields = "__all__"
