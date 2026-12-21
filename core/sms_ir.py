import json
import os
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


class SmsIrError(Exception):
    pass


def send_verify_code(mobile, code):
    api_key = os.getenv("SMSIR_API_KEY", "").strip()
    enabled = os.getenv("SMSIR_OTP_ENABLED", "false").strip().lower() in {"1", "true", "yes", "on"}
    template_id = os.getenv("SMSIR_OTP_TEMPLATE_ID", "963946").strip()

    if not enabled:
        raise SmsIrError("ورود پیامکی هنوز توسط مدیر سامانه فعال نشده است.")
    if not api_key:
        raise SmsIrError("تنظیمات سرویس پیامک کامل نیست.")
    if not template_id.isdigit():
        raise SmsIrError("شناسه قالب پیامک معتبر نیست.")

    # SMS.ir Verify expects the mobile without Iran's leading zero.
    api_mobile = mobile[1:] if mobile.startswith("0") else mobile
    payload = {
        "mobile": api_mobile,
        "templateId": int(template_id),
        "parameters": [{"name": "CODE", "value": str(code)}],
    }
    request = Request(
        "https://api.sms.ir/v1/send/verify",
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "Accept": "application/json",
            "x-api-key": api_key,
        },
        method="POST",
    )
    try:
        with urlopen(request, timeout=12) as response:
            body = response.read().decode("utf-8", errors="replace")
            result = json.loads(body) if body else {}
    except (HTTPError, URLError, TimeoutError, ValueError) as exc:
        raise SmsIrError("ارتباط با سرویس پیامک برقرار نشد.") from exc
    except Exception as exc:
        raise SmsIrError("ارسال کد تأیید ناموفق بود.") from exc

    # SMS.ir may return HTTP 200 with a non-success status in the JSON body.
    if not isinstance(result, dict) or result.get("status") != 1:
        raise SmsIrError("سرویس پیامک درخواست را نپذیرفت.")
    return result
