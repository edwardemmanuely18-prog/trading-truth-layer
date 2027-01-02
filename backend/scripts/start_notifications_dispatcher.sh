#!/usr/bin/env bash
set -euo pipefail

export TTL_DATABASE_SERVICE="notifications_dispatcher"

# The deployment preflight must observe the worker as disabled. It verifies
# role identity, TLS, grants, connection limits and provider configuration.
export TTL_NOTIFICATIONS_DISPATCHER_ENABLED="false"
python -m app.services.notifications_v2.dispatcher.deployment_preflight

# A provisioned worker can remain idle until a separate activation gate is
# deliberately changed in Render. It does not claim queue items while idle.
if [[ "${TTL_NOTIFICATIONS_DISPATCHER_ACTIVATE:-false}" != "true" ]]; then
    echo "NOTIFICATIONS_DISPATCHER_ACTIVATION=DISABLED"
    exec sleep infinity
fi

export TTL_NOTIFICATIONS_DISPATCHER_ENABLED="true"
exec python -m app.scripts.run_notifications_dispatcher
