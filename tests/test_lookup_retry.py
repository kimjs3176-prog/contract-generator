"""조회 요청: 일시 오류는 한 번 더, 키·사용량 문제는 바로 까닭을."""
import io
import urllib.error

import pytest

from contractgen import lookup


def _http(code):
    return urllib.error.HTTPError("http://x", code, "", {}, io.BytesIO())


def _run(monkeypatch, *results):
    calls = []

    def read(req):
        calls.append(req)
        r = results[len(calls) - 1]
        if isinstance(r, Exception):
            raise r
        return r
    monkeypatch.setattr(lookup, "_read", read)
    monkeypatch.setattr(lookup, "RETRY_WAIT", 0)
    try:
        return lookup._open("req"), len(calls)
    except lookup.LookupError as e:
        return str(e), len(calls)


@pytest.mark.parametrize("first", [_http(502), urllib.error.URLError("reset"), ConnectionResetError()])
def test_transient_error_is_retried_once(monkeypatch, first):
    assert _run(monkeypatch, first, b"ok") == (b"ok", 2)
    text, n = _run(monkeypatch, first, first)
    assert n == 2 and text


@pytest.mark.parametrize("err, word", [(_http(403), "인증키"), (_http(429), "너무 많이"), (TimeoutError(), "연결하지"),
                                       (urllib.error.URLError(TimeoutError()), "연결하지")])
def test_no_retry(monkeypatch, err, word):
    text, n = _run(monkeypatch, err)
    assert n == 1 and word in text


def test_quota_is_not_called_a_bad_key():
    xml = "<r><resultCode>{}</resultCode><resultMsg>{}</resultMsg></r>"
    with pytest.raises(lookup.LookupError, match="사용량"):
        lookup._xml_items(xml.format(22, "LIMITED NUMBER OF SERVICE REQUESTS EXCEEDS ERROR").encode())
    with pytest.raises(lookup.LookupError, match="인증키가"):
        lookup._xml_items(xml.format(30, "SERVICE KEY IS NOT REGISTERED ERROR").encode())
