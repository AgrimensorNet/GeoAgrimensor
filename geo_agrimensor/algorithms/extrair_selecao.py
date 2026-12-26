"""Acesso pelo Processing à ação de extração da camada ativa."""

from pathlib import Path

from qgis.PyQt.QtGui import QIcon
from qgis.core import Qgis, QgsProcessingException

from . import GeoToolsAlgorithm


class ExtrairSelecaoAlgorithm(GeoToolsAlgorithm):
    def __init__(self, extrair=None):
        super().__init__()
        self.extrair = extrair

    def name(self):
        return "extrair_selecao"

    def displayName(self):
        return self._titulo_processing(7, "Extrair Feições Selecionadas")

    def shortHelpString(self):
        return ("Cria uma camada temporária com as feições selecionadas na camada "
                "vetorial ativa, no SRC original. Requer a interface gráfica do QGIS.")

    def icon(self):
        return QIcon(str(Path(__file__).parents[1] / "icons" / "extrair_selecao.svg"))

    def flags(self):
        return super().flags() | Qgis.ProcessingAlgorithmFlag.NoThreading

    def createInstance(self):
        return ExtrairSelecaoAlgorithm(self.extrair)

    def initAlgorithm(self, config=None):
        pass

    def processAlgorithm(self, parameters, context, feedback):
        if self.extrair is None:
            raise QgsProcessingException("Esta ferramenta requer a interface gráfica do QGIS.")
        if not self.extrair():
            raise QgsProcessingException("Não foi possível extrair as feições da camada ativa.")
        return {}
