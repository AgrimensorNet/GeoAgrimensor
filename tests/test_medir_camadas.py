"""Testes focados do núcleo e algoritmo Medir Camadas."""

from pathlib import Path
import math
import unittest

from qgis.PyQt.QtCore import QMetaType, Qt
from qgis.PyQt.QtGui import QColor
from qgis.core import (
    QgsApplication,
    QgsCoordinateReferenceSystem,
    QgsExpression,
    QgsExpressionContext,
    QgsExpressionContextUtils,
    QgsFeature,
    QgsField,
    QgsFieldConstraints,
    QgsGeometry,
    QgsPalLayerSettings,
    QgsPoint,
    QgsProcessingContext,
    QgsProcessingFeedback,
    QgsProcessingParameterDefinition,
    QgsProject,
    QgsVectorLayerCache,
    QgsVectorLayer,
    QgsVectorLayerSimpleLabeling,
    Qgis,
)
from qgis.gui import QgsAttributeTableModel

from geo_agrimensor.algorithms.medir_camadas import MedirCamadasAlgorithm
from geo_agrimensor.medir_camadas import (
    ErroMedicaoCamadas,
    PROPRIEDADE_BASE,
    aplicar_plano_camadas_dinamicas,
    converter_area,
    converter_distancia,
    formatar_medicao,
    medir_camada,
    medir_geometria_elipsoidal,
    nome_campo_medicao,
    preparar_plano_camadas_dinamicas,
)
from geo_agrimensor.medir_camadas_expression import (
    registrar_funcao_elipsoidal,
    remover_funcao_elipsoidal,
)
from geo_agrimensor.medir_camadas_refresh import MedicaoVirtualFieldRefresher
from geo_agrimensor.medir_camadas_sgl import (
    distancia_horizontal,
    geocentrica_para_local,
    geodesica_para_geocentrica,
    medir_geometria_sgl,
)


from tests.qgis_test_app import APP, diretorio_temporario_qgis


def camada_wkt(tipo, wkts, crs="EPSG:31983", nome="Medicao"):
    camada = QgsVectorLayer(f"{tipo}?crs={crs}&field=nome:string", nome, "memory")
    feicoes = []
    for indice, wkt in enumerate(wkts):
        feicao = QgsFeature(camada.fields())
        feicao.setAttributes([f"F{indice + 1}"])
        feicao.setGeometry(QgsGeometry.fromWkt(wkt))
        feicoes.append(feicao)
    camada.dataProvider().addFeatures(feicoes)
    return camada


class FeedbackCaptura(QgsProcessingFeedback):
    def __init__(self):
        super().__init__()
        self.infos = []

    def pushInfo(self, info):
        self.infos.append(info)


class NucleoMedicaoTest(unittest.TestCase):
    def test_quadrado_area_perimetro_e_conversoes(self):
        camada = camada_wkt(
            "Polygon",
            ["POLYGON ((0 0, 100 0, 100 100, 0 100, 0 0))"],
        )
        resultado = medir_camada(camada)
        medicao = resultado.medicoes[0]
        self.assertEqual(resultado.crs_calculo.authid(), "EPSG:31983")
        self.assertAlmostEqual(medicao.area_m2, 10000.0)
        self.assertAlmostEqual(medicao.perimetro_m, 400.0)
        self.assertEqual(converter_area(medicao.area_m2, "ha"), 1.0)
        self.assertEqual(converter_area(medicao.area_m2, "km2"), 0.01)
        self.assertAlmostEqual(converter_area(4046.8564224, "ac"), 1.0)
        self.assertEqual(converter_distancia(1000, "km"), 1.0)
        self.assertEqual(converter_distancia(1, "cm"), 100.0)
        self.assertEqual(converter_distancia(1, "mm"), 1000.0)
        self.assertAlmostEqual(converter_distancia(1, "ft"), 3.280839895013123)

    def test_poligono_com_vazio_e_multipoligono(self):
        vazio = camada_wkt(
            "Polygon",
            [
                "POLYGON ((0 0, 100 0, 100 100, 0 100, 0 0), "
                "(40 40, 60 40, 60 60, 40 60, 40 40))"
            ],
        )
        medicao = medir_camada(vazio).medicoes[0]
        self.assertAlmostEqual(medicao.area_m2, 9600.0)
        self.assertAlmostEqual(medicao.perimetro_m, 480.0)

        multi = camada_wkt(
            "MultiPolygon",
            [
                "MULTIPOLYGON (((0 0, 100 0, 100 100, 0 100, 0 0)), "
                "((200 0, 300 0, 300 100, 200 100, 200 0)))"
            ],
        )
        medicao = medir_camada(multi).medicoes[0]
        self.assertAlmostEqual(medicao.area_m2, 20000.0)
        self.assertAlmostEqual(medicao.perimetro_m, 800.0)

    def test_linha_e_multilinha(self):
        linha = camada_wkt(
            "LineString", ["LINESTRING (0 0, 100 0, 100 100)"]
        )
        self.assertAlmostEqual(medir_camada(linha).medicoes[0].comprimento_m, 200.0)
        multi = camada_wkt(
            "MultiLineString",
            ["MULTILINESTRING ((0 0, 100 0), (0 100, 100 100))"],
        )
        self.assertAlmostEqual(medir_camada(multi).medicoes[0].comprimento_m, 200.0)

    def test_camada_geografica_transforma_em_memoria_e_preserva_origem(self):
        camada = camada_wkt(
            "Polygon",
            [
                "POLYGON ((-47.91 -15.81, -47.90 -15.81, -47.90 -15.80, "
                "-47.91 -15.80, -47.91 -15.81))"
            ],
            "EPSG:4674",
        )
        feicao_antes = next(camada.getFeatures())
        wkt_antes = feicao_antes.geometry().asWkt(17)
        atributos_antes = feicao_antes.attributes()
        resultado = medir_camada(camada)
        self.assertEqual(resultado.crs_calculo.authid(), "EPSG:31983")
        self.assertGreater(resultado.medicoes[0].area_m2, 0)
        feicao_depois = next(camada.getFeatures())
        self.assertEqual(feicao_depois.geometry().asWkt(17), wkt_antes)
        self.assertEqual(feicao_depois.attributes(), atributos_antes)
        self.assertEqual(camada.crs().authid(), "EPSG:4674")

    def test_fuso_ambiguo_geometria_invalida_src_invalido_e_vazia(self):
        ambiguo = camada_wkt(
            "LineString", ["LINESTRING (-48.1 -15, -47.9 -15)"], "EPSG:4674"
        )
        with self.assertRaisesRegex(ErroMedicaoCamadas, "fusos ou hemisférios"):
            medir_camada(ambiguo)

        invalida = camada_wkt(
            "Polygon", ["POLYGON ((0 0, 100 100, 0 100, 100 0, 0 0))"]
        )
        with self.assertRaisesRegex(ErroMedicaoCamadas, "geometria inválida"):
            medir_camada(invalida)

        src_invalido = camada_wkt("LineString", ["LINESTRING (0 0, 1 1)"])
        src_invalido.setCrs(QgsCoordinateReferenceSystem())
        with self.assertRaisesRegex(ErroMedicaoCamadas, "SRC inválido"):
            medir_camada(src_invalido)

        vazia = camada_wkt("LineString", [])
        with self.assertRaisesRegex(ErroMedicaoCamadas, "não possui feições"):
            medir_camada(vazia)

    def test_precisao_e_nomenclatura(self):
        self.assertEqual(formatar_medicao(1.234567, 4), "1.2346")
        self.assertEqual(formatar_medicao(1.9, 0), "2")
        self.assertEqual(nome_campo_medicao("area", "utm", "m2"), "area_utm_m2")
        self.assertEqual(nome_campo_medicao("perim", "utm", "ft"), "perim_utm_ft")
        self.assertEqual(nome_campo_medicao("comp", "futuro", "km"), "comp_futuro_km")


