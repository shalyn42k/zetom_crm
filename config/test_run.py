# claude — some checks (2FA, login lockout) are off while `manage.py test`
# runs. Only the command itself counts: a stray "test" among the arguments of
# any other process must not switch them off.
import sys


def is_test_run():
    return sys.argv[1:2] == ["test"]
