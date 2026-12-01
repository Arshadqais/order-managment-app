import os
from io import BytesIO, StringIO
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from django.contrib.auth import get_user_model
from django.core import mail
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.test import Client, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from PIL import Image

from .models import ComplaintPhoto, Ticket


class SupportWorkflowTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        users = get_user_model().objects
        cls.admin = users.create_superuser(
            "boss@gmail.com", email="boss@gmail.com", password="admin-test-pass-728"
        )
        cls.employee = users.create_user(
            "technician@gmail.com", email="technician@gmail.com", password="employee-test-pass-728"
        )
        cls.other = users.create_user("other")

    def sign_in(self, portal, user, password):
        return self.client.post(reverse(portal), {
            "username": user.username, "password": password,
        })

    def test_complaint_to_filtered_work_history(self):
        self.assertContains(self.client.get(reverse("complaint")), "Submit a complaint")
        response = self.client.post(reverse("complaint"), {
            "customer": "Sample Customer", "phone": "050 123 4567",
            "email": "customer@example.com",
            "address": "Office 7", "description": "Wi-Fi disconnects",
        }, follow=True)
        ticket = Ticket.objects.get()
        self.assertContains(response, f"Your reference is #{ticket.pk}")
        detail = reverse("ticket", args=[ticket.pk])
        self.assertEqual(self.client.get(detail).status_code, 302)
        self.sign_in("admin-login", self.admin, "admin-test-pass-728")
        self.assertContains(self.client.get(reverse("queue")), "Sample Customer")
        self.client.post(detail, {"action": "route", "mode": "onsite"})
        self.client.logout()
        self.sign_in("employee-login", self.employee, "employee-test-pass-728")
        self.assertContains(self.client.get(reverse("queue")), "On-site visit")
        self.assertEqual(self.client.post(detail, {"action": "route", "mode": "remote"}).status_code, 403)
        self.client.post(detail, {"action": "complete", "resolution": "Replaced faulty router."})
        self.client.post(detail, {"action": "complete", "resolution": "Duplicate update."})
        ticket.refresh_from_db()
        self.assertEqual(ticket.completed_by, self.employee)
        self.assertEqual(ticket.mode, "onsite")
        self.assertEqual(ticket.resolution, "Replaced faulty router.")
        self.assertEqual(ticket.phone, "+971501234567")
        self.assertEqual(ticket.sms_status, Ticket.SmsStatus.QUEUED)
        self.assertEqual(ticket.email_status, Ticket.EmailStatus.QUEUED)
        with self.settings(EMAIL_HOST="smtp.example.com", DEFAULT_FROM_EMAIL="desk@example.com"):
            call_command("send_completion_email", stdout=StringIO())
            call_command("send_completion_email", stdout=StringIO())
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].to, ["customer@example.com"])
        self.assertIn(f"#{ticket.pk}", mail.outbox[0].subject)
        ticket.refresh_from_db()
        self.assertEqual(ticket.email_status, Ticket.EmailStatus.ACCEPTED)
        credentials = {
            "TWILIO_ACCOUNT_SID": "AC" + "0" * 32,
            "TWILIO_AUTH_TOKEN": "test-token",
            "TWILIO_FROM_NUMBER": "+15005550006",
        }
        with patch.dict(os.environ, credentials), patch("support.sms.urlopen") as send:
            send.return_value.__enter__.return_value.status = 201
            call_command("send_completion_sms", stdout=StringIO())
            call_command("send_completion_sms", stdout=StringIO())
            send.assert_called_once()
            message = parse_qs(send.call_args.args[0].data.decode())
            self.assertEqual(message["To"], ["+971501234567"])
            self.assertIn(f"#{ticket.pk}", message["Body"][0])
        ticket.refresh_from_db()
        self.assertEqual(ticket.sms_status, Ticket.SmsStatus.ACCEPTED)
        self.assertContains(self.client.get(reverse("queue"), {"view": "history"}), "Sample Customer")
        self.client.force_login(self.other)
        self.assertEqual(self.client.get(detail).status_code, 404)
        self.client.force_login(self.admin)
        date = timezone.localdate(ticket.completed_at).isoformat()
        response = self.client.get(reverse("queue"), {
            "view": "history", "employee": "technician", "start": date, "end": date,
        })
        self.assertContains(response, "Completed by technician")
        self.assertContains(self.client.get(detail), "Replaced faulty router.")
        response = self.client.get(reverse("queue"), {"view": "history", "employee": "other"})
        self.assertNotContains(response, "Sample Customer")

    def test_role_specific_logins_and_csrf(self):
        response = self.sign_in("admin-login", self.employee, "employee-test-pass-728")
        self.assertContains(response, "invalid for this portal")
        response = self.sign_in("employee-login", self.admin, "admin-test-pass-728")
        self.assertContains(response, "invalid for this portal")
        self.assertEqual(Client(enforce_csrf_checks=True).post(reverse("complaint")).status_code, 403)

    def test_approved_employee_sets_password_from_gmail_link(self):
        self.client.force_login(self.admin)
        response = self.client.post(reverse("admin:auth_user_add"), {"username": "New.Tech@Gmail.com"})
        self.assertEqual(response.status_code, 302)
        employee = get_user_model().objects.get(username="new.tech@gmail.com")
        self.assertEqual(employee.email, employee.username)
        self.assertFalse(employee.has_usable_password())
        self.assertFalse(employee.is_staff)
        self.client.logout()

        reset = reverse("employee-password-reset")
        setup = reverse("employee-password-setup")
        login = self.client.get(reverse("employee-login"))
        self.assertContains(login, f'href="{setup}">Set password</a>')
        self.assertContains(login, f'href="{reset}">Reset password</a>')
        response = self.client.post(reset, {"email": "unknown@gmail.com"}, follow=True)
        self.assertContains(response, "Check your Gmail")
        self.assertEqual(len(mail.outbox), 0)
        response = self.client.post(setup, {"email": "NEW.TECH@gmail.com"}, follow=True, secure=True)
        self.assertContains(response, "Check your Gmail")
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].to, [employee.email])
        link = next(line for line in mail.outbox[0].body.splitlines() if line.startswith("https://"))
        path = urlsplit(link).path
        response = self.client.get(path, follow=True)
        self.assertContains(response, "Choose your password")
        password = "new-support-desk-password-728"
        response = self.client.post(response.request["PATH_INFO"], {
            "new_password1": password,
            "new_password2": password,
        }, follow=True)
        self.assertContains(response, "Password saved")
        self.assertContains(self.client.get(path, follow=True), "This link is invalid or expired")
        response = self.client.post(reverse("employee-login"), {
            "username": employee.email.upper(),
            "password": password,
        })
        self.assertRedirects(response, reverse("queue"))

    def test_admin_can_choose_password_through_the_same_flow(self):
        with patch.dict(os.environ):
            os.environ.pop("DJANGO_SUPERUSER_PASSWORD", None)
            call_command(
                "createsuperuser", interactive=False, username="owner@gmail.com",
                email="owner@gmail.com", stdout=StringIO(),
            )
        owner = get_user_model().objects.get(username="owner@gmail.com")
        self.assertTrue(owner.is_superuser)
        self.assertFalse(owner.has_usable_password())
        self.client.post(reverse("password_reset"), {"email": owner.email})
        link = next(line for line in mail.outbox[0].body.splitlines() if line.startswith("http://"))
        response = self.client.get(urlsplit(link).path)
        password = "owner-support-desk-password-728"
        self.assertRedirects(self.client.post(response.url, {
            "new_password1": password,
            "new_password2": password,
        }), reverse("password_reset_complete"))
        self.assertRedirects(self.sign_in("admin-login", owner, password), reverse("queue"))

    @override_settings(ADMIN_SETUP_EMAIL="newowner@gmail.com", ADMIN_SETUP_SECRET="test-setup-code")
    def test_admin_signup_requires_approved_gmail_and_setup_code(self):
        signup = reverse("admin-signup")
        self.assertContains(self.client.get(reverse("admin-login")), "Create admin account")
        self.assertNotContains(self.client.get(reverse("employee-login")), "Create admin account")
        password = "owner-chosen-desk-password-728"
        data = {
            "username": "NewOwner@gmail.com",
            "setup_code": "incorrect",
            "password1": password,
            "password2": password,
        }
        self.assertContains(self.client.post(signup, data), "Gmail address or setup code is incorrect")
        data["setup_code"] = "test-setup-code"
        self.assertContains(
            self.client.post(signup, {**data, "username": "otheraddr@gmail.com"}),
            "Gmail address or setup code is incorrect",
        )
        users = get_user_model().objects
        self.assertFalse(users.filter(username__in=["newowner@gmail.com", "otheraddr@gmail.com"]).exists())
        with self.settings(ADMIN_SETUP_SECRET=""):
            self.assertContains(self.client.post(signup, data), "Admin account setup is disabled")
        self.assertRedirects(self.client.post(signup, data), reverse("admin-login"))
        owner = users.get(username="newowner@gmail.com")
        self.assertEqual(owner.email, owner.username)
        self.assertTrue(owner.is_staff and owner.is_superuser)
        self.assertEqual(self.client.post(signup, {**data, "password1": "changed-password-728",
                                                "password2": "changed-password-728"}).status_code, 200)
        self.assertRedirects(self.sign_in("admin-login", owner, password), reverse("queue"))

    def test_public_submission_rate_limit(self):
        for _ in range(20):
            self.assertEqual(self.client.post(reverse("complaint")).status_code, 200)
        self.assertEqual(self.client.post(reverse("complaint")).status_code, 429)
        self.assertFalse(Ticket.objects.exists())

    def test_photo_upload_and_staff_access(self):
        uploads = []
        for size in [(80, 40), (48, 64)]:
            image = BytesIO()
            Image.new("RGB", size, "red").save(image, "PNG")
            uploads.append(SimpleUploadedFile("screenshot.png", image.getvalue(), "image/png"))
        self.assertContains(self.client.get(reverse("complaint")), "multiple")
        response = self.client.post(reverse("complaint"), {
            "customer": "Sample Customer", "phone": "050 123 4567",
            "email": "customer@example.com",
            "address": "Office 7", "description": "Wi-Fi disconnects",
            "photo": uploads,
        })
        self.assertRedirects(response, reverse("complaint"))
        ticket = Ticket.objects.get()
        first, second = ticket.photos.order_by("pk").values_list("pk", flat=True)
        url = reverse("complaint-photo", args=[ticket.pk])
        second_url = reverse("complaint-photo-item", args=[ticket.pk, second])
        self.assertEqual(self.client.get(url).status_code, 302)
        self.assertEqual(self.client.get(second_url).status_code, 302)
        self.client.force_login(self.other)
        detail = self.client.get(reverse("ticket", args=[ticket.pk]))
        self.assertContains(detail, "Attached photos")
        self.assertContains(detail, reverse("complaint-photo-item", args=[ticket.pk, first]))
        self.assertContains(detail, second_url)
        response = self.client.get(url)
        self.assertEqual(response["Content-Type"], "image/jpeg")
        self.assertIn("no-store", response["Cache-Control"])
        with Image.open(BytesIO(response.content)) as photo:
            self.assertEqual(photo.size, (80, 40))
        with Image.open(BytesIO(self.client.get(second_url).content)) as photo:
            self.assertEqual(photo.size, (48, 64))
        other_ticket = Ticket.objects.create(customer="Other complaint")
        cross_ticket_url = reverse("complaint-photo-item", args=[other_ticket.pk, second])
        self.assertEqual(self.client.get(cross_ticket_url).status_code, 404)
        Ticket.objects.filter(pk=ticket.pk).update(
            completed_at=timezone.now(), completed_by=self.employee,
        )
        self.assertEqual(self.client.get(url).status_code, 404)
        self.assertEqual(self.client.get(second_url).status_code, 404)
        for user in (self.employee, self.admin):
            self.client.force_login(user)
            self.assertEqual(self.client.get(url).status_code, 200)
            self.assertEqual(self.client.get(second_url).status_code, 200)

    def test_invalid_or_oversized_photo_rejects_complaint(self):
        image = BytesIO()
        Image.new("RGB", (10, 10), "red").save(image, "PNG")
        valid = image.getvalue()
        for photos, error in [
            ([valid, b"not an image"], "Upload a valid JPEG, PNG or WebP image."),
            ([valid, b"x" * (5 * 1024 * 1024 + 1)], "Choose a photo that is 5 MB or smaller."),
            ([valid] * 6, "Choose up to 5 photos."),
        ]:
            response = self.client.post(reverse("complaint"), {
                "customer": "Sample Customer", "phone": "050 123 4567",
                "email": "customer@example.com",
                "address": "Office 7", "description": "Wi-Fi disconnects",
                "photo": [
                    SimpleUploadedFile("screenshot.png", photo, "image/png") for photo in photos
                ],
            })
            self.assertContains(response, error)
        self.assertFalse(Ticket.objects.exists())
        self.assertFalse(ComplaintPhoto.objects.exists())

    def test_invalid_contact_details_reject_complaint(self):
        response = self.client.post(reverse("complaint"), {
            "customer": "Sample Customer", "phone": "+92 300 123 4567",
            "email": "missing-at-sign", "address": "Office 7", "description": "Wi-Fi disconnects",
        })
        self.assertContains(response, "Enter a valid email address.")
        self.assertContains(response, "Enter a UAE phone number")
        self.assertFalse(Ticket.objects.exists())

    def test_legacy_complaint_without_email_can_be_completed(self):
        ticket = Ticket.objects.create(
            customer="Legacy Customer", phone="03001234567",
            address="Office 7", description="Wi-Fi disconnects", mode=Ticket.Mode.REMOTE,
        )
        self.client.force_login(self.employee)
        response = self.client.post(reverse("ticket", args=[ticket.pk]), {
            "action": "complete", "resolution": "Reconnected the access point.",
        })
        self.assertRedirects(response, reverse("ticket", args=[ticket.pk]))
        ticket.refresh_from_db()
        self.assertEqual(ticket.completed_by, self.employee)
        self.assertEqual(ticket.email_status, "")
