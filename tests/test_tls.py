"""証明書の一覧（cfdbot/tls.py）と、つながらないときの道具の止まり方。このコンピューターの中だけの小さなサーバーで試す（外にはつながない）。"""

from __future__ import annotations

import http.server
import ipaddress
import ssl
import threading
import time
import urllib.error
import urllib.request
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone

import pytest

from cfdbot import crypto_live, edinet as ED, jquants as J, news, tls
from cfdbot.agents import collector

pytest.importorskip("cryptography")
certifi = pytest.importorskip("certifi")

from cryptography import x509  # noqa: E402
from cryptography.hazmat.primitives import hashes, serialization  # noqa: E402
from cryptography.hazmat.primitives.asymmetric import ec  # noqa: E402
from cryptography.x509.oid import NameOID  # noqa: E402

PEM, NOW = serialization.Encoding.PEM, datetime.now(timezone.utc)


def _name(text):
    return x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, text)])


def issuer(text):
    """作った発行元: （鍵、証明書）。"""
    key = ec.generate_private_key(ec.SECP256R1())
    ski = x509.SubjectKeyIdentifier.from_public_key(key.public_key())
    usage = x509.KeyUsage(digital_signature=True, content_commitment=False, key_encipherment=False, data_encipherment=False, key_agreement=False,
                          key_cert_sign=True, crl_sign=True, encipher_only=False, decipher_only=False)
    cert = (x509.CertificateBuilder().subject_name(_name(text)).issuer_name(_name(text)).public_key(key.public_key()).serial_number(x509.random_serial_number())
            .not_valid_before(NOW - timedelta(days=1)).not_valid_after(NOW + timedelta(days=30)).add_extension(x509.BasicConstraints(True, None), critical=True)
            .add_extension(usage, critical=True).add_extension(ski, critical=False).sign(key, hashes.SHA256()))
    return key, cert


def site(by, host="127.0.0.1"):
    """発行元 by が出した、サイトの証明書と鍵（1 つのファイルの中身）。"""
    key, name = ec.generate_private_key(ec.SECP256R1()), x509.IPAddress(ipaddress.ip_address(host)) if host[0].isdigit() else x509.DNSName(host)
    cert = (x509.CertificateBuilder().subject_name(_name("site")).issuer_name(by[1].subject).public_key(key.public_key()).serial_number(x509.random_serial_number())
            .not_valid_before(NOW - timedelta(days=1)).not_valid_after(NOW + timedelta(days=30)).add_extension(x509.SubjectAlternativeName([name]), critical=False)
            .add_extension(x509.BasicConstraints(False, None), critical=True)
            .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(by[0].public_key()), critical=False).sign(by[0], hashes.SHA256()))
    return cert.public_bytes(PEM) + key.private_bytes(PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())


@contextmanager
def server(reply, pem_file=None):
    """reply(handler) が返事を書く、小さなサーバー。pem_file があれば HTTPS。中で受けた回数を数える。"""
    asked = []

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            asked.append(self.path)
            reply(self)

        def log_message(self, *a):
            pass

    class Quiet(http.server.ThreadingHTTPServer):
        daemon_threads = True

        def handle_error(self, *a):                             # 相手が証明書を断ったときの記録は、出さない
            pass
    srv = Quiet(("127.0.0.1", 0), Handler)
    if pem_file is not None:
        c = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        c.load_cert_chain(pem_file)
        c.set_alpn_protocols(["http/1.1"])
        srv.socket = c.wrap_socket(srv.socket, server_side=True, do_handshake_on_connect=False)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        yield f"{'http' if pem_file is None else 'https'}://127.0.0.1:{srv.server_port}", asked
    finally:
        srv.shutdown()
        srv.server_close()


def ok(h, body=b'{"status": 0, "data": []}'):
    h.send_response(200)
    h.send_header("Content-Length", str(len(body)))
    h.end_headers()
    h.wfile.write(body)


