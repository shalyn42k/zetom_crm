# claude
"""Way back in when nobody in the CRM can help.

An administrator's password and 2FA are changed only by a superuser, and a
running installation has none: it is retired once the system is set up. So
both steps live here, for whoever can run commands on the server.

    manage.py admin_access restore <login>               new password, 2FA from scratch
    manage.py admin_access restore <login> --make-admin  the same + the administrator role
    manage.py admin_access retire <login>                switch a superuser off

Every run is written to the Activity Log; restore also mails the account's owner.
"""
from getpass import getpass

from axes.utils import reset as reset_login_failures
from django.contrib.auth import get_user_model, password_validation
from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import translation
from django.utils.translation import gettext
from django_otp.plugins.otp_static.models import StaticDevice
from django_otp.plugins.otp_totp.models import TOTPDevice

from crm.notification.services import mail_service
from crm.users.models import Role, UserProfile
from crm.users.services.deactivation import deactivate_user, restore_access
from crm.users.services.hierarchy import user_level

User = get_user_model()


class Command(BaseCommand):
    help = "Give an administrator access back (restore) or switch a superuser off (retire)."

    def add_arguments(self, parser):
        parser.add_argument("action", choices=["restore", "retire"])
        parser.add_argument("login")
        parser.add_argument("--make-admin", action="store_true", help="restore: also give the administrator role")

    def handle(self, *args, action, login, make_admin, **options):
        user = User.objects.filter(username=login).first()
        if user is None:
            raise CommandError(f'No user "{login}".')
        if action == "restore":
            self._restore(user, make_admin)
        else:
            self._retire(user)

    def _restore(self, user, make_admin):
        profile, _created = UserProfile.objects.get_or_create(user=user)
        admin_role = Role.objects.get(code="admin")
        in_crm = not user.is_superuser and user_level(user) < admin_role.level  # an administrator can help
        if in_crm and not make_admin:
            raise CommandError(
                f'"{user.username}" is below the administrators: one of them can help in the CRM; '
                "to appoint them, add --make-admin."
            )
        was_active = user.is_active
        password = self._ask_password(user)
        with transaction.atomic():
            if make_admin:
                profile.role = admin_role
                profile.save(update_fields=["role"])
            restore_access(user, password)
        reset_login_failures(username=user.username)
        records = []
        if user.email:
            with translation.override("pl"):
                records = mail_service.send_to_staff(
                    subject=gettext("Zetom CRM: access to your account was restored"),
                    body=gettext(
                        "The password of your account was changed on the server and two-factor authentication "
                        "was reset. If you didn't ask for this, contact the administrator right away."
                    ),
                    recipients=[user.email],
                )
        self.stdout.write(self.style.SUCCESS(
            f'"{user.username}" can log in with the new password and will set up 2FA again. '
            "Log in right away: until then the password alone is enough."
        ))
        if not was_active:
            self.stdout.write(self.style.WARNING("The account was switched off; it is on again."))
        if not mail_service.was_sent(records):
            self.stdout.write(self.style.WARNING("The e-mail about it was not sent: tell them yourself."))

    def _ask_password(self, user):
        password = getpass("New password: ")
        if password != getpass("New password (again): "):
            raise CommandError("The passwords don't match. Nothing was changed.")
        try:
            password_validation.validate_password(password, user)
        except ValidationError as exc:
            raise CommandError(" ".join(exc.messages) + " Nothing was changed.") from exc
        return password

    def _retire(self, user):
        if not user.is_superuser:
            raise CommandError(f'"{user.username}" is not a superuser.')
        ready = User.objects.filter(
            is_active=True, profile__role__code="admin", totpdevice__confirmed=True,
        ).exclude(pk=user.pk).distinct().count()
        if not ready:
            raise CommandError(
                "No other active administrator has logged in and set up 2FA yet: nobody could run the CRM."
            )
        with transaction.atomic():
            deactivate_user(user, actor=user)
            user.is_superuser = False
            user.save(update_fields=["is_superuser"])
            TOTPDevice.objects.filter(user=user).delete()
            StaticDevice.objects.filter(user=user).delete()
        self.stdout.write(self.style.SUCCESS(f'"{user.username}" is switched off; their history stays.'))
        if ready == 1:
            self.stdout.write(self.style.WARNING("Only one administrator is left. Two are safer."))
