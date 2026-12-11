from sqlalchemy import (
    Column,
    Integer,
    String,
    ForeignKey,
    DateTime,
    Index,
    text,
)
from sqlalchemy.sql import func

from app.core.db import Base


class BrokerAccount(Base):

    __tablename__ = "broker_accounts"

    id = Column(
        Integer,
        primary_key=True,
        index=True,
    )

    # Canonical identity is workspace-scoped and independent of the connection
    # used to discover or access the external account. The first connection_id
    # remains as a compatibility/primary provenance pointer; additional links
    # are represented by BrokerAccountConnectionLinkV2.
    workspace_id = Column(
        Integer,
        ForeignKey("workspaces.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )

    identity_provider = Column(String(64), nullable=False)
    identity_server = Column(String(128), nullable=False, default="")
    identity_account_id = Column(String(128), nullable=False)
    identity_environment = Column(String(32), nullable=False, default="unknown")
    lifecycle_revision = Column(Integer, nullable=False, default=1)

    connection_id = Column(
        Integer,
        ForeignKey(
            "broker_connections.id"
        ),
        nullable=False,
        index=True,
    )

    broker_account_id = Column(
        String,
        nullable=False,
        index=True,
    )

    account_name = Column(
        String,
        nullable=True,
    )

    environment = Column(
        String,
        nullable=True,
    )

    currency = Column(
        String,
        nullable=True,
    )

    status = Column(
        String,
        nullable=False,
        default="active",
    )

    __table_args__ = (
        Index(
            "uq_broker_accounts_canonical_identity_v2",
            "workspace_id",
            "identity_provider",
            "identity_server",
            "identity_account_id",
            "identity_environment",
            unique=True,
        ),
    )

class BrokerAccountConnectionLinkV2(Base):
    """Append-preserving association between a canonical account and a connection.

    Ended links are retained. Rediscovery after an ended link creates a new row
    rather than reactivating or overwriting prior association history.
    """

    __tablename__ = "broker_account_connection_links_v2"

    id = Column(Integer, primary_key=True, index=True)
    broker_account_id = Column(
        Integer,
        ForeignKey("broker_accounts.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    connection_id = Column(
        Integer,
        ForeignKey("broker_connections.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    linked_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())
    ended_at = Column(DateTime(timezone=True), nullable=True)
    link_source = Column(String(48), nullable=False, default="account_discovery")

    __table_args__ = (
        Index(
            "uq_broker_account_connection_active_v2",
            "broker_account_id",
            "connection_id",
            unique=True,
            postgresql_where=text("ended_at IS NULL"),
            sqlite_where=text("ended_at IS NULL"),
        ),
    )
