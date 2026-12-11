"""Fixture comuni: file d'esempio finti e una cartella di lavoro temporanea."""

import shutil
import subprocess
import sys
from pathlib import Path

import pytest

RADICE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RADICE / "scripts"))
sys.path.insert(0, str(RADICE))

import genera_campioni  # noqa: E402

PASSWORD = "password-di-prova"


@pytest.fixture(scope="session")
def campioni(tmp_path_factory):
    return genera_campioni.genera(tmp_path_factory.mktemp("samples"))


@pytest.fixture
def base(tmp_path):
    """Cartella di lavoro con il dizionario d'esempio."""
    (tmp_path / "dizionari").mkdir()
    shutil.copy(RADICE / "dizionari" / "esempio.yaml", tmp_path / "dizionari" / "esempio.yaml")
    return tmp_path


def soffice_disponibile() -> bool:
    return shutil.which("soffice") is not None


def ricalcola_con_libreoffice(percorso: Path, cartella: Path) -> Path:
    """Apre il file con LibreOffice (che ricalcola le formule) e lo risalva in xlsx."""
    cartella.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        ["soffice", "--headless", "--calc", "--convert-to", "xlsx", "--outdir", str(cartella), str(percorso)],
        check=True,
        capture_output=True,
        timeout=180,
    )
    return cartella / (percorso.stem + ".xlsx")
