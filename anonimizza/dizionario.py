"""Caricamento dei dizionari di commessa e delle regole regex.

Un dizionario e' un file YAML in ``dizionari/<commessa>.yaml``. Se esiste anche
``dizionari/comune.yaml`` viene unito a quello della commessa (utile per i dati
validi per tutte le commesse, per esempio il nome della propria societa').

Struttura del file YAML::

    commessa: "esempio"
    voci:
      CLIENTE:
        - valore: "Acme Energia S.p.A."        # forma principale
          varianti: ["Acme Energia", "ACME"]   # altre forme dello stesso nome
      PERSONA:
        - valore: "Mario Rossi"
          varianti: ["M. Rossi", "Rossi Mario"]
    regole:
      CODICE_DOC:
        pattern: '\\b\\d{4}-[A-Z]{3}-[A-Z]{2}-\\d{3}(?:-[A-Z])?\\b'
      TELEFONO:
        attiva: false                          # disattiva una regola predefinita
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

import yaml

# Categorie previste per le voci del dizionario.
CATEGORIE_DIZIONARIO = ["CLIENTE", "SITO", "IMPIANTO", "PERSONA", "SOCIETA", "CODICE_DOC", "ALTRO"]

# Un nome di categoria valido: maiuscole, cifre e trattino basso.
_NOME_CATEGORIA = re.compile(r"^[A-Z][A-Z0-9_]*$")


def _partita_iva_valida(testo: str) -> bool:
    """Controlla la cifra di controllo di una partita IVA italiana (11 cifre)."""
    cifre = re.sub(r"\D", "", testo)[-11:]
    if len(cifre) != 11:
        return False
    somma = 0
    for i, c in enumerate(cifre[:10]):
        n = int(c)
        if i % 2 == 1:  # posizioni pari (contando da 1): si raddoppia
            n *= 2
            if n > 9:
                n -= 9
        somma += n
    return (10 - somma % 10) % 10 == int(cifre[10])


# Validatori che si possono richiamare dal YAML con "validatore: <nome>".
VALIDATORI = {"partita_iva": _partita_iva_valida}

# Regole predefinite, applicate nell'ordine indicato (le piu' specifiche prima).
# "anche_numeri": la regola si applica anche alle celle Excel numeriche.
# Un gruppo con nome "valore" indica la sola parte da mascherare.
REGOLE_PREDEFINITE: dict[str, dict] = {
    "EMAIL": {
        "pattern": r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}",
    },
    "IBAN": {
        "pattern": r"\b[A-Z]{2}\d{2}(?:[ ]?[A-Z0-9]){11,30}\b",
        "maiuscole_esatte": True,
    },
    "CODICE_DOC": {
        # Esempio: 0864-PRC-EL-001-A. Da adattare nel dizionario della commessa.
        "pattern": r"\b\d{4}-[A-Z]{2,4}-[A-Z]{2}-\d{3}(?:-[A-Z0-9]{1,2})?\b",
    },
    "ORDINE": {
        # Esempio: "OdA 4500123456", "Ordine n. 123456". Si maschera solo il numero.
        "pattern": r"\b(?:OdA|ODA|PO|P\.O\.|[Oo]rdine|ORDINE)\s*(?:n\.|nr\.|n°|N°|n|nr)?\s*(?P<valore>\d{6,12})\b",
    },
    "PARTITA_IVA": {
        "pattern": r"(?<![\w])(?:IT[ ]?)?\d{11}(?!\d)",
        "validatore": "partita_iva",
        "anche_numeri": True,
    },
    "CODICE_FISCALE": {
        "pattern": r"\b[A-Z]{6}\d{2}[A-EHLMPR-T]\d{2}[A-Z]\d{3}[A-Z]\b",
    },
    "TELEFONO": {
        # Numeri italiani (fissi 0..., cellulari 3...) con o senza +39, oppure
        # numeri internazionali con il "+". Esclude le date (01-02-2026).
        # Un numero che inizia con 3 e ha punti o trattini (es. 345.678.901)
        # potrebbe essere un importo: si maschera solo se vicino c'e' una parola
        # di contesto ("tel.", "cell.", ...). I numeri con +, 00 o 0 iniziale e
        # i cellulari scritti nei formati tipici (333 1234567, 333 123 4567)
        # si mascherano sempre.
        "pattern": (
            r"(?<![\w+])(?!\d{1,2}[-./ ]\d{1,2}[-./ ]\d{2,4}(?!\d))"
            r"(?:(?:(?:\+|00)39[ ]?)?(?:0\d{1,3}|3\d{2})(?:[ .-]?\d){5,8}"
            r"|\+\d{1,3}[ .-]?\d{2,4}(?:[ .-]?\d{2,4}){1,4})(?![\d])"
        ),
        "contesto": [
            "tel", "telefono", "telefonico", "cell", "cellulare", "mobile", "fax", "phone",
            "recapito", "recapiti", "contatto", "contatti", "chiamare", "whatsapp", "numero verde",
        ],
        "finestra": 30,
        "senza_contesto_se": r"(?:\+|00|0)\d.*|3\d{2}(?: ?\d{6,7}| \d{3} \d{3,4})",
    },
}


@dataclass
class Voce:
    """Una voce del dizionario: un nome con le sue varianti."""

    categoria: str
    indice: int  # posizione della voce nella sua categoria (serve a distinguerle)
    valore: str  # forma principale
    varianti: list[str] = field(default_factory=list)
    maiuscole_esatte: bool = False

    def forme(self) -> list[str]:
        """Tutte le forme della voce: principale per prima, poi le varianti."""
        visti, risultato = set(), []
        for f in [self.valore, *self.varianti]:
            f = str(f).strip()
            if f and f not in visti:
                visti.add(f)
                risultato.append(f)
        return risultato


@dataclass
class Regola:
    """Una regola regex (email, telefono, codice documento, ...)."""

    categoria: str
    regex: re.Pattern
    validatore: str | None = None
    anche_numeri: bool = False
    # Parole di contesto: se indicate, un valore trovato si accetta solo se una
    # di queste parole compare nei "finestra" caratteri prima, a meno che il
    # valore corrisponda per intero a "senza_contesto_se".
    contesto: re.Pattern | None = None
    finestra: int = 30
    senza_contesto_se: re.Pattern | None = None
    # Solo per "controlla-dizionario": regola scritta o modificata nel YAML,
    # ed esempi che deve riconoscere (esempi_si) o ignorare (esempi_no).
    personalizzata: bool = False
    esempi_si: list[str] = field(default_factory=list)
    esempi_no: list[str] = field(default_factory=list)

    def _contesto_ok(self, testo: str, inizio: int, fine: int) -> bool:
        if self.contesto is None:
            return True
        if self.senza_contesto_se is not None and self.senza_contesto_se.fullmatch(testo[inizio:fine]):
            return True
        return self.contesto.search(testo[max(0, inizio - self.finestra) : inizio]) is not None

    def trova(self, testo: str):
        """Restituisce (inizio, fine) delle parti da mascherare, gia' validate."""
        for m in self.regex.finditer(testo):
            if "valore" in self.regex.groupindex and m.group("valore") is not None:
                inizio, fine = m.span("valore")
            else:
                inizio, fine = m.span()
            if inizio == fine:
                continue
            if self.validatore and not VALIDATORI[self.validatore](testo[inizio:fine]):
                continue
            if not self._contesto_ok(testo, inizio, fine):
                continue
            yield inizio, fine