class AlgoritmoMedicaoTest(unittest.TestCase):
    def test_varias_camadas_campos_e_log(self):
        poligono = camada_wkt(
            "Polygon",
            ["POLYGON ((0 0, 100 0, 100 100, 0 100, 0 0))"],
            nome="Areas",
        )
        linha = camada_wkt(
            "LineString", ["LINESTRING (0 0, 100 0)"], nome="Linhas"
        )
        algoritmo = MedirCamadasAlgorithm()
        algoritmo.initAlgorithm()
        feedback = FeedbackCaptura()
        resultado = algoritmo.processAlgorithm(
            {
                "CAMADAS": [poligono, linha],
                "UNIDADE_DISTANCIA": 0,
                "UNIDADE_AREA": 1,
                "PRECISAO": 4,
                "METODO": 0,
                "ROTULOS": False,
                "SUBSTITUIR_ROTULAGEM": False,
            },
            QgsProcessingContext(),
            feedback,
        )
        self.assertEqual(resultado, {})
        log = "\n".join(feedback.infos)
        self.assertIn("Camada: Areas", log)
        self.assertIn("área=1.0000 ha", log)
        self.assertIn("perímetro=400.0000 m", log)
        self.assertIn("Camada: Linhas", log)
        self.assertIn("comprimento=100.0000 m", log)
        self.assertIn("area_utm_ha", poligono.fields().names())
        self.assertIn("perim_utm_m", poligono.fields().names())
        self.assertIn("comp_utm_m", linha.fields().names())


