"""Testes focados da ferramenta Definir SRC em UTM."""

import math
import unittest
from unittest.mock import patch

from qgis.PyQt.QtWidgets import QMainWindow
from qgis.core import (
    QgsApplication,
    QgsCoordinateReferenceSystem,
    QgsCoordinateTransform,
    QgsExpression,
    QgsFeature,
    QgsGeometry,
    QgsPointXY,
    QgsProject,
    QgsRectangle,
    QgsVectorLayer,
)
from qgis.gui import QgsMapCanvas, QgsMessageBar

from geo_agrimensor.plugin import GeoAgrimensorPlugin
from geo_agrimensor.utm_crs import (
    ErroDefinicaoSrcUtm,
    codigo_epsg_sirgas_utm,
    definir_src_projeto_em_utm,
    identificar_fuso_hemisferio,
    obter_src_sirgas_utm,
)


from tests.qgis_test_app import APP


def camada_ponto(crs="EPSG:4674"):
    camada = QgsVectorLayer(f"Point?crs={crs}&field=nome:string", "referencia", "memory")
    feicao = QgsFeature(camada.fields())
    feicao.setAttributes(["Ponto"])
    feicao.setGeometry(QgsGeometry.fromPointXY(QgsPointXY(-47.9, -15.8)))
    camada.dataProvider().addFeature(feicao)
    return camada


class IfaceFalsa:
    def __init__(self):
        self._janela = QMainWindow()
        self._canvas = QgsMapCanvas(self._janela)
        self._mensagens = QgsMessageBar(self._janela)

    def mainWindow(self):
        return self._janela

    def mapCanvas(self):
        return self._canvas

    def messageBar(self):
        return self._mensagens


class CalculoUtmTest(unittest.TestCase):
    def test_exemplos_esperados(self):
        exemplos = [
            (-38.95, -4.29, 24, "S", 31984),  # Barreira-CE
            (-47.88, -15.79, 23, "S", 31983),  # Brasília-DF
            (-60.02, -3.12, 20, "S", 31980),  # Manaus-AM
        ]
        for longitude, latitude, fuso, hemisferio, epsg in exemplos:
            with self.subTest(epsg=epsg):
                self.assertEqual(
                    identificar_fuso_hemisferio(longitude, latitude),
                    (fuso, hemisferio),
                )
                self.assertEqual(codigo_epsg_sirgas_utm(fuso, hemisferio), epsg)
                self.assertEqual(obter_src_sirgas_utm(fuso, hemisferio).authid(), f"EPSG:{epsg}")

    def test_limites_de_fuso_e_equador(self):
        self.assertEqual(identificar_fuso_hemisferio(-48.000001, -10), (22, "S"))
        self.assertEqual(identificar_fuso_hemisferio(-48.0, -10), (23, "S"))
        self.assertEqual(identificar_fuso_hemisferio(-42.0, -10), (24, "S"))
        self.assertEqual(identificar_fuso_hemisferio(-54.0, 0.0), (22, "N"))
        self.assertEqual(identificar_fuso_hemisferio(-180.0, 0.0), (1, "N"))
        self.assertEqual(identificar_fuso_hemisferio(180.0, 0.0), (60, "N"))

    def test_coordenadas_invalidas_e_fora_do_dominio(self):
        for longitude, latitude in [
            (math.nan, 0),
            (0, math.inf),
            (-180.1, 0),
            (180.1, 0),
            (0, -80.1),
            (0, 84.1),
        ]:
            with self.subTest(longitude=longitude, latitude=latitude):
                with self.assertRaises(ErroDefinicaoSrcUtm):
                    identificar_fuso_hemisferio(longitude, latitude)

    def test_src_indisponivel_ou_inexistente(self):
        with self.assertRaisesRegex(ErroDefinicaoSrcUtm, "Não há SRC EPSG"):
            obter_src_sirgas_utm(26, "S")
        with self.assertRaisesRegex(ErroDefinicaoSrcUtm, "não está disponível"):
            obter_src_sirgas_utm(
                23, "S", lambda _codigo: QgsCoordinateReferenceSystem()
            )


