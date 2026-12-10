from datetime import datetime, timezone

from app.models.open_position import OpenPosition
from app.models.account_snapshot import (
    AccountSnapshot,
)

from app.services.broker_connectors.mt5_connector import (
    MT5Connector,
)
from app.core.temporal_values import parse_epoch_timestamp


def sync_mt5_positions(
    db,
    connection,
    credential,
):

    connector = MT5Connector(
        credential
    )

    positions = (
        connector.sync_positions()
    )

    db.query(OpenPosition).filter(
        OpenPosition.workspace_id
        == connection.workspace_id,
        OpenPosition.broker_connection_id
        == connection.id,
    ).delete()

    imported = 0

    for position in positions:

        side = "buy"

        if getattr(
            position,
            "type",
            0,
        ) == 1:
            side = "sell"

        opened_temporal = parse_epoch_timestamp(
            position.time,
            epoch_unit="seconds",
            source_system="MT5",
            field_name="MT5 position open time",
        )
        record = OpenPosition(
            workspace_id=
                connection.workspace_id,

            broker_connection_id=
                connection.id,

            position_id=
                str(position.ticket),

            symbol=
                position.symbol,

            side=
                side,

            volume=
                float(position.volume),

            open_price=
                float(position.price_open),

            current_price=
                float(position.price_current),

            floating_pnl=
                float(position.profit),

            opened_at=opened_temporal.storage_utc_naive,
            temporal_provenance={
                "schema_version": 1,
                "source_system": "MT5",
                "events": {"opened_at": opened_temporal.to_provenance()},
                "ingested_at_utc": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
            },
        )

        db.add(record)

        imported += 1

    db.commit()

    return {
        "success": True,
        "records_imported": imported,
        "records_detected": imported,
    }


def sync_mt5_account_state(
    db,
    connection,
    credential,
):

    connector = MT5Connector(
        credential
    )

    state = (
        connector.sync_account_state()
    )

    if not state:
        return {
            "success": False,
            "records_imported": 0,
        }

    snapshot = AccountSnapshot(
        workspace_id=
            connection.workspace_id,

        broker_connection_id=
            connection.id,

        balance=
            state["balance"],

        equity=
            state["equity"],

        margin=
            state["margin"],

        free_margin=
            state["free_margin"],

        leverage=
            state["leverage"],

        currency=
            state["currency"],
    )

    db.add(snapshot)

    db.commit()

    return {
        "success": True,
        "records_imported": 1,
        "records_detected": 1,
    }