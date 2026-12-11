#!/bin/sh
# Checks the database (the corujao's atenadados), then hands over to the
# container's command. The tables are the corujao's: nothing is migrated here.
set -e
python -m db.check
exec "$@"
