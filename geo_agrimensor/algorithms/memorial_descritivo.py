"""Ponto de acesso Processing para o Memorial Descritivo."""

from pathlib import Path

from qgis.PyQt.QtGui import QIcon
from qgis.core import QgsProcessingAlgorithm, QgsProcessingException


class MemorialDescritivoAlgorithm(QgsProcessingAlgorithm):
    """Abre a interface compartilhada no contexto gráfico do QGIS."""

    def __init__(self, abrir_dialogo=None):
        super().__init__()
        self.abrir_dialogo = abrir_dialogo

    def name(self):
        return "memorial_descritivo"

    def displayName(self):
        return "Memorial Descritivo"

    def group(self):
        return "GeoTools"

    def groupId(self):
        return "geotools"

    def shortHelpString(self):
        return (
            "Abre a etapa Geometria e confrontações do Memorial Descritivo. "
            "Nesta versão, a ferramenta extrai e ordena os vértices de um único "
            "Polygon/PolygonZ, apresentando coordenadas SIRGAS 2000 geográficas "
            "ou UTM. Calcula área, perímetro e distâncias pelos métodos Cartesiano / UTM, "
            "Elipsoidal (GRS80) e SGL — Padrão INCRA. O SGL exige valores Z "
            "finitos representando altitudes elipsoidais em metros. Exibe Azimute "
            "Plano (Quadrícula UTM) e Azimute Verdadeiro (Geodésico)."
        )

    def icon(self):
        caminho = Path(__file__).parents[1] / "icons" / "memorial_descritivo.svg"
        return QIcon(str(caminho))

    def flags(self):
        return super().flags() | QgsProcessingAlgorithm.FlagNoThreading

    def createInstance(self):
        return MemorialDescritivoAlgorithm(self.abrir_dialogo)

    def initAlgorithm(self, config=None):
        pass

    def processAlgorithm(self, parameters, context, feedback):
        if self.abrir_dialogo is None:
            raise QgsProcessingException(
                "Esta ferramenta requer a interface gráfica do QGIS."
            )
        self.abrir_dialogo()
        feedback.pushInfo("Diálogo Memorial Descritivo aberto.")
        return {}
