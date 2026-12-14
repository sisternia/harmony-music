from django.urls import path

from .views import (
    AccountMeView,
    AdminUpdateUserLockView,
    AdminUserListView,
    AdminUpdateUserRoleView,
    ChangePasswordView,
    CheckVerifyCodeView,
    ConfirmVerifyCodeView,
    LoginView,
    RegisterView,
    ResetPasswordView,
    SendVerifyCodeView,
    TokenRefreshAccountView,
    ValidateVerifyCodeView,
)

urlpatterns = [
    path(
        "auth/register/",
        RegisterView.as_view(),
        name="register",
    ),

    path(
        "auth/login/",
        LoginView.as_view(),
        name="login",
    ),

    path(
        "auth/refresh/",
        TokenRefreshAccountView.as_view(),
        name="token_refresh",
    ),

    path(
        "auth/send-verify-code/",
        SendVerifyCodeView.as_view(),
        name="send_verify_code",
    ),

    path(
        "auth/check-verify-code/",
        CheckVerifyCodeView.as_view(),
        name="check_verify_code",
    ),

    path(
        "auth/confirm-verify-code/",
        ConfirmVerifyCodeView.as_view(),
        name="confirm_verify_code",
    ),

    path(
        "auth/validate-verify-code/",
        ValidateVerifyCodeView.as_view(),
        name="validate_verify_code",
    ),

    path(
        "auth/reset-password/",
        ResetPasswordView.as_view(),
        name="reset_password",
    ),

    path(
        "auth/me/",
        AccountMeView.as_view(),
        name="account_me",
    ),

    path(
        "auth/change-password/",
        ChangePasswordView.as_view(),
        name="change_password",
    ),

    path(
        "admin/users/",
        AdminUserListView.as_view(),
        name="admin_users",
    ),

    path(
        "admin/users/update-role/",
        AdminUpdateUserRoleView.as_view(),
        name="admin_update_user_role",
    ),

    path(
        "admin/users/update-lock/",
        AdminUpdateUserLockView.as_view(),
        name="admin_update_user_lock",
    ),
]
