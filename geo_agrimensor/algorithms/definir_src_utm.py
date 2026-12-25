"""Algoritmo Processing de execução direta para definir o SRC do projeto."""

from pathlib import Path

from qgis.PyQt.QtGui import QIcon
from qgis.core import Qgis, QgsProcessingAlgorithm, QgsProcessingException, QgsProject

from ..utm_crs import ErroDefinicaoSrcUtm, definir_src_projeto_em_utm


class DefinirSrcUtmAlgorithm(QgsProcessingAlgorithm):
    """Executa no contexto gráfico e compartilha a mesma lógica da ação."""

    def __init__(self, iface=None):
        super().__init__()
        self.iface = iface

    def name(self):
        return "definir_src_utm"

    def displayName(self):
        return "Definir SRC em UTM"

    def group(self):
        return "GeoTools"

    def groupId(self):
        return "geotools"

    def shortHelpString(self):
        return (
            "Define o SRC do projeto para SIRGAS 2000 / UTM conforme o centro "
            "do mapa ativo. Não altera o SRC das camadas, não reprojeta arquivos "
            "e não cria saídas. Deve ser executado na interface gráfica do QGIS."
        )

    def icon(self):
        caminho = Path(__file__).parents[1] / "icons" / "definir_src_utm.svg"
        return QIcon(str(caminho))

    def flags(self):
        return super().flags() | Qgis.ProcessingAlgorithmFlag.NoThreading

    def createInstance(self):
        return DefinirSrcUtmAlgorithm(self.iface)

    def initAlgorithm(self, config=None):
        pass

    def processAlgorithm(self, parameters, context, feedback):
        if self.iface is None or self.iface.mapCanvas() is None:
            raise QgsProcessingException(
                "Esta ferramenta requer o mapa ativo na interface gráfica do QGIS."
            )
        try:
            resultado = definir_src_projeto_em_utm(
                QgsProject.instance(), self.iface.mapCanvas()
            )
        except ErroDefinicaoSrcUtm as erro:
            raise QgsProcessingException(str(erro)) from erro

        if resultado.alterado:
            mensagem = f"SRC do projeto atualizado: {resultado.descricao}."
        else:
            mensagem = f"O SRC do projeto já está correto: {resultado.descricao}."
        feedback.pushInfo(mensagem)
        self.iface.messageBar().pushSuccess("Geo Agrimensor", mensagem)
        return {}
