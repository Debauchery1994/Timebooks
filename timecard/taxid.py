"""Tax IDs (SSN / EIN from a contractor's W-9), kept encrypted in the workbook (1.6).

The workbook is a plain .xlsx anyone with the file can open, so a tax ID is never stored as text: only its last 4
digits (to tell people apart) and the number encrypted with a key made from the owner's tax ID password (scrypt +
Fernet, as for encrypted backups). The password's salt and a check value live in Company Settings; the password
itself is never saved, and the key is kept in memory only while the app is open and the Employees tab unlocked.
Lose the password and the numbers can't be read back: they're re-entered from the paper W-9s (set_password with
reset=True clears them).
"""
from __future__ import annotations

import re
import secrets
from typing import TYPE_CHECKING

from .backup import BackupKey, make_key

if TYPE_CHECKING:
    from .models import Company, Employee

_CHECK = b"TimeBooks tax IDs"
TIN_TYPES = ("SSN", "EIN")
TAX_CLASSES = ("Individual / sole proprietor", "Single-member LLC", "LLC (partnership)", "LLC (C corp)",
               "LLC (S corp)", "C corporation", "S corporation", "Partnership", "Trust / estate", "Other")
MIN_PASSWORD = 8


class TaxIdPasswordError(ValueError):
    """The tax ID password is wrong (or none is set)."""


def has_password(company: "Company") -> bool:
    return bool(company.tin_salt and company.tin_check)


def key_fits(company: "Company", key: BackupKey | None) -> bool:
    """True when `key` was made for this workbook's current tax ID password (not another workbook's, and not the
    one from before the password was changed)."""
    return key is not None and has_password(company) and key.salt.hex() == company.tin_salt


def _fernet(key: BackupKey):
    from cryptography.fernet import Fernet
    return Fernet(key.key)


def set_password(company: "Company", employees: list["Employee"], password: str,
                 old_key: BackupKey | None = None, reset: bool = False) -> BackupKey:
    """Set (or change) the tax ID password. Changing it re-encrypts every stored number with the new key (old_key
    must unlock them); reset=True instead clears them (a forgotten password: re-enter from the W-9s)."""
    if len(password) < MIN_PASSWORD:
        raise ValueError(f"Use at least {MIN_PASSWORD} characters.")
    plain = {}
    if not reset:
        for e in employees:
            if e.tin_enc:
                if old_key is None:
                    raise TaxIdPasswordError("Unlock the tax IDs with the current password first.")
                plain[e.employee_id] = decrypt(old_key, e.tin_enc)
    salt = secrets.token_bytes(16)
    key = make_key(password, salt)
    company.tin_salt, company.tin_check = salt.hex(), _fernet(key).encrypt(_CHECK).decode("ascii")
    for e in employees:
        if reset:
            e.tin_enc = e.tin_last4 = ""   # the masked number goes too: there's nothing behind it any more
        elif e.employee_id in plain:
            e.tin_enc = encrypt(key, plain[e.employee_id])
    return key


def unlock(company: "Company", password: str) -> BackupKey:
    from cryptography.fernet import InvalidToken
    if not has_password(company):
        raise TaxIdPasswordError("No tax ID password is set yet.")
    key = make_key(password, bytes.fromhex(company.tin_salt))
    try:
        if _fernet(key).decrypt(company.tin_check.encode("ascii")) == _CHECK:
            return key
    except (InvalidToken, ValueError):
        pass
    raise TaxIdPasswordError("That isn't the tax ID password.")


def encrypt(key: BackupKey, tin: str) -> str:
    return _fernet(key).encrypt(tin.encode("ascii")).decode("ascii")


def decrypt(key: BackupKey, token: str) -> str:
    from cryptography.fernet import InvalidToken
    try:
        return _fernet(key).decrypt(token.encode("ascii")).decode("ascii")
    except (InvalidToken, ValueError):
        raise TaxIdPasswordError("A stored tax ID couldn't be read with this password.") from None


def clean(text: str, kind: str) -> str:
    """The 9 digits of an SSN or EIN, formatted (123-45-6789 / 12-3456789). Raises ValueError if it isn't 9 digits
    or is an SSN that can't exist (000 / 666 / 9xx area, 00 group, 0000 serial)."""
    digits = re.sub(r"\D", "", text or "")
    if len(digits) != 9:
        raise ValueError(f"An {kind} has 9 digits.")
    if kind == "SSN":
        if digits[:3] in ("000", "666") or digits[0] == "9" or digits[3:5] == "00" or digits[5:] == "0000":
            raise ValueError("That isn't a valid SSN; check the W-9.")
        return f"{digits[:3]}-{digits[3:5]}-{digits[5:]}"
    return f"{digits[:2]}-{digits[2:]}"


def masked(e: "Employee") -> str:
    if not e.tin_last4:
        return ""
    return ("••-•••" if e.tin_type == "EIN" else "•••-••-") \
        + e.tin_last4
