from datetime import timedelta
from unittest.mock import patch

from django.contrib.auth.hashers import check_password, make_password
from django.utils import timezone
from rest_framework import status
from rest_framework.test import APITestCase

from .models import Account
from .models import VerifyAccount


class AccountAuthTests(APITestCase):

    def setUp(self):

        self.register_url = "/api/accounts/auth/register/"
        self.login_url = "/api/accounts/auth/login/"
        self.send_verify_url = "/api/accounts/auth/send-verify-code/"
        self.check_verify_url = "/api/accounts/auth/check-verify-code/"
        self.confirm_verify_url = "/api/accounts/auth/confirm-verify-code/"
        self.validate_verify_url = "/api/accounts/auth/validate-verify-code/"
        self.reset_password_url = "/api/accounts/auth/reset-password/"

        self.email = "vu784512000@gmail.com"
        self.password = "OldPass@123"
        self.new_password = "NewPass@123"

        self.account = Account.objects.create(
            email=self.email,
            password="test-password",
        )

    def _create_verify_account(
        self,
        *,
        code="123456",
        minutes_ago=0,
        status_value=VerifyAccount.VerifyStatus.UNVERIFIED,
        verify_time=None,
        lock_time=None,
    ):

        verify = VerifyAccount.objects.create(
            user=self.account,
            verify_code=code,
            verify_status=status_value,
            verify_time=verify_time,
            lock_time=lock_time,
        )

        if minutes_ago:
            VerifyAccount.objects.filter(
                verify_id=verify.verify_id
            ).update(
                create_time=timezone.now() - timedelta(minutes=minutes_ago)
            )
            verify.refresh_from_db()

        return verify

    @patch("apps.accounts.services.EmailValidationService.validate", return_value=True)
    @patch("apps.accounts.services.MailService.send_verify_email")
    def test_register_success(self, mock_send_verify_email, mock_validate):

        mock_verify = VerifyAccount(
            verify_id=1,
            user=self.account,
            verify_code="654321",
            verify_status=VerifyAccount.VerifyStatus.UNVERIFIED,
        )
        mock_send_verify_email.return_value = mock_verify

        response = self.client.post(
            self.register_url,
            {
                "email": "newuser@gmail.com",
                "password": "StrongPass@123",
                "confirm_password": "StrongPass@123",
            },
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["message"], "Register Success")
        self.assertTrue(Account.objects.filter(email="newuser@gmail.com").exists())

    @patch("apps.accounts.services.EmailValidationService.validate", return_value=False)
    def test_register_invalid_email(self, mock_validate):

        response = self.client.post(
            self.register_url,
            {
                "email": "fake@gmail.com",
                "password": "StrongPass@123",
                "confirm_password": "StrongPass@123",
            },
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(
            response.data["errors"]["email"][0],
            "This email address is invalid.",
        )

    def test_login_success(self):

        self.account.password = make_password(self.password)
        self.account.save(update_fields=["password"])
        self._create_verify_account(status_value=VerifyAccount.VerifyStatus.VERIFIED)

        response = self.client.post(
            self.login_url,
            {"email": self.email, "password": self.password},
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["email"], self.email)
        self.assertEqual(response.data["role"], "USER")

        refresh_res = self.client.post(
            "/api/accounts/auth/refresh/",
            {"refresh": response.data["refresh"]},
            format="json",
        )
        self.assertEqual(refresh_res.status_code, status.HTTP_200_OK)
        self.assertEqual(refresh_res.data["email"], self.email)
        self.assertEqual(refresh_res.data["role"], "USER")
        self.assertTrue(bool(refresh_res.data["access"]))
        self.assertTrue(bool(refresh_res.data["refresh"]))
        self.assertNotEqual(refresh_res.data["refresh"], response.data["refresh"])

        # Sliding refresh token can be chained seamlessly without forcing re-login
        second_refresh = self.client.post(
            "/api/accounts/auth/refresh/",
            {"refresh": refresh_res.data["refresh"]},
            format="json",
        )
        self.assertEqual(second_refresh.status_code, status.HTTP_200_OK)
        self.assertTrue(bool(second_refresh.data["access"]))

        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {response.data['access']}")
        self.assertEqual(self.client.get("/api/accounts/admin/users/").status_code, status.HTTP_403_FORBIDDEN)
        self.assertEqual(
            self.client.post(
                "/api/accounts/admin/users/update-role/",
                {"user_id": self.account.user_id, "role_code": "ADMIN"},
            ).status_code,
            status.HTTP_403_FORBIDDEN,
        )

    def test_admin_endpoints_require_admin_role(self):
        from apps.roles_permissions.models import RoleAccount
        from rest_framework_simplejwt.tokens import RefreshToken

        users_url = "/api/accounts/admin/users/"
        update_url = "/api/accounts/admin/users/update-role/"
        self.assertEqual(self.client.get(users_url).status_code, status.HTTP_401_UNAUTHORIZED)
        self.assertEqual(
            self.client.post(update_url, {"user_id": self.account.user_id, "role_code": "ADMIN"}).status_code,
            status.HTTP_401_UNAUTHORIZED,
        )

        admin = Account.objects.create(
            email="admin@example.com",
            password=make_password("StrongPass@123"),
            role=RoleAccount.objects.get(role_code="ADMIN"),
        )
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {RefreshToken.for_user(admin).access_token}")
        self.assertEqual(self.client.get(users_url).status_code, status.HTTP_200_OK)
        self.assertEqual(
            self.client.post(update_url, {"user_id": self.account.user_id, "role_code": "ADMIN"}).status_code,
            status.HTTP_200_OK,
        )

    @patch("apps.accounts.services.MailService.send_verify_email")
    def test_send_verify_code_reuses_existing_record(self, mock_send_verify_email):

        verify = self._create_verify_account(code="111111")
        mock_send_verify_email.return_value = verify

        response = self.client.post(
            self.send_verify_url,
            {
                "email": self.email,
            },
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["message"], "Verification code sent successfully.")
        self.assertEqual(
            VerifyAccount.objects.filter(user=self.account).count(),
            1,
        )

    def test_validate_verify_code_success(self):

        verify = self._create_verify_account(code="222222", minutes_ago=1)

        response = self.client.post(
            self.validate_verify_url,
            {
                "email": self.email,
                "verify_code": verify.verify_code,
            },
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertTrue(response.data["is_valid"])
        self.assertFalse(response.data["is_expired"])

    def test_validate_verify_code_expired(self):

        verify = self._create_verify_account(code="333333", minutes_ago=11)

        response = self.client.post(
            self.validate_verify_url,
            {
                "email": self.email,
                "verify_code": verify.verify_code,
            },
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertFalse(response.data["is_valid"])
        self.assertTrue(response.data["is_expired"])

    def test_confirm_verify_code_success(self):

        verify = self._create_verify_account(code="444444", minutes_ago=1)

        response = self.client.post(
            self.confirm_verify_url,
            {
                "email": self.email,
                "verify_code": verify.verify_code,
            },
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        verify.refresh_from_db()
        self.assertEqual(
            verify.verify_status,
            VerifyAccount.VerifyStatus.VERIFIED,
        )
        self.assertIsNotNone(verify.verify_time)

    def test_reset_password_success(self):

        verify = self._create_verify_account(code="555555", minutes_ago=1)

        response = self.client.post(
            self.reset_password_url,
            {
                "email": self.email,
                "verify_code": verify.verify_code,
                "new_password": self.new_password,
                "confirm_new_password": self.new_password,
            },
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.account.refresh_from_db()
        self.assertTrue(
            check_password(self.new_password, self.account.password)
        )

        # Consumed OTP cannot be replayed a second time
        replay = self.client.post(
            self.reset_password_url,
            {
                "email": self.email,
                "verify_code": verify.verify_code,
                "new_password": "AnotherPass@123",
                "confirm_new_password": "AnotherPass@123",
            },
            format="json",
        )
        self.assertIn(replay.status_code, (status.HTTP_400_BAD_REQUEST, status.HTTP_404_NOT_FOUND))

    def test_reset_password_expired_code(self):

        verify = self._create_verify_account(code="666666", minutes_ago=11)

        response = self.client.post(
            self.reset_password_url,
            {
                "email": self.email,
                "verify_code": verify.verify_code,
                "new_password": self.new_password,
                "confirm_new_password": self.new_password,
            },
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(
            response.data["message"],
            "Verification code has expired.",
        )

    def test_account_me_and_change_password(self):
        me_url = "/api/accounts/auth/me/"
        change_url = "/api/accounts/auth/change-password/"

        # Unauthenticated requests rejected
        self.assertEqual(self.client.get(me_url).status_code, status.HTTP_401_UNAUTHORIZED)
        self.assertEqual(self.client.post(change_url, {}, format="json").status_code, status.HTTP_401_UNAUTHORIZED)

        # Hash password, verify & login to obtain Bearer token
        self.account.password = make_password(self.password)
        self.account.save(update_fields=["password"])
        VerifyAccount.objects.create(
            user=self.account,
            verify_code="999999",
            verify_status=VerifyAccount.VerifyStatus.VERIFIED,
        )
        login_res = self.client.post(
            "/api/accounts/auth/login/",
            {"email": self.email, "password": self.password},
            format="json",
        )
        self.assertEqual(login_res.status_code, status.HTTP_200_OK)
        headers = {"HTTP_AUTHORIZATION": f"Bearer {login_res.data['access']}"}

        # GET /auth/me/ returns current account profile
        me_res = self.client.get(me_url, **headers)
        self.assertEqual(me_res.status_code, status.HTTP_200_OK)
        self.assertEqual(me_res.data["data"]["email"], self.email)
        self.assertEqual(me_res.data["data"]["verify_status"], VerifyAccount.VerifyStatus.VERIFIED)

        # Wrong current password rejected
        wrong_res = self.client.post(
            change_url,
            {
                "current_password": "WrongPassword@1",
                "new_password": self.new_password,
                "confirm_new_password": self.new_password,
            },
            format="json",
            **headers,
        )
        self.assertEqual(wrong_res.status_code, status.HTTP_400_BAD_REQUEST)

        # Same password rejected
        same_res = self.client.post(
            change_url,
            {
                "current_password": self.password,
                "new_password": self.password,
                "confirm_new_password": self.password,
            },
            format="json",
            **headers,
        )
        self.assertEqual(same_res.status_code, status.HTTP_400_BAD_REQUEST)

        # Valid password change succeeds and persists, revoking old tokens and issuing fresh ones
        ok_res = self.client.post(
            change_url,
            {
                "current_password": self.password,
                "new_password": self.new_password,
                "confirm_new_password": self.new_password,
            },
            format="json",
            **headers,
        )
        self.assertEqual(ok_res.status_code, status.HTTP_200_OK)
        self.assertTrue(bool(ok_res.data.get("access")))
        self.assertTrue(bool(ok_res.data.get("refresh")))
        self.account.refresh_from_db()
        self.assertTrue(check_password(self.new_password, self.account.password))

        # Old token & refresh token are immediately revoked after password change
        self.assertEqual(self.client.get(me_url, **headers).status_code, status.HTTP_401_UNAUTHORIZED)
        old_refresh_res = self.client.post(
            "/api/accounts/auth/refresh/",
            {"refresh": login_res.data["refresh"]},
            format="json",
        )
        self.assertEqual(old_refresh_res.status_code, status.HTTP_401_UNAUTHORIZED)

        # Fresh token returned from change-password works immediately
        fresh_headers = {"HTTP_AUTHORIZATION": f"Bearer {ok_res.data['access']}"}
        self.assertEqual(self.client.get(me_url, **fresh_headers).status_code, status.HTTP_200_OK)

    def test_admin_security_hardening_and_cli_rotation(self):
        from django.core.management import call_command
        from apps.roles_permissions.models import RoleAccount

        admin = Account.objects.create(
            email="sec-admin@example.com",
            password=make_password("AdminPass@123"),
            role=RoleAccount.objects.get(role_code="ADMIN"),
        )
        login_res = self.client.post(
            self.login_url,
            {"email": admin.email, "password": "AdminPass@123"},
            format="json",
        )
        self.assertEqual(login_res.status_code, status.HTTP_200_OK)
        admin_headers = {"HTTP_AUTHORIZATION": f"Bearer {login_res.data['access']}"}

        # Public forgot-password / OTP reset is blocked for ADMIN accounts
        self.assertEqual(
            self.client.post(self.send_verify_url, {"email": admin.email}, format="json").status_code,
            status.HTTP_403_FORBIDDEN,
        )
        self.assertEqual(
            self.client.post(
                self.reset_password_url,
                {
                    "email": admin.email,
                    "verify_code": "123456",
                    "new_password": "HijackPass@123",
                    "confirm_new_password": "HijackPass@123",
                },
                format="json",
            ).status_code,
            status.HTTP_403_FORBIDDEN,
        )

        # Web password change for ADMIN is blocked by default
        self.assertEqual(
            self.client.post(
                "/api/accounts/auth/change-password/",
                {
                    "current_password": "AdminPass@123",
                    "new_password": "HijackPass@123",
                    "confirm_new_password": "HijackPass@123",
                },
                format="json",
                **admin_headers,
            ).status_code,
            status.HTTP_403_FORBIDDEN,
        )

        # Admin cannot self-demote
        self.assertEqual(
            self.client.post(
                "/api/accounts/admin/users/update-role/",
                {"user_id": admin.user_id, "role_code": "USER"},
                format="json",
                **admin_headers,
            ).status_code,
            status.HTTP_400_BAD_REQUEST,
        )

        # Rotating password via server CLI immediately revokes all existing tokens
        call_command("manage_admin", email=admin.email, password="NewCliAdmin#2026")
        self.assertEqual(
            self.client.get("/api/accounts/auth/me/", **admin_headers).status_code,
            status.HTTP_401_UNAUTHORIZED,
        )
        self.assertEqual(
            self.client.post(
                "/api/accounts/auth/refresh/",
                {"refresh": login_res.data["refresh"]},
                format="json",
            ).status_code,
            status.HTTP_401_UNAUTHORIZED,
        )

    def test_login_brute_force_lockout_and_cli_unlock(self):
        from django.core.cache import cache
        from django.core.management import call_command

        cache.clear()
        self.account.password = make_password(self.password)
        self.account.save(update_fields=["password"])
        self._create_verify_account(status_value=VerifyAccount.VerifyStatus.VERIFIED)

        # 4 wrong passwords -> 401; 5th wrong password -> 429 lockout
        for i in range(4):
            r = self.client.post(
                self.login_url,
                {"email": self.email, "password": f"WrongPass@{i}"},
                format="json",
            )
            self.assertEqual(r.status_code, status.HTTP_401_UNAUTHORIZED)

        r5 = self.client.post(
            self.login_url,
            {"email": self.email, "password": "WrongPass@5"},
            format="json",
        )
        self.assertEqual(r5.status_code, status.HTTP_429_TOO_MANY_REQUESTS)

        # Even correct password is rejected while locked
        blocked = self.client.post(
            self.login_url,
            {"email": self.email, "password": self.password},
            format="json",
        )
        self.assertEqual(blocked.status_code, status.HTTP_429_TOO_MANY_REQUESTS)

        # CLI unlock restores login immediately
        call_command("manage_admin", unlock=self.email)
        ok = self.client.post(
            self.login_url,
            {"email": self.email, "password": self.password},
            format="json",
        )
        self.assertEqual(ok.status_code, status.HTTP_200_OK)

    def test_admin_lock_and_unlock_user_account(self):
        from apps.roles_permissions.models import RoleAccount

        self.account.password = make_password(self.password)
        self.account.save(update_fields=["password"])
        self._create_verify_account(
            status_value=VerifyAccount.VerifyStatus.VERIFIED,
            verify_time=timezone.now(),
        )

        # User logs in normally before lock
        user_login = self.client.post(
            self.login_url,
            {"email": self.email, "password": self.password},
            format="json",
        )
        self.assertEqual(user_login.status_code, status.HTTP_200_OK)
        user_headers = {"HTTP_AUTHORIZATION": f"Bearer {user_login.data['access']}"}
        user_refresh = user_login.data["refresh"]

        # Create admin and sign in
        admin = Account.objects.create(
            email="lock-admin@example.com",
            password=make_password("StrongAdmin@123"),
            role=RoleAccount.objects.get(role_code="ADMIN"),
        )
        admin_login = self.client.post(
            self.login_url,
            {"email": admin.email, "password": "StrongAdmin@123"},
            format="json",
        )
        self.assertEqual(admin_login.status_code, status.HTTP_200_OK)
        admin_headers = {"HTTP_AUTHORIZATION": f"Bearer {admin_login.data['access']}"}

        lock_url = "/api/accounts/admin/users/update-lock/"

        # Regular user cannot call lock endpoint
        self.assertEqual(
            self.client.post(
                lock_url,
                {"user_id": self.account.user_id, "locked": True},
                format="json",
                **user_headers,
            ).status_code,
            status.HTTP_403_FORBIDDEN,
        )

        # Admin cannot lock self
        self.assertEqual(
            self.client.post(
                lock_url,
                {"user_id": admin.user_id, "locked": True},
                format="json",
                **admin_headers,
            ).status_code,
            status.HTTP_400_BAD_REQUEST,
        )

        # Admin locks regular user -> returns is_locked=True & verify_status=LOCKED
        locked_res = self.client.post(
            lock_url,
            {"user_id": self.account.user_id, "locked": True, "reason": "Vi phạm điều khoản"},
            format="json",
            **admin_headers,
        )
        self.assertEqual(locked_res.status_code, status.HTTP_200_OK)
        self.assertTrue(locked_res.data["data"]["is_locked"])
        self.assertEqual(locked_res.data["data"]["verify_status"], VerifyAccount.VerifyStatus.LOCKED)

        # Locked user is blocked from login, existing JWT API, refresh token, and OTP reset
        self.assertEqual(
            self.client.post(
                self.login_url,
                {"email": self.email, "password": self.password},
                format="json",
            ).status_code,
            status.HTTP_403_FORBIDDEN,
        )
        self.assertEqual(
            self.client.get("/api/accounts/auth/me/", **user_headers).status_code,
            status.HTTP_401_UNAUTHORIZED,
        )
        self.assertEqual(
            self.client.post(
                "/api/accounts/auth/refresh/",
                {"refresh": user_refresh},
                format="json",
            ).status_code,
            status.HTTP_403_FORBIDDEN,
        )
        self.assertEqual(
            self.client.post(
                self.send_verify_url,
                {"email": self.email},
                format="json",
            ).status_code,
            status.HTTP_403_FORBIDDEN,
        )

        # Admin unlocks user -> restores VERIFIED status & user can log in and call APIs again
        unlocked_res = self.client.post(
            lock_url,
            {"user_id": self.account.user_id, "locked": False},
            format="json",
            **admin_headers,
        )
        self.assertEqual(unlocked_res.status_code, status.HTTP_200_OK)
        self.assertFalse(unlocked_res.data["data"]["is_locked"])
        self.assertEqual(unlocked_res.data["data"]["verify_status"], VerifyAccount.VerifyStatus.VERIFIED)

        relogin = self.client.post(
            self.login_url,
            {"email": self.email, "password": self.password},
            format="json",
        )
        self.assertEqual(relogin.status_code, status.HTTP_200_OK)
        self.assertEqual(
            self.client.get(
                "/api/accounts/auth/me/",
                HTTP_AUTHORIZATION=f"Bearer {relogin.data['access']}",
            ).status_code,
            status.HTTP_200_OK,
        )

    def test_healthz_endpoint(self):
        for url in ("/healthz", "/healthz/"):
            res = self.client.get(url, HTTP_X_REQUEST_ID="django-trace-42")
            self.assertEqual(res.status_code, status.HTTP_200_OK)
            self.assertEqual(res.headers.get("X-Request-ID"), "django-trace-42")
            self.assertIn("X-Response-Time-Ms", res.headers)
            data = res.json()
            self.assertEqual(data["status"], "ok")
            self.assertEqual(data["service"], "accounts")
            self.assertEqual(data["database"], "ok")
            self.assertIn("observability", data)

    def test_accounts_json_formatter_redacts_secrets(self):
        import json
        import logging
        from config.observability import AccountsJsonFormatter

        fmt = AccountsJsonFormatter()
        logger = logging.getLogger("accounts.test")
        rec = logger.makeRecord(
            logger.name,
            logging.INFO,
            __file__,
            1,
            "Auth event",
            (),
            None,
            extra={"password": "Secret@123", "verify_code": "123456", "safe": "ok"},
        )
        parsed = json.loads(fmt.format(rec))
        self.assertEqual(parsed["service"], "accounts")
        self.assertEqual(parsed["password"], "[REDACTED]")
        self.assertEqual(parsed["verify_code"], "[REDACTED]")
        self.assertEqual(parsed["safe"], "ok")
