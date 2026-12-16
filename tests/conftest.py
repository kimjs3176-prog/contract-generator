"""시험 공통 설정."""
import pytest


@pytest.fixture(autouse=True)
def _no_real_exit(monkeypatch):
    """업데이트의 '강제 종료 타이머'가 시험 도중 pytest 를 꺼 버리지 않게 — 끝내는 함수를 직접 준 호출만 통과시킨다."""
    from contractgen import updater
    real = updater.exit_soon

    def guarded(seconds=5.0, exit_=None):
        if exit_ is not None:
            real(seconds, exit_)
    monkeypatch.setattr(updater, "exit_soon", guarded)
