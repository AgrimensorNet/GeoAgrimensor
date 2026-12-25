"""Ponto de acesso Processing para o diálogo GeoXYZ compartilhado."""

from pathlib import Path

from qgis.PyQt.QtGui import QIcon
from qgis.core import Qgis, QgsProcessingAlgorithm, QgsProcessingException


class GeoXYZAlgorithm(QgsProcessingAlgorithm):
    """Abre o GeoXYZ no contexto gráfico, sem processamento secundário."""

    def __init__(self, abrir_dialogo=None):
        super().__init__()
        self.abrir_dialogo = abrir_dialogo

    def name(self):
        return "geoxyz"

    def displayName(self):
        return "GeoXYZ"

    def group(self):
        return "GeoTools"

    def groupId(self):
        return "geotools"

    def shortHelpString(self):
        return (
            "Abre o GeoXYZ para importar um ponto 2D ou 3D por coordenadas "
            "individuais ou WKT. Requer a interface gráfica do QGIS."
        )

    def icon(self):
        caminho = Path(__file__).parents[1] / "icons" / "geoxyz.svg"
        return QIcon(str(caminho))

    def flags(self):
        return super().flags() | Qgis.ProcessingAlgorithmFlag.NoThreading

    def createInstance(self):
        return GeoXYZAlgorithm(self.abrir_dialogo)

    def initAlgorithm(self, config=None):
        pass

    def processAlgorithm(self, parameters, context, feedback):
        if self.abrir_dialogo is None:
            raise QgsProcessingException(
                "Esta ferramenta requer a interface gráfica do QGIS."
            )
        self.abrir_dialogo()
        feedback.pushInfo("Diálogo GeoXYZ aberto.")
        return {}