class DefinicaoProjetoTest(unittest.TestCase):
    def setUp(self):
        self.projeto = QgsProject.instance()
        self.projeto.clear()
        self.canvas = QgsMapCanvas()

    def tearDown(self):
        self.canvas.setLayers([])
        self.projeto.clear()

    def test_src_ja_correto_nao_altera(self):
        crs = QgsCoordinateReferenceSystem("EPSG:31983")
        camada = camada_ponto("EPSG:31983")
        self.projeto.addMapLayer(camada)
        self.projeto.setCrs(crs)
        self.canvas.setDestinationCrs(crs)
        self.canvas.setLayers([camada])
        self.canvas.setExtent(QgsRectangle(150000, 8200000, 250000, 8300000))
        resultado = definir_src_projeto_em_utm(self.projeto, self.canvas)
        self.assertFalse(resultado.alterado)
        self.assertEqual(resultado.crs.authid(), "EPSG:31983")

    def test_altera_projeto_preserva_src_da_camada_e_localizacao(self):
        origem = QgsCoordinateReferenceSystem("EPSG:4674")
        camada = camada_ponto("EPSG:4674")
        self.projeto.addMapLayer(camada)
        self.projeto.setCrs(origem)
        self.canvas.setDestinationCrs(origem)
        self.canvas.setLayers([camada])
        self.canvas.setExtent(QgsRectangle(-48.2, -16.1, -47.6, -15.5))

        resultado = definir_src_projeto_em_utm(self.projeto, self.canvas)

        self.assertTrue(resultado.alterado)
        self.assertEqual(self.projeto.crs().authid(), "EPSG:31983")
        self.assertEqual(camada.crs().authid(), "EPSG:4674")
        self.assertEqual(self.canvas.mapSettings().destinationCrs().authid(), "EPSG:31983")
        self.assertFalse(self.canvas.extent().isEmpty())
        centro_geografico = QgsCoordinateTransform(
            resultado.crs, origem, self.projeto.transformContext()
        ).transform(self.canvas.extent().center())
        self.assertAlmostEqual(centro_geografico.x(), -47.9, places=2)
        self.assertAlmostEqual(centro_geografico.y(), -15.8, places=2)

    def test_projeto_sem_camadas_e_tratado(self):
        self.projeto.setCrs(QgsCoordinateReferenceSystem("EPSG:4674"))
        self.canvas.setDestinationCrs(QgsCoordinateReferenceSystem("EPSG:4674"))
        self.canvas.setExtent(QgsRectangle(-48, -16, -47, -15))
        with self.assertRaisesRegex(ErroDefinicaoSrcUtm, "não possui camadas visíveis"):
            definir_src_projeto_em_utm(self.projeto, self.canvas)


