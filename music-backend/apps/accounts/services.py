import html
import secrets
import smtplib
import socket
from contextlib import suppress
from email.utils import parseaddr
from datetime import timedelta

import dns.resolver
from decouple import config
from django.core.mail import send_mail
from django.utils import timezone

from django.conf import settings
from django.contrib.auth.hashers import make_password

from .models import Account
from .models import VerifyAccount


class EmailValidationService:

    SMTP_TIMEOUT = 10
    DEFAULT_FROM_EMAIL = config("DEFAULT_FROM_EMAIL", default="")

    @staticmethod
    def _is_valid_syntax(email: str) -> bool:

        name, addr = parseaddr(email)
        if addr != email:
            return False

        if "@" not in email:
            return False

        local_part, domain = email.rsplit("@", 1)
        if not local_part or not domain:
            return False

        if local_part.startswith(".") or local_part.endswith("."):
            return False

        if ".." in local_part or ".." in domain:
            return False

        return True

    @staticmethod
    def _get_mx_hosts(domain: str) -> list[str]:

        answers = dns.resolver.resolve(domain, "MX")
        return [
            str(r.exchange).rstrip(".")
            for r in sorted(answers, key=lambda r: r.preference)
        ]

    @staticmethod
    def _smtp_check(email: str, mx_host: str) -> bool:

        try:

            with smtplib.SMTP(
                mx_host,
                25,
                timeout=EmailValidationService.SMTP_TIMEOUT,
            ) as smtp:

                smtp.ehlo_or_helo_if_needed()

                with suppress(smtplib.SMTPException, socket.error):
                    smtp.starttls()
                    smtp.ehlo()

                from_email = (
                    EmailValidationService.DEFAULT_FROM_EMAIL
                    or "no-reply@example.com"
                )

                smtp.mail(from_email)
                code, _ = smtp.rcpt(email)

                return 200 <= code < 300

        except Exception:

            return False

    @staticmethod
    def validate(email: str) -> bool:

        if not EmailValidationService._is_valid_syntax(email):
            return False

        # Only probe outbound port 25 when STRICT_EMAIL_SMTP_CHECK=True (residential ISPs block port 25).
        # Otherwise validate email syntax and DNS MX records (or syntax-only in console dev mode).
        if not getattr(settings, "STRICT_EMAIL_SMTP_CHECK", False):
            local_part, domain = email.rsplit("@", 1)
            if "." not in domain or len(domain.split(".")[-1]) < 2:
                return False
            if "console" in str(getattr(settings, "EMAIL_BACKEND", "")).lower():
                return True
            try:
                return bool(EmailValidationService._get_mx_hosts(domain.lower()))
            except (
                dns.resolver.NXDOMAIN,
                dns.resolver.NoAnswer,
                dns.resolver.NoNameservers,
                dns.exception.Timeout,
            ):
                return False
            except Exception:
                return False

        try:

            domain = email.rsplit("@", 1)[1].lower()
            mx_hosts = EmailValidationService._get_mx_hosts(domain)

            if not mx_hosts:
                return False

            for mx_host in mx_hosts[:3]:
                if EmailValidationService._smtp_check(email, mx_host):
                    return True

            return False

        except (
            dns.resolver.NXDOMAIN,
            dns.resolver.NoAnswer,
            dns.resolver.NoNameservers,
            dns.exception.Timeout,
        ):

            return False

        except Exception:

            return False


