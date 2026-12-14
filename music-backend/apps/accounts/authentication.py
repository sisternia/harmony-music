"""Authenticate the Account model used by the accounts API."""

import hashlib

from rest_framework_simplejwt.authentication import JWTAuthentication
from rest_framework_simplejwt.exceptions import AuthenticationFailed, InvalidToken
from rest_framework_simplejwt.settings import api_settings

from .models import Account, VerifyAccount


def is_account_locked(account: Account) -> bool:
    """Return True if an administrator has locked this account."""
    latest_verify = (
        VerifyAccount.objects.filter(user=account)
        .order_by("-create_time")
        .first()
    )
    return bool(
        latest_verify and latest_verify.verify_status == VerifyAccount.VerifyStatus.LOCKED
    )


def account_password_fingerprint(account: Account) -> str:
    """Short non-reversible fingerprint tied to the account's current password hash.

    Changing or resetting the password immediately rotates this fingerprint so all
    previously issued refresh/access tokens for that account are revoked.
    """
    raw = f"{account.user_id}:{account.password}".encode("utf-8")
    return hashlib.sha256(raw).hexdigest()[:16]


class AccountJWTAuthentication(JWTAuthentication):
    def get_user(self, validated_token):
        try:
            user_id = validated_token[api_settings.USER_ID_CLAIM]
        except KeyError as exc:
            raise InvalidToken("Token contained no account ID") from exc

        try:
            account = Account.objects.select_related("role").get(user_id=user_id)
        except Account.DoesNotExist as exc:
            raise AuthenticationFailed("Account not found", code="user_not_found") from exc

        if is_account_locked(account):
            raise AuthenticationFailed(
                "Tài khoản của bạn đã bị Quản trị viên tạm khóa.",
                code="account_locked",
            )

        token_fp = validated_token.get("pw_fp")
        if token_fp and token_fp != account_password_fingerprint(account):
            raise AuthenticationFailed(
                "Phiên đăng nhập đã bị thu hồi do mật khẩu vừa thay đổi.",
                code="session_revoked",
            )
        return account
