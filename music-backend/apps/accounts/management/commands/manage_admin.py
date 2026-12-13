"""Server-side CLI for safely managing Administrator accounts.

Usage examples (inside accounts container or music-backend/):
  python manage.py manage_admin --list
  python manage.py manage_admin --email boss@private.vn --password 'Strong#Password2026'
  python manage.py manage_admin --rename-from admin@harmony-auralis.site --email boss@private.vn --password 'Strong#Password2026'
  python manage.py manage_admin --unlock boss@private.vn
"""

from django.contrib.auth.hashers import make_password
from django.core.cache import cache
from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from apps.accounts.models import Account, VerifyAccount
from apps.roles_permissions.models import RoleAccount


class Command(BaseCommand):
    help = "Create, rotate password, rename, unlock, or list ADMIN accounts safely via server CLI."

    def add_arguments(self, parser):
        parser.add_argument("--list", action="store_true", help="List all ADMIN accounts.")
        parser.add_argument("--email", type=str, help="Target ADMIN email address.")
        parser.add_argument(
            "--rename-from",
            type=str,
            help="Existing ADMIN email to rename to --email (optional).",
        )
        parser.add_argument("--password", type=str, help="New strong password (rotates hash & revokes old tokens).")
        parser.add_argument("--unlock", type=str, help="Clear brute-force lockout for the given email.")

    def handle(self, *args, **options):
        if options["list"]:
            admins = Account.objects.select_related("role").filter(
                role__role_code=RoleAccount.RoleCode.ADMIN
            ).order_by("user_id")
            if not admins.exists():
                self.stdout.write("No ADMIN accounts found.")
                return
            for acc in admins:
                self.stdout.write(f"ID={acc.user_id} | email={acc.email} | updated={acc.update_time}")
            return

        if options["unlock"]:
            target = options["unlock"].strip().lower()
            cache.delete(f"auth_login_fail:{target}")
            cache.delete(f"auth_login_lock:{target}")
            acc = Account.objects.filter(email__iexact=target).first()
            if acc:
                VerifyAccount.objects.filter(user=acc).update(lock_time=None)
                self.stdout.write(self.style.SUCCESS(f"Unlocked account: {acc.email}"))
            else:
                self.stdout.write(self.style.WARNING(f"Cleared cache lock for {target} (account not found in DB)."))
            return

        email = (options.get("email") or "").strip().lower()
        rename_from = (options.get("rename_from") or "").strip().lower()
        password = options.get("password") or ""

        if not email:
            raise CommandError("Provide --email (or --list / --unlock <email>).")

        if password and len(password) < 10:
            raise CommandError("Admin password must be at least 10 characters long.")

        admin_role, _ = RoleAccount.objects.get_or_create(
            role_code=RoleAccount.RoleCode.ADMIN,
            defaults={"role_name": "Admin"},
        )

        account = None
        if rename_from:
            account = Account.objects.select_related("role").filter(email__iexact=rename_from).first()
            if account is None:
                raise CommandError(f"Source account not found: {rename_from}")
            if rename_from != email and Account.objects.filter(email__iexact=email).exists():
                raise CommandError(f"Destination email already exists: {email}")
            account.email = email
        else:
            account = Account.objects.select_related("role").filter(email__iexact=email).first()

        if account is None:
            if not password:
                raise CommandError("--password is required when creating a new ADMIN account.")
            account = Account.objects.create(
                email=email,
                password=make_password(password),
                role=admin_role,
            )
            action = "Created ADMIN account"
        else:
            update_fields = ["role", "update_time"]
            account.role = admin_role
            if rename_from:
                update_fields.append("email")
            if password:
                account.password = make_password(password)
                update_fields.append("password")
            account.save(update_fields=update_fields)
            action = "Updated ADMIN account"

        # Ensure verified & clear any prior lockouts
        verify = VerifyAccount.objects.filter(user=account).order_by("-create_time").first()
        if verify:
            verify.verify_status = VerifyAccount.VerifyStatus.VERIFIED
            verify.verify_time = verify.verify_time or timezone.now()
            verify.lock_time = None
            verify.save(update_fields=["verify_status", "verify_time", "lock_time"])
        else:
            VerifyAccount.objects.create(
                user=account,
                verify_code="000000",
                verify_status=VerifyAccount.VerifyStatus.VERIFIED,
                verify_time=timezone.now(),
            )

        for key_email in {email, rename_from}:
            if key_email:
                cache.delete(f"auth_login_fail:{key_email}")
                cache.delete(f"auth_login_lock:{key_email}")

        extra = " (password rotated — all previous tokens revoked)" if password else ""
        self.stdout.write(self.style.SUCCESS(f"{action}: ID={account.user_id} | {account.email}{extra}"))

