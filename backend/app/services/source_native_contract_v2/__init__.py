"""Governed source-native evidence and metric contracts for TTL V2.

The contract separates observation inventory from semantic approval. Source
payloads can describe their own values, but source declarations never approve
a mapping, claim requirement, analytical domain, or verification result.
"""

from .contract import (
    CONTRACT_VERSION,
    DIMENSIONS,
    MappingRule,
    SourceNativeMappingCatalog,
    DEFAULT_SOURCE_NATIVE_MAPPING_CATALOG,
    build_source_metric_inventory,
    describe_source_metric,
    describe_source_native_record,
    build_source_native_record_inventory,
    evaluate_metric_fitness,
    metric_quantity_dimension,
    project_source_native_record,
    resolve_mapping,
)

__all__ = [
    "CONTRACT_VERSION",
    "DIMENSIONS",
    "MappingRule",
    "SourceNativeMappingCatalog",
    "DEFAULT_SOURCE_NATIVE_MAPPING_CATALOG",
    "build_source_metric_inventory",
    "describe_source_metric",
    "describe_source_native_record",
    "build_source_native_record_inventory",
    "evaluate_metric_fitness",
    "metric_quantity_dimension",
    "project_source_native_record",
    "resolve_mapping",
]
