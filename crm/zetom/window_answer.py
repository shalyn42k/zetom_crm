# claude
"""An action opened from a window (static/js/dialog.js, `data-json`) answers
into that window: a refusal keeps the window and everything typed in it."""

from functools import wraps

from django.contrib import messages
from django.http import HttpResponseForbidden, JsonResponse

# claude — for a message that is no error, yet the action was not done
REFUSED = "refused"


# claude
def window_answer(view):
    """Leaves an ordinary request alone. To a window the same action answers
    {ok, error, url}: its error messages go into the window instead of the
    next page, the other ones wait for that page as usual. `url` is where the
    action would have sent the browser."""

    @wraps(view)
    def wrapped(self, request, *args, **kwargs):
        if (
            request.method != "POST"
            or request.headers.get("X-Requested-With") != "XMLHttpRequest"
        ):
            return view(self, request, *args, **kwargs)
        waiting = len(list(messages.get_messages(request)))  # left by earlier pages
        response = view(self, request, *args, **kwargs)
        errors = []
        # reading empties the queue, so everything that is not ours goes back
        for number, message in enumerate(list(messages.get_messages(request))):
            if number >= waiting and (
                message.level >= messages.ERROR or message.extra_tags == REFUSED
            ):
                errors.append(str(message.message))
            else:
                messages.add_message(
                    request, message.level, message.message, message.extra_tags
                )
        if isinstance(response, HttpResponseForbidden):
            return JsonResponse(
                {"ok": False, "error": response.content.decode()}, status=403
            )
        url = response.headers.get("Location", "")
        if errors:
            return JsonResponse({"ok": False, "error": " ".join(errors), "url": url})
        if url:
            return JsonResponse({"ok": True, "url": url})
        return response

    return wrapped
