from django.urls import path

from . import views, workload_views

urlpatterns = [
    path("me/", views.UserProfileEditView.as_view(), name="user_profile_edit"),
    path("2fa/", views.otp_gate, name="otp_gate"),
    path("2fa/backup-codes/", views.otp_backup_codes, name="otp_backup_codes"),
    path("kto-co-robi/", workload_views.kto_co_robi, name="user_workload"),  # claude — to-do 17
]