class MailService:

    @staticmethod
    def generate_verify_code():

        return f"{secrets.randbelow(1_000_000):06d}"

    @staticmethod
    def send_verify_email(account: Account):

        verify_code = MailService.generate_verify_code()

        verify = (
            VerifyAccount.objects.filter(
                user=account,
            )
            .order_by("-create_time")
            .first()
        )

        if verify:
            VerifyAccount.objects.filter(
                verify_id=verify.verify_id,
            ).update(
                verify_code=verify_code,
                create_time=timezone.now(),
            )
            verify.refresh_from_db()
        else:
            verify = VerifyAccount.objects.create(
                user=account,
                verify_code=verify_code,
            )

        expire_minutes = getattr(settings, "VERIFY_CODE_EXPIRE_MINUTES", 10)
        raw_from = getattr(settings, "DEFAULT_FROM_EMAIL", "") or "no-reply@harmonyauralis.vn"
        from_header = raw_from if "<" in raw_from else f"Harmony Auralis <{raw_from}>"
        spaced_code = " ".join(verify_code)
        html_message = f"""<!DOCTYPE html>
<html lang="vi">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width,initial-scale=1.0" />
  <title>Mã xác thực Harmony Auralis</title>
</head>
<body style="margin:0;padding:0;background-color:#fbf9fb;color:#352d3c;font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,Helvetica,Arial,sans-serif;">
  <table role="presentation" width="100%" cellspacing="0" cellpadding="0" style="background-color:#fbf9fb;padding:28px 14px 40px;">
    <tr>
      <td align="center">
        <table role="presentation" width="100%" cellspacing="0" cellpadding="0" style="max-width:540px;background-color:#ffffff;border:1px solid #e5dce7;border-radius:18px;overflow:hidden;box-shadow:0 8px 28px rgba(53,45,60,0.06);">
          <tr><td style="height:4px;background-color:#a04e55;font-size:0;line-height:0;">&nbsp;</td></tr>
          <tr>
            <td style="padding:20px 28px 15px;border-bottom:1px solid #e5dce7;">
              <span style="display:inline-block;width:28px;height:28px;line-height:28px;text-align:center;border-radius:8px;background-color:#28232f;color:#ffffff;font-size:15px;font-weight:700;vertical-align:middle;margin-right:9px;">♪</span>
              <span style="font-size:15px;font-weight:800;letter-spacing:0.04em;color:#352d3c;vertical-align:middle;">HARMONY AURALIS</span>
            </td>
          </tr>
          <tr>
            <td style="padding:26px 28px 28px;text-align:center;">
              <div style="display:inline-block;padding:4px 12px;border-radius:999px;background-color:#f5e7eb;color:#a04e55;font-size:12px;font-weight:700;margin-bottom:12px;">
                Xác thực tài khoản
              </div>
              <h1 style="margin:0 0 10px;font-size:21px;font-weight:800;color:#352d3c;">Mã xác thực 6 chữ số của bạn</h1>
              <p style="margin:0 0 20px;font-size:14px;line-height:1.6;color:#6f6277;">
                Nhập mã bên dưới để hoàn tất xác thực email cho tài khoản <strong>{html.escape(account.email)}</strong>.
              </p>
              <div style="margin:0 auto 20px;padding:18px 22px;background-color:#f6f2f6;border:1px solid #e5dce7;border-radius:14px;">
                <span style="font-family:ui-monospace,SFMono-Regular,Menlo,Consolas,monospace;font-size:32px;font-weight:800;letter-spacing:0.18em;color:#a04e55;">{spaced_code}</span>
              </div>
              <p style="margin:0;font-size:12.5px;line-height:1.55;color:#6f6277;">
                Mã có hiệu lực trong <strong>{expire_minutes} phút</strong>. Nếu bạn không yêu cầu mã này, vui lòng bỏ qua email này.
              </p>
            </td>
          </tr>
          <tr>
            <td style="padding:16px 24px;background-color:#f6f2f6;border-top:1px solid #e5dce7;text-align:center;font-size:11.5px;color:#6f6277;">
              Harmony Auralis · Không gian Piano &amp; Âm nhạc thông minh
            </td>
          </tr>
        </table>
      </td>
    </tr>
  </table>
</body>
</html>"""

        send_mail(
            subject="[Harmony Auralis] Mã xác thực tài khoản của bạn",
            message=(
                f"Mã xác thực 6 chữ số của bạn là: {verify_code}\n\n"
                f"Mã có hiệu lực trong {expire_minutes} phút.\n"
                "Nếu bạn không yêu cầu mã này, vui lòng bỏ qua email này."
            ),
            from_email=from_header,
            recipient_list=[
                account.email,
            ],
            html_message=html_message,
            fail_silently=False,
        )

        return verify