@dataclass
class Dizionario:
    """Voci e regole valide per una commessa."""

    commessa: str
    voci: list[Voce]
    regole: list[Regola]


def _leggi_yaml(percorso: Path) -> dict:
    try:
        with open(percorso, encoding="utf-8") as f:
            dati = yaml.safe_load(f) or {}
    except yaml.YAMLError as e:
        raise ValueError(f"Errore di formato YAML in {percorso}: {e}") from e
    if not isinstance(dati, dict):
        raise ValueError(f"Il dizionario {percorso} non ha la struttura attesa.")
    return dati


def _unisci(base: dict, aggiunta: dict) -> dict:
    """Unisce due dizionari YAML: le voci si sommano, le regole si sovrascrivono."""
    voci = {k: list(v or []) for k, v in (base.get("voci") or {}).items()}
    for cat, elenco in (aggiunta.get("voci") or {}).items():
        voci.setdefault(cat, []).extend(elenco or [])
    regole = dict(base.get("regole") or {})
    for nome, regola in (aggiunta.get("regole") or {}).items():
        regole[nome] = {**regole.get(nome, {}), **(regola or {})}
    return {"voci": voci, "regole": regole}


def carica_dizionario(cartella_dizionari: Path, commessa: str | None) -> Dizionario:
    """Carica ``<commessa>.yaml`` (piu' ``comune.yaml`` se presente).

    Con ``commessa=None`` si usano solo le regole predefinite e il dizionario comune.
    """
    cartella_dizionari = Path(cartella_dizionari)
    dati: dict = {"voci": {}, "regole": {}}
    comune = cartella_dizionari / "comune.yaml"
    if comune.exists():
        dati = _unisci(dati, _leggi_yaml(comune))
    if commessa is not None:
        percorso = cartella_dizionari / f"{commessa}.yaml"
        if not percorso.exists():
            raise FileNotFoundError(
                f"Dizionario non trovato: {percorso}. Crealo partendo da dizionari/esempio.yaml."
            )
        dati = _unisci(dati, _leggi_yaml(percorso))
    return costruisci_dizionario(dati, commessa)


