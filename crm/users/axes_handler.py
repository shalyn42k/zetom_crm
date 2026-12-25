# claude
"""Login limit per account, on top of the usual "5 failures per login + IP".

All failures for one login within the cool-off hour count together,
whatever address they come from. A browser its owner has already passed 2FA in is not held by this
second limit, so nobody can lock a person out of their own computer just by
guessing. Unlock by hand: `manage.py axes_reset_username <login>`.
"""
from axes.attempts import get_cool_off_threshold
from axes.handlers.database import AxesDatabaseHandler
from axes.helpers import get_client_username
from axes.models import AccessAttempt
from django.conf import settings
from django.contrib.auth import get_user_model
from django.db.models import Sum

from crm.users import otp_trust


# claude
class LoginLimitHandler(AxesDatabaseHandler):
    def is_locked(self, request, credentials=None):
        return super().is_locked(request, credentials) or self._account_locked(request, credentials)

    def _account_locked(self, request, credentials):
        username = get_client_username(request, credentials)
        if not username:
            return False
        failures = AccessAttempt.objects.filter(
            username=username, attempt_time__gte=get_cool_off_threshold(request),
        ).aggregate(total=Sum("failures_since_start"))["total"] or 0
        if failures < settings.LOGIN_FAILURES_PER_ACCOUNT:
            return False
        user = get_user_model().objects.filter(username=username).first()
        return user is None or not otp_trust.is_trusted(request, user)
