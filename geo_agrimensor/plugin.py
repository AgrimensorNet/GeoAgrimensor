"""Ciclo de vida, menu e barra de ferramentas do Geo Agrimensor."""

from pathlib import Path

from qgis import processing
from qgis.PyQt.QtGui import QIcon
from qgis.PyQt.QtWidgets import QAction, QMenu, QToolBar
from qgis.core import QgsApplication, QgsProject

from .provider import GeoAgrimensorProvider
from .geoxyz_dialog import GeoXYZDialog
from .memorial_descritivo_dialog import MemorialDescritivoDialog
from .medir_camadas_refresh import MedicaoVirtualFieldRefresher
from .medir_camadas_expression import (
    registrar_funcao_elipsoidal,
    remover_funcao_elipsoidal,
)
from .utm_crs import ErroDefinicaoSrcUtm, definir_src_projeto_em_utm


IMPORTAR_PONTOS_ALGORITHM_ID = "geo_agrimensor:importar_pontos"
MEDIR_CAMADAS_ALGORITHM_ID = "geo_agrimensor:medir_camadas"
DIVIDIR_POLIGONOS_ALGORITHM_ID = "geo_agrimensor:dividir_poligonos"


class GeoAgrimensorPlugin:
    """Registra o provider e os pontos de acesso gráficos autorizados."""

    def __init__(self, iface):
        self.iface = iface
        self.provider = None
        self.action_importar_pontos = None
        self.action_definir_utm = None
        self.action_geoxyz = None
        self.action_medir_camadas = None
        self.action_dividir_poligonos = None
        self.action_memorial_descritivo = None
        self.geoxyz_dialog = None
        self.memorial_descritivo_dialog = None
        self.medicao_refresher = None
        self.funcao_elipsoidal_registrada = False
        self.toolbar = None
        self.menu = None
        self.menu_geotools = None

    def initGui(self):
        if not self.funcao_elipsoidal_registrada:
            self.funcao_elipsoidal_registrada = registrar_funcao_elipsoidal()
        if self.medicao_refresher is None:
            self.medicao_refresher = MedicaoVirtualFieldRefresher(
                QgsProject.instance()
            )
            self.medicao_refresher.start()
        if self.provider is None:
            self.provider = GeoAgrimensorProvider(
                self.iface,
                self._abrir_geoxyz,
                self._registrar_camada_medicao,
                self._abrir_memorial_descritivo,
            )
            QgsApplication.processingRegistry().addProvider(self.provider)
        if self.iface is not None and self.action_importar_pontos is None:
            self._registrar_interface()

    def _registrar_interface(self):
        janela = self.iface.mainWindow()
        pasta_icones = Path(__file__).parent / "icons"
        self.action_importar_pontos = QAction(
            QIcon(str(pasta_icones / "importar_pontos.svg")),
            "Importar Pontos",
            janela,
        )
        self.action_importar_pontos.setObjectName(
            "GeoAgrimensorImportarPontosAction"
        )
        self.action_importar_pontos.setToolTip("Importar Pontos")
        self.action_importar_pontos.triggered.connect(
            self._abrir_importar_pontos
        )

        self.action_definir_utm = QAction(
            QIcon(str(pasta_icones / "definir_src_utm.svg")),
            "Definir SRC em UTM",
            janela,
        )
        self.action_definir_utm.setObjectName("GeoAgrimensorDefinirSrcUtmAction")
        self.action_definir_utm.setToolTip(
            "Define o SRC do projeto para SIRGAS 2000 / UTM conforme o centro do mapa."
        )
        self.action_definir_utm.triggered.connect(self._executar_definir_utm)

        self.action_geoxyz = QAction(
            QIcon(str(pasta_icones / "geoxyz.svg")), "GeoXYZ", janela
        )
        self.action_geoxyz.setObjectName("GeoAgrimensorGeoXYZAction")
        self.action_geoxyz.setToolTip("GeoXYZ — Importar e Exportar Pontos")
        self.action_geoxyz.triggered.connect(self._abrir_geoxyz)

        self.action_medir_camadas = QAction(
            QIcon(str(pasta_icones / "medir_camadas.svg")),
            "Medir Camadas",
            janela,
        )
        self.action_medir_camadas.setObjectName("GeoAgrimensorMedirCamadasAction")
        self.action_medir_camadas.setToolTip("Medir Camadas")
        self.action_medir_camadas.triggered.connect(self._abrir_medir_camadas)

        self.action_dividir_poligonos = QAction(
            QIcon(str(pasta_icones / "dividir_poligonos.svg")),
            "Dividir Polígonos",
            janela,
        )
        self.action_dividir_poligonos.setObjectName(
            "GeoAgrimensorDividirPoligonosAction"
        )
        self.action_dividir_poligonos.setToolTip("Dividir Polígonos")
        self.action_dividir_poligonos.triggered.connect(
            self._abrir_dividir_poligonos
        )

        self.action_memorial_descritivo = QAction(
            QIcon(str(pasta_icones / "memorial_descritivo.svg")),
            "Memorial Descritivo",
            janela,
        )
        self.action_memorial_descritivo.setObjectName(
            "GeoAgrimensorMemorialDescritivoAction"
        )
        self.action_memorial_descritivo.setToolTip("Memorial Descritivo")
        self.action_memorial_descritivo.triggered.connect(
            self._abrir_memorial_descritivo
        )

        self.toolbar = QToolBar("Geo Agrimensor", janela)
        self.toolbar.setObjectName("GeoAgrimensorToolbar")
        janela.addToolBar(self.toolbar)
        self.toolbar.addAction(self.action_importar_pontos)
        self.toolbar.addAction(self.action_definir_utm)
        self.toolbar.addAction(self.action_geoxyz)
        self.toolbar.addAction(self.action_medir_camadas)
        self.toolbar.addAction(self.action_dividir_poligonos)
        self.toolbar.addAction(self.action_memorial_descritivo)

        self.menu = QMenu("Geo Agrimensor", janela.menuBar())
        self.menu.setObjectName("GeoAgrimensorMenu")
        janela.menuBar().addMenu(self.menu)
        self.menu_geotools = self.menu.addMenu("GeoTools")
        self.menu_geotools.addAction(self.action_importar_pontos)
        self.menu_geotools.addAction(self.action_definir_utm)
        self.menu_geotools.addAction(self.action_geoxyz)
        self.menu_geotools.addAction(self.action_medir_camadas)
        self.menu_geotools.addAction(self.action_dividir_poligonos)
        self.menu_geotools.addAction(self.action_memorial_descritivo)

    def _abrir_importar_pontos(self):
        processing.execAlgorithmDialog(IMPORTAR_PONTOS_ALGORITHM_ID, {})

    def _abrir_geoxyz(self):
        if self.geoxyz_dialog is None:
            self.geoxyz_dialog = GeoXYZDialog(self.iface)
        self.geoxyz_dialog.show()
        self.geoxyz_dialog.raise_()
        self.geoxyz_dialog.activateWindow()

    def _abrir_medir_camadas(self):
        processing.execAlgorithmDialog(MEDIR_CAMADAS_ALGORITHM_ID, {})

    def _abrir_dividir_poligonos(self):
        processing.execAlgorithmDialog(DIVIDIR_POLIGONOS_ALGORITHM_ID, {})

    def _abrir_memorial_descritivo(self):
        if self.memorial_descritivo_dialog is None:
            self.memorial_descritivo_dialog = MemorialDescritivoDialog(self.iface)
        self.memorial_descritivo_dialog.show()
        self.memorial_descritivo_dialog.raise_()
        self.memorial_descritivo_dialog.activateWindow()

    def _registrar_camada_medicao(self, camada):
        if self.medicao_refresher is not None:
            self.medicao_refresher.register_layer(camada)

    def _executar_definir_utm(self):
        try:
            resultado = definir_src_projeto_em_utm(
                QgsProject.instance(), self.iface.mapCanvas()
            )
        except ErroDefinicaoSrcUtm as erro:
            self.iface.messageBar().pushCritical("Geo Agrimensor", str(erro))
            return

        if resultado.alterado:
            mensagem = f"SRC do projeto atualizado: {resultado.descricao}."
        else:
            mensagem = f"O SRC do projeto já está correto: {resultado.descricao}."
        self.iface.messageBar().pushSuccess("Geo Agrimensor", mensagem)

    def unload(self):
        if self.action_memorial_descritivo is not None:
            try:
                self.action_memorial_descritivo.triggered.disconnect(
                    self._abrir_memorial_descritivo
                )
            except (TypeError, RuntimeError):
                pass
        if self.action_dividir_poligonos is not None:
            try:
                self.action_dividir_poligonos.triggered.disconnect(
                    self._abrir_dividir_poligonos
                )
            except (TypeError, RuntimeError):
                pass
        if self.action_medir_camadas is not None:
            try:
                self.action_medir_camadas.triggered.disconnect(
                    self._abrir_medir_camadas
                )
            except (TypeError, RuntimeError):
                pass
        if self.action_geoxyz is not None:
            try:
                self.action_geoxyz.triggered.disconnect(self._abrir_geoxyz)
            except (TypeError, RuntimeError):
                pass
        if self.action_importar_pontos is not None:
            try:
                self.action_importar_pontos.triggered.disconnect(
                    self._abrir_importar_pontos
                )
            except (TypeError, RuntimeError):
                pass
        if self.action_definir_utm is not None:
            try:
                self.action_definir_utm.triggered.disconnect(
                    self._executar_definir_utm
                )
            except (TypeError, RuntimeError):
                pass
        if self.toolbar is not None:
            self.toolbar.removeAction(self.action_importar_pontos)
            self.toolbar.removeAction(self.action_definir_utm)
            self.toolbar.removeAction(self.action_geoxyz)
            self.toolbar.removeAction(self.action_medir_camadas)
            self.toolbar.removeAction(self.action_dividir_poligonos)
            self.toolbar.removeAction(self.action_memorial_descritivo)
            self.iface.mainWindow().removeToolBar(self.toolbar)
            self.toolbar.setParent(None)
            self.toolbar.deleteLater()
        if self.menu_geotools is not None:
            self.menu_geotools.removeAction(self.action_importar_pontos)
            self.menu_geotools.removeAction(self.action_definir_utm)
            self.menu_geotools.removeAction(self.action_geoxyz)
            self.menu_geotools.removeAction(self.action_medir_camadas)
            self.menu_geotools.removeAction(self.action_dividir_poligonos)
            self.menu_geotools.removeAction(self.action_memorial_descritivo)
        if self.menu is not None:
            self.iface.mainWindow().menuBar().removeAction(self.menu.menuAction())
            self.menu.setParent(None)
            self.menu.deleteLater()
        if self.action_importar_pontos is not None:
            self.action_importar_pontos.setParent(None)
            self.action_importar_pontos.deleteLater()
        if self.action_definir_utm is not None:
            self.action_definir_utm.setParent(None)
            self.action_definir_utm.deleteLater()
        if self.action_geoxyz is not None:
            self.action_geoxyz.setParent(None)
            self.action_geoxyz.deleteLater()
        if self.action_medir_camadas is not None:
            self.action_medir_camadas.setParent(None)
            self.action_medir_camadas.deleteLater()
        if self.action_dividir_poligonos is not None:
            self.action_dividir_poligonos.setParent(None)
            self.action_dividir_poligonos.deleteLater()
        if self.action_memorial_descritivo is not None:
            self.action_memorial_descritivo.setParent(None)
            self.action_memorial_descritivo.deleteLater()
        if self.geoxyz_dialog is not None:
            self.geoxyz_dialog.close()
            self.geoxyz_dialog.setParent(None)
            self.geoxyz_dialog.deleteLater()
        if self.memorial_descritivo_dialog is not None:
            self.memorial_descritivo_dialog.close()
            self.memorial_descritivo_dialog.setParent(None)
            self.memorial_descritivo_dialog.deleteLater()
        self.action_importar_pontos = None
        self.action_definir_utm = None
        self.action_geoxyz = None
        self.action_medir_camadas = None
        self.action_dividir_poligonos = None
        self.action_memorial_descritivo = None
        self.geoxyz_dialog = None
        self.memorial_descritivo_dialog = None
        self.toolbar = None
        self.menu_geotools = None
        self.menu = None

        if self.provider is not None:
            QgsApplication.processingRegistry().removeProvider(self.provider)
            self.provider = None
        if self.medicao_refresher is not None:
            self.medicao_refresher.stop()
            self.medicao_refresher = None
        if self.funcao_elipsoidal_registrada:
            remover_funcao_elipsoidal()
            self.funcao_elipsoidal_registrada = False