class CamposDinamicosTest(unittest.TestCase):
    QUADRADO = (
        "POLYGON ((500000 8200000, 500100 8200000, 500100 8200100, "
        "500000 8200100, 500000 8200000))"
    )

    def setUp(self):
        from qgis.core import QgsProject

        QgsProject.instance().clear()

    def tearDown(self):
        from qgis.core import QgsProject

        QgsProject.instance().clear()

    def _aplicar(self, camada, dist="m", area="m2", precisao=4, rotulos=True, confirmar=False):
        planos = preparar_plano_camadas_dinamicas(
            [camada], dist, area, precisao, rotulos, confirmar
        )
        aplicar_plano_camadas_dinamicas(planos)
        return planos[0]

    def test_campos_equivalentes_e_atualizam_apos_edicao_e_nova_feicao(self):
        camada = camada_wkt("Polygon", [self.QUADRADO])
        resultado_nucleo = medir_camada(camada).medicoes[0]
        self._aplicar(camada, rotulos=False)
        feicao = next(camada.getFeatures())
        self.assertEqual(feicao["area_utm_m2"], resultado_nucleo.area_m2)
        self.assertEqual(feicao["perim_utm_m"], resultado_nucleo.perimetro_m)

        retangulo = QgsGeometry.fromWkt(
            "POLYGON ((500000 8200000, 500200 8200000, 500200 8200100, "
            "500000 8200100, 500000 8200000))"
        )
        camada.dataProvider().changeGeometryValues({feicao.id(): retangulo})
        editada = next(camada.getFeatures())
        self.assertEqual(editada["area_utm_m2"], 20000.0)
        self.assertEqual(editada["perim_utm_m"], 600.0)

        nova = QgsFeature(camada.fields())
        nova.setAttribute("nome", "Nova")
        nova.setGeometry(QgsGeometry.fromWkt(self.QUADRADO))
        camada.dataProvider().addFeature(nova)
        valores = sorted(f["area_utm_m2"] for f in camada.getFeatures())
        self.assertEqual(valores, [10000.0, 20000.0])

    def test_geografica_multipartes_vazio_e_conversao(self):
        camada_geo = camada_wkt(
            "Polygon",
            [
                "POLYGON ((-47.91 -15.81, -47.90 -15.81, -47.90 -15.80, "
                "-47.91 -15.80, -47.91 -15.81))"
            ],
            "EPSG:4674",
        )
        plano = self._aplicar(camada_geo, area="ha", dist="km", precisao=6, rotulos=False)
        feicao = next(camada_geo.getFeatures())
        nucleo = plano.resultado.medicoes[0]
        self.assertAlmostEqual(
            feicao["area_utm_ha"], nucleo.area_m2 * 0.0001, places=6
        )
        self.assertAlmostEqual(
            feicao["perim_utm_km"], nucleo.perimetro_m * 0.001, places=6
        )

        multiparte = camada_wkt(
            "MultiPolygon",
            [
                "MULTIPOLYGON (((500000 8200000,500100 8200000,500100 8200100,"
                "500000 8200100,500000 8200000),(500040 8200040,500060 8200040,"
                "500060 8200060,500040 8200060,500040 8200040)),((500200 8200000,"
                "500300 8200000,500300 8200100,500200 8200100,500200 8200000)))"
            ],
        )
        self._aplicar(multiparte, rotulos=False)
        f = next(multiparte.getFeatures())
        self.assertEqual(f["area_utm_m2"], 19600.0)
        self.assertEqual(f["perim_utm_m"], 880.0)

    def test_reexecucao_substitui_unidades_sem_duplicar_e_atualiza_precisao(self):
        camada = camada_wkt("Polygon", [self.QUADRADO])
        camada.addExpressionField(
            "1.0", QgsField("area_sgl_m2", QMetaType.Type.Double)
        )
        self._aplicar(camada, rotulos=False)
        self._aplicar(camada, rotulos=False)
        self.assertEqual(camada.fields().names().count("area_utm_m2"), 1)
        self.assertEqual(camada.fields().names().count("perim_utm_m"), 1)

        self._aplicar(camada, dist="km", area="ha", precisao=2, rotulos=False)
        nomes = camada.fields().names()
        self.assertNotIn("area_utm_m2", nomes)
        self.assertNotIn("perim_utm_m", nomes)
        self.assertIn("area_utm_ha", nomes)
        self.assertIn("perim_utm_km", nomes)
        self.assertIn("area_sgl_m2", nomes)
        quantidade = len(nomes)
        self._aplicar(camada, dist="km", area="ha", precisao=6, rotulos=False)
        self.assertEqual(len(camada.fields()), quantidade)
        self.assertNotIn(
            "round(",
            camada.expressionField(camada.fields().indexOf("area_utm_ha")),
        )
        self.assertEqual(
            camada.fields().field("area_utm_ha").type(), QMetaType.Type.Double
        )
        self.assertEqual(camada.fields().field("area_utm_ha").precision(), 6)

    def test_edicao_invalida_ou_fora_do_dominio_resulta_em_nulo(self):
        camada = camada_wkt("Polygon", [self.QUADRADO])
        self._aplicar(camada, rotulos=False)
        fid = next(camada.getFeatures()).id()
        invalida = QgsGeometry.fromWkt(
            "POLYGON ((500000 8200000,500100 8200100,500000 8200100,"
            "500100 8200000,500000 8200000))"
        )
        camada.dataProvider().changeGeometryValues({fid: invalida})
        self.assertIsNone(next(camada.getFeatures())["area_utm_m2"])

        fora = QgsGeometry.fromWkt(
            "POLYGON ((-41.9 -15.8,-41.8 -15.8,-41.8 -15.7,-41.9 -15.7,-41.9 -15.8))"
        )
        transformada = camada_wkt("Polygon", [fora.asWkt()], "EPSG:4674")
        self._aplicar(transformada, rotulos=False)
        # A execução inicial adota o fuso 24S; mover depois para 23S deve dar NULL.
        fid_geo = next(transformada.getFeatures()).id()
        transformada.dataProvider().changeGeometryValues(
            {
                fid_geo: QgsGeometry.fromWkt(
                    "POLYGON ((-47.9 -15.8,-47.8 -15.8,-47.8 -15.7,"
                    "-47.9 -15.7,-47.9 -15.8))"
                )
            }
        )
        self.assertIsNone(next(transformada.getFeatures())["area_utm_m2"])

    def test_protege_campos_de_terceiros_e_valida_todas_antes_de_alterar(self):
        primeira = camada_wkt("Polygon", [self.QUADRADO], nome="Primeira")
        conflito = camada_wkt("Polygon", [self.QUADRADO], nome="Conflito")
        conflito.dataProvider().addAttributes(
            [QgsField("area_utm_m2", QMetaType.Type.Double)]
        )
        conflito.updateFields()
        with self.assertRaisesRegex(
            ErroMedicaoCamadas, "Substituir campos de medição existentes"
        ):
            preparar_plano_camadas_dinamicas(
                [primeira, conflito], "m", "m2", 4, False, False,
                substituir_campos_existentes=False,
            )
        self.assertNotIn("area_utm_m2", primeira.fields().names())
        self.assertIn("area_utm_m2", conflito.fields().names())

    def test_substitui_campo_fisico_e_virtual_sem_afetar_outros_atributos(self):
        camada = camada_wkt("Polygon", [self.QUADRADO])
        camada.dataProvider().addAttributes(
            [
                QgsField("area_utm_m2", QMetaType.Type.Double),
                QgsField("area_utm_ha", QMetaType.Type.Double),
            ]
        )
        camada.updateFields()
        feicao = next(camada.getFeatures())
        camada.dataProvider().changeAttributeValues(
            {
                feicao.id(): {
                    camada.fields().indexOf("area_utm_m2"): 123.0,
                    camada.fields().indexOf("area_utm_ha"): 9.9,
                }
            }
        )
        self._aplicar(camada, rotulos=False)
        indice = camada.fields().indexOf("area_utm_m2")
        self.assertTrue(camada.expressionField(indice))
        atual = next(camada.getFeatures())
        self.assertEqual(atual["area_utm_m2"], 10000.0)
        self.assertEqual(atual["area_utm_ha"], 9.9)
        self.assertEqual(atual["nome"], "F1")

        virtual = camada_wkt("Polygon", [self.QUADRADO])
        virtual.addExpressionField(
            "999", QgsField("area_utm_m2", QMetaType.Type.Double)
        )
        self.assertEqual(next(virtual.getFeatures())["area_utm_m2"], 999.0)
        self._aplicar(virtual, rotulos=False)
        self.assertEqual(next(virtual.getFeatures())["area_utm_m2"], 10000.0)
        self.assertNotEqual(
            virtual.expressionField(virtual.fields().indexOf("area_utm_m2")),
            "999",
        )

    def test_substituicao_preserva_edicao_pendente_e_pode_ser_desativada(self):
        camada = camada_wkt("Polygon", [self.QUADRADO])
        camada.dataProvider().addAttributes(
            [QgsField("area_utm_m2", QMetaType.Type.Double)]
        )
        camada.updateFields()
        feicao = next(camada.getFeatures())
        camada.startEditing()
        camada.changeAttributeValue(
            feicao.id(), camada.fields().indexOf("nome"), "Edição pendente"
        )
        planos = preparar_plano_camadas_dinamicas(
            [camada], "m", "m2", 4, False, False
        )
        aplicar_plano_camadas_dinamicas(planos)
        self.assertTrue(camada.isEditable())
        self.assertEqual(next(camada.getFeatures())["nome"], "Edição pendente")
        self.assertTrue(
            camada.expressionField(camada.fields().indexOf("area_utm_m2"))
        )
        camada.rollBack()

        bloqueada = camada_wkt("Polygon", [self.QUADRADO])
        bloqueada.dataProvider().addAttributes(
            [QgsField("area_utm_m2", QMetaType.Type.Double)]
        )
        bloqueada.updateFields()
        with self.assertRaisesRegex(
            ErroMedicaoCamadas, "Substituir campos de medição existentes"
        ):
            preparar_plano_camadas_dinamicas(
                [bloqueada], "m", "m2", 4, False, False,
                substituir_campos_existentes=False,
            )
        self.assertFalse(
            bloqueada.expressionField(
                bloqueada.fields().indexOf("area_utm_m2")
            )
        )

    def test_parametro_avancado_substituir_campos_padrao_habilitado(self):
        algoritmo = MedirCamadasAlgorithm()
        algoritmo.initAlgorithm()
        parametro = algoritmo.parameterDefinition("SUBSTITUIR_CAMPOS")
        self.assertIsNotNone(parametro)
        self.assertTrue(parametro.defaultValue())
        self.assertTrue(
            parametro.flags() & QgsProcessingParameterDefinition.FlagAdvanced
        )

    def test_substituicao_e_comum_aos_tres_metodos_e_protege_restricoes(self):
        casos = (
            ("utm", "Polygon", self.QUADRADO, "EPSG:31983", "area_utm_m2"),
            (
                "elip",
                "Polygon",
                "POLYGON((-47.91 -15.81,-47.90 -15.81,-47.90 -15.80,"
                "-47.91 -15.80,-47.91 -15.81))",
                "EPSG:4674",
                "area_elip_m2",
            ),
            (
                "sgl",
                "PolygonZ",
                "POLYGON Z((-47.91 -15.81 100,-47.90 -15.81 105,"
                "-47.90 -15.80 110,-47.91 -15.80 95,-47.91 -15.81 100))",
                "EPSG:4674",
                "area_sgl_m2",
            ),
        )
        for metodo, tipo, wkt, crs, nome in casos:
            with self.subTest(metodo=metodo):
                camada = camada_wkt(tipo, [wkt], crs)
                camada.dataProvider().addAttributes(
                    [QgsField(nome, QMetaType.Type.Double)]
                )
                camada.updateFields()
                plano = preparar_plano_camadas_dinamicas(
                    [camada], "m", "m2", 4, False, False, metodo
                )
                aplicar_plano_camadas_dinamicas(plano)
                self.assertTrue(
                    camada.expressionField(camada.fields().indexOf(nome))
                )
                if metodo == "utm":
                    self.assertGreater(next(camada.getFeatures())[nome], 0)

        protegida = camada_wkt("Polygon", [self.QUADRADO])
        campo = QgsField("area_utm_m2", QMetaType.Type.Double)
        restricoes = QgsFieldConstraints()
        restricoes.setConstraint(QgsFieldConstraints.ConstraintNotNull)
        campo.setConstraints(restricoes)
        protegida.dataProvider().addAttributes([campo])
        protegida.updateFields()
        with self.assertRaisesRegex(ErroMedicaoCamadas, "campo protegido"):
            preparar_plano_camadas_dinamicas(
                [protegida], "m", "m2", 4, False, False
            )
        self.assertIn("area_utm_m2", protegida.fields().names())

    def test_rotulagem_dinamica_buffer_simbologia_e_protecao(self):
        camada = camada_wkt("Polygon", [self.QUADRADO])
        cor_antes = camada.renderer().symbol().color()
        self._aplicar(camada, area="ha", rotulos=True)
        self.assertTrue(camada.labelsEnabled())
        configuracao = camada.labeling().settings()
        self.assertTrue(configuracao.isExpression)
        self.assertIn('"area_utm_ha"', configuracao.fieldName)
        self.assertIn('"perim_utm_m"', configuracao.fieldName)
        self.assertIn("format_number", configuracao.fieldName)
        self.assertEqual(configuracao.placement, Qgis.LabelPlacement.OverPoint)
        self.assertEqual(configuracao.multilineAlign, QgsPalLayerSettings.MultiCenter)
        self.assertTrue(configuracao.centroidInside)
        self.assertFalse(configuracao.centroidWhole)
        self.assertFalse(configuracao.fitInPolygonOnly)
        self.assertEqual(configuracao.quadOffset, QgsPalLayerSettings.QuadrantOver)
        formato = configuracao.format()
        self.assertEqual(formato.font().family(), "Arial")
        self.assertEqual(formato.size(), 10.0)
        self.assertEqual(formato.color(), QColor(Qt.black))
        self.assertTrue(formato.buffer().enabled())
        self.assertEqual(formato.buffer().color(), QColor(Qt.white))
        self.assertEqual(formato.buffer().size(), 1.0)
        self.assertEqual(camada.renderer().symbol().color(), cor_antes)
        expressao_rotulo = QgsExpression(configuracao.fieldName)
        self.assertFalse(expressao_rotulo.hasParserError())
        contexto = QgsExpressionContext()
        contexto.appendScopes(
            QgsExpressionContextUtils.globalProjectLayerScopes(camada)
        )
        contexto.setFeature(next(camada.getFeatures()))
        texto = expressao_rotulo.evaluate(contexto)
        self.assertFalse(expressao_rotulo.hasEvalError())
        self.assertEqual(texto, "Área: 1,0000 ha\nPerímetro: 400,0000 m")

        # Rótulo já gerenciado deve acompanhar novos campos mesmo com a opção
        # desmarcada, sem criar rótulo em camadas que ainda não o possuem.
        self._aplicar(camada, dist="km", area="m2", rotulos=False)
        expressao_atualizada = camada.labeling().settings().fieldName
        self.assertIn('"area_utm_m2"', expressao_atualizada)
        self.assertIn('"perim_utm_km"', expressao_atualizada)

        # Uma personalização posterior invalida a assinatura gerenciada.
        cfg_editada = camada.labeling().settings()
        cfg_editada.fieldName = "'Rótulo personalizado'"
        camada.setLabeling(QgsVectorLayerSimpleLabeling(cfg_editada))
        with self.assertRaisesRegex(ErroMedicaoCamadas, "rotulagem não gerenciada"):
            preparar_plano_camadas_dinamicas(
                [camada], "m", "m2", 4, True, False
            )

        personalizada = camada_wkt("LineString", ["LINESTRING (500000 8200000,500100 8200000)"])
        cfg = QgsPalLayerSettings()
        cfg.fieldName = "nome"
        personalizada.setLabeling(QgsVectorLayerSimpleLabeling(cfg))
        personalizada.setLabelsEnabled(True)
        with self.assertRaisesRegex(ErroMedicaoCamadas, "rotulagem não gerenciada"):
            preparar_plano_camadas_dinamicas(
                [personalizada], "m", "m2", 4, True, False
            )
        self._aplicar(personalizada, rotulos=True, confirmar=True)
        self.assertTrue(
            personalizada.customProperty(f"{PROPRIEDADE_BASE}/labeling", False)
        )
        self.assertEqual(
            personalizada.labeling().settings().placement,
            Qgis.LabelPlacement.Line,
        )

    def test_rotulos_desmarcados_preservam_rotulagem_personalizada(self):
        camada = camada_wkt("LineString", ["LINESTRING (500000 8200000,500100 8200000)"])
        cfg = QgsPalLayerSettings()
        cfg.fieldName = "nome"
        camada.setLabeling(QgsVectorLayerSimpleLabeling(cfg))
        camada.setLabelsEnabled(True)
        self._aplicar(camada, rotulos=False)
        self.assertEqual(camada.labeling().settings().fieldName, "nome")

    def test_persistencia_no_projeto(self):
        from qgis.core import QgsProject

        projeto = QgsProject.instance()
        camada = camada_wkt("Polygon", [self.QUADRADO], nome="Persistente")
        projeto.addMapLayer(camada)
        self._aplicar(camada, rotulos=True)
        with diretorio_temporario_qgis() as pasta:
            caminho = Path(pasta) / "medicao.qgz"
            self.assertTrue(projeto.write(str(caminho)))
            projeto.clear()
            self.assertTrue(projeto.read(str(caminho)))
            restaurada = next(
                layer for layer in projeto.mapLayers().values() if layer.name() == "Persistente"
            )
            self.assertIn("area_utm_m2", restaurada.fields().names())
            self.assertEqual(
                restaurada.customProperty(f"{PROPRIEDADE_BASE}/area_field", ""),
                "area_utm_m2",
            )
            self.assertTrue(restaurada.labelsEnabled())
            atualizador = MedicaoVirtualFieldRefresher(projeto)
            atualizador.start()
            self.assertEqual(atualizador.connection_count(), 1)
            projeto.removeMapLayer(restaurada.id())
            self.assertEqual(atualizador.connection_count(), 0)
            atualizador.stop()

    def test_posicionamento_poligonos_estreitos_irregulares_e_multipartes(self):
        geometrias = [
            "POLYGON ((500000 8200000,500500 8200000,500500 8200010,"
            "500000 8200010,500000 8200000))",
            "POLYGON ((500000 8200000,500200 8200000,500200 8200050,"
            "500050 8200050,500050 8200200,500000 8200200,500000 8200000))",
            "MULTIPOLYGON (((500000 8200000,500100 8200000,500100 8200100,"
            "500000 8200100,500000 8200000)),((500300 8200000,500350 8200000,"
            "500350 8200050,500300 8200050,500300 8200000)))",
        ]
        for indice, wkt in enumerate(geometrias):
            with self.subTest(indice=indice):
                tipo = "MultiPolygon" if wkt.startswith("MULTI") else "Polygon"
                camada = camada_wkt(tipo, [wkt])
                self._aplicar(camada, rotulos=True)
                cfg = camada.labeling().settings()
                self.assertEqual(cfg.placement, Qgis.LabelPlacement.OverPoint)
                self.assertTrue(cfg.centroidInside)
                self.assertFalse(cfg.fitInPolygonOnly)
                self.assertFalse(cfg.centroidWhole)
                self.assertFalse(
                    any(
                        nome.lower() in {"x", "y"}
                        for nome in camada.fields().names()
                    )
                )

    def test_modelo_tabela_atualiza_edicao_undo_redo_commit_e_cancelamento(self):
        camada = camada_wkt("Polygon", [self.QUADRADO])
        self._aplicar(camada, rotulos=True)
        atualizador = MedicaoVirtualFieldRefresher(QgsProject.instance())
        self.assertTrue(atualizador.register_layer(camada))
        self.assertFalse(atualizador.register_layer(camada))
        self.assertEqual(atualizador.connection_count(), 1)

        cache = QgsVectorLayerCache(camada, 100)
        cache.setFullCache(True)
        modelo = QgsAttributeTableModel(cache)
        modelo.loadLayer()
        indice_campo = camada.fields().indexOf("area_utm_m2")
        coluna = modelo.fieldCol(indice_campo)
        fid = next(camada.getFeatures()).id()

        def valor_modelo():
            return float(modelo.data(modelo.index(0, coluna), Qt.EditRole))

        self.assertEqual(valor_modelo(), 10000.0)
        camada.startEditing()
        retangulo = QgsGeometry.fromWkt(
            "POLYGON ((500000 8200000,500200 8200000,500200 8200100,"
            "500000 8200100,500000 8200000))"
        )
        camada.changeGeometry(fid, retangulo)
        QgsApplication.processEvents()
        self.assertEqual(valor_modelo(), 20000.0)
        self.assertEqual(camada.getFeature(fid)[indice_campo], 20000.0)

        expressao_rotulo = QgsExpression(camada.labeling().settings().fieldName)
        contexto = QgsExpressionContext()
        contexto.appendScopes(
            QgsExpressionContextUtils.globalProjectLayerScopes(camada)
        )
        contexto.setFeature(camada.getFeature(fid))
        self.assertIn("20000,0000", expressao_rotulo.evaluate(contexto))

        camada.undoStack().undo()
        QgsApplication.processEvents()
        self.assertEqual(valor_modelo(), 10000.0)
        camada.undoStack().redo()
        QgsApplication.processEvents()
        self.assertEqual(valor_modelo(), 20000.0)
        self.assertTrue(camada.commitChanges())
        QgsApplication.processEvents()
        self.assertEqual(valor_modelo(), 20000.0)

        camada.startEditing()
        maior = QgsGeometry.fromWkt(
            "POLYGON ((500000 8200000,500300 8200000,500300 8200100,"
            "500000 8200100,500000 8200000))"
        )
        camada.changeGeometry(fid, maior)
        QgsApplication.processEvents()
        self.assertEqual(valor_modelo(), 30000.0)
        nova = QgsFeature(camada.fields())
        nova.setAttribute("nome", "Nova")
        nova.setGeometry(QgsGeometry.fromWkt(self.QUADRADO))
        self.assertTrue(camada.addFeature(nova))
        QgsApplication.processEvents()
        self.assertEqual(modelo.rowCount(), 2)
        linha_nova = modelo.idToRow(nova.id())
        self.assertEqual(
            float(modelo.data(modelo.index(linha_nova, coluna), Qt.EditRole)),
            10000.0,
        )
        camada.rollBack()
        QgsApplication.processEvents()
        self.assertEqual(valor_modelo(), 20000.0)
        self.assertEqual(modelo.rowCount(), 1)

        modelo.deleteLater()
        cache.deleteLater()
        atualizador.stop()


