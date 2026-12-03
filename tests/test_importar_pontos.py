"""Testes focados do PROMPT 001 em uma instalação real do QGIS."""

import gc
from pathlib import Path
import unittest

from qgis.core import (
    Qgis,
    QgsApplication,
    QgsCoordinateReferenceSystem,
    QgsFeature,
    QgsGeometry,
    QgsProcessing,
    QgsProcessingContext,
    QgsProcessingFeedback,
    QgsVectorFileWriter,
    QgsVectorLayer,
    QgsWkbTypes,
)

from geo_agrimensor.plugin import GeoAgrimensorPlugin
from geo_agrimensor.algorithms.importar_pontos import ImportarPontosAlgorithm


from tests.qgis_test_app import APP, diretorio_temporario_qgis

CSV_SIGEF_SINTETICO = """\
QRCODE;CODIGO;METODO_POSICIONAMENTO;TIPO_VERTICE;SIGMA_X;SIGMA_Y;SIGMA_Z;LADO;INDICE;X;Y;Z;GEOMETRIA_WKT;
QR-001;0001;PG1;M;0,17;0,18;0,29;0001/0002;1;41 12 12,345 W;09 23 45,678 S;123.47;POINT Z (-41.2034292 -9.3960217 123.47);
QR-002;0002;PG1;M;0,19;0,21;0,31;0002/0003;2;41 12 13,456 W;09 23 46,789 S;124.58;POINT Z (-41.2037378 -9.3963303 124.58);
QR-003;0003;PG1;M;0,22;0,23;0,32;0003/0004;3;41 12 14,567 W;09 23 48,901 S;125.69;POINT Z (-41.2040464 -9.3969169 125.69);
QR-004;0004;PG1;M;0,24;0,25;0,33;0004/0005;4;41 12 16,789 W;09 23 47,890 S;126.71;POINT Z (-41.2046636 -9.3966361 126.71);
QR-005;0005;PG1;M;0,26;0,27;0,34;0005/0006;5;41 12 15,678 W;09 23 44,567 S;127.82;POINT Z (-41.2043550 -9.3957131 127.82);
QR-006;0006;PG1;M;0,28;0,29;0,35;0006/0001;6;41 12 13,210 W;09 23 43,456 S;128.93;POINT Z (-41.2036694 -9.3954044 128.93);
"""


def criar_tabela(campos_uri, linhas):
    camada = QgsVectorLayer(f"None?{campos_uri}", "tabela", "memory")
    if not camada.isValid():
        raise AssertionError("Falha ao criar tabela de teste.")
    atributos = camada.fields()
    feicoes = []
    for linha in linhas:
        feicao = QgsFeature(atributos)
        feicao.setAttributes(linha)
        feicoes.append(feicao)
    camada.dataProvider().addFeatures(feicoes)
    return camada


def executar(camada, **alteracoes):
    parametros = {
        "INPUT": camada,
        "X_FIELD": "X",
        "Y_FIELD": "Y",
        "Z_FIELD": None,
        "DECIMAL_SEPARATOR": 0,
        "CRS": QgsCoordinateReferenceSystem("EPSG:31983"),
        "OUTPUT": QgsProcessing.TEMPORARY_OUTPUT,
    }
    parametros.update(alteracoes)
    contexto = QgsProcessingContext()
    algoritmo = ImportarPontosAlgorithm()
    algoritmo.initAlgorithm()
    resultados = algoritmo.processAlgorithm(
        parametros, contexto, QgsProcessingFeedback()
    )
    camada_saida = contexto.getMapLayer(resultados["OUTPUT"])
    return resultados, camada_saida, contexto


def carregar_csv_sigef(caminho):
    uri = (
        f"file:///{caminho.as_posix()}?type=csv&delimiter=;"
        "&useHeader=yes&detectTypes=no&geomType=none&subsetIndex=no&watchFile=no"
    )
    return QgsVectorLayer(uri, caminho.stem, "delimitedtext")


def converter_gms_referencia(texto):
    graus, minutos, segundos, hemisferio = texto.split()
    valor = int(graus) + int(minutos) / 60 + float(segundos.replace(",", ".")) / 3600
    return -valor if hemisferio.upper() in {"S", "W", "O"} else valor


