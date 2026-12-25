# claude — limits for the website intake (POST /zetom/api/site-request/):
# body size, a per-address counter of wrong tokens, an hourly cap on accepted
# requests. No HTTP here: the view turns the answers into 413 / 429.
#
# The numbers are read on every call (not at import) so that settings
# overrides, including in tests, take effect.
import logging
from datetime import timedelta

from django.conf import settings
from django.core.cache import cache
from django.core.exceptions import RequestDataTooBig
from django.utils import timezone

from config.client_ip import get_client_ip
from crm.zetom.models import RequestNull, RequestSource

logger = logging.getLogger(__name__)

DEFAULT_MAX_BYTES = 32 * 1024
DEFAULT_MAX_BAD_TOKENS = 10
DEFAULT_MAX_PER_HOUR = 60
WINDOW_SECONDS = 3600
RETRY_AFTER = str(WINDOW_SECONDS)


def _limit(name, default):
    return getattr(settings, name, default)


def _bad_token_key(request):
    return f"site-intake-bad-token:{get_client_ip(request)}"


def _address_is_trusted():
    # Without the Cloudflare header every request comes from the tunnel
    # container, so one visitor would close the intake for everybody.
    return bool(getattr(settings, "TRUST_CF_CONNECTING_IP", False))


def body_too_large(request):
    limit = _limit("SITE_INTAKE_MAX_BYTES", DEFAULT_MAX_BYTES)
    try:
        length = int(request.META.get("CONTENT_LENGTH") or "")
    except ValueError:
        length = None
    if length is not None:
        return length > limit
    try:
        return len(request.body) > limit
    except RequestDataTooBig:
        return True


def address_blocked(request):
    if not _address_is_trusted():
        return False
    count = cache.get(_bad_token_key(request), 0)
    return count >= _limit("SITE_INTAKE_MAX_BAD_TOKENS", DEFAULT_MAX_BAD_TOKENS)


def register_bad_token(request):
    ip = get_client_ip(request)
    logger.warning("site intake: wrong token from %s", ip)
    if not _address_is_trusted():
        return
    key = _bad_token_key(request)
    cache.add(key, 0, WINDOW_SECONDS)
    try:
        cache.incr(key)
    except ValueError:
        # the entry expired between add and incr
        cache.set(key, 1, WINDOW_SECONDS)


def hourly_cap_reached():
    limit = _limit("SITE_INTAKE_MAX_PER_HOUR", DEFAULT_MAX_PER_HOUR)
    since = timezone.now() - timedelta(seconds=WINDOW_SECONDS)
    # all_objects: approved and deleted leads count too, else the cap is softer
    recent = RequestNull.all_objects.filter(
        source=RequestSource.SITE, created_at__gte=since
    ).count()
    if recent >= limit:
        logger.warning("site intake: hourly cap reached (%s in the last hour)", recent)
        return True
    return False
