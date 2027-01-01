from __future__ import annotations

from typing import Any

import pytest

from app.api.routes import reports


PDF_GENERATORS = [
    (
        "build_due_diligence_pdf",
        "app.services.pdf.due_diligence_pdf_service",
        "build_due_diligence_pdf",
        (7,),
        {"db": object()},
    ),
    (
        "build_verification_pdf",
        "app.services.pdf.verification_pdf_service",
        "build_verification_pdf",
        (8,),
        {"db": object()},
    ),
    (
        "build_audit_pdf",
        "app.services.pdf.audit_pdf_service",
        "build_audit_pdf",
        (9,),
        {"db": object()},
    ),
    (
        "build_allocator_pdf",
        "app.services.pdf.allocator_pdf_service",
        "build_allocator_pdf",
        (10,),
        {"db": object()},
    ),
    (
        "build_investigation_pdf",
        "app.services.pdf.investigation_pdf_service",
        "build_investigation_pdf",
        (11,),
        {"db": object()},
    ),
    (
        "build_executive_pdf",
        "app.services.pdf.executive_pdf_service",
        "build_executive_pdf",
        (12,),
        {"db": object()},
    ),
    (
        "generate_volume_1_pdf",
        "app.services.pdf.guidebooks.volume_1.volume_1_pdf_service",
        "generate_volume_1_pdf",
        (),
        {},
    ),
    (
        "generate_volume_2_pdf",
        "app.services.pdf.guidebooks.volume_2.volume_2_pdf_service",
        "generate_volume_2_pdf",
        (),
        {},
    ),
    (
        "generate_volume_3_pdf",
        "app.services.pdf.guidebooks.volume_3.volume_3_pdf_service",
        "generate_volume_3_pdf",
        (),
        {},
    ),
    (
        "generate_volume_4_pdf",
        "app.services.pdf.guidebooks.volume_4.volume_4_pdf_service",
        "generate_volume_4_pdf",
        (),
        {},
    ),
]


@pytest.mark.parametrize(
    ("wrapper_name", "module_path", "function_name", "args", "kwargs"),
    PDF_GENERATORS,
)
def test_pdf_generator_wrapper_loads_target_only_when_called(
    monkeypatch: pytest.MonkeyPatch,
    wrapper_name: str,
    module_path: str,
    function_name: str,
    args: tuple[Any, ...],
    kwargs: dict[str, Any],
) -> None:
    calls: list[tuple[str, str, tuple[Any, ...], dict[str, Any]]] = []

    def fake_call(
        target_module: str,
        target_function: str,
        *target_args: Any,
        **target_kwargs: Any,
    ) -> str:
        calls.append(
            (target_module, target_function, target_args, target_kwargs)
        )
        return "generated"

    monkeypatch.setattr(reports, "_call_pdf_generator", fake_call)
    wrapper = getattr(reports, wrapper_name)

    result = wrapper(*args, **kwargs)

    assert result == "generated"
    assert calls == [(module_path, function_name, args, kwargs)]
