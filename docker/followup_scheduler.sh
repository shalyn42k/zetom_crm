#!/bin/sh
set -eu

INTERVAL="${FOLLOWUP_REMINDERS_INTERVAL_SECONDS:-60}"

case "$INTERVAL" in
  ''|*[!0-9]*)
    echo "Invalid FOLLOWUP_REMINDERS_INTERVAL_SECONDS='$INTERVAL', fallback to 60"
    INTERVAL=60
    ;;
esac

if [ "$INTERVAL" -lt 10 ]; then
  INTERVAL=10
fi

# The scheduler does not run migrations (SKIP_DJANGO_INIT=1); web does at
# start. Wait until the database has every migration, so the first run on a
# new database does not fail on missing tables.
# The last line of the check's output says why (unapplied migrations, no
# database, bad settings).
until check_out=$(python manage.py migrate --check 2>&1); do
  echo "Waiting for migrations to be applied: $(printf '%s\n' "$check_out" | tail -n 1)"
  sleep 5
done

echo "Follow-up scheduler started (interval=${INTERVAL}s)"

# A failed run is reported in the log, and the loop goes on.
while true; do
  if python manage.py create_followup_reminders; then
    :
  else
    echo "create_followup_reminders failed (exit $?)" >&2
  fi
  sleep "$INTERVAL"
done
