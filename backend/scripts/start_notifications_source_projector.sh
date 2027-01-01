#!/usr/bin/env bash
set -euo pipefail

export TTL_DATABASE_SERVICE="notifications_source_projector"

# Run the deployment preflight while the source projector is explicitly disabled.
export TTL_NOTIFICATIONS_SOURCE_PROJECTOR_ENABLED="false"
python -m app.scripts.preflight_notifications_source_projector

# Only after every read-only role, RLS, TLS and function-contract check passes,
# enable the in-app source projector process. This worker does not dispatch email.
export TTL_NOTIFICATIONS_SOURCE_PROJECTOR_ENABLED="true"
exec python -m app.scripts.run_notifications_source_projector
