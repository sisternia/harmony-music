from datetime import timedelta
import logging

from django.conf import settings
from django.contrib.auth.hashers import check_password, make_password
from django.core.cache import cache
from django.utils import timezone

from drf_yasg.utils import swagger_auto_schema

from rest_framework import status
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView
from rest_framework_simplejwt.exceptions import TokenError
from rest_framework_simplejwt.tokens import RefreshToken

from apps.roles_permissions.models import RoleAccount
from apps.roles_permissions.permissions import IsAdminOrUserRole, IsAdminRole

from .admin_serializers import UserDisplaySerializer
from .authentication import account_password_fingerprint, is_account_locked
from .models import Account, VerifyAccount
from .serializers import (
    AdminUpdateUserLockSerializer,
    AdminUpdateUserRoleSerializer,
    ChangePasswordSerializer,
    LoginSerializer,
    RegisterSerializer,
    ResetPasswordRequestSerializer,
    SendVerifyCodeSerializer,
    VerifyCodeSerializer,
)
from .services import MailService, VerifyCodeService

logger = logging.getLogger(__name__)


def _server_error_payload(message: str, exc: Exception) -> dict:
    payload = {"message": message}
    if getattr(settings, "DEBUG", False):
        payload["error"] = str(exc)
    return payload


def _is_admin_account(account: Account | None) -> bool:
    return bool(
        account
        and getattr(account, "role", None)
        and account.role.role_code == RoleAccount.RoleCode.ADMIN
    )


def _issue_account_tokens(account: Account) -> tuple[str, str, str]:
    role_code = account.role.role_code if getattr(account, "role", None) else RoleAccount.RoleCode.USER
    refresh = RefreshToken.for_user(account)
    refresh["email"] = account.email
    refresh["role"] = role_code
    refresh["pw_fp"] = account_password_fingerprint(account)
    access = refresh.access_token
    if role_code == RoleAccount.RoleCode.ADMIN:
        admin_minutes = max(5, int(getattr(settings, "JWT_ADMIN_ACCESS_MINUTES", 60)))
        access.set_exp(lifetime=timedelta(minutes=admin_minutes))
    return str(access), str(refresh), role_code


def _login_fail_key(email: str) -> str:
    return f"auth_login_fail:{email.strip().lower()}"


def _login_lock_key(email: str) -> str:
    return f"auth_login_lock:{email.strip().lower()}"


def _get_lockout_remaining_seconds(email: str, verify: VerifyAccount | None) -> int:
    now = timezone.now()
    if verify and verify.lock_time and verify.lock_time > now:
        return max(1, int((verify.lock_time - now).total_seconds()))
    locked_until_ts = cache.get(_login_lock_key(email))
    if isinstance(locked_until_ts, (int, float)):
        rem = int(locked_until_ts - now.timestamp())
        if rem > 0:
            return rem
    return 0


def _record_failed_login(email: str, account: Account | None, verify: VerifyAccount | None) -> int:
    max_attempts = max(1, int(getattr(settings, "AUTH_MAX_FAILED_LOGINS", 5)))
    lock_minutes = max(1, int(getattr(settings, "AUTH_LOCKOUT_MINUTES", 15)))
    lock_seconds = lock_minutes * 60
    fail_key = _login_fail_key(email)
    attempts = int(cache.get(fail_key) or 0) + 1
    cache.set(fail_key, attempts, timeout=lock_seconds)
    if attempts < max_attempts:
        return 0
    now = timezone.now()
    lock_until = now + timedelta(minutes=lock_minutes)
    cache.set(_login_lock_key(email), lock_until.timestamp(), timeout=lock_seconds)
    cache.delete(fail_key)
    if account is not None:
        if verify is not None:
            VerifyAccount.objects.filter(verify_id=verify.verify_id).update(lock_time=lock_until)
        else:
            VerifyAccount.objects.create(
                user=account,
                verify_code="000000",
                verify_status=(
                    VerifyAccount.VerifyStatus.VERIFIED
                    if _is_admin_account(account)
                    else VerifyAccount.VerifyStatus.UNVERIFIED
                ),
                verify_time=now if _is_admin_account(account) else None,
                lock_time=lock_until,
            )
    return lock_seconds


def _clear_failed_logins(email: str, verify: VerifyAccount | None) -> None:
    cache.delete(_login_fail_key(email))
    cache.delete(_login_lock_key(email))
    if verify is not None and verify.lock_time is not None:
        VerifyAccount.objects.filter(verify_id=verify.verify_id).update(lock_time=None)


