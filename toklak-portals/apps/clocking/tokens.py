"""The gate kiosk's rotating code.

Every 30 seconds the kiosk shows a new QR code and a 6-character code. Both are
signed with an HMAC of (school, gate, 30-second window) using a key derived from
SECRET_KEY, so nothing is stored and nobody can make one without the server.
A code is accepted only for the CURRENT window and the one before it, so a
screenshot or a WhatsApp photo of the QR stops working within about a minute.
"""
import hashlib
import hmac
import time

from django.conf import settings

WINDOW = 30
QR_PREFIX = "TOKLAK-GATE:"
CODE_ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"  # no 0/O, 1/I/L: easy to read and type
CODE_LEN = 6


class TokenError(Exception):
    pass


def _key():
    return hashlib.sha256(("toklak-gate-clock:" + settings.SECRET_KEY).encode()).digest()


def window(now=None):
    return int((time.time() if now is None else now) // WINDOW)


def seconds_left(now=None):
    now = time.time() if now is None else now
    return max(1, int(WINDOW - (now % WINDOW)))


def _mac(purpose, school_id, gate_id, w):
    return hmac.new(_key(), f"{purpose}:{school_id}:{gate_id}:{w}".encode(), hashlib.sha256).digest()


def qr_payload(gate, w):
    sig = _mac("qr", gate.school_id, gate.pk, w).hex()[:24]
    return f"{QR_PREFIX}{gate.school_id}.{gate.pk}.{w}.{sig}"


def short_code(gate, w):
    digest = _mac("code", gate.school_id, gate.pk, w)
    n = int.from_bytes(digest[:8], "big")
    out = []
    for _ in range(CODE_LEN):
        n, r = divmod(n, len(CODE_ALPHABET))
        out.append(CODE_ALPHABET[r])
    return "".join(out)


def qr_svg(payload):
    import segno
    return segno.make(payload, error="m").svg_inline(scale=8, dark="#0B1220", light="#FFFFFF", border=2, omitsize=True)


def normal_code(text):
    return "".join(ch for ch in str(text or "").upper() if ch.isalnum())[:CODE_LEN + 2]


def verify(school, raw, gates, now=None):
    """Check a scanned QR payload or a typed 6-character code against this school's
    active gates. Returns (gate, method). Raises TokenError with a plain message."""
    raw = str(raw or "").strip()
    cur = window(now)
    ok_windows = (cur, cur - 1)
    if raw.upper().startswith(QR_PREFIX):
        parts = raw[len(QR_PREFIX):].strip().split(".")
        if len(parts) != 4 or not all(p.isalnum() for p in parts) or not all(p.isdigit() for p in parts[:3]):
            raise TokenError("That isn't a TOKLAK gate code.")
        school_id, gate_id, w = (int(p) for p in parts[:3])
        if school_id != school.pk:
            raise TokenError("That code belongs to another school's gate.")
        gate = next((g for g in gates if g.pk == gate_id), None)
        expected = _mac("qr", school_id, gate_id, w).hex()[:24]
        if gate is None or not hmac.compare_digest(expected, parts[3].lower()):
            raise TokenError("That gate code isn't valid.")
        if w not in ok_windows:
            raise TokenError("That code has expired. Scan the code showing on the gate screen now.")
        return gate, "scan"
    code = normal_code(raw)
    if len(code) != CODE_LEN or any(ch not in CODE_ALPHABET for ch in code):
        raise TokenError(f"Type the {CODE_LEN}-character code shown under the QR code at the gate.")
    for g in gates:
        for w in ok_windows:
            if hmac.compare_digest(short_code(g, w), code):
                return g, "code"
    raise TokenError("That code isn't valid or has expired. Codes change every 30 seconds: type the one showing now.")
