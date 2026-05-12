# core/urls.py

from core.views import send_current_status
from django.urls import path
from . import views

urlpatterns = [
    path("", views.index, name="index"),
    path("login/", views.user_login, name="login"),
    path("register/", views.user_register, name="register"),
    path("logout/", views.user_logout, name="logout"),
    path("dashboard/", views.dashboard, name="dashboard"),
    path("fisher/<int:fisher_id>/send-status/", send_current_status, name="send_current_status"),
    path("settings/update/", views.update_settings, name="update_settings"),
    path("user/profile/", views.user_profile, name="user_profile"),
    path("user/nominee/add/", views.add_nominee, name="add_nominee"),
    path("user/nominee/edit/<int:nominee_id>/", views.edit_nominee, name="edit_nominee"),
    path("user/nominee/delete/<int:nominee_id>/", views.delete_nominee, name="delete_nominee"),
]