class VerifyCodeService:

    @staticmethod
    def get_expire_minutes() -> int:

        return getattr(
            settings,
            "VERIFY_CODE_EXPIRE_MINUTES",
            10,
        )

    @staticmethod
    def get_expire_at(verify: VerifyAccount):

        return verify.create_time + timedelta(
            minutes=VerifyCodeService.get_expire_minutes()
        )

    @staticmethod
    def is_expired(verify: VerifyAccount) -> bool:

        return timezone.now() >= VerifyCodeService.get_expire_at(
            verify
        )

    @staticmethod
    def check_code(email: str, verify_code: str):

        try:

            account = Account.objects.get(email=email)
            verify = (
                VerifyAccount.objects.filter(
                    user=account,
                    verify_code=verify_code,
                )
                .order_by("-create_time")
                .first()
            )

            if not verify:
                return {
                    "exists": False,
                    "is_valid": False,
                    "is_expired": False,
                    "message": "Verification code not found.",
                }

            is_expired = VerifyCodeService.is_expired(verify)

            return {
                "exists": True,
                "is_valid": verify.verify_status == VerifyAccount.VerifyStatus.UNVERIFIED
                and not is_expired,
                "is_expired": is_expired,
                "expire_at": VerifyCodeService.get_expire_at(verify),
                "created_at": verify.create_time,
                "verify_status": verify.verify_status,
                "message": (
                    "Verification code is valid."
                    if verify.verify_status == VerifyAccount.VerifyStatus.UNVERIFIED
                    and not is_expired
                    else "Verification code has expired."
                ),
            }

        except Account.DoesNotExist:

            return {
                "exists": False,
                "is_valid": False,
                "is_expired": False,
                "message": "Account not found.",
            }

    @staticmethod
    def confirm_code(email: str, verify_code: str):

        try:

            account = Account.objects.get(email=email)
            verify = (
                VerifyAccount.objects.filter(
                    user=account,
                    verify_code=verify_code,
                )
                .order_by("-create_time")
                .first()
            )

            if not verify:
                return {
                    "exists": False,
                    "confirmed": False,
                    "message": "Verification code not found.",
                }

            if verify.verify_status == VerifyAccount.VerifyStatus.VERIFIED:
                return {
                    "exists": True,
                    "confirmed": True,
                    "is_expired": False,
                    "verify_status": verify.verify_status,
                    "message": "Account already verified.",
                }

            if VerifyCodeService.is_expired(verify):
                return {
                    "exists": True,
                    "confirmed": False,
                    "is_expired": True,
                    "verify_status": verify.verify_status,
                    "message": "Verification code has expired.",
                }

            verify.verify_status = VerifyAccount.VerifyStatus.VERIFIED
            verify.verify_time = timezone.now()
            verify.save(
                update_fields=[
                    "verify_status",
                    "verify_time",
                ]
            )

            return {
                "exists": True,
                "confirmed": True,
                "is_expired": False,
                "verify_status": verify.verify_status,
                "verify_time": verify.verify_time,
                "message": "Account verified successfully.",
            }

        except Account.DoesNotExist:

            return {
                "exists": False,
                "confirmed": False,
                "message": "Account not found.",
            }

    @staticmethod
    def validate_code(email: str, verify_code: str):

        try:

            account = Account.objects.get(email=email)
            verify = (
                VerifyAccount.objects.filter(
                    user=account,
                    verify_code=verify_code,
                )
                .order_by("-create_time")
                .first()
            )

            if not verify:
                return {
                    "exists": False,
                    "is_valid": False,
                    "is_expired": False,
                    "message": "Verification code not found.",
                }

            is_expired = VerifyCodeService.is_expired(verify)
            is_valid = not is_expired

            return {
                "exists": True,
                "is_valid": is_valid,
                "is_expired": is_expired,
                "verify_status": verify.verify_status,
                "created_at": verify.create_time,
                "expire_at": VerifyCodeService.get_expire_at(verify),
                "message": (
                    "Verification code is valid."
                    if is_valid
                    else "Verification code has expired."
                ),
            }

        except Account.DoesNotExist:

            return {
                "exists": False,
                "is_valid": False,
                "is_expired": False,
                "message": "Account not found.",
            }

    @staticmethod
    def reset_password(
        email: str,
        verify_code: str,
        new_password: str,
    ):

        try:

            account = Account.objects.get(email=email)
            verify = (
                VerifyAccount.objects.filter(
                    user=account,
                    verify_code=verify_code,
                )
                .order_by("-create_time")
                .first()
            )

            if not verify:
                return {
                    "exists": False,
                    "reset": False,
                    "message": "Verification code not found.",
                }

            if VerifyCodeService.is_expired(verify):
                return {
                    "exists": True,
                    "reset": False,
                    "is_expired": True,
                    "verify_status": verify.verify_status,
                    "message": "Verification code has expired.",
                }

            account.password = make_password(new_password)
            account.save(update_fields=["password", "update_time"])

            # Invalidate the consumed OTP immediately so it cannot be replayed
            VerifyAccount.objects.filter(verify_id=verify.verify_id).update(
                verify_code=f"{secrets.randbelow(1_000_000):06d}",
                create_time=timezone.now() - timedelta(minutes=VerifyCodeService.get_expire_minutes() + 5),
            )

            return {
                "exists": True,
                "reset": True,
                "is_expired": False,
                "verify_status": verify.verify_status,
                "user_id": account.user_id,
                "email": account.email,
                "message": "Password reset successfully.",
            }

        except Account.DoesNotExist:

            return {
                "exists": False,
                "reset": False,
                "message": "Account not found.",
            }