@pytest.fixture
def lists(tmp_path, monkeypatch):
    """ふだんの一覧（SSL_CERT_FILE）と、certifi の一覧を、作った発行元のものに差し替える。"""
    old, new = issuer("old root"), issuer("new root")
    for name, who in (("usual", old), ("mozilla", new)):
        (tmp_path / f"{name}.pem").write_bytes(who[1].public_bytes(PEM))
    monkeypatch.setenv("SSL_CERT_FILE", str(tmp_path / "usual.pem"))
    monkeypatch.delenv("SSL_CERT_DIR", raising=False)
    monkeypatch.setattr(certifi, "where", lambda: str(tmp_path / "mozilla.pem"))
    monkeypatch.setattr(urllib.request, "_opener", None)        # urlopen は、始めに読んだ一覧を覚えている
    tls.context.cache_clear()

    def certificate(by, host="127.0.0.1"):
        f = tmp_path / f"site_{len(list(tmp_path.iterdir()))}.pem"
        f.write_bytes(site(by, host))
        return f
    yield old, new, certificate
    tls.context.cache_clear()


# --------------------------------------------------------------------------- 証明書の一覧
def test_a_site_whose_issuer_is_only_in_the_newer_list_is_accepted(lists):
    old, new, certificate = lists
    for by in (old, new):                                       # ふだんの一覧にある発行元も、certifi の一覧にだけある発行元も
        with server(ok, certificate(by)) as (url, asked):
            with urllib.request.urlopen(url, timeout=5, context=tls.context()) as r:
                assert r.status == 200 and asked == ["/"]
    with server(ok, certificate(new)) as (url, asked), pytest.raises(urllib.error.URLError) as e:
        urllib.request.urlopen(url, timeout=5)                  # 直す前の形（ふだんの一覧だけ）では、2026-12-25 の Mac と同じ所で止まる
    assert "CERTIFICATE_VERIFY_FAILED" in str(e.value) and asked == [] and tls.why(e.value)


def test_the_certificate_is_still_checked(lists):
    _, new, certificate = lists
    unknown = issuer("nobody knows")
    for pem in (certificate(unknown), certificate(new, "other.example")):          # 知らない発行元・別のサイトの証明書
        with server(ok, pem) as (url, asked), pytest.raises(urllib.error.URLError) as e:
            urllib.request.urlopen(url, timeout=5, context=tls.context())
        assert asked == [] and "証明書" in tls.why(e.value)
    c = tls.context()
    assert c.verify_mode == ssl.CERT_REQUIRED and c.check_hostname and tls.context() is c
    assert tls.why(TimeoutError("timed out")) is None and tls.why(urllib.error.URLError("no route to host")) is None


def test_the_rest_of_the_connection_is_the_same_as_usual(lists):
    old, _, certificate = lists
    said = []

    def reply(h):
        said.append((h.connection.version(), h.connection.selected_alpn_protocol()))
        ok(h)
    with server(reply, certificate(old)) as (url, _):
        for more in ({}, {"context": tls.context()}):
            urllib.request.urlopen(url, timeout=5, **more).close()
    assert said[0] == said[1] and said[0][1] == "http/1.1"


@pytest.mark.parametrize("broken", ["no package", "no file", "half a package"])
def test_without_the_newer_list_the_usual_list_is_used(lists, monkeypatch, broken):
    old, new, certificate = lists
    if broken == "no package":
        monkeypatch.setitem(__import__("sys").modules, "certifi", None)
    elif broken == "half a package":                            # 部品の入れ替えが途中で切れて、フォルダだけが残った形
        monkeypatch.delattr(certifi, "where")
    else:
        monkeypatch.setattr(certifi, "where", lambda: "/no/such/file.pem")
    with server(ok, certificate(old)) as (url, _), urllib.request.urlopen(url, timeout=5, context=tls.context()) as r:
        assert r.status == 200
    with server(ok, certificate(new)) as (url, _), pytest.raises(urllib.error.URLError):
        urllib.request.urlopen(url, timeout=5, context=tls.context())


# --------------------------------------------------------------------------- 取得の道具（EDINET・J-Quants・毎日の開示の収集・暗号資産・ニュース）
def test_every_fetching_tool_uses_both_lists(lists, monkeypatch):
    _, new, certificate = lists
    with server(ok, certificate(new)) as (url, asked):
        monkeypatch.setattr(ED, "BASE", url + "/")
        monkeypatch.setattr(J, "BASE", url)
        assert ED.http_getter("KEY")("documents.json", {"type": 2})[0] == 200
        assert J.http_getter("KEY", sleep=lambda s: pytest.fail("待った"))("/x", {}) == (200, b'{"status": 0, "data": []}')
        assert collector.http_get(url + "/doc", tries=1) == b'{"status": 0, "data": []}'
        assert crypto_live.http_json("GET", url + "/v1/status", {}) == {"status": 0, "data": []}
        assert news.http_get(url + "/klines") == (200, b'{"status": 0, "data": []}')
        assert [p.split("?")[0] for p in asked] == ["/documents.json", "/x", "/doc", "/v1/status", "/klines"]


def test_an_unknown_certificate_stops_at_once_instead_of_waiting(lists, monkeypatch):
    _, _, certificate = lists
    with server(ok, certificate(issuer("nobody knows"))) as (url, asked):
        monkeypatch.setattr(ED, "BASE", url + "/")
        monkeypatch.setattr(J, "BASE", url)
        never = lambda s: pytest.fail("待っても直らないのに、待った")
        with pytest.raises(ED.Stop, match="証明書.*指令役") as e:
            ED.Client(ED.http_getter("SECRETKEY"), sleep=never, log=never).document("D1", 5)
        with pytest.raises(J.Stop, match="証明書.*指令役") as f:
            J.http_getter("SECRETKEY", sleep=never)("/x", {})
        assert asked == [] and "SECRETKEY" not in str(e.value) + str(f.value)


# --------------------------------------------------------------------------- 返事の途中で切れたとき（EDINET）
def test_a_reply_that_stalls_or_breaks_off_is_told_as_not_connected(monkeypatch):
    def stall(h):
        h.send_response(200)
        h.send_header("Content-Length", "100")
        h.end_headers()
        h.wfile.write(b"half")
        h.wfile.flush()
        time.sleep(1.0)

    def cut(h, status=200):
        h.send_response(status)
        h.send_header("Content-Length", "100")
        h.end_headers()
        h.wfile.write(b"half")
    for reply, words in ((stall, "timed out"), (cut, "IncompleteRead")):
        with server(reply) as (url, _):
            monkeypatch.setattr(ED, "BASE", url + "/")
            status, why = ED.http_getter("SECRETKEY", timeout=0.3)("documents/D1", {"type": 5})
            assert status == -1 and words in why.decode() and "SECRETKEY" not in why.decode()
    with server(lambda h: cut(h, 503)) as (url, _):             # 断りの返事の中身が、途中で切れた
        monkeypatch.setattr(ED, "BASE", url + "/")
        assert ED.http_getter("K", timeout=0.3)("documents/D1", {"type": 5}) == (503, b"")
        status, why = ED.http_getter("SECRETKEY")("documents/D 1", {"type": 5})        # URL の入った理由でも、キーは出さない
        assert status == -1 and "D 1" in why.decode() and "SECRETKEY" not in why.decode()


def test_after_a_stalled_reply_the_client_waits_and_goes_on(monkeypatch):
    turn = []

    def reply(h):
        turn.append(1)
        if len(turn) == 1:
            h.send_response(200)
            h.send_header("Content-Length", "100")
            h.end_headers()
            time.sleep(1.0)
        else:
            ok(h, b"PK the document")
    slept, said = [], []
    with server(reply) as (url, _):
        monkeypatch.setattr(ED, "BASE", url + "/")
        c = ED.Client(ED.http_getter("K", timeout=0.3), sleep=slept.append, log=said.append, doc_interval=0.0)
        assert c.document("D1", 5) == (200, b"PK the document")
    assert slept == [600.0] and "timed out" in said[0] and "10 分待ってやり直す" in said[0]          # 2026-12-25 05:33 は、ここで、待たずに終わっていた
