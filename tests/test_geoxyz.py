"""Testes focados da importação GeoXYZ."""

import gc
from pathlib import Path
import unittest
from unittest.mock import patch

from qgis.PyQt.QtCore import QEvent, Qt
from qgis.PyQt.QtGui import QColor, QKeyEvent
from qgis.PyQt.QtWidgets import QApplication, QMainWindow
from qgis.core import (
    QgsApplication,
    QgsCoordinateReferenceSystem,
    QgsCoordinateTransform,
    QgsFeature,
    QgsGeometry,
    QgsPoint,
    QgsPointXY,
    QgsProject,
    QgsRectangle,
    Qgis,
    QgsVectorLayer,
    QgsWkbTypes,
)
from qgis.gui import QgsMapCanvas, QgsMapTool, QgsMessageBar

from geo_agrimensor.geoxyz import (
    ErroGeoXYZ,
    ErroExportacaoGeoXYZ,
    aplicar_rotulagem_nome,
    criar_camada_resultado,
    determinar_src_exportacao,
    gerar_wkt_exportacao,
    geometria_de_coordenadas,
    geometria_de_wkt,
    salvar_camada_geopackage,
    texto_previa,
    validar_geometria_e_src,
)
from geo_agrimensor.geoxyz_dialog import GeoXYZDialog
from geo_agrimensor.geoxyz_map_tool import GeoXYZSelectionMapTool
from geo_agrimensor.plugin import GeoAgrimensorPlugin


from tests.qgis_test_app import APP, diretorio_temporario_qgis


class IfaceFalsa:
    def __init__(self):
        self._janela = QMainWindow()
        self._canvas = QgsMapCanvas(self._janela)
        self._mensagens = QgsMessageBar(self._janela)
        self._active = None

    def mainWindow(self):
        return self._janela

    def mapCanvas(self):
        return self._canvas

    def messageBar(self):
        return self._mensagens

    def activeLayer(self):
        return self._active


def criar_camada_exportacao(pontos, crs="EPSG:4674", com_z=False):
    tipo = "PointZ" if com_z else "Point"
    camada = QgsVectorLayer(
        f"{tipo}?crs={crs}&field=Nome:string&field=Altitude:string",
        "Pontos para exportar",
        "memory",
    )
    feicoes = []
    for x, y, z, nome, altitude in pontos:
        feicao = QgsFeature(camada.fields())
        feicao.setAttributes([nome, altitude])
        if com_z:
            feicao.setGeometry(QgsGeometry(QgsPoint(x, y, z)))
        else:
            feicao.setGeometry(QgsGeometry.fromPointXY(QgsPointXY(x, y)))
        feicoes.append(feicao)
    camada.dataProvider().addFeatures(feicoes)
    return camada


class GeometriaGeoXYZTest(unittest.TestCase):
    def test_coordenadas_individuais_2d_3d_negativas_e_separadores(self):
        ponto_2d = geometria_de_coordenadas("-38,95", "-4.29")
        self.assertEqual(ponto_2d.wkbType(), QgsWkbTypes.Point)
        self.assertEqual(
            (ponto_2d.constGet().x(), ponto_2d.constGet().y()), (-38.95, -4.29)
        )

        ponto_z = geometria_de_coordenadas("548854.331", "9524461,348", "71.311")
        self.assertEqual(ponto_z.wkbType(), QgsWkbTypes.PointZ)
        self.assertAlmostEqual(ponto_z.constGet().z(), 71.311)

    def test_wkt_point_e_pointz(self):
        ponto = geometria_de_wkt("Point (548854.331 9524461.348)")
        ponto_z = geometria_de_wkt("Point Z (548854.331 9524461.348 71.311)")
        self.assertEqual(ponto.wkbType(), QgsWkbTypes.Point)
        self.assertEqual(ponto_z.wkbType(), QgsWkbTypes.PointZ)
        self.assertEqual(ponto_z.constGet().z(), 71.311)

    def test_coordenadas_e_wkt_invalidos(self):
        coordenadas_invalidas = [
            ("", "2", ""),
            ("1.2,3", "2", ""),
            ("NaN", "2", ""),
            ("1", "inf", ""),
            ("1", "2", "inválido"),
        ]
        for valores in coordenadas_invalidas:
            with self.subTest(valores=valores), self.assertRaises(ErroGeoXYZ):
                geometria_de_coordenadas(*valores)

        wkts_invalidos = [
            "texto inválido",
            "POINT EMPTY",
            "MULTIPOINT ((1 2))",
            "LINESTRING (1 2, 3 4)",
            "POLYGON ((0 0, 1 0, 1 1, 0 0))",
            "POINT M (1 2 3)",
            "POINT ZM (1 2 3 4)",
        ]
        for wkt in wkts_invalidos:
            with self.subTest(wkt=wkt), self.assertRaises(ErroGeoXYZ):
                geometria_de_wkt(wkt)

    def test_src_geografico_e_limites(self):
        crs = QgsCoordinateReferenceSystem("EPSG:4674")
        validar_geometria_e_src(geometria_de_coordenadas("-180", "90"), crs)
        for x, y in [("180.1", "0"), ("0", "-90.1")]:
            with self.subTest(x=x, y=y), self.assertRaises(ErroGeoXYZ):
                validar_geometria_e_src(geometria_de_coordenadas(x, y), crs)

    def test_previa_preserva_dimensao(self):
        self.assertTrue(texto_previa(geometria_de_coordenadas("1", "2")).startswith("Point ("))
        self.assertTrue(
            texto_previa(geometria_de_coordenadas("1", "2", "3")).startswith("Point Z (")
        )


class SaidaGeoXYZTest(unittest.TestCase):
    def setUp(self):
        QgsProject.instance().clear()
        self.crs = QgsCoordinateReferenceSystem("EPSG:31983")

    def tearDown(self):
        QgsProject.instance().clear()

    def test_camada_temporaria_preserva_atributos_src_e_geometria(self):
        camada = criar_camada_resultado(
            geometria_de_coordenadas("500000", "8200000", "725,25"),
            self.crs,
            "0012",
            "Marco principal",
        )
        self.assertTrue(camada.isValid())
        self.assertEqual(camada.crs().authid(), "EPSG:31983")
        self.assertTrue(QgsWkbTypes.hasZ(camada.wkbType()))
        feicao = next(camada.getFeatures())
        self.assertEqual(feicao["Nome"], "0012")
        self.assertEqual(feicao["Descrição"], "Marco principal")

    def test_rotulagem_nome_buffer_e_preservacao_dos_dados(self):
        camada = criar_camada_resultado(
            geometria_de_coordenadas("500000.123", "8200000.456"),
            self.crs,
            "0012",
            "Marco principal",
        )
        feicao_antes = next(camada.getFeatures())
        wkt_antes = feicao_antes.geometry().asWkt(17)
        atributos_antes = feicao_antes.attributes()

        aplicar_rotulagem_nome(camada)

        self.assertTrue(camada.labelsEnabled())
        configuracao = camada.labeling().settings()
        self.assertEqual(configuracao.fieldName, "Nome")
        self.assertFalse(configuracao.isExpression)
        self.assertEqual(configuracao.placement, Qgis.LabelPlacement.AroundPoint)
        self.assertEqual(configuracao.dist, 2.0)
        self.assertEqual(configuracao.distUnits, Qgis.RenderUnit.Millimeters)
        formato = configuracao.format()
        self.assertEqual(formato.font().family(), "Arial")
        self.assertEqual(formato.size(), 10.0)
        self.assertEqual(formato.sizeUnit(), Qgis.RenderUnit.Points)
        self.assertEqual(formato.color(), QColor(Qt.black))
        self.assertTrue(formato.buffer().enabled())
        self.assertEqual(formato.buffer().color(), QColor(Qt.white))
        self.assertEqual(formato.buffer().size(), 1.0)
        self.assertEqual(
            formato.buffer().sizeUnit(), Qgis.RenderUnit.Millimeters
        )
        feicao_depois = next(camada.getFeatures())
        self.assertEqual(feicao_depois.geometry().asWkt(17), wkt_antes)
        self.assertEqual(feicao_depois.attributes(), atributos_antes)

    def test_nome_vazio_nao_cria_texto_ficticio(self):
        camada = criar_camada_resultado(
            geometria_de_coordenadas("1", "2"), self.crs, "", "Sem nome"
        )
        aplicar_rotulagem_nome(camada)
        self.assertEqual(next(camada.getFeatures())["Nome"], "")
        self.assertEqual(camada.labeling().settings().fieldName, "Nome")

    def test_saida_geopackage(self):
        camada = criar_camada_resultado(
            geometria_de_wkt("POINT (500000 8200000)"), self.crs, "007", "Teste"
        )
        with diretorio_temporario_qgis() as pasta:
            saida, caminho = salvar_camada_geopackage(
                camada, str(Path(pasta) / "geoxyz"), QgsProject.instance()
            )
            self.assertTrue(Path(caminho).exists())
            self.assertEqual(saida.featureCount(), 1)
            self.assertEqual(next(saida.getFeatures())["Nome"], "007")
            aplicar_rotulagem_nome(saida)
            self.assertTrue(saida.labelsEnabled())
            self.assertEqual(saida.labeling().settings().fieldName, "Nome")
            saida.setDataSource("", "GeoXYZ encerrado", "ogr")
            del saida
            gc.collect()

    def test_erro_nao_adiciona_saida_parcial_ao_projeto(self):
        quantidade = len(QgsProject.instance().mapLayers())
        with self.assertRaises(ErroGeoXYZ):
            geometria_de_coordenadas("inválido", "2")
        self.assertEqual(len(QgsProject.instance().mapLayers()), quantidade)


class ExportacaoGeoXYZTest(unittest.TestCase):
    def setUp(self):
        QgsProject.instance().clear()
        QgsProject.instance().setCrs(QgsCoordinateReferenceSystem("EPSG:31983"))

    def tearDown(self):
        QgsProject.instance().clear()

    def test_point_pointz_um_ou_varios_e_ordem_deterministica(self):
        camada = criar_camada_exportacao(
            [(-47.9, -15.8, 100.25, "B", "200"), (-47.8, -15.7, 101.5, "A", "201")],
            com_z=True,
        )
        feicoes = list(camada.getFeatures())
        crs = determinar_src_exportacao(camada, feicoes, "original")
        texto_2d = gerar_wkt_exportacao(camada, reversed(feicoes), crs, "sem")
        self.assertEqual(len(texto_2d.splitlines()), 2)
        self.assertTrue(all(linha.startswith("Point (") for linha in texto_2d.splitlines()))
        texto_z = gerar_wkt_exportacao(camada, feicoes[:1], crs, "geometria")
        self.assertEqual(texto_z, "Point Z (-47.9 -15.8 100.25)")

    def test_ausencia_de_selecao_e_altitude_invalida(self):
        camada = criar_camada_exportacao([(1, 2, 0, "A", "inválida")])
        crs = camada.crs()
        with self.assertRaisesRegex(ErroExportacaoGeoXYZ, "Selecione um ou mais"):
            gerar_wkt_exportacao(camada, [], crs, "sem")
        feicoes = list(camada.getFeatures())
        with self.assertRaisesRegex(ErroExportacaoGeoXYZ, "não possui altitude"):
            gerar_wkt_exportacao(camada, feicoes, crs, "geometria")
        with self.assertRaisesRegex(ErroExportacaoGeoXYZ, "altitude inválida"):
            gerar_wkt_exportacao(camada, feicoes, crs, "atributo", "Altitude")

    def test_altitude_de_atributo_e_precisao_personalizada(self):
        camada = criar_camada_exportacao(
            [(500000.123456, 8200000.987654, 0, "P", "71,3114")],
            "EPSG:31983",
        )
        feicoes = list(camada.getFeatures())
        texto = gerar_wkt_exportacao(
            camada, feicoes, camada.crs(), "atributo", "Altitude", 3, 2
        )
        self.assertEqual(texto, "Point Z (500000.123 8200000.988 71.31)")

    def test_src_original_projeto_geografico_personalizado_e_utm(self):
        camada = criar_camada_exportacao([(-47.9, -15.8, 123.456, "P", "")], com_z=True)
        feicoes = list(camada.getFeatures())
        self.assertEqual(
            determinar_src_exportacao(camada, feicoes, "original").authid(),
            "EPSG:4674",
        )
        self.assertEqual(
            determinar_src_exportacao(camada, feicoes, "projeto").authid(),
            "EPSG:31983",
        )
        self.assertEqual(
            determinar_src_exportacao(camada, feicoes, "geografico").authid(),
            "EPSG:4674",
        )
        personalizado = QgsCoordinateReferenceSystem("EPSG:3857")
        self.assertEqual(
            determinar_src_exportacao(
                camada, feicoes, "personalizado", crs_personalizado=personalizado
            ).authid(),
            "EPSG:3857",
        )
        utm = determinar_src_exportacao(camada, feicoes, "utm")
        self.assertEqual(utm.authid(), "EPSG:31983")
        texto = gerar_wkt_exportacao(
            camada, feicoes, utm, "geometria", casas_xy=3, casas_z=3
        )
        self.assertTrue(texto.startswith("Point Z ("))
        self.assertTrue(texto.endswith(" 123.456)"))

    def test_utm_rejeita_pontos_em_fusos_distintos(self):
        camada = criar_camada_exportacao(
            [(-47.9, -15.8, 0, "A", ""), (-41.9, -15.8, 0, "B", "")]
        )
        with self.assertRaisesRegex(ErroExportacaoGeoXYZ, "fusos ou hemisférios diferentes"):
            determinar_src_exportacao(camada, list(camada.getFeatures()), "utm")

    def test_exportacao_e_compativel_com_importacao_e_preserva_origem(self):
        camada = criar_camada_exportacao(
            [(-47.9123456789, -15.8123456789, 88.7654321, "P", "")], com_z=True
        )
        feicao_antes = next(camada.getFeatures())
        wkt_antes = feicao_antes.geometry().asWkt(17)
        atributos_antes = feicao_antes.attributes()
        texto = gerar_wkt_exportacao(
            camada, [feicao_antes], camada.crs(), "geometria"
        )
        importada = geometria_de_wkt(texto)
        self.assertEqual(importada.wkbType(), QgsWkbTypes.PointZ)
        self.assertEqual(importada.constGet().z(), 88.7654321)
        feicao_depois = next(camada.getFeatures())
        self.assertEqual(feicao_depois.geometry().asWkt(17), wkt_antes)
        self.assertEqual(feicao_depois.attributes(), atributos_antes)


