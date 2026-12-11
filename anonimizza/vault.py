"""Vault cifrato di una sessione.

Ogni sessione ha una cartella ``vault/<sessione>/`` con:

* ``info.json``    dati NON sensibili in chiaro (data, formato, commessa, sale);
                   servono per elencare le sessioni senza password;
* ``dati.enc``     tabella di corrispondenza e stato della sessione, cifrati;
* ``originale.enc`` copia cifrata del documento originale: la ricostruzione
                   parte da qui, anche se nel frattempo l'originale e' stato
                   spostato o modificato.

La chiave si ricava dalla password con Scrypt (sale casuale per ogni sessione)
e si cifra con Fernet (AES-128-CBC + HMAC-SHA256), libreria ``cryptography``.
"""

from __future__ import annotations

import base64
import json
import os
import secrets
from datetime import datetime
from pathlib import Path

from cryptography.fernet import Fernet, InvalidToken
from cryptography.hazmat.primitives.kdf.scrypt import Scrypt

VERSIONE = 1


class PasswordErrata(Exception):
    """La password non apre il vault (o il vault e' stato alterato)."""


def _chiave(password: str, sale: bytes) -> bytes:
    kdf = Scrypt(salt=sale, length=32, n=2**15, r=8, p=1)
    return base64.urlsafe_b64encode(kdf.derive(password.encode("utf-8")))


def nuovo_id_sessione() -> str:
    """ID leggibile e non sensibile: data-ora + 4 caratteri casuali."""
    return datetime.now().strftime("%Y%m%d-%H%M%S") + "-" + secrets.token_hex(2)


def crea_vault(
    cartella_vault: Path,
    sessione: str,
    password: str,
    info: dict,
    dati: dict,
    originale: bytes,
) -> Path:
    """Crea il vault cifrato di una nuova sessione."""
    cartella = Path(cartella_vault) / sessione
    cartella.mkdir(parents=True, exist_ok=False)
    sale = os.urandom(16)
    fernet = Fernet(_chiave(password, sale))
    info = {
        "versione": VERSIONE,
        "sessione": sessione,
        "creata": datetime.now().isoformat(timespec="seconds"),
        "sale": base64.b64encode(sale).decode("ascii"),
        **info,
    }
    (cartella / "info.json").write_text(json.dumps(info, indent=2, ensure_ascii=False), encoding="utf-8")
    (cartella / "dati.enc").write_bytes(
        fernet.encrypt(json.dumps(dati, ensure_ascii=False).encode("utf-8"))
    )
    (cartella / "originale.enc").write_bytes(fernet.encrypt(originale))
    return cartella


def leggi_info(cartella_vault: Path, sessione: str) -> dict:
    percorso = Path(cartella_vault) / sessione / "info.json"
    if not percorso.exists():
        raise FileNotFoundError(f"Sessione non trovata nel vault: {sessione}")
    return json.loads(percorso.read_text(encoding="utf-8"))


def apri_vault(cartella_vault: Path, sessione: str, password: str) -> tuple[dict, dict, bytes]:
    """Restituisce (info, dati, byte dell'originale). Errore se la password e' sbagliata."""
    info = leggi_info(cartella_vault, sessione)
    cartella = Path(cartella_vault) / sessione
    fernet = Fernet(_chiave(password, base64.b64decode(info["sale"])))
    try:
        dati = json.loads(fernet.decrypt((cartella / "dati.enc").read_bytes()).decode("utf-8"))
        originale = fernet.decrypt((cartella / "originale.enc").read_bytes())
    except InvalidToken as e:
        raise PasswordErrata("Password errata (oppure il vault e' danneggiato).") from e
    return info, dati, originale


def elenca_sessioni(cartella_vault: Path) -> list[dict]:
    """Elenco delle sessioni (solo dati in chiaro), dalla piu' recente."""
    cartella_vault = Path(cartella_vault)
    if not cartella_vault.exists():
        return []
    sessioni = []
    for c in sorted(cartella_vault.iterdir(), reverse=True):
        if (c / "info.json").exists():
            sessioni.append(json.loads((c / "info.json").read_text(encoding="utf-8")))
    return sessioni