class PluginTest(unittest.TestCase):
    def test_carrega_registra_e_descarrega_provider(self):
        plugin = GeoAgrimensorPlugin(None)
        plugin.initGui()
        try:
            provider = QgsApplication.processingRegistry().providerById("geo_agrimensor")
            self.assertIsNotNone(provider)
            self.assertEqual(provider.name(), "Geo Agrimensor")
            algoritmo = QgsApplication.processingRegistry().algorithmById(
                "geo_agrimensor:importar_pontos"
            )
            self.assertIsNotNone(algoritmo)
            self.assertEqual(algoritmo.group(), "GeoTools")
        finally:
            plugin.unload()
        self.assertIsNone(
            QgsApplication.processingRegistry().providerById("geo_agrimensor")
        )


class ImportarPontosTest(unittest.TestCase):
    def test_csv_sigef_sintetico_preserva_texto_importa_seis_pointz_e_compara_wkt(self):
        pasta = self.enterContext(diretorio_temporario_qgis())
        arquivo = Path(pasta) / "sigef_sintetico.csv"
        arquivo.write_text(CSV_SIGEF_SINTETICO, encoding="utf-8")
        tabela = carregar_csv_sigef(arquivo)
        self.assertTrue(tabela.isValid())
        self.assertEqual(tabela.featureCount(), 6)
        self.assertEqual(
            tabela.fields().names(),
            [
                "QRCODE", "CODIGO", "METODO_POSICIONAMENTO", "TIPO_VERTICE",
                "SIGMA_X", "SIGMA_Y", "SIGMA_Z", "LADO", "INDICE", "X", "Y",
                "Z", "GEOMETRIA_WKT",
            ],
        )
        primeira = next(tabela.getFeatures())
        self.assertEqual(primeira["X"], "41 12 12,345 W")
        self.assertEqual(primeira["Y"], "09 23 45,678 S")
        self.assertEqual(primeira["Z"], "123.47")
        self.assertEqual(primeira["SIGMA_X"], "0,17")

        _, saida, _ = executar(
            tabela,
            Z_FIELD="Z",
            CRS=QgsCoordinateReferenceSystem("EPSG:4674"),
        )
        self.assertEqual(saida.featureCount(), 6)
        self.assertEqual(saida.crs().authid(), "EPSG:4674")
        self.assertTrue(QgsWkbTypes.hasZ(saida.wkbType()))

        originais = list(tabela.getFeatures())
        importadas = list(saida.getFeatures())
        for original, importada in zip(originais, importadas, strict=True):
            self.assertEqual(importada.attributes(), original.attributes())
            ponto = importada.geometry().constGet()
            esperado_x = converter_gms_referencia(original["X"])
            esperado_y = converter_gms_referencia(original["Y"])
            self.assertAlmostEqual(ponto.x(), esperado_x, places=12)
            self.assertAlmostEqual(ponto.y(), esperado_y, places=12)
            self.assertAlmostEqual(ponto.z(), float(original["Z"]), places=12)

            ponto_wkt = QgsGeometry.fromWkt(original["GEOMETRIA_WKT"]).asPoint()
            self.assertLessEqual(abs(ponto.x() - ponto_wkt.x()), 1.5e-7)
            self.assertLessEqual(abs(ponto.y() - ponto_wkt.y()), 1.5e-7)

    def test_gms_separadores_por_campo_hemisferios_e_src(self):
        tabela = criar_tabela(
            "field=X:string&field=Y:string&field=Z:string",
            [["42 15 18,000 O", "10 30 36,000 S", "142.37"]],
        )
        _, saida, _ = executar(
            tabela,
            Z_FIELD="Z",
            CRS=QgsCoordinateReferenceSystem("EPSG:4674"),
        )
        ponto = next(saida.getFeatures()).geometry().constGet()
        self.assertAlmostEqual(ponto.x(), -42.255, places=12)
        self.assertAlmostEqual(ponto.y(), -10.51, places=12)
        self.assertAlmostEqual(ponto.z(), 142.37, places=12)

        tabela_ponto = criar_tabela(
            "field=X:string&field=Y:string",
            [["42 15 18.000 E", "10 30 36.000 N"]],
        )
        _, saida_ponto, _ = executar(
            tabela_ponto,
            CRS=QgsCoordinateReferenceSystem("EPSG:4674"),
        )
        ponto = next(saida_ponto.getFeatures()).geometry().asPoint()
        self.assertAlmostEqual(ponto.x(), 42.255, places=12)
        self.assertAlmostEqual(ponto.y(), 10.51, places=12)

        with self.assertRaisesRegex(Exception, "Selecione um SRC geográfico compatível"):
            executar(tabela, Z_FIELD="Z", CRS=QgsCoordinateReferenceSystem("EPSG:31984"))

    def test_gms_rejeita_limites_hemisferios_e_formatos_invalidos(self):
        casos = [
            ("181 00 00 W", "04 00 00 S"),
            ("180 00 00,001 W", "04 00 00 S"),
            ("38 60 00 W", "04 00 00 S"),
            ("38 00 60 W", "04 00 00 S"),
            ("38 00 00 N", "04 00 00 S"),
            ("38 00 00 W", "91 00 00 S"),
            ("38 00 00 W", "04 00 00 W"),
            ("-38 00 00 W", "04 00 00 S"),
        ]
        for x, y in casos:
            with self.subTest(x=x, y=y):
                tabela = criar_tabela(
                    "field=X:string&field=Y:string", [[x, y]]
                )
                with self.assertRaisesRegex(Exception, "coordenadas inválidas"):
                    executar(tabela, CRS=QgsCoordinateReferenceSystem("EPSG:4674"))

    def test_point_2d_preserva_atributos_crs_e_zero_inicial(self):
        tabela = criar_tabela(
            "field=Codigo:string&field=X:double&field=Y:double&field=Descricao:string",
            [["0012", 500000.125, 9200000.5, "Marco A"]],
        )
        _, saida, _ = executar(tabela)
        self.assertIsNotNone(saida)
        self.assertEqual(saida.featureCount(), 1)
        self.assertEqual(saida.crs().authid(), "EPSG:31983")
        self.assertEqual(QgsWkbTypes.flatType(saida.wkbType()), QgsWkbTypes.Point)
        self.assertFalse(QgsWkbTypes.hasZ(saida.wkbType()))
        feicao = next(saida.getFeatures())
        self.assertEqual(feicao["Codigo"], "0012")
        self.assertEqual(feicao["Descricao"], "Marco A")
        self.assertAlmostEqual(feicao.geometry().asPoint().x(), 500000.125)

    def test_pointz_quando_z_selecionado(self):
        tabela = criar_tabela(
            "field=X:string&field=Y:string&field=Altitude:string",
            [["10,25", "20,5", "123,75"]],
        )
        _, saida, _ = executar(
            tabela,
            Z_FIELD="Altitude",
            DECIMAL_SEPARATOR=2,
            CRS=QgsCoordinateReferenceSystem("EPSG:4674"),
        )
        self.assertTrue(QgsWkbTypes.hasZ(saida.wkbType()))
        ponto = next(saida.getFeatures()).geometry().constGet()
        self.assertAlmostEqual(ponto.x(), 10.25)
        self.assertAlmostEqual(ponto.y(), 20.5)
        self.assertAlmostEqual(ponto.z(), 123.75)

    def test_sugere_x_y_inequivocos_e_permite_mapeamento_manual(self):
        tabela = criar_tabela(
            "field=Este:double&field=Norte:double&field=X_manual:double&field=Y_manual:double",
            [[1.0, 2.0, 30.0, 40.0]],
        )
        _, automatica, contexto_automatico = executar(tabela, X_FIELD=None, Y_FIELD=None)
        ponto = next(automatica.getFeatures()).geometry().asPoint()
        self.assertEqual((ponto.x(), ponto.y()), (1.0, 2.0))
        _, manual, _ = executar(tabela, X_FIELD="X_manual", Y_FIELD="Y_manual")
        ponto = next(manual.getFeatures()).geometry().asPoint()
        self.assertEqual((ponto.x(), ponto.y()), (30.0, 40.0))

    def test_rejeita_vazio_nan_infinito_e_ambiguidade_sem_saida_parcial(self):
        casos = ["", "NaN", "inf"]
        for valor in casos:
            with self.subTest(valor=valor):
                tabela = criar_tabela(
                    "field=X:string&field=Y:string", [[valor, "2"]]
                )
                with self.assertRaisesRegex(Exception, "coordenadas inválidas"):
                    executar(tabela)

        tabela = criar_tabela(
            "field=X:string&field=Y:string", [["1.234,5", "2,0"]]
        )
        with self.assertRaisesRegex(Exception, "separador decimal é ambíguo"):
            executar(tabela)

        with diretorio_temporario_qgis() as pasta:
            destino = Path(pasta) / "nao_deve_existir.gpkg"
            tabela = criar_tabela(
                "field=X:string&field=Y:string", [["inválido", "2"]]
            )
            with self.assertRaisesRegex(Exception, "coordenadas inválidas"):
                executar(tabela, OUTPUT=str(destino))
            self.assertFalse(destino.exists())

    def test_txt_e_csv_por_provedor_delimitedtext(self):
        with diretorio_temporario_qgis() as pasta:
            pasta = Path(pasta)
            fontes = [
                (pasta / "pontos.txt", ";", "Codigo;X;Y\n001;10,5;20,25\n"),
                (pasta / "pontos.csv", ",", "Codigo,X,Y\n002,30.5,40.25\n"),
            ]
            for caminho, delimitador, conteudo in fontes:
                caminho.write_text(conteudo, encoding="utf-8")
                uri = (
                    f"file:///{caminho.as_posix()}?type=csv&delimiter={delimitador}"
                    "&useHeader=yes&detectTypes=no&geomType=none&subsetIndex=no&watchFile=no"
                )
                tabela = QgsVectorLayer(uri, caminho.stem, "delimitedtext")
                self.assertTrue(tabela.isValid(), caminho.suffix)
                _, saida, contexto = executar(
                    tabela,
                    DECIMAL_SEPARATOR=2 if caminho.suffix == ".txt" else 1,
                )
                self.assertEqual(saida.featureCount(), 1)
                self.assertEqual(next(saida.getFeatures())["Codigo"], "001" if caminho.suffix == ".txt" else "002")
                del saida, contexto, tabela
                gc.collect()

    def test_saida_geopackage(self):
        tabela = criar_tabela(
            "field=X:double&field=Y:double&field=Nome:string", [[1, 2, "A"]]
        )
        with diretorio_temporario_qgis() as pasta:
            destino = Path(pasta) / "pontos.gpkg"
            resultados, camada_saida, contexto = executar(tabela, OUTPUT=str(destino))
            self.assertTrue(destino.exists())
            camada = QgsVectorLayer(resultados["OUTPUT"], "resultado", "ogr")
            self.assertTrue(camada.isValid())
            self.assertEqual(camada.featureCount(), 1)
            del camada, camada_saida, contexto
            gc.collect()

    def test_planilhas_xlsx_e_ods_quando_drivers_disponiveis(self):
        tabela = criar_tabela(
            "field=Codigo:string&field=X:double&field=Y:double", [["007", 1.5, 2.5]]
        )
        drivers = {item.driverName for item in QgsVectorFileWriter.ogrDriverList()}
        configuracoes = [("XLSX", ".xlsx"), ("ODS", ".ods")]
        testados = 0
        with diretorio_temporario_qgis() as pasta:
            for driver, extensao in configuracoes:
                if driver not in drivers:
                    continue
                opcoes = QgsVectorFileWriter.SaveVectorOptions()
                opcoes.driverName = driver
                opcoes.layerName = "Pontos"
                opcoes.actionOnExistingFile = QgsVectorFileWriter.CreateOrOverwriteFile
                caminho = Path(pasta) / f"pontos{extensao}"
                resultado = QgsVectorFileWriter.writeAsVectorFormatV3(
                    tabela,
                    str(caminho),
                    QgsProcessingContext().transformContext(),
                    opcoes,
                )
                self.assertEqual(resultado[0], QgsVectorFileWriter.NoError, resultado)
                fonte = QgsVectorLayer(f"{caminho}|layername=Pontos", driver, "ogr")
                self.assertTrue(fonte.isValid(), driver)
                _, saida, contexto = executar(fonte)
                self.assertEqual(saida.featureCount(), 1)
                testados += 1
                del saida, contexto, fonte
                gc.collect()
        self.assertGreater(testados, 0, "Nenhum driver de planilha estava disponível.")


if __name__ == "__main__":
    unittest.main(verbosity=2)
