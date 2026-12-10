import hashlib, json

def canonical_series_key(source_code: str, dataset_code: str, source_series_key: str) -> str:
    payload="|".join((source_code.strip().upper(),dataset_code.strip().upper(),source_series_key.strip()))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()

def observation_key(series_id: str, period_start: str, vintage_date: str | None) -> str:
    payload=f"{series_id}|{period_start}|{vintage_date or 'CURRENT'}"
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()

def value_hash(value_text: str | None, value: object) -> str:
    payload=json.dumps({"source_value_text":value_text,"value":str(value) if value is not None else None},sort_keys=True,separators=(",",":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()
