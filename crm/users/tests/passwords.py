# claude — passwords for tests: made up on every run, so no literal in the code
# looks like a leaked secret to scanners.
import secrets


def random_password():
    return f"T1-{secrets.token_urlsafe(12)}"
