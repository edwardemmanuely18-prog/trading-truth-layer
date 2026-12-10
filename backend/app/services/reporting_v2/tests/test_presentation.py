from enum import Enum

from app.services.reporting_v2.presentation import format_semantic_label


class ExampleCode(str, Enum):
    INTERNAL_REVIEWER = "INTERNAL_REVIEWER"


def test_formats_upper_and_lower_snake_case_semantic_codes():
    assert format_semantic_label("INSTITUTIONAL_INVESTIGATION_CENTRE") == "Institutional Investigation Centre"
    assert format_semantic_label("not_assessed") == "Not Assessed"
    assert format_semantic_label("PUBLIC_TRUST_LAYER") == "Public Trust Layer"


def test_preserves_known_institutional_acronyms():
    assert format_semantic_label("IIS") == "IIS"
    assert format_semantic_label("PTL") == "PTL"
    assert format_semantic_label("UTC") == "UTC"
    assert format_semantic_label("SHA") == "SHA"


def test_formats_enum_instances():
    assert format_semantic_label(ExampleCode.INTERNAL_REVIEWER) == "Internal Reviewer"


def test_preserves_mixed_case_free_text_and_opaque_identifiers():
    assert format_semantic_label("Evidence Registry") == "Evidence Registry"
    assert format_semantic_label("iis-source-001_f86ee6a74c") == "iis-source-001_f86ee6a74c"
    assert format_semantic_label("user_supplied narrative") == "user_supplied narrative"


def test_handles_none_and_blank_values():
    assert format_semantic_label(None) == ""
    assert format_semantic_label("  ") == ""
