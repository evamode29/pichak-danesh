from datetime import timedelta
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone
from django.contrib.auth.hashers import check_password

from core.models import SmsOtpChallenge, UserProfile, ClassRoom
from students.models import StudentProfile


User = get_user_model()


class SmsOtpLoginTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username="otp_student", password="existing-pass", is_active=True)
        UserProfile.objects.create(
            user=self.user,
            role=UserProfile.Role.STUDENT,
            mobile="09120000021",
        )
        classroom = ClassRoom.objects.create(name="کلاس آزمون OTP", grade=6)
        StudentProfile.objects.create(
            user=self.user,
            classroom=classroom,
            mobile="09120000021",
        )

    @patch.dict("os.environ", {"SMSIR_OTP_ENABLED": "true", "SMSIR_API_KEY": "test-key"})
    @patch("core.simple_auth.secrets.randbelow", return_value=123456)
    @patch("core.simple_auth.send_verify_code")
    def test_sms_otp_login_and_password_login_remains_available(self, send_sms, _random):
        response = self.client.post(
            reverse("login"),
            {"action": "send_otp", "mobile": "۰۹۱۲۰۰۰۰۰۲۱"},
        )
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.context["otp_pending"])
        send_sms.assert_called_once_with("09120000021", "123456")

        challenge = SmsOtpChallenge.objects.get(mobile="09120000021")
        self.assertTrue(check_password("123456", challenge.code_hash))
        self.assertNotEqual(challenge.code_hash, "123456")

        response = self.client.post(
            reverse("login"),
            {"action": "verify_otp", "otp_code": "۱۲۳۴۵۶"},
        )
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.url, reverse("simple-student"))
        challenge.refresh_from_db()
        self.assertIsNotNone(challenge.consumed_at)

        self.client.logout()
        response = self.client.post(
            reverse("login"),
            {"action": "password", "identifier": "09120000021", "password": "existing-pass"},
        )
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.url, reverse("simple-student"))

    @patch.dict("os.environ", {"SMSIR_OTP_ENABLED": "true", "SMSIR_API_KEY": "test-key"})
    @patch("core.simple_auth.send_verify_code")
    def test_unknown_mobile_does_not_send_sms_or_create_challenge(self, send_sms):
        response = self.client.post(
            reverse("login"),
            {"action": "send_otp", "mobile": "09129999999"},
        )
        self.assertEqual(response.status_code, 200)
        send_sms.assert_not_called()
        self.assertEqual(SmsOtpChallenge.objects.count(), 0)

    @patch.dict("os.environ", {"SMSIR_OTP_ENABLED": "false"})
    def test_sms_otp_is_disabled_by_default(self):
        response = self.client.post(
            reverse("login"),
            {"action": "send_otp", "mobile": "09120000021"},
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "هنوز توسط مدیر سامانه فعال نشده")
        self.assertEqual(SmsOtpChallenge.objects.count(), 0)
