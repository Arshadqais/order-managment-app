from django.contrib import admin
from django.contrib.auth.views import LogoutView, PasswordResetCompleteView, PasswordResetDoneView
from django.urls import path
from django.views.generic import RedirectView

from . import views

urlpatterns = [
    path("", views.complaint, name="complaint"),
    path("employee/login/", views.PortalLogin.as_view(), name="employee-login"),
    path("admin/login/", views.PortalLogin.as_view(admin_portal=True), name="admin-login"),
    path("admin/signup/", views.admin_signup, name="admin-signup"),
    path("password/", views.StaffPasswordReset.as_view(), name="password_reset"),
    path(
        "employee/password/setup/",
        views.StaffPasswordReset.as_view(title="Set your password"),
        name="employee-password-setup",
    ),
    path(
        "employee/password/reset/",
        views.StaffPasswordReset.as_view(title="Reset your password"),
        name="employee-password-reset",
    ),
    path(
        "password/sent/",
        PasswordResetDoneView.as_view(template_name="staff_password/password_reset_done.html"),
        name="password_reset_done",
    ),
    path(
        "password/set/<uidb64>/<token>/",
        views.StaffPasswordResetConfirm.as_view(),
        name="password_reset_confirm",
    ),
    path(
        "password/complete/",
        PasswordResetCompleteView.as_view(template_name="staff_password/password_reset_complete.html"),
        name="password_reset_complete",
    ),
    path("logout/", LogoutView.as_view(next_page="/"), name="logout"),
    path("desk/", views.queue, name="queue"),
    path("desk/<int:pk>/", views.ticket_detail, name="ticket"),
    path("desk/<int:pk>/photo/", views.complaint_photo, name="complaint-photo"),
    path("desk/<int:pk>/photo/<int:photo_pk>/", views.complaint_photo, name="complaint-photo-item"),
    path("accounts/login/", RedirectView.as_view(pattern_name="admin-login")),
    path("accounts/", admin.site.urls),
]