class InterfacePluginTest(unittest.TestCase):
    def test_registro_ordem_abertura_e_remocao_de_acoes(self):
        iface = IfaceFalsa()
        plugin = GeoAgrimensorPlugin(iface)
        plugin.initGui()
        try:
            self.assertGreaterEqual(
                QgsExpression.functionIndex("geo_agrimensor_elip_measure"), 0
            )
            self.assertGreaterEqual(
                QgsExpression.functionIndex("geo_agrimensor_sgl_measure"), 0
            )
            self.assertIsNotNone(plugin.action_importar_pontos)
            self.assertIsNotNone(plugin.action_definir_utm)
            self.assertIsNotNone(plugin.action_dividir_poligonos)
            self.assertEqual(
                plugin.toolbar.actions(),
                [
                    plugin.action_importar_pontos,
                    plugin.action_definir_utm,
                    plugin.action_geoxyz,
                    plugin.action_medir_camadas,
                    plugin.action_dividir_poligonos,
                    plugin.action_importar_kml,
                    plugin.action_extrair_selecao,
                    plugin.action_youtube,
                ],
            )
            self.assertIn(plugin.action_youtube, plugin.menu.actions())
            self.assertEqual(
                plugin.menu_geotools.actions(),
                [
                    plugin.action_importar_pontos,
                    plugin.action_definir_utm,
                    plugin.action_geoxyz,
                    plugin.action_medir_camadas,
                    plugin.action_dividir_poligonos,
                    plugin.action_importar_kml,
                    plugin.action_extrair_selecao,
                    plugin.action_extrair_outro_src,
                ],
            )
            self.assertEqual(plugin.action_importar_pontos.toolTip(), "Importar Pontos")
            with patch(
                "geo_agrimensor.plugin.processing.execAlgorithmDialog"
            ) as abrir_dialogo:
                plugin.action_importar_pontos.trigger()
                abrir_dialogo.assert_called_once_with(
                    "geo_agrimensor:importar_pontos", {}
                )
                abrir_dialogo.reset_mock()
                plugin.action_medir_camadas.trigger()
                abrir_dialogo.assert_called_once_with(
                    "geo_agrimensor:medir_camadas", {}
                )
                abrir_dialogo.reset_mock()
                plugin.action_dividir_poligonos.trigger()
                abrir_dialogo.assert_called_once_with(
                    "geo_agrimensor:dividir_poligonos", {}
                )
            algoritmo = QgsApplication.processingRegistry().algorithmById(
                "geo_agrimensor:definir_src_utm"
            )
            self.assertIsNotNone(algoritmo)
            self.assertEqual(algoritmo.group(), "GeoTools")
        finally:
            acao = plugin.action_definir_utm
            toolbar = plugin.toolbar
            menu = plugin.menu
            plugin.unload()
        self.assertNotIn(toolbar, iface.mainWindow().findChildren(type(toolbar)))
        self.assertNotIn(menu.menuAction(), iface.mainWindow().menuBar().actions())
        self.assertIsNone(
            QgsApplication.processingRegistry().algorithmById(
                "geo_agrimensor:definir_src_utm"
            )
        )
        self.assertIsNone(plugin.action_definir_utm)
        self.assertIsNone(plugin.action_importar_pontos)
        self.assertIsNone(plugin.action_medir_camadas)
        self.assertIsNone(plugin.action_dividir_poligonos)
        self.assertIsNone(plugin.action_memorial_descritivo)
        self.assertIsNone(plugin.action_geoxyz)
        self.assertIsNone(plugin.action_importar_kml)
        self.assertIsNone(plugin.action_extrair_selecao)
        self.assertIsNone(plugin.action_extrair_outro_src)
        self.assertIsNone(plugin.action_youtube)
        self.assertIsNone(plugin.medicao_refresher)
        self.assertLess(
            QgsExpression.functionIndex("geo_agrimensor_elip_measure"), 0
        )
        self.assertLess(
            QgsExpression.functionIndex("geo_agrimensor_sgl_measure"), 0
        )

    def test_recarregamento_nao_duplica_acoes_ou_barra(self):
        iface = IfaceFalsa()
        plugin = GeoAgrimensorPlugin(iface)
        plugin.initGui()
        plugin.unload()
        plugin.initGui()
        try:
            barras = [
                barra
                for barra in iface.mainWindow().findChildren(type(plugin.toolbar))
                if barra.objectName() == "GeoAgrimensorToolbar"
            ]
            acoes = plugin.toolbar.actions()
            self.assertEqual(len(barras), 1)
            self.assertEqual(
                [acao.objectName() for acao in acoes],
                [
                    "GeoAgrimensorImportarPontosAction",
                    "GeoAgrimensorDefinirSrcUtmAction",
                    "GeoAgrimensorGeoXYZAction",
                    "GeoAgrimensorMedirCamadasAction",
                    "GeoAgrimensorDividirPoligonosAction",
                    "GeoAgrimensorImportarKmlAction",
                    "GeoAgrimensorExtrairSelecaoAction",
                    "GeoAgrimensorYouTubeAction",
                ],
            )
        finally:
            plugin.unload()


if __name__ == "__main__":
    unittest.main(verbosity=2)