class DialogoGeoXYZTest(unittest.TestCase):
    def setUp(self):
        QgsProject.instance().clear()
        QgsProject.instance().setCrs(QgsCoordinateReferenceSystem("EPSG:4674"))
        self.iface = IfaceFalsa()
        self.iface.mapCanvas().setDestinationCrs(
            QgsCoordinateReferenceSystem("EPSG:4674")
        )

    def tearDown(self):
        QgsProject.instance().clear()

    def test_previa_automatica_e_importacao_temporaria(self):
        dialogo = GeoXYZDialog(self.iface)
        dialogo.seletor_crs.setCrs(QgsCoordinateReferenceSystem("EPSG:4674"))
        dialogo.campo_x.setText("-38,95")
        dialogo.campo_y.setText("-4,29")
        dialogo.campo_nome.setText("0001")
        self.assertIn("Point", dialogo.campo_previa.text())
        self.assertTrue(dialogo.botao_importar.isEnabled())
        self.assertTrue(dialogo.exibir_rotulo.isChecked())
        dialogo.centralizar.setChecked(False)
        dialogo.importar()
        camadas = list(QgsProject.instance().mapLayers().values())
        self.assertEqual(len(camadas), 1)
        self.assertEqual(next(camadas[0].getFeatures())["Nome"], "0001")
        self.assertTrue(camadas[0].labelsEnabled())
        dialogo.close()

    def test_opcao_desmarcada_nao_habilita_rotulagem(self):
        dialogo = GeoXYZDialog(self.iface)
        dialogo.seletor_crs.setCrs(QgsCoordinateReferenceSystem("EPSG:4674"))
        dialogo.campo_x.setText("-38.95")
        dialogo.campo_y.setText("-4.29")
        dialogo.exibir_rotulo.setChecked(False)
        dialogo.centralizar.setChecked(False)
        dialogo.importar()
        camada = next(iter(QgsProject.instance().mapLayers().values()))
        self.assertFalse(camada.labelsEnabled())
        dialogo.close()

    def test_wkt_invalido_desabilita_importacao_e_exportar_disponivel(self):
        dialogo = GeoXYZDialog(self.iface)
        dialogo.tipo_entrada.setCurrentIndex(1)
        dialogo.campo_wkt.setPlainText("LINESTRING (0 0, 1 1)")
        self.assertFalse(dialogo.botao_importar.isEnabled())
        self.assertEqual(dialogo.campo_previa.text(), "")
        self.assertTrue(dialogo.abas.isTabEnabled(1))
        dialogo.close()

    def test_previa_exportacao_selecao_copia_e_txt(self):
        camada = criar_camada_exportacao(
            [(-47.9, -15.8, 0, "A", "10"), (-47.8, -15.7, 0, "B", "20")]
        )
        QgsProject.instance().addMapLayer(camada)
        self.iface._active = camada
        dialogo = GeoXYZDialog(self.iface)
        dialogo.camada_exportacao.setLayer(camada)
        self.assertEqual(
            dialogo.mensagem_exportacao.text(),
            "Selecione um ou mais pontos no mapa.",
        )
        self.assertFalse(dialogo.botao_copiar.isEnabled())

        camada.selectByIds([feicao.id() for feicao in camada.getFeatures()])
        self.assertEqual(dialogo.quantidade_selecionada.text(), "2")
        linhas = dialogo.previa_exportacao.toPlainText().splitlines()
        self.assertEqual(len(linhas), 2)
        self.assertTrue(dialogo.botao_copiar.isEnabled())
        dialogo.copiar_exportacao()
        self.assertEqual(
            QApplication.clipboard().text(), dialogo.previa_exportacao.toPlainText()
        )

        with diretorio_temporario_qgis() as pasta:
            destino = Path(pasta) / "pontos.txt"
            with patch(
                "geo_agrimensor.geoxyz_dialog.QFileDialog.getSaveFileName",
                return_value=(str(destino), "Arquivo de texto (*.txt)"),
            ):
                dialogo.salvar_exportacao_txt()
            self.assertEqual(
                destino.read_text(encoding="utf-8"),
                dialogo.previa_exportacao.toPlainText(),
            )

        camada.removeSelection()
        self.assertEqual(dialogo.previa_exportacao.toPlainText(), "")
        self.assertFalse(dialogo.botao_salvar_txt.isEnabled())
        dialogo.close()

    def test_registro_ordem_dialogo_unico_e_remocao(self):
        plugin = GeoAgrimensorPlugin(self.iface)
        plugin.initGui()
        try:
            self.assertEqual(
                [acao.objectName() for acao in plugin.toolbar.actions()],
                [
                    "GeoAgrimensorImportarPontosAction",
                    "GeoAgrimensorDefinirSrcUtmAction",
                    "GeoAgrimensorGeoXYZAction",
                    "GeoAgrimensorMedirCamadasAction",
                    "GeoAgrimensorDividirPoligonosAction",
                    "GeoAgrimensorMemorialDescritivoAction",
                ],
            )
            plugin.action_geoxyz.trigger()
            primeiro = plugin.geoxyz_dialog
            plugin.action_geoxyz.trigger()
            self.assertIs(plugin.geoxyz_dialog, primeiro)
            self.assertIsNotNone(
                QgsApplication.processingRegistry().algorithmById(
                    "geo_agrimensor:geoxyz"
                )
            )
        finally:
            dialogo = plugin.geoxyz_dialog
            plugin.unload()
        self.assertIsNone(plugin.action_geoxyz)
        self.assertIsNone(plugin.geoxyz_dialog)
        self.assertFalse(dialogo.isVisible())

    def _preparar_selecao_interativa(self):
        camada = criar_camada_exportacao(
            [
                (-47.9000, -15.8000, 0, "A", ""),
                (-47.8900, -15.7900, 0, "B", ""),
            ]
        )
        QgsProject.instance().addMapLayer(camada)
        self.iface._active = camada
        canvas = self.iface.mapCanvas()
        canvas.resize(800, 600)
        crs_mapa = QgsCoordinateReferenceSystem("EPSG:3857")
        canvas.setDestinationCrs(crs_mapa)
        transformacao = QgsCoordinateTransform(
            camada.crs(), crs_mapa, QgsProject.instance().transformContext()
        )
        pontos_mapa = [
            transformacao.transform(feicao.geometry().constGet().x(), feicao.geometry().constGet().y())
            for feicao in camada.getFeatures()
        ]
        canvas.setLayers([camada])
        canvas.setExtent(
            QgsRectangle(
                min(p.x() for p in pontos_mapa) - 1000,
                min(p.y() for p in pontos_mapa) - 1000,
                max(p.x() for p in pontos_mapa) + 1000,
                max(p.y() for p in pontos_mapa) + 1000,
            )
        )
        canvas.refresh()
        QApplication.processEvents()
        dialogo = GeoXYZDialog(self.iface)
        dialogo.camada_exportacao.setLayer(camada)
        dialogo.abas.setCurrentIndex(1)
        return camada, canvas, dialogo, pontos_mapa

    def test_selecao_interativa_alterna_varios_e_ignora_clique_vazio(self):
        camada, canvas, dialogo, pontos_mapa = self._preparar_selecao_interativa()
        dados_antes = [
            (f.id(), f.geometry().asWkt(17), f.attributes())
            for f in camada.getFeatures()
        ]
        dialogo.ativar_selecao_interativa()
        ferramenta = dialogo._ferramenta_selecao
        self.assertIsInstance(ferramenta, GeoXYZSelectionMapTool)
        self.assertIs(canvas.mapTool(), ferramenta)

        pixels = [canvas.mapSettings().mapToPixel().transform(p) for p in pontos_mapa]
        ferramenta.alternar_ponto_em_pixel(round(pixels[0].x()), round(pixels[0].y()))
        self.assertEqual(camada.selectedFeatureCount(), 1)
        self.assertEqual(dialogo.quantidade_selecionada.text(), "1")
        self.assertEqual(len(dialogo.previa_exportacao.toPlainText().splitlines()), 1)
        ferramenta.alternar_ponto_em_pixel(round(pixels[1].x()), round(pixels[1].y()))
        self.assertEqual(camada.selectedFeatureCount(), 2)

        selecao_antes = camada.selectedFeatureIds()
        self.assertIsNone(ferramenta.alternar_ponto_em_pixel(2, 2))
        self.assertEqual(camada.selectedFeatureIds(), selecao_antes)
        ferramenta.alternar_ponto_em_pixel(round(pixels[0].x()), round(pixels[0].y()))
        self.assertEqual(camada.selectedFeatureCount(), 1)

        dialogo.limpar_selecao()
        self.assertEqual(camada.selectedFeatureCount(), 0)
        self.assertEqual(dialogo.previa_exportacao.toPlainText(), "")
        dados_depois = [
            (f.id(), f.geometry().asWkt(17), f.attributes())
            for f in camada.getFeatures()
        ]
        self.assertEqual(dados_depois, dados_antes)
        dialogo.close()

    def test_finalizacao_esc_e_fechamento_restauram_ferramenta_anterior(self):
        camada, canvas, dialogo, _ = self._preparar_selecao_interativa()
        anterior = QgsMapTool(canvas)
        canvas.setMapTool(anterior)
        camada.selectByIds([next(camada.getFeatures()).id()])
        dialogo.ativar_selecao_interativa()
        dialogo.finalizar_selecao_interativa()
        self.assertIs(canvas.mapTool(), anterior)
        self.assertEqual(camada.selectedFeatureCount(), 1)

        dialogo.ativar_selecao_interativa()
        ferramenta = dialogo._ferramenta_selecao
        evento_esc = QKeyEvent(QEvent.KeyPress, Qt.Key_Escape, Qt.NoModifier)
        ferramenta.keyPressEvent(evento_esc)
        self.assertIs(canvas.mapTool(), anterior)
        self.assertEqual(camada.selectedFeatureCount(), 1)
        self.assertIsNone(dialogo._ferramenta_selecao)

        dialogo.ativar_selecao_interativa()
        dialogo.close()
        self.assertIs(canvas.mapTool(), anterior)
        self.assertIsNone(dialogo._ferramenta_selecao)

    def test_troca_de_aba_e_camada_finaliza_selecao(self):
        _, canvas, dialogo, _ = self._preparar_selecao_interativa()
        anterior = QgsMapTool(canvas)
        canvas.setMapTool(anterior)
        dialogo.ativar_selecao_interativa()
        dialogo.abas.setCurrentIndex(0)
        self.assertIs(canvas.mapTool(), anterior)
        self.assertIsNone(dialogo._ferramenta_selecao)
        segunda = criar_camada_exportacao([(-47.8, -15.7, 0, "C", "")])
        QgsProject.instance().addMapLayer(segunda)
        dialogo.abas.setCurrentIndex(1)
        dialogo.ativar_selecao_interativa()
        dialogo.camada_exportacao.setLayer(segunda)
        self.assertIs(canvas.mapTool(), anterior)
        self.assertIsNone(dialogo._ferramenta_selecao)
        dialogo.close()


if __name__ == "__main__":
    unittest.main(verbosity=2)
