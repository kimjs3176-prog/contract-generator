"""만든 HWPX 를 한글에서 열 수 있는지 python-hwpx 검증기로 확인."""
from __future__ import annotations


def verify(data: bytes) -> list[str]:
    """python-hwpx 검증기로 한글에서 열 수 있는 문서인지 확인한다. 문제가 없으면 빈 목록."""
    try:
        from hwpx import validate_editor_open_safety
    except ImportError:
        return []
    try:
        report = validate_editor_open_safety(data)
    except Exception as e:  # noqa: BLE001
        return [f"검증기 실행 실패: {e}"]
    if report.ok:
        return []
    issues = [str(i) for i in report.validate_package.issues] + [str(i) for i in report.validate_document.issues]
    issues += [str(e) for e in report.blocking_package_errors]
    if not report.reopen_ok:
        issues.append(f"다시 열기 실패: {report.reopen_error}")
    return issues or [report.summary if isinstance(report.summary, str) else "검증 경고"]