class LoginView(APIView):

    authentication_classes = []
    permission_classes = []
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "auth_login"

    @swagger_auto_schema(
        tags=["Auth"],
        operation_summary="Login",
        operation_description="Login with email and password",
        request_body=LoginSerializer,
        responses={
            200: "Login Success",
            400: "Validation Error",
            401: "Unauthorized",
            403: "Forbidden",
            429: "Too Many Requests",
            500: "Internal Server Error",
            503: "Service Unavailable",
        },
    )
    def post(self, request):

        serializer = LoginSerializer(data=request.data)

        if not serializer.is_valid():
            return Response(
                {"message": "Validation Error", "errors": serializer.errors},
                status=status.HTTP_400_BAD_REQUEST,
            )

        email_input = serializer.validated_data["email"].strip()
        try:
            account = Account.objects.select_related("role").get(email=email_input)
            verify = (
                VerifyAccount.objects.filter(user=account)
                .order_by("-create_time")
                .first()
            )

            remaining_lock = _get_lockout_remaining_seconds(email_input, verify)
            if remaining_lock > 0:
                wait_mins = max(1, (remaining_lock + 59) // 60)
                return Response(
                    {
                        "message": (
                            f"Tài khoản đang tạm khóa do nhập sai mật khẩu quá nhiều lần. "
                            f"Vui lòng thử lại sau {wait_mins} phút."
                        )
                    },
                    status=status.HTTP_429_TOO_MANY_REQUESTS,
                )

            if not check_password(serializer.validated_data["password"], account.password):
                locked_for = _record_failed_login(email_input, account, verify)
                if locked_for > 0:
                    wait_mins = max(1, (locked_for + 59) // 60)
                    return Response(
                        {
                            "message": (
                                f"Bạn đã nhập sai mật khẩu quá nhiều lần. "
                                f"Tài khoản tạm khóa trong {wait_mins} phút để bảo vệ an toàn."
                            )
                        },
                        status=status.HTTP_429_TOO_MANY_REQUESTS,
                    )
                return Response(
                    {"message": "Invalid Email or Password"},
                    status=status.HTTP_401_UNAUTHORIZED,
                )

            _clear_failed_logins(email_input, verify)
            is_admin = _is_admin_account(account)

            if verify and verify.verify_status == VerifyAccount.VerifyStatus.LOCKED:
                return Response(
                    {
                        "message": (
                            "Tài khoản của bạn đã bị Quản trị viên tạm khóa. "
                            "Vui lòng liên hệ hỗ trợ để được mở khóa."
                        )
                    },
                    status=status.HTTP_403_FORBIDDEN,
                )

            if not is_admin and (not verify or verify.verify_status == VerifyAccount.VerifyStatus.UNVERIFIED):
                return Response(
                    {"message": "Account is not verified."},
                    status=status.HTTP_403_FORBIDDEN,
                )

            access, refresh, role_code = _issue_account_tokens(account)

            return Response(
                {
                    "message": "Login Success",
                    "user_id": account.user_id,
                    "email": account.email,
                    "role": role_code,
                    "access": access,
                    "refresh": refresh,
                },
                status=status.HTTP_200_OK,
            )

        except Account.DoesNotExist:
            remaining_lock = _get_lockout_remaining_seconds(email_input, None)
            if remaining_lock > 0:
                wait_mins = max(1, (remaining_lock + 59) // 60)
                return Response(
                    {
                        "message": (
                            f"Tài khoản đang tạm khóa do nhập sai mật khẩu quá nhiều lần. "
                            f"Vui lòng thử lại sau {wait_mins} phút."
                        )
                    },
                    status=status.HTTP_429_TOO_MANY_REQUESTS,
                )
            _record_failed_login(email_input, None, None)
            return Response(
                {"message": "Invalid Email or Password"},
                status=status.HTTP_401_UNAUTHORIZED,
            )
        except Exception as e:
            logger.exception("LoginView unexpected error")
            return Response(
                _server_error_payload("Internal Server Error", e),
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )


class TokenRefreshAccountView(APIView):

    authentication_classes = []
    permission_classes = []
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "auth_refresh"

    @swagger_auto_schema(
        tags=["Auth"],
        operation_summary="Refresh JWT Access Token",
        operation_description="Exchange a valid refresh token for a fresh sliding access & refresh token pair containing email and role claims.",
        responses={200: "Token Refreshed", 400: "Validation Error", 401: "Invalid Token"},
    )
    def post(self, request):
        raw_refresh = str(request.data.get("refresh") or "").strip()
        if not raw_refresh:
            return Response(
                {"message": "Refresh token is required."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        try:
            refresh = RefreshToken(raw_refresh)
            user_id = refresh.get("user_id")
            account = Account.objects.select_related("role").get(user_id=user_id)
            if is_account_locked(account):
                return Response(
                    {"message": "Tài khoản của bạn đã bị Quản trị viên tạm khóa."},
                    status=status.HTTP_403_FORBIDDEN,
                )
            token_fp = refresh.get("pw_fp")
            if token_fp and token_fp != account_password_fingerprint(account):
                return Response(
                    {"message": "Phiên đăng nhập đã bị thu hồi do mật khẩu thay đổi."},
                    status=status.HTTP_401_UNAUTHORIZED,
                )
            access, next_refresh, role_code = _issue_account_tokens(account)
            return Response(
                {
                    "message": "Token Refreshed",
                    "user_id": account.user_id,
                    "email": account.email,
                    "role": role_code,
                    "access": access,
                    "refresh": next_refresh,
                },
                status=status.HTTP_200_OK,
            )
        except (TokenError, Account.DoesNotExist):
            return Response(
                {"message": "Invalid or expired refresh token."},
                status=status.HTTP_401_UNAUTHORIZED,
            )
        except Exception as e:
            logger.exception("TokenRefreshAccountView unexpected error")
            return Response(
                _server_error_payload("Internal Server Error", e),
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )


class RegisterView(APIView):

    authentication_classes = []
    permission_classes = []
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "auth_otp"

    @swagger_auto_schema(
        tags=["Auth"],
        operation_summary="Register",
        operation_description="Register account",
        request_body=RegisterSerializer,
        responses={
            200: "Register Success",
            400: "Validation Error",
            401: "Unauthorized",
            403: "Forbidden",
            404: "Not Found",
            500: "Internal Server Error",
            503: "Service Unavailable",
        },
    )
    def post(self, request):

        serializer = RegisterSerializer(data=request.data)

        if not serializer.is_valid():
            return Response(
                {"message": "Validation Error", "errors": serializer.errors},
                status=status.HTTP_400_BAD_REQUEST,
            )

        try:
            account = Account.objects.create(
                email=serializer.validated_data["email"],
                password=make_password(serializer.validated_data["password"]),
                role=RoleAccount.objects.get(role_code=RoleAccount.RoleCode.USER),
            )

            verify = MailService.send_verify_email(account)

            payload = {
                "message": "Register Success",
                "user_id": account.user_id,
                "email": account.email,
                "verify_id": verify.verify_id,
            }
            if getattr(settings, "DEBUG", False) and "console" in str(
                getattr(settings, "EMAIL_BACKEND", "")
            ).lower():
                payload["dev_verify_code"] = verify.verify_code

            return Response(payload, status=status.HTTP_200_OK)

        except Exception as e:
            logger.exception("Accounts API unexpected error")
            return Response(
                _server_error_payload("Internal Server Error", e),
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )


class SendVerifyCodeView(APIView):

    authentication_classes = []
    permission_classes = []
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "auth_otp"

    @swagger_auto_schema(
        tags=["Auth"],
        operation_summary="Send Verify Code",
        operation_description="Send a 6-digit verification code to the registered email.",
        request_body=SendVerifyCodeSerializer,
        responses={
            200: "Verification Code Sent",
            400: "Validation Error",
            401: "Unauthorized",
            403: "Forbidden",
            404: "Account Not Found",
            500: "Internal Server Error",
            503: "Service Unavailable",
        },
    )
    def post(self, request):

        serializer = SendVerifyCodeSerializer(data=request.data)

        if not serializer.is_valid():
            return Response(
                {"message": "Validation Error", "errors": serializer.errors},
                status=status.HTTP_400_BAD_REQUEST,
            )

        try:
            account = serializer.account
            if _is_admin_account(account):
                return Response(
                    {
                        "message": (
                            "Tài khoản Quản trị viên không hỗ trợ đặt lại mật khẩu qua web. "
                            "Vui lòng sử dụng lệnh CLI trên máy chủ."
                        )
                    },
                    status=status.HTTP_403_FORBIDDEN,
                )
            if is_account_locked(account):
                return Response(
                    {
                        "message": (
                            "Tài khoản này đang bị tạm khóa. "
                            "Vui lòng liên hệ Quản trị viên để được mở khóa."
                        )
                    },
                    status=status.HTTP_403_FORBIDDEN,
                )
            verify = MailService.send_verify_email(account)

            payload = {
                "message": "Verification code sent successfully.",
                "verify_id": verify.verify_id,
                "user_id": account.user_id,
                "email": account.email,
                "verify_status": verify.verify_status,
                "create_time": verify.create_time,
                "verify_time": verify.verify_time,
                "lock_time": verify.lock_time,
                "expire_at": VerifyCodeService.get_expire_at(verify),
                "expire_minutes": VerifyCodeService.get_expire_minutes(),
            }
            if getattr(settings, "DEBUG", False) and "console" in str(
                getattr(settings, "EMAIL_BACKEND", "")
            ).lower():
                payload["verify_code"] = verify.verify_code

            return Response(payload, status=status.HTTP_200_OK)

        except Exception as e:
            logger.exception("Accounts API unexpected error")
            return Response(
                _server_error_payload("Internal Server Error", e),
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )


class CheckVerifyCodeView(APIView):

    authentication_classes = []
    permission_classes = []
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "auth_otp"

    @swagger_auto_schema(
        tags=["Auth"],
        operation_summary="Check Verify Code Expiry",
        operation_description="Check whether a 6-digit verification code is still valid or expired.",
        request_body=VerifyCodeSerializer,
        responses={
            200: "Verification code checked successfully.",
            400: "Validation Error",
            401: "Unauthorized",
            403: "Forbidden",
            404: "Not Found",
            500: "Internal Server Error",
            503: "Service Unavailable",
        },
    )
    def post(self, request):

        serializer = VerifyCodeSerializer(data=request.data)

        if not serializer.is_valid():
            return Response(
                {"message": "Validation Error", "errors": serializer.errors},
                status=status.HTTP_400_BAD_REQUEST,
            )

        try:
            result = VerifyCodeService.check_code(
                email=serializer.validated_data["email"],
                verify_code=serializer.validated_data["verify_code"],
            )
        except Exception as e:
            logger.exception("Accounts verification service error")
            return Response(
                _server_error_payload("Service Unavailable", e),
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )

        if not result["exists"]:
            return Response(
                {"message": result["message"]},
                status=status.HTTP_404_NOT_FOUND,
            )

        return Response(
            {
                "message": result["message"],
                "verify_status": result["verify_status"],
                "is_valid": result["is_valid"],
                "is_expired": result["is_expired"],
                "created_at": result["created_at"],
                "expire_at": result["expire_at"],
                "expire_minutes": VerifyCodeService.get_expire_minutes(),
            },
            status=status.HTTP_200_OK,
        )


class ConfirmVerifyCodeView(APIView):

    authentication_classes = []
    permission_classes = []
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "auth_otp"

    @swagger_auto_schema(
        tags=["Auth"],
        operation_summary="Confirm Verify Code",
        operation_description="Confirm the 6-digit verification code and mark the account as VERIFIED when it is correct and not expired.",
        request_body=VerifyCodeSerializer,
        responses={
            200: "Verification code confirmed successfully.",
            400: "Validation Error",
            401: "Unauthorized",
            403: "Forbidden",
            404: "Not Found",
            500: "Internal Server Error",
            503: "Service Unavailable",
        },
    )
    def post(self, request):

        serializer = VerifyCodeSerializer(data=request.data)

        if not serializer.is_valid():
            return Response(
                {"message": "Validation Error", "errors": serializer.errors},
                status=status.HTTP_400_BAD_REQUEST,
            )

        target_account = Account.objects.select_related("role").filter(
            email=serializer.validated_data["email"]
        ).first()
        if target_account and is_account_locked(target_account):
            return Response(
                {
                    "message": (
                        "Tài khoản này đang bị tạm khóa. "
                        "Vui lòng liên hệ Quản trị viên để được mở khóa."
                    )
                },
                status=status.HTTP_403_FORBIDDEN,
            )

        try:
            result = VerifyCodeService.confirm_code(
                email=serializer.validated_data["email"],
                verify_code=serializer.validated_data["verify_code"],
            )
        except Exception as e:
            logger.exception("Accounts verification service error")
            return Response(
                _server_error_payload("Service Unavailable", e),
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )

        if not result["exists"]:
            return Response(
                {"message": result["message"]},
                status=status.HTTP_404_NOT_FOUND,
            )

        if not result.get("confirmed", False):
            return Response(
                {
                    "message": result["message"],
                    "data": {
                        "is_expired": result.get("is_expired", False),
                        "verify_status": result.get("verify_status"),
                    },
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        return Response(
            {
                "message": result["message"],
                "verify_status": result["verify_status"],
                "verify_time": result.get("verify_time"),
            },
            status=status.HTTP_200_OK,
        )


class ValidateVerifyCodeView(APIView):

    authentication_classes = []
    permission_classes = []
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "auth_otp"

    @swagger_auto_schema(
        tags=["Auth"],
        operation_summary="Validate Verify Code",
        operation_description="Validate the 6-digit verification code without changing verify_status.",
        request_body=VerifyCodeSerializer,
        responses={
            200: "Verification code validated successfully.",
            400: "Validation Error",
            401: "Unauthorized",
            403: "Forbidden",
            404: "Not Found",
            500: "Internal Server Error",
            503: "Service Unavailable",
        },
    )
    def post(self, request):

        serializer = VerifyCodeSerializer(data=request.data)

        if not serializer.is_valid():
            return Response(
                {"message": "Validation Error", "errors": serializer.errors},
                status=status.HTTP_400_BAD_REQUEST,
            )

        target_account = Account.objects.select_related("role").filter(
            email=serializer.validated_data["email"]
        ).first()
        if _is_admin_account(target_account):
            return Response(
                {
                    "message": (
                        "Tài khoản Quản trị viên không hỗ trợ đặt lại mật khẩu qua web. "
                        "Vui lòng sử dụng lệnh CLI trên máy chủ."
                    )
                },
                status=status.HTTP_403_FORBIDDEN,
            )
        if target_account and is_account_locked(target_account):
            return Response(
                {
                    "message": (
                        "Tài khoản này đang bị tạm khóa. "
                        "Vui lòng liên hệ Quản trị viên để được mở khóa."
                    )
                },
                status=status.HTTP_403_FORBIDDEN,
            )

        try:
            result = VerifyCodeService.validate_code(
                email=serializer.validated_data["email"],
                verify_code=serializer.validated_data["verify_code"],
            )
        except Exception as e:
            logger.exception("Accounts verification service error")
            return Response(
                _server_error_payload("Service Unavailable", e),
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )

        if not result["exists"]:
            return Response(
                {"message": result["message"]},
                status=status.HTTP_404_NOT_FOUND,
            )

        return Response(
            {
                "message": result["message"],
                "verify_status": result["verify_status"],
                "is_valid": result["is_valid"],
                "is_expired": result["is_expired"],
                "created_at": result["created_at"],
                "expire_at": result["expire_at"],
                "expire_minutes": VerifyCodeService.get_expire_minutes(),
            },
            status=status.HTTP_200_OK,
        )


class ResetPasswordView(APIView):

    authentication_classes = []
    permission_classes = []
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "auth_otp"

    @swagger_auto_schema(
        tags=["Auth"],
        operation_summary="Reset Password",
        operation_description="Set a new password without needing the old password.",
        request_body=ResetPasswordRequestSerializer,
        responses={
            200: "Reset Password Success",
            400: "Validation Error",
            401: "Unauthorized",
            403: "Forbidden",
            404: "Not Found",
            500: "Internal Server Error",
            503: "Service Unavailable",
        },
    )
    def post(self, request):

        serializer = ResetPasswordRequestSerializer(data=request.data)

        if not serializer.is_valid():
            return Response(
                {"message": "Validation Error", "errors": serializer.errors},
                status=status.HTTP_400_BAD_REQUEST,
            )

        target_account = Account.objects.select_related("role").filter(
            email=serializer.validated_data["email"]
        ).first()
        if _is_admin_account(target_account):
            return Response(
                {
                    "message": (
                        "Tài khoản Quản trị viên không hỗ trợ đặt lại mật khẩu qua web. "
                        "Vui lòng sử dụng lệnh CLI trên máy chủ."
                    )
                },
                status=status.HTTP_403_FORBIDDEN,
            )
        if target_account and is_account_locked(target_account):
            return Response(
                {
                    "message": (
                        "Tài khoản này đang bị tạm khóa. "
                        "Vui lòng liên hệ Quản trị viên để được mở khóa."
                    )
                },
                status=status.HTTP_403_FORBIDDEN,
            )

        try:
            result = VerifyCodeService.reset_password(
                email=serializer.validated_data["email"],
                verify_code=serializer.validated_data["verify_code"],
                new_password=serializer.validated_data["new_password"],
            )
        except Exception as e:
            logger.exception("Accounts verification service error")
            return Response(
                _server_error_payload("Service Unavailable", e),
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )

        if not result["exists"]:
            return Response(
                {"message": result["message"]},
                status=status.HTTP_404_NOT_FOUND,
            )

        if not result.get("reset", False):
            return Response(
                {
                    "message": result["message"],
                    "data": {
                        "is_expired": result.get("is_expired", False),
                        "verify_status": result.get("verify_status"),
                    },
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        return Response(
            {
                "message": result["message"],
                "email": result["email"],
                "user_id": result["user_id"],
            },
            status=status.HTTP_200_OK,
        )


class AccountMeView(APIView):

    permission_classes = [IsAdminOrUserRole]

    @swagger_auto_schema(
        tags=["Auth"],
        operation_summary="Current Account Profile",
        operation_description="Return profile metadata of the currently authenticated account.",
        responses={200: "Profile retrieved successfully.", 401: "Unauthorized"},
    )
    def get(self, request):
        account = request.user
        latest_verify = (
            VerifyAccount.objects.filter(user=account)
            .order_by("-create_time")
            .first()
        )
        verify_status = (
            VerifyAccount.VerifyStatus.VERIFIED
            if account.role and account.role.role_code == RoleAccount.RoleCode.ADMIN
            else (latest_verify.verify_status if latest_verify else None)
        )
        return Response(
            {
                "message": "Profile retrieved successfully.",
                "data": UserDisplaySerializer(
                    {
                        "user_id": account.user_id,
                        "email": account.email,
                        "role_id": account.role.role_id if account.role else None,
                        "role_code": account.role.role_code if account.role else None,
                        "role_name": account.role.role_name if account.role else None,
                        "verify_status": verify_status,
                        "create_time": account.create_time,
                        "update_time": account.update_time,
                    }
                ).data,
            },
            status=status.HTTP_200_OK,
        )


class ChangePasswordView(APIView):

    permission_classes = [IsAdminOrUserRole]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "auth_login"

    @swagger_auto_schema(
        tags=["Auth"],
        operation_summary="Change Password",
        operation_description="Change password for the currently authenticated account after verifying current password.",
        request_body=ChangePasswordSerializer,
        responses={
            200: "Password changed successfully.",
            400: "Validation Error",
            401: "Unauthorized",
            500: "Internal Server Error",
        },
    )
    def post(self, request):
        serializer = ChangePasswordSerializer(data=request.data)
        if not serializer.is_valid():
            return Response(
                {"message": "Validation Error", "errors": serializer.errors},
                status=status.HTTP_400_BAD_REQUEST,
            )

        try:
            account = request.user
            if _is_admin_account(account) and not getattr(
                settings, "ALLOW_ADMIN_WEB_PASSWORD_CHANGE", False
            ):
                return Response(
                    {
                        "message": (
                            "Đổi mật khẩu Quản trị viên qua giao diện web đã bị khóa để bảo vệ hệ thống. "
                            "Vui lòng đổi mật khẩu trực tiếp trên máy chủ bằng lệnh manage_admin."
                        )
                    },
                    status=status.HTTP_403_FORBIDDEN,
                )

            current_password = serializer.validated_data["current_password"]
            new_password = serializer.validated_data["new_password"]

            if not check_password(current_password, account.password):
                return Response(
                    {"message": "Current password is incorrect."},
                    status=status.HTTP_400_BAD_REQUEST,
                )

            if check_password(new_password, account.password):
                return Response(
                    {"message": "New password must be different from the current password."},
                    status=status.HTTP_400_BAD_REQUEST,
                )

            account.password = make_password(new_password)
            account.save(update_fields=["password", "update_time"])
            access, refresh, role_code = _issue_account_tokens(account)

            return Response(
                {
                    "message": "Password changed successfully.",
                    "user_id": account.user_id,
                    "email": account.email,
                    "role": role_code,
                    "access": access,
                    "refresh": refresh,
                    "update_time": account.update_time,
                },
                status=status.HTTP_200_OK,
            )
        except Exception as e:
            logger.exception("ChangePasswordView unexpected error")
            return Response(
                _server_error_payload("Internal Server Error", e),
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )


class AdminUserListView(APIView):

    permission_classes = [IsAdminRole]

    @swagger_auto_schema(
        tags=["Admin"],
        operation_summary="List Users",
        operation_description="Display user data.",
        responses={
            200: "User data retrieved successfully.",
            400: "Bad Request",
            401: "Unauthorized",
            403: "Forbidden",
            404: "Not Found",
            500: "Internal Server Error",
            503: "Service Unavailable",
        },
    )
    def get(self, request):

        try:
            accounts = Account.objects.select_related("role").order_by("user_id")
            data = [
                self._serialize_user(account)
                for account in accounts
            ]

            return Response(
                {
                    "message": "User data retrieved successfully.",
                    "data": data,
                },
                status=status.HTTP_200_OK,
            )

        except Exception as e:
            logger.exception("Accounts API unexpected error")
            return Response(
                _server_error_payload("Internal Server Error", e),
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )

    def _serialize_user(self, account):

        latest_verify = (
            VerifyAccount.objects.filter(user=account)
            .order_by("-create_time")
            .first()
        )
        locked = bool(
            latest_verify and latest_verify.verify_status == VerifyAccount.VerifyStatus.LOCKED
        )
        if locked:
            verify_status = VerifyAccount.VerifyStatus.LOCKED
        elif account.role and account.role.role_code == RoleAccount.RoleCode.ADMIN:
            verify_status = VerifyAccount.VerifyStatus.VERIFIED
        else:
            verify_status = latest_verify.verify_status if latest_verify else None

        return UserDisplaySerializer(
            {
                "user_id": account.user_id,
                "email": account.email,
                "role_id": account.role.role_id if account.role else None,
                "role_code": account.role.role_code if account.role else None,
                "role_name": account.role.role_name if account.role else None,
                "verify_status": verify_status,
                "is_locked": locked,
                "create_time": account.create_time,
                "update_time": account.update_time,
            }
        ).data


class AdminUpdateUserRoleView(APIView):

    permission_classes = [IsAdminRole]

    @swagger_auto_schema(
        tags=["Admin"],
        operation_summary="Update User Role",
        operation_description="Update the role of a user by user_id.",
        request_body=AdminUpdateUserRoleSerializer,
        responses={
            200: "User role updated successfully.",
            400: "Validation Error",
            404: "Not Found",
            500: "Internal Server Error",
        },
    )
    def post(self, request):

        serializer = AdminUpdateUserRoleSerializer(data=request.data)

        if not serializer.is_valid():
            return Response(
                {"message": "Validation Error", "errors": serializer.errors},
                status=status.HTTP_400_BAD_REQUEST,
            )

        try:
            account = serializer.account
            role = RoleAccount.objects.get(
                role_code=serializer.validated_data["role_code"]
            )

            if _is_admin_account(account) and role.role_code != RoleAccount.RoleCode.ADMIN:
                if account.user_id == request.user.user_id:
                    return Response(
                        {"message": "Không thể tự hạ quyền Quản trị viên của chính mình."},
                        status=status.HTTP_400_BAD_REQUEST,
                    )
                admin_count = Account.objects.filter(
                    role__role_code=RoleAccount.RoleCode.ADMIN
                ).count()
                if admin_count <= 1:
                    return Response(
                        {"message": "Hệ thống phải giữ lại ít nhất một tài khoản Quản trị viên."},
                        status=status.HTTP_400_BAD_REQUEST,
                    )

            account.role = role
            account.save(update_fields=["role", "update_time"])

            latest_verify = (
                VerifyAccount.objects.filter(user=account)
                .order_by("-create_time")
                .first()
            )

            verify_status = (
                VerifyAccount.VerifyStatus.VERIFIED
                if role.role_code == RoleAccount.RoleCode.ADMIN
                else (latest_verify.verify_status if latest_verify else None)
            )

            return Response(
                {
                    "message": "User role updated successfully.",
                    "data": {
                        "user_id": account.user_id,
                        "email": account.email,
                        "role_id": role.role_id,
                        "role_code": role.role_code,
                        "role_name": role.role_name,
                        "verify_status": verify_status,
                        "is_locked": bool(
                            latest_verify and latest_verify.verify_status == VerifyAccount.VerifyStatus.LOCKED
                        ),
                        "create_time": account.create_time,
                        "update_time": account.update_time,
                    },
                },
                status=status.HTTP_200_OK,
            )

        except Account.DoesNotExist:
            return Response(
                {"message": "Account not found."},
                status=status.HTTP_404_NOT_FOUND,
            )

        except RoleAccount.DoesNotExist:
            return Response(
                {"message": "Role not found."},
                status=status.HTTP_404_NOT_FOUND,
            )

        except Exception as e:
            logger.exception("Accounts API unexpected error")
            return Response(
                _server_error_payload("Internal Server Error", e),
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )


class AdminUpdateUserLockView(APIView):

    permission_classes = [IsAdminRole]

    @swagger_auto_schema(
        tags=["Admin"],
        operation_summary="Lock or Unlock User Account",
        operation_description="Lock or unlock a non-admin user account by user_id.",
        request_body=AdminUpdateUserLockSerializer,
        responses={
            200: "Account lock status updated successfully.",
            400: "Validation Error",
            404: "Not Found",
            500: "Internal Server Error",
        },
    )
    def post(self, request):

        serializer = AdminUpdateUserLockSerializer(data=request.data)

        if not serializer.is_valid():
            return Response(
                {"message": "Validation Error", "errors": serializer.errors},
                status=status.HTTP_400_BAD_REQUEST,
            )

        try:
            account = serializer.account
            locked = bool(serializer.validated_data["locked"])

            if locked:
                if account.user_id == request.user.user_id:
                    return Response(
                        {"message": "Không thể tự khóa tài khoản của chính mình."},
                        status=status.HTTP_400_BAD_REQUEST,
                    )
                if _is_admin_account(account):
                    return Response(
                        {"message": "Không thể khóa tài khoản Quản trị viên qua giao diện web."},
                        status=status.HTTP_400_BAD_REQUEST,
                    )

            latest_verify = (
                VerifyAccount.objects.filter(user=account)
                .order_by("-create_time")
                .first()
            )
            now = timezone.now()

            if locked:
                if latest_verify:
                    # Preserve prior VERIFIED state via verify_time so unlocking restores it accurately
                    if (
                        latest_verify.verify_status == VerifyAccount.VerifyStatus.VERIFIED
                        and latest_verify.verify_time is None
                    ):
                        latest_verify.verify_time = now
                    latest_verify.verify_status = VerifyAccount.VerifyStatus.LOCKED
                    latest_verify.lock_time = now
                    latest_verify.save(update_fields=["verify_status", "verify_time", "lock_time"])
                else:
                    latest_verify = VerifyAccount.objects.create(
                        user=account,
                        verify_code="000000",
                        verify_status=VerifyAccount.VerifyStatus.LOCKED,
                        lock_time=now,
                    )
            else:
                if latest_verify:
                    if latest_verify.verify_status == VerifyAccount.VerifyStatus.LOCKED:
                        restored_status = (
                            VerifyAccount.VerifyStatus.VERIFIED
                            if latest_verify.verify_time is not None
                            else VerifyAccount.VerifyStatus.UNVERIFIED
                        )
                        latest_verify.verify_status = restored_status
                    latest_verify.lock_time = None
                    latest_verify.save(update_fields=["verify_status", "lock_time"])
                _clear_failed_logins(account.email, latest_verify)

            account.save(update_fields=["update_time"])

            verify_status = (
                VerifyAccount.VerifyStatus.LOCKED
                if locked
                else (
                    VerifyAccount.VerifyStatus.VERIFIED
                    if _is_admin_account(account)
                    else (latest_verify.verify_status if latest_verify else None)
                )
            )

            return Response(
                {
                    "message": "Đã khóa tài khoản thành công." if locked else "Đã mở khóa tài khoản thành công.",
                    "data": UserDisplaySerializer(
                        {
                            "user_id": account.user_id,
                            "email": account.email,
                            "role_id": account.role.role_id if account.role else None,
                            "role_code": account.role.role_code if account.role else None,
                            "role_name": account.role.role_name if account.role else None,
                            "verify_status": verify_status,
                            "is_locked": locked,
                            "create_time": account.create_time,
                            "update_time": account.update_time,
                        }
                    ).data,
                },
                status=status.HTTP_200_OK,
            )

        except Exception as e:
            logger.exception("AdminUpdateUserLockView unexpected error")
            return Response(
                _server_error_payload("Internal Server Error", e),
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )
