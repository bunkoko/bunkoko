"""HTTPS のサイトの証明書を確かめるときに使う、発行元の一覧（2026-12-25）。

2026-12-25 に、EDINET のサイトの証明書が、新しい発行元（GlobalSign Root R46）のものに替わった（12-23 から有効のもの）。Mac の Python が使う一覧（/etc/ssl/cert.pem）は古く、
この発行元を知らないので、つながらなくなった（docs/jquants_added.md 11 章）。そこで、いつもの一覧に、certifi（Mozilla の一覧。部品として入っている）の分も足す。
**確かめることそのものは、やめない**: どちらの一覧にも無い発行元・期限切れ・別のサイトの証明書は、今までどおり断る。
"""

from __future__ import annotations

import ssl
from functools import lru_cache

HELP = "待っても直らない。この行を、そのまま指令役に見せる"


@lru_cache(maxsize=1)
def context() -> ssl.SSLContext:
    """いつもの一覧 ＋ certifi の一覧で確かめる設定（ほかは、urlopen がふだん使う設定と同じ）。certifi が無い・読めないときは、いつもの一覧だけ。"""
    c = ssl.create_default_context()
    c.set_alpn_protocols(["http/1.1"])
    try:
        import certifi

        c.load_verify_locations(certifi.where())
    except Exception:  # noqa: BLE001                    部品が無い・こわれている・読めない: 足せないだけで、確かめることは、やめない
        pass
    return c


def why(e: BaseException) -> str | None:
    """証明書を確かめられなかった例外なら、その理由の 1 行。ほかの例外（時間切れ・切断など）は None。"""
    e = getattr(e, "reason", None) if isinstance(getattr(e, "reason", None), BaseException) else e
    if not isinstance(e, ssl.SSLCertVerificationError):
        return None
    return f"サイトの証明書を確かめられない（{e.verify_message or e}）"
