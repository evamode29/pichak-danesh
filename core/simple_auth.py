import hashlib
import secrets
from datetime import timedelta

from django.conf import settings
from django.contrib.auth import authenticate, get_user_model, login, logout
from django.contrib.auth.hashers import check_password, make_password
from django.shortcuts import redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from core.models import SmsOtpChallenge, UserProfile
from core.sms import SmsError, normalize_mobile
from core.sms_ir import SmsIrError, send_verify_code
from students.models import StudentProfile

User = get_user_model()
OTP_LIFETIME = timedelta(minutes=5)
OTP_RESEND_WAIT = timedelta(seconds=60)
OTP_HOURLY_LIMIT = 5
OTP_MAX_ATTEMPTS = 5


def _session_key_hash(session_key):
    return hashlib.sha256((session_key or "").encode("utf-8")).hexdigest()


def _user_for_identifier(identifier):
    identifier = (identifier or "").strip()
    if not identifier:
        return None

    try:
        mobile = normalize_mobile(identifier)
    except SmsError:
        mobile = None

    if mobile:
        profile = UserProfile.objects.filter(mobile=mobile).select_related("user").first()
        if profile:
            return profile.user
        student = StudentProfile.objects.filter(mobile=mobile).select_related("user").first()
        if student:
            return student.user

    return User.objects.filter(username=identifier).first()


def _user_for_mobile(mobile):
    # Search both legacy phone fields and normalize before deciding. The same
    # number may appear on both profile types for one account; that is OK.
    candidates = []
    for profile in UserProfile.objects.filter(mobile__isnull=False).exclude(mobile="").select_related("user"):
        try:
            if normalize_mobile(profile.mobile) == mobile and profile.is_active_profile and profile.user.is_active:
                candidates.append(profile.user)
        except SmsError:
            continue
    for profile in StudentProfile.objects.filter(mobile__isnull=False).exclude(mobile="").select_related("user"):
        try:
            if normalize_mobile(profile.mobile) == mobile and profile.user.is_active:
                candidates.append(profile.user)
        except SmsError:
            continue

    unique_users = {user.pk: user for user in candidates}
    if len(unique_users) != 1:
        return None
    user = next(iter(unique_users.values()))
    profile = UserProfile.objects.filter(user=user).first()
    if profile and not profile.is_active_profile:
        return None
    return user


def _login_redirect(request, user):
    login(request, user)
    profile = UserProfile.objects.filter(user=user).first()
    if (
        user.is_superuser
        or user.is_staff
        or (profile and profile.role in (UserProfile.Role.ADMIN, UserProfile.Role.TEACHER))
    ):
        return redirect("simple-teacher")
    return redirect("simple-student")


def _login_context(request, error=None, success=None):
    challenge_id = request.session.get("sms_otp_challenge_id")
    pending = SmsOtpChallenge.objects.filter(
        pk=challenge_id,
        session_key_hash=_session_key_hash(request.session.session_key),
        consumed_at__isnull=True,
        expires_at__gt=timezone.now(),
    ).first() if challenge_id else None
    return {
        "error": error,
        "success": success,
        "otp_pending": bool(pending),
        "otp_mobile_hint": (pending.mobile[:4] + "***" + pending.mobile[-3:]) if pending else "",
    }


def login_view(request):
    if request.method == "POST":
        action = request.POST.get("action", "password").strip()

        if action == "send_otp":
            try:
                mobile = normalize_mobile(request.POST.get("mobile", ""))
            except SmsError:
                return render(request, "login.html", _login_context(request, error="شماره همراه معتبر نیست."))

            now = timezone.now()
            recent = SmsOtpChallenge.objects.filter(mobile=mobile, created_at__gte=now - timedelta(hours=1))
            latest = recent.order_by("-created_at").first()
            if latest and latest.created_at > now - OTP_RESEND_WAIT:
                return render(request, "login.html", _login_context(request, error="برای ارسال دوباره کد کمی صبر کن."))
            if recent.count() >= OTP_HOURLY_LIMIT:
                return render(request, "login.html", _login_context(request, error="تعداد درخواست‌ها زیاد است. یک ساعت دیگر دوباره تلاش کن."))

            user = _user_for_mobile(mobile)
            # Do not reveal whether a mobile is registered.
            if user is None:
                return render(
                    request,
                    "login.html",
                    _login_context(request, success="اگر این شماره به حساب فعالی متصل باشد، کد ورود برای آن ارسال می‌شود."),
                )

            request.session.save()
            code = f"{secrets.randbelow(1_000_000):06d}"
            challenge = SmsOtpChallenge.objects.create(
                mobile=mobile,
                code_hash=make_password(code),
                session_key_hash=_session_key_hash(request.session.session_key),
                expires_at=now + OTP_LIFETIME,
            )
            try:
                send_verify_code(mobile, code)
            except SmsIrError as exc:
                challenge.consumed_at = timezone.now()
                challenge.save(update_fields=["consumed_at"])
                return render(request, "login.html", _login_context(request, error=str(exc)))

            request.session["sms_otp_challenge_id"] = challenge.pk
            return render(
                request,
                "login.html",
                _login_context(request, success="اگر این شماره به حساب فعالی متصل باشد، کد ورود ارسال شده است."),
            )

        if action == "verify_otp":
            challenge_id = request.session.get("sms_otp_challenge_id")
            challenge = SmsOtpChallenge.objects.filter(
                pk=challenge_id,
                session_key_hash=_session_key_hash(request.session.session_key),
                consumed_at__isnull=True,
            ).first() if challenge_id else None
            if not challenge or challenge.expires_at <= timezone.now():
                request.session.pop("sms_otp_challenge_id", None)
                return render(request, "login.html", _login_context(request, error="کد منقضی شده است؛ دوباره درخواست کد بده."))

            code = (request.POST.get("otp_code") or "").strip().translate(str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789"))
            if not (code.isdigit() and len(code) == 6) or not check_password(code, challenge.code_hash):
                challenge.attempts += 1
                if challenge.attempts >= OTP_MAX_ATTEMPTS:
                    challenge.consumed_at = timezone.now()
                challenge.save(update_fields=["attempts", "consumed_at"])
                message = "کد واردشده درست نیست." if challenge.attempts < OTP_MAX_ATTEMPTS else "تعداد تلاش‌ها بیش از حد مجاز بود؛ دوباره کد بگیر."
                return render(request, "login.html", _login_context(request, error=message))

            user = _user_for_mobile(challenge.mobile)
            if user is None:
                challenge.consumed_at = timezone.now()
                challenge.save(update_fields=["consumed_at"])
                request.session.pop("sms_otp_challenge_id", None)
                return render(request, "login.html", _login_context(request, error="حساب قابل ورود پیدا نشد."))

            challenge.consumed_at = timezone.now()
            challenge.save(update_fields=["consumed_at"])
            request.session.pop("sms_otp_challenge_id", None)
            return _login_redirect(request, user)

        identifier = request.POST.get("identifier", "").strip()
        password = request.POST.get("password", "")
        user = _user_for_identifier(identifier)
        authenticated = authenticate(request, username=user.username, password=password) if user else None
        if authenticated is not None:
            return _login_redirect(request, authenticated)
        return render(request, "login.html", _login_context(request, error="نام کاربری یا رمز عبور نادرست است."))

    return render(request, "login.html", _login_context(request))


@require_POST
def logout_view(request):
    logout(request)
    return redirect("home")