class MetodoElipsoidalTest(unittest.TestCase):
    POLIGONO = (
        "POLYGON ((-47.91 -15.81, -47.90 -15.81, -47.90 -15.80, "
        "-47.91 -15.80, -47.91 -15.81))"
    )

    @classmethod
    def setUpClass(cls):
        cls.funcao_registrada = registrar_funcao_elipsoidal()

    @classmethod
    def tearDownClass(cls):
        if cls.funcao_registrada:
            remover_funcao_elipsoidal()

    def setUp(self):
        QgsProject.instance().clear()

    def tearDown(self):
        QgsProject.instance().clear()

    def _aplicar(self, camada, dist="m", area="m2", precisao=4, rotulos=True):
        planos = preparar_plano_camadas_dinamicas(
            [camada], dist, area, precisao, rotulos, False
        )
        aplicar_plano_camadas_dinamicas(planos)
        return planos[0]

    def _referencia_poligono(self, exterior, vazio=None):
        from pyproj import Geod

        geod = Geod(ellps="GRS80")
        area, perimetro = geod.polygon_area_perimeter(
            [p[0] for p in exterior], [p[1] for p in exterior]
        )
        if vazio:
            area_vazio, perimetro_vazio = geod.polygon_area_perimeter(
                [p[0] for p in vazio], [p[1] for p in vazio]
            )
            area = abs(area) - abs(area_vazio)
            perimetro += perimetro_vazio
        return abs(area), perimetro

    def test_referencia_independente_area_perimetro_com_vazio(self):
        exterior = [
            (-47.91, -15.81), (-47.89, -15.81), (-47.89, -15.79),
            (-47.91, -15.79), (-47.91, -15.81),
        ]
        vazio = [
            (-47.905, -15.805), (-47.895, -15.805),
            (-47.895, -15.795), (-47.905, -15.795),
            (-47.905, -15.805),
        ]
        wkt = (
            "POLYGON ((-47.91 -15.81,-47.89 -15.81,-47.89 -15.79,"
            "-47.91 -15.79,-47.91 -15.81),(-47.905 -15.805,"
            "-47.895 -15.805,-47.895 -15.795,-47.905 -15.795,"
            "-47.905 -15.805))"
        )
        camada = camada_wkt("Polygon", [wkt], "EPSG:4674")
        medicao = medir_camada(camada, "elip").medicoes[0]
        area, perimetro = self._referencia_poligono(exterior, vazio)
        self.assertAlmostEqual(medicao.area_m2, area, delta=0.05)
        self.assertAlmostEqual(medicao.perimetro_m, perimetro, delta=0.01)

    def test_referencia_independente_linha_e_crs_projetado(self):
        from pyproj import Geod
        from qgis.core import QgsCoordinateTransform

        pontos = [(-48.1, -15.0), (-47.9, -15.0), (-47.8, -15.1)]
        geod = Geod(ellps="GRS80")
        esperado = sum(
            geod.inv(*inicio, *fim)[2]
            for inicio, fim in zip(pontos, pontos[1:])
        )
        geografica = camada_wkt(
            "LineString",
            ["LINESTRING (-48.1 -15,-47.9 -15,-47.8 -15.1)"],
            "EPSG:4674",
        )
        self.assertAlmostEqual(
            medir_camada(geografica, "elip").medicoes[0].comprimento_m,
            esperado,
            delta=0.01,
        )
        transformacao = QgsCoordinateTransform(
            QgsCoordinateReferenceSystem("EPSG:4674"),
            QgsCoordinateReferenceSystem("EPSG:31983"),
            QgsProject.instance(),
        )
        geometria = next(geografica.getFeatures()).geometry()
        geometria.transform(transformacao)
        projetada = camada_wkt("LineString", [geometria.asWkt(17)], "EPSG:31983")
        self.assertAlmostEqual(
            medir_camada(projetada, "elip").medicoes[0].comprimento_m,
            esperado,
            delta=0.02,
        )

    def test_campos_elip_coexistem_com_utm_e_equivalem_ao_nucleo(self):
        camada = camada_wkt("Polygon", [self.POLIGONO], "EPSG:4674")
        plano_utm = preparar_plano_camadas_dinamicas(
            [camada], "m", "ha", 6, False, False, "utm"
        )[0]
        aplicar_plano_camadas_dinamicas([plano_utm])
        plano_elip = preparar_plano_camadas_dinamicas(
            [camada], "m", "ha", 6, True, False, "elip"
        )[0]
        aplicar_plano_camadas_dinamicas([plano_elip])
        feicao = next(camada.getFeatures())
        self.assertIn("area_utm_ha", camada.fields().names())
        self.assertIn("area_elip_ha", camada.fields().names())
        self.assertIn("perim_elip_m", camada.fields().names())
        self.assertAlmostEqual(
            feicao["area_elip_ha"],
            plano_elip.resultado.medicoes[0].area_m2 * 0.0001,
            places=6,
        )
        self.assertIn("area_elip_ha", camada.labeling().settings().fieldName)
        self.assertEqual(plano_elip.resultado.elipsoide, "GRS80")

    def test_independe_configuracao_projeto_e_atualiza_dinamicamente(self):
        projeto = QgsProject.instance()
        projeto.setEllipsoid("WGS84")
        camada = camada_wkt("Polygon", [self.POLIGONO], "EPSG:4674")
        plano = preparar_plano_camadas_dinamicas(
            [camada], "m", "m2", 4, False, False, "elip"
        )[0]
        aplicar_plano_camadas_dinamicas([plano])
        antes = next(camada.getFeatures())["area_elip_m2"]
        projeto.setEllipsoid("NONE")
        self.assertAlmostEqual(next(camada.getFeatures())["area_elip_m2"], antes)
        fid = next(camada.getFeatures()).id()
        camada.dataProvider().changeGeometryValues(
            {fid: QgsGeometry.fromWkt(
                "POLYGON ((-47.91 -15.81,-47.89 -15.81,-47.89 -15.80,"
                "-47.91 -15.80,-47.91 -15.81))"
            )}
        )
        depois = next(camada.getFeatures())["area_elip_m2"]
        self.assertGreater(depois, antes * 1.9)

    def test_validacoes_e_geometria_original_preservada(self):
        camada = camada_wkt("Polygon", [self.POLIGONO], "EPSG:4674")
        antes = next(camada.getFeatures()).geometry().asWkt(17)
        medir_camada(camada, "elip")
        self.assertEqual(next(camada.getFeatures()).geometry().asWkt(17), antes)
        self.assertEqual(camada.crs().authid(), "EPSG:4674")
        with self.assertRaisesRegex(ErroMedicaoCamadas, "todo de medi"):
            medir_camada(camada, "desconhecido")
        with self.assertRaisesRegex(ErroMedicaoCamadas, "SRC inv"):
            medir_geometria_elipsoidal(
                QgsGeometry.fromWkt("LINESTRING (0 0,1 1)"),
                QgsCoordinateReferenceSystem(),
                "comprimento",
            )

    def test_multiparte_reexecucao_e_persistencia(self):
        projeto = QgsProject.instance()
        camada = camada_wkt(
            "MultiPolygon",
            [
                "MULTIPOLYGON (((-47.91 -15.81,-47.90 -15.81,"
                "-47.90 -15.80,-47.91 -15.80,-47.91 -15.81)),"
                "((-47.89 -15.81,-47.88 -15.81,-47.88 -15.80,"
                "-47.89 -15.80,-47.89 -15.81)))"
            ],
            "EPSG:4674",
            "Elipsoidal persistente",
        )
        projeto.addMapLayer(camada)
        primeiro = preparar_plano_camadas_dinamicas(
            [camada], "m", "m2", 4, False, False, "elip"
        )[0]
        aplicar_plano_camadas_dinamicas([primeiro])
        self.assertGreater(next(camada.getFeatures())["area_elip_m2"], 0)
        segundo = preparar_plano_camadas_dinamicas(
            [camada], "km", "ha", 6, False, False, "elip"
        )[0]
        aplicar_plano_camadas_dinamicas([segundo])
        nomes = camada.fields().names()
        self.assertNotIn("area_elip_m2", nomes)
        self.assertIn("area_elip_ha", nomes)
        self.assertEqual(nomes.count("area_elip_ha"), 1)
        with diretorio_temporario_qgis() as pasta:
            caminho = Path(pasta) / "elipsoidal.qgz"
            self.assertTrue(projeto.write(str(caminho)))
            projeto.clear()
            self.assertTrue(projeto.read(str(caminho)))
            restaurada = next(iter(projeto.mapLayers().values()))
            nova = QgsFeature(restaurada.fields())
            nova.setAttribute("nome", "Após reabrir")
            nova.setGeometry(QgsGeometry.fromWkt(self.POLIGONO))
            restaurada.dataProvider().addFeature(nova)
            valor = next(restaurada.getFeatures())["area_elip_ha"]
            self.assertIsNotNone(valor)
            self.assertGreater(valor, 0)

    def test_algoritmo_elipsoidal_log_e_nomes(self):
        camada = camada_wkt("LineString", ["LINESTRING (-48.1 -15,-47.9 -15)"], "EPSG:4674")
        algoritmo = MedirCamadasAlgorithm()
        algoritmo.initAlgorithm()
        feedback = FeedbackCaptura()
        algoritmo.processAlgorithm(
            {
                "CAMADAS": [camada], "UNIDADE_DISTANCIA": 0,
                "UNIDADE_AREA": 0, "PRECISAO": 4, "METODO": 1,
                "ROTULOS": False, "SUBSTITUIR_ROTULAGEM": False,
            },
            QgsProcessingContext(), feedback,
        )
        self.assertIn("comp_elip_m", camada.fields().names())
        log = "\n".join(feedback.infos)
        self.assertIn("todo: Elipsoidal", log)
        self.assertIn("Elipsoide: GRS80", log)

    def test_modelo_tabela_atualiza_comprimento_de_linha(self):
        camada = camada_wkt(
            "LineString", ["LINESTRING (500000 8200000,500100 8200000)"]
        )
        self._aplicar(camada, rotulos=True)
        atualizador = MedicaoVirtualFieldRefresher(QgsProject.instance())
        atualizador.register_layer(camada)
        cache = QgsVectorLayerCache(camada, 100)
        cache.setFullCache(True)
        modelo = QgsAttributeTableModel(cache)
        modelo.loadLayer()
        indice = camada.fields().indexOf("comp_utm_m")
        coluna = modelo.fieldCol(indice)
        fid = next(camada.getFeatures()).id()
        camada.startEditing()
        camada.changeGeometry(
            fid,
            QgsGeometry.fromWkt(
                "LINESTRING (500000 8200000,500200 8200000)"
            ),
        )
        QgsApplication.processEvents()
        self.assertEqual(
            float(modelo.data(modelo.index(0, coluna), Qt.EditRole)), 200.0
        )
        camada.rollBack()
        modelo.deleteLater()
        cache.deleteLater()
        atualizador.stop()


class MetodoSglTest(unittest.TestCase):
    POLIGONO_Z = (
        "POLYGON Z ((-47.91 -15.81 100,-47.90 -15.81 110,"
        "-47.90 -15.80 105,-47.91 -15.80 95,-47.91 -15.81 100))"
    )

    @classmethod
    def setUpClass(cls):
        cls.registrou = registrar_funcao_elipsoidal()

    @classmethod
    def tearDownClass(cls):
        if cls.registrou:
            remover_funcao_elipsoidal()

    def setUp(self):
        QgsProject.instance().clear()

    def tearDown(self):
        QgsProject.instance().clear()

    def test_transformacoes_e_distancia_contra_pyproj(self):
        from pyproj import Transformer

        latitude, longitude, altura = -15.81, -47.91, 100.0
        esperado = Transformer.from_crs(4989, 4988, always_xy=True).transform(
            longitude, latitude, altura
        )
        calculado = geodesica_para_geocentrica(latitude, longitude, altura)
        for obtido, referencia in zip(calculado, esperado):
            self.assertAlmostEqual(obtido, referencia, places=4)
        local = geocentrica_para_local(calculado, calculado)
        self.assertEqual(local, (0.0, 0.0, 0.0))
        outro = geodesica_para_geocentrica(-15.81, -47.90, 110.0)
        referencia_dh = math.sqrt(
            sum((a - b) ** 2 for a, b in zip(calculado, outro)) - 10.0 ** 2
        )
        self.assertAlmostEqual(
            distancia_horizontal(calculado, outro, 100.0, 110.0),
            referencia_dh,
            places=9,
        )

    def test_area_perimetro_nucleo_campo_e_alturas(self):
        from pyproj import Transformer

        camada = camada_wkt("PolygonZ", [self.POLIGONO_Z], "EPSG:4674")
        geometria = next(camada.getFeatures()).geometry()
        area = medir_geometria_sgl(
            geometria, camada.crs(), "area", "z"
        ).area_m2
        perimetro = medir_geometria_sgl(
            geometria, camada.crs(), "perim", "z"
        ).distancia_m
        geodesicos = [
            (-47.91, -15.81, 100.0), (-47.90, -15.81, 110.0),
            (-47.90, -15.80, 105.0), (-47.91, -15.80, 95.0),
            (-47.91, -15.81, 100.0),
        ]
        transformar = Transformer.from_crs(4989, 4988, always_xy=True)
        xyz = [transformar.transform(*p) for p in geodesicos]
        origem = tuple(sum(p[i] for p in xyz[:-1]) / 4.0 for i in range(3))
        lon0, lat0, _ = Transformer.from_crs(
            4988, 4989, always_xy=True
        ).transform(*origem)
        phi, lam = math.radians(lat0), math.radians(lon0)
        locais = []
        for x, y, z in xyz:
            dx, dy, dz = x - origem[0], y - origem[1], z - origem[2]
            locais.append((
                -math.sin(lam) * dx + math.cos(lam) * dy,
                -math.sin(phi) * math.cos(lam) * dx
                - math.sin(phi) * math.sin(lam) * dy + math.cos(phi) * dz,
            ))
        area_referencia = abs(sum(
            locais[i][0] * locais[i + 1][1]
            - locais[i + 1][0] * locais[i][1]
            for i in range(4)
        ) / 2.0)
        perimetro_referencia = sum(
            math.sqrt(
                sum((xyz[i][j] - xyz[i + 1][j]) ** 2 for j in range(3))
                - (geodesicos[i][2] - geodesicos[i + 1][2]) ** 2
            )
            for i in range(4)
        )
        self.assertAlmostEqual(area, area_referencia, delta=0.01)
        self.assertAlmostEqual(perimetro, perimetro_referencia, delta=0.001)
        plano = preparar_plano_camadas_dinamicas(
            [camada], "m", "ha", 6, True, False, "sgl", "z", None, True
        )[0]
        aplicar_plano_camadas_dinamicas([plano])
        feicao = next(camada.getFeatures())
        self.assertAlmostEqual(feicao["area_sgl_ha"], area * 0.0001, places=6)
        self.assertAlmostEqual(feicao["perim_sgl_m"], perimetro, places=6)
        self.assertIn("area_sgl_ha", camada.labeling().settings().fieldName)
        self.assertNotIn("Estimado", camada.labeling().settings().fieldName)

    def test_z_automatico_ausente_valores_zero_negativo_e_legado(self):
        camada = camada_wkt(
            "Polygon",
            ["POLYGON ((-47.91 -15.81,-47.90 -15.81,-47.90 -15.80,"
             "-47.91 -15.80,-47.91 -15.81))"],
            "EPSG:4674",
        )
        mensagem = "requer geometrias com alturas elipsoidais nos vértices"
        with self.assertRaisesRegex(ErroMedicaoCamadas, mensagem):
            medir_camada(camada, "sgl")

        camada_z = camada_wkt(
            "LineStringZ",
            ["LINESTRING Z (-47.91 -15.81 -25.5,-47.90 -15.81 0)"],
            "EPSG:4674",
        )
        resultado = medir_camada(camada_z, "sgl")
        self.assertGreater(resultado.medicoes[0].comprimento_m, 0)
        self.assertFalse(resultado.estimada)

        invalida = QgsVectorLayer(
            "LineStringZ?crs=EPSG:4674&field=nome:string", "Z inválido", "memory"
        )
        feicao = QgsFeature(invalida.fields())
        feicao.setGeometry(QgsGeometry.fromPolyline([
            QgsPoint(-47.91, -15.81, 10.0),
            QgsPoint(-47.90, -15.81, math.nan),
        ]))
        invalida.dataProvider().addFeature(feicao)
        with self.assertRaisesRegex(ErroMedicaoCamadas, mensagem):
            medir_camada(invalida, "sgl")

        # Contrato interno legado: projetos já salvos com altura constante
        # continuam avaliáveis, embora a opção não exista mais na interface.
        plano = preparar_plano_camadas_dinamicas(
            [camada], "m", "m2", 4, True, False,
            "sgl", "constante", -25.5, False,
        )[0]
        aplicar_plano_camadas_dinamicas([plano])
        self.assertTrue(plano.resultado.estimada)
        self.assertIn("SGL — Estimado", camada.labeling().settings().fieldName)
        self.assertEqual(
            camada.customProperty("geo_agrimensor/medicao/sgl/constant_height"),
            -25.5,
        )
        for metodo in ("utm", "elip"):
            p = preparar_plano_camadas_dinamicas(
                [camada], "m", "m2", 4, False, False, metodo
            )[0]
            aplicar_plano_camadas_dinamicas([p])
        nomes = camada.fields().names()
        self.assertIn("area_sgl_m2", nomes)
        self.assertIn("area_utm_m2", nomes)
        self.assertIn("area_elip_m2", nomes)

    def test_multiparte_vazio_e_preservacao(self):
        wkt = (
            "MULTIPOLYGON Z (((-47.91 -15.81 100,-47.89 -15.81 100,"
            "-47.89 -15.79 100,-47.91 -15.79 100,-47.91 -15.81 100),"
            "(-47.905 -15.805 100,-47.895 -15.805 100,-47.895 -15.795 100,"
            "-47.905 -15.795 100,-47.905 -15.805 100)),"
            "((-47.88 -15.81 100,-47.87 -15.81 100,-47.87 -15.80 100,"
            "-47.88 -15.80 100,-47.88 -15.81 100)))"
        )
        camada = camada_wkt("MultiPolygonZ", [wkt], "EPSG:4674")
        antes = next(camada.getFeatures()).geometry().asWkt(17)
        resultado = medir_camada(camada, "sgl")
        self.assertGreater(resultado.medicoes[0].area_m2, 0)
        self.assertEqual(next(camada.getFeatures()).geometry().asWkt(17), antes)
        self.assertEqual(camada.crs().authid(), "EPSG:4674")

    def test_atualizacao_z_undo_redo_reexecucao_e_persistencia(self):
        projeto = QgsProject.instance()
        camada = camada_wkt("PolygonZ", [self.POLIGONO_Z], "EPSG:4674", "SGL")
        projeto.addMapLayer(camada)
        plano = preparar_plano_camadas_dinamicas(
            [camada], "m", "m2", 6, True, False, "sgl"
        )[0]
        aplicar_plano_camadas_dinamicas([plano])
        atualizador = MedicaoVirtualFieldRefresher(projeto)
        atualizador.register_layer(camada)
        fid = next(camada.getFeatures()).id()
        inicial = camada.getFeature(fid)["perim_sgl_m"]
        camada.startEditing()
        alterada = QgsGeometry.fromWkt(
            "POLYGON Z ((-47.91 -15.81 100,-47.90 -15.81 210,"
            "-47.90 -15.80 105,-47.91 -15.80 95,-47.91 -15.81 100))"
        )
        camada.changeGeometry(fid, alterada)
        QgsApplication.processEvents()
        modificado = camada.getFeature(fid)["perim_sgl_m"]
        self.assertNotEqual(modificado, inicial)
        camada.undoStack().undo()
        QgsApplication.processEvents()
        self.assertAlmostEqual(camada.getFeature(fid)["perim_sgl_m"], inicial)
        camada.undoStack().redo()
        QgsApplication.processEvents()
        self.assertAlmostEqual(camada.getFeature(fid)["perim_sgl_m"], modificado)
        camada.rollBack()
        atualizador.stop()

        novo = preparar_plano_camadas_dinamicas(
            [camada], "km", "ha", 3, False, False, "sgl"
        )[0]
        aplicar_plano_camadas_dinamicas([novo])
        self.assertNotIn("area_sgl_m2", camada.fields().names())
        self.assertIn("area_sgl_ha", camada.fields().names())
        with diretorio_temporario_qgis() as pasta:
            caminho = Path(pasta) / "sgl.qgz"
            self.assertTrue(projeto.write(str(caminho)))
            projeto.clear()
            self.assertTrue(projeto.read(str(caminho)))
            restaurada = next(iter(projeto.mapLayers().values()))
            nova = QgsFeature(restaurada.fields())
            nova.setGeometry(QgsGeometry.fromWkt(self.POLIGONO_Z))
            restaurada.dataProvider().addFeature(nova)
            self.assertIsNotNone(next(restaurada.getFeatures())["area_sgl_ha"])

    def test_algoritmo_sgl_sem_parametros_de_altura(self):
        camada = camada_wkt(
            "LineStringZ", ["LINESTRING Z (-47.91 -15.81 100,-47.90 -15.81 120)"],
            "EPSG:4674",
        )
        algoritmo = MedirCamadasAlgorithm()
        algoritmo.initAlgorithm()
        for nome in (
            "ORIGEM_ALTURA", "ALTURA_CONSTANTE", "CONFIRMAR_Z_ELIPSOIDAL"
        ):
            self.assertIsNone(algoritmo.parameterDefinition(nome))
        feedback = FeedbackCaptura()
        algoritmo.processAlgorithm(
            {
                "CAMADAS": [camada], "UNIDADE_DISTANCIA": 0,
                "UNIDADE_AREA": 0, "PRECISAO": 4, "METODO": 2,
                "ROTULOS": True, "SUBSTITUIR_ROTULAGEM": False,
            }, QgsProcessingContext(), feedback,
        )
        self.assertIn("comp_sgl_m", camada.fields().names())
        log = "\n".join(feedback.infos)
        self.assertIn("SGL — Padrão INCRA", log)
        self.assertIn("valores Z dos vértices", log)
        self.assertNotIn("Estimado", camada.labeling().settings().fieldName)


if __name__ == "__main__":
    unittest.main(verbosity=2)
