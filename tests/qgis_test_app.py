"""Aplicação QGIS compartilhada pelos testes, isolada fora do projeto."""

import atexit
from contextlib import contextmanager
import gc
from pathlib import Path
import shutil
import tempfile

from qgis.core import QgsApplication


_APP_CRIADA = QgsApplication.instance() is None
_PERFIL_TEMPORARIO = None
_REMOCOES_ADIADAS = []

if _APP_CRIADA:
    _PERFIL_TEMPORARIO = tempfile.mkdtemp(prefix="geo_agrimensor_qgis_")
    APP = QgsApplication([], False, _PERFIL_TEMPORARIO, "external")
else:
    APP = QgsApplication.instance()

APP.initQgis()


@contextmanager
def diretorio_temporario_qgis():
    """Remove temporários agora ou após o QGIS liberar bloqueios no Windows."""
    caminho = Path(tempfile.mkdtemp(prefix="geo_agrimensor_"))
    try:
        yield str(caminho)
    finally:
        gc.collect()
        try:
            shutil.rmtree(caminho)
        except PermissionError:
            _REMOCOES_ADIADAS.append(caminho)


def _encerrar_aplicacao():
    if not _APP_CRIADA:
        return
    APP.exitQgis()
    gc.collect()
    for caminho in _REMOCOES_ADIADAS:
        shutil.rmtree(caminho, ignore_errors=True)
    shutil.rmtree(_PERFIL_TEMPORARIO, ignore_errors=True)


atexit.register(_encerrar_aplicacao)