def carica_dizionario_file(percorso: Path) -> Dizionario:
    """Carica un singolo file YAML (senza comune.yaml), per controllarlo."""
    dati = _unisci({"voci": {}, "regole": {}}, _leggi_yaml(Path(percorso)))
    return costruisci_dizionario(dati, Path(percorso).stem)


def costruisci_dizionario(dati: dict, commessa: str | None) -> Dizionario:
    """Trasforma il contenuto YAML (gia' unito) in voci e regole."""
    if not isinstance(dati.get("voci"), dict) or not isinstance(dati.get("regole"), dict):
        raise ValueError("'voci' e 'regole' devono essere elenchi di categorie (nome: ...).")

    # --- voci ---
    voci: list[Voce] = []
    for categoria, elenco in dati["voci"].items():
        categoria = str(categoria).upper()
        if not _NOME_CATEGORIA.match(categoria):
            raise ValueError(f"Nome di categoria non valido: {categoria!r}")
        if not isinstance(elenco, list):
            raise ValueError(f"La categoria {categoria} deve contenere un elenco di voci (righe con '- ').")
        for i, elemento in enumerate(elenco, start=1):
            if isinstance(elemento, str):  # forma breve: solo il valore
                elemento = {"valore": elemento}
            if not isinstance(elemento, dict) or not elemento.get("valore"):
                raise ValueError(f"Voce n. {i} senza 'valore' nella categoria {categoria}")
            varianti = elemento.get("varianti") or []
            if isinstance(varianti, str):  # una sola variante scritta senza [ ]
                varianti = [varianti]
            voci.append(
                Voce(
                    categoria=categoria,
                    indice=i,
                    valore=str(elemento["valore"]),
                    varianti=[str(v) for v in varianti],
                    maiuscole_esatte=bool(elemento.get("maiuscole_esatte", False)),
                )
            )

    # --- regole: predefinite + quelle del YAML (che possono modificarle o aggiungerne) ---
    config = {nome: dict(r) for nome, r in REGOLE_PREDEFINITE.items()}
    personalizzate = set()
    for nome, r in dati["regole"].items():
        nome = str(nome).upper()
        if r is not None and not isinstance(r, dict):
            raise ValueError(f"La regola {nome} deve avere dei campi (pattern: ...).")
        config[nome] = {**config.get(nome, {}), **(r or {})}
        personalizzate.add(nome)
    regole: list[Regola] = []
    for nome, r in config.items():
        if r.get("attiva", True) is False:
            continue
        if not _NOME_CATEGORIA.match(nome):
            raise ValueError(f"Nome di regola non valido: {nome!r}")
        if not r.get("pattern"):
            raise ValueError(f"La regola {nome} non ha un 'pattern'.")
        if r.get("validatore") and r["validatore"] not in VALIDATORI:
            raise ValueError(f"Validatore sconosciuto nella regola {nome}: {r['validatore']}")
        flag = 0 if r.get("maiuscole_esatte") else re.IGNORECASE
        # Le regole con maiuscole esatte predefinite (IBAN, codice fiscale) restano
        # comunque tolleranti: i codici fiscali si scrivono anche in minuscolo.
        if nome == "CODICE_FISCALE":
            flag = re.IGNORECASE
        contesto = None
        if r.get("contesto"):
            parole = "|".join(re.escape(str(p)).replace(r"\ ", r"\s+") for p in r["contesto"])
            contesto = re.compile(rf"(?<!\w)(?:{parole})(?!\w)", re.IGNORECASE)
        try:
            regex = re.compile(r["pattern"], flag)
            senza_contesto = re.compile(r["senza_contesto_se"]) if r.get("senza_contesto_se") else None
        except re.error as e:
            raise ValueError(f"Espressione regolare non valida nella regola {nome}: {e}") from e
        regole.append(
            Regola(
                categoria=nome,
                regex=regex,
                validatore=r.get("validatore"),
                anche_numeri=bool(r.get("anche_numeri", False)),
                contesto=contesto,
                finestra=int(r.get("finestra", 30)),
                senza_contesto_se=senza_contesto,
                personalizzata=nome in personalizzate,
                esempi_si=[str(x) for x in (r.get("esempi_si") or [])],
                esempi_no=[str(x) for x in (r.get("esempi_no") or [])],
            )
        )

    return Dizionario(commessa=commessa or "", voci=voci, regole=regole)
