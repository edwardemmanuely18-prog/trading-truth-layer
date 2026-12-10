from datetime import date
from types import SimpleNamespace
from sqlalchemy import create_engine, select, Table, Column, Integer, BigInteger
from app.core.db import Base
from app.services.market_environment.context.context_resolver import claim_period_observation_filter
from app.services.market_environment.models.observation import MarketEnvironmentObservation
from app.services.market_environment.normalization.vintages import latest_available_observations


def test_claim_window_includes_reference_period_or_release_vintage_in_scope():
    engine=create_engine("sqlite://")
    # The fixture uses an isolated SQLite schema; stub only the three pre-existing TTL FK targets.
    if "workspaces" not in Base.metadata.tables:
        Table("workspaces",Base.metadata,Column("id",Integer,primary_key=True))
    if "users" not in Base.metadata.tables:
        Table("users",Base.metadata,Column("id",Integer,primary_key=True))
    if "ucs_claims" not in Base.metadata.tables:
        Table("ucs_claims",Base.metadata,Column("id",BigInteger,primary_key=True))
    table_names=(
        "workspaces", "users", "market_environment_sources", "market_environment_dimensions", "market_environment_datasets",
        "market_environment_series", "market_environment_releases", "market_environment_acquisition_runs",
        "market_environment_observations",
    )
    Base.metadata.create_all(engine,tables=[Base.metadata.tables[name] for name in table_names])
    observations=MarketEnvironmentObservation.__table__
    with engine.begin() as conn:
        conn.execute(observations.insert(),[
            {"id":1,"series_id":"s1","observation_period_start":date(2026,10,10),"vintage_date":None,"released_at":None,
             "temporal_availability_basis":"UNKNOWN","revision_number":1,"source_value_hash":"a"*64,
             "canonical_observation_key":"1"*64,"is_current":True,"raw_payload":{}},
            {"id":2,"series_id":"s1","observation_period_start":date(2026,9,1),"vintage_date":date(2026,10,15),"released_at":None,
             "temporal_availability_basis":"SOURCE_VINTAGE","revision_number":1,"source_value_hash":"b"*64,
             "canonical_observation_key":"2"*64,"is_current":True,"raw_payload":{}},
            {"id":3,"series_id":"s1","observation_period_start":date(2026,10,20),"vintage_date":date(2026,11,2),"released_at":None,
             "temporal_availability_basis":"SOURCE_VINTAGE","revision_number":1,"source_value_hash":"c"*64,
             "canonical_observation_key":"3"*64,"is_current":True,"raw_payload":{}},
        ])
        predicate,_=claim_period_observation_filter(date(2026,10,1),date(2026,10,31))
        rows=conn.execute(select(observations).where(predicate)).mappings().all()

    assert len(rows)==3  # candidates include the after-period vintage so the PIT filter can count it
    candidates=[SimpleNamespace(
        id=row["id"],series_id="s1",observation_period_start=row["observation_period_start"],
        vintage_date=row["vintage_date"],released_at=row["released_at"],
        temporal_availability_basis=row["temporal_availability_basis"],revision_number=row["revision_number"],
    ) for row in rows]
    eligible,counts=latest_available_observations(candidates,date(2026,10,31))
    assert {item.observation_period_start for item in eligible}=={date(2026,9,1)}
    assert counts["unknown"]==1
    assert counts["future"]==1
