"""Testes da divisão cartesiana de polígonos em partes iguais."""

import math
from pathlib import Path
import unittest

from qgis.PyQt.QtCore import QMetaType
from qgis.core import (
    Qgis,
    QgsApplication,
    QgsCoordinateReferenceSystem,
    QgsCoordinateTransform,
    QgsExpression,
    QgsFeature,
    QgsField,
    QgsGeometry,
    QgsLineString,
    QgsPoint,
    QgsPointXY,
    QgsPolygon,
    QgsProcessing,
    QgsProcessingContext,
    QgsProcessingFeedback,
    QgsProcessingFeatureSourceDefinition,
    QgsProcessingOutputLayerDefinition,
    QgsProject,
    QgsVectorLayer,
    QgsWkbTypes,
)

from geo_agrimensor.algorithms.dividir_poligonos import DividirPoligonosAlgorithm
from geo_agrimensor.dividir_poligonos import (
    ERRO_AREA_QUALIDADE_M2,
    ErroDivisaoPoligonos,
    InterpoladorAltitudesPoligono,
    converter_poligono_2d,
    dividir_geometria_area_desejada,
    dividir_geometria_partes_iguais,
    dividir_geometria_porcentagem,
    validar_linha_referencia,
    validar_particionamento,
    validar_poligono_entrada,
    tolerancia_topologica_automatica,
)
from geo_agrimensor.plugin import GeoAgrimensorPlugin
from geo_agrimensor.medir_camadas import (
    aplicar_plano_camadas_dinamicas,
    medir_camada,
    medir_geometria_elipsoidal,
    preparar_plano_camadas_dinamicas,
)
from geo_agrimensor.medir_camadas_sgl import medir_geometria_sgl
from geo_agrimensor.medir_camadas_expression import (
    registrar_funcao_elipsoidal,
    remover_funcao_elipsoidal,
)
from tests.qgis_test_app import APP, diretorio_temporario_qgis


def geometria(wkt):
    return QgsGeometry.fromWkt(wkt)


def linha(x1=0, y1=0, x2=0, y2=10):
    return (QgsPointXY(x1, y1), QgsPointXY(x2, y2))


def area_elipsoidal_pyproj(geometria_origem, crs_origem):
    """Referência independente GRS80 para polígonos simples com anéis."""
    from pyproj import Geod

    geometria_geo = QgsGeometry(geometria_origem)
    geografico = QgsCoordinateReferenceSystem("EPSG:4674")
    if crs_origem != geografico:
        geometria_geo.transform(
            QgsCoordinateTransform(
                crs_origem,
                geografico,
                QgsProject.instance().transformContext(),
            )
        )
    aneis = geometria_geo.asPolygon()
    geod = Geod(ellps="GRS80")

    def area_anel(anel):
        area, _ = geod.polygon_area_perimeter(
            [ponto.x() for ponto in anel],
            [ponto.y() for ponto in anel],
        )
        return abs(area)

    return area_anel(aneis[0]) - sum(area_anel(anel) for anel in aneis[1:])


def area_sgl_pyproj(geometria_origem, crs_origem):
    """Referência independente: PyProj 3D, rotação ENU e fórmula de Gauss."""
    from pyproj import Transformer

    geometria_geo = QgsGeometry(geometria_origem)
    geografico = QgsCoordinateReferenceSystem("EPSG:4674")
    if crs_origem != geografico:
        geometria_geo.transform(
            QgsCoordinateTransform(
                crs_origem,
                geografico,
                QgsProject.instance().transformContext(),
            )
        )
    poligono = geometria_geo.constGet()
    aneis = [list(poligono.exteriorRing().points())]
    aneis.extend(
        list(poligono.interiorRing(indice).points())
        for indice in range(poligono.numInteriorRings())
    )
    para_xyz = Transformer.from_crs(4989, 4988, always_xy=True)
    aneis_xyz = [
        [para_xyz.transform(p.x(), p.y(), p.z()) for p in anel]
        for anel in aneis
    ]
    vertices = [p for anel in aneis_xyz for p in anel[:-1]]
    origem = tuple(sum(p[i] for p in vertices) / len(vertices) for i in range(3))
    lon0, lat0, _ = Transformer.from_crs(
        4988, 4989, always_xy=True
    ).transform(*origem)
    phi, lam = math.radians(lat0), math.radians(lon0)

    def local(ponto):
        dx, dy, dz = (
            ponto[0] - origem[0],
            ponto[1] - origem[1],
            ponto[2] - origem[2],
        )
        return (
            -math.sin(lam) * dx + math.cos(lam) * dy,
            -math.sin(phi) * math.cos(lam) * dx
            - math.sin(phi) * math.sin(lam) * dy
            + math.cos(phi) * dz,
        )

    areas = []
    for anel in aneis_xyz:
        locais = [local(ponto) for ponto in anel]
        areas.append(
            abs(
                sum(
                    locais[i][0] * locais[i + 1][1]
                    - locais[i + 1][0] * locais[i][1]
                    for i in range(len(locais) - 1)
                )
                / 2.0
            )
        )
    return areas[0] - sum(areas[1:])


def criar_camada(tipo, wkts, crs="EPSG:31983", campos=None, atributos=None):
    camada = QgsVectorLayer(f"{tipo}?crs={crs}", "entrada", "memory")
    if campos:
        camada.dataProvider().addAttributes(
            [QgsField(nome, tipo_campo) for nome, tipo_campo in campos]
        )
        camada.updateFields()
    feicoes = []
    for indice, wkt in enumerate(wkts):
        feicao = QgsFeature(camada.fields())
        feicao.setGeometry(geometria(wkt))
        if atributos:
            feicao.setAttributes(atributos[indice])
        feicoes.append(feicao)
    camada.dataProvider().addFeatures(feicoes)
    camada.updateExtents()
    return camada


def executar(poligonos, referencia, feedback=None, **alteracoes):
    parametros = {
        "POLIGONOS": poligonos,
        "LINHA_REFERENCIA": referencia,
        "METODO_DIVISAO": 0,
        "NUMERO_PARTES": 2,
        "AREA_DESEJADA": 1.0,
        "UNIDADE_AREA": 0,
        "PARCELAS_SUCESSIVAS": False,
        "PORCENTAGEM": 50.0,
        "METODO_CALCULO": 0,
        "INVERTER_LADO": False,
        "OUTPUT": QgsProcessing.TEMPORARY_OUTPUT,
    }
    parametros.update(alteracoes)
    contexto = QgsProcessingContext()
    contexto.setProject(QgsProject.instance())
    algoritmo = DividirPoligonosAlgorithm()
    algoritmo.initAlgorithm()
    resultado = algoritmo.processAlgorithm(
        parametros, contexto, feedback or QgsProcessingFeedback()
    )
    camada_saida = contexto.getMapLayer(resultado["OUTPUT"])
    if camada_saida is None:
        camada_saida = QgsVectorLayer(resultado["OUTPUT"], "parcelas", "ogr")
    return camada_saida, contexto


class NucleoDivisaoTest(unittest.TestCase):
    RETANGULO = geometria("POLYGON((0 0,12 0,12 10,0 10,0 0))")

    def conferir(self, poligono, quantidade, referencia=None):
        resultado = dividir_geometria_partes_iguais(
            poligono, referencia or linha(), quantidade
        )
        self.assertEqual(len(resultado.parcelas), quantidade)
        self.assertLessEqual(
            resultado.validacao.maior_erro_absoluto, ERRO_AREA_QUALIDADE_M2
        )
        self.assertLessEqual(
            resultado.validacao.diferenca_area_total,
            resultado.validacao.tolerancia_topologica,
        )
        self.assertLessEqual(
            resultado.validacao.area_diferenca_simetrica,
            resultado.validacao.tolerancia_topologica,
        )
        self.assertLessEqual(
            resultado.validacao.area_sobreposta,
            resultado.validacao.tolerancia_topologica,
        )
        return resultado

    def test_retangulo_em_duas_tres_e_quatro_partes(self):
        for quantidade in (2, 3, 4):
            with self.subTest(quantidade=quantidade):
                resultado = self.conferir(self.RETANGULO, quantidade)
                esperado = self.RETANGULO.area() / quantidade
                for area in resultado.validacao.areas:
                    self.assertAlmostEqual(area, esperado, delta=0.01)

    def test_linha_inclinada_e_linha_externa(self):
        inclinada = self.conferir(
            self.RETANGULO, 3, linha(-10, -10, 20, 20)
        )
        externa = self.conferir(
            self.RETANGULO, 3, linha(100, 100, 100, 110)
        )
        self.assertEqual(len(inclinada.parcelas), 3)
        self.assertEqual(len(externa.parcelas), 3)

    def test_inversao_preserva_cortes_e_reverte_ordem(self):
        normal = dividir_geometria_partes_iguais(
            self.RETANGULO, linha(), 3, False
        )
        invertido = dividir_geometria_partes_iguais(
            self.RETANGULO, linha(), 3, True
        )
        self.assertEqual(normal.cortes, invertido.cortes)
        for primeira, segunda in zip(normal.parcelas, reversed(invertido.parcelas)):
            self.assertTrue(primeira.equals(segunda))

    def test_irregular_concavo_conectado_e_anel_interno(self):
        irregular = geometria(
            "POLYGON((0 0,14 0,12 5,15 10,4 12,0 7,0 0))"
        )
        concavo = geometria(
            "POLYGON((0 0,10 0,10 4,4 4,4 10,0 10,0 0))"
        )
        com_anel = geometria(
            "POLYGON((0 0,20 0,20 10,0 10,0 0),(8 3,12 3,12 7,8 7,8 3))"
        )
        self.conferir(irregular, 3)
        concavo.translate(550000.123, 9520000.456)
        com_anel.translate(550000.123, 9520000.456)
        referencia_utm = linha(549900.5, 9519900.25, 549900.5, 9520300.875)
        self.conferir(concavo, 2, referencia_utm)
        resultado_anel = self.conferir(com_anel, 3, referencia_utm)
        self.assertTrue(any(len(parcela.asPolygon()) > 1 for parcela in resultado_anel.parcelas))

    def test_rejeita_parcela_descontinua_geometria_invalida_e_linha_degenerada(self):
        forma_c = geometria(
            "POLYGON((0 0,10 0,10 2,2 2,2 8,10 8,10 10,0 10,0 0))"
        )
        with self.assertRaisesRegex(ErroDivisaoPoligonos, "parcela descontínua"):
            dividir_geometria_partes_iguais(forma_c, linha(), 2)

        invalida = geometria("POLYGON((0 0,10 10,0 10,10 0,0 0))")
        with self.assertRaisesRegex(ErroDivisaoPoligonos, "geometria inválida"):
            validar_poligono_entrada(invalida, 7)

        multiparte = geometria(
            "MULTIPOLYGON(((0 0,2 0,2 2,0 2,0 0)),((5 0,7 0,7 2,5 2,5 0)))"
        )
        with self.assertRaisesRegex(ErroDivisaoPoligonos, "multiparte desconectados"):
            validar_poligono_entrada(multiparte, 8)

        degenerada = geometria("LINESTRING(1 1,1 1)")
        with self.assertRaisesRegex(ErroDivisaoPoligonos, "degenerada"):
            validar_linha_referencia(degenerada, 2)

    def test_parametros_invalidos_cancelamento_e_falha_de_convergencia(self):
        for quantidade in (0, 1):
            with self.assertRaisesRegex(ErroDivisaoPoligonos, "número de partes"):
                dividir_geometria_partes_iguais(
                    self.RETANGULO, linha(), quantidade
                )
        with self.assertRaisesRegex(ErroDivisaoPoligonos, "cancelada"):
            dividir_geometria_partes_iguais(
                self.RETANGULO, linha(), 2, cancelar=lambda: True
            )
        with self.assertRaisesRegex(ErroDivisaoPoligonos, "não convergiu"):
            dividir_geometria_partes_iguais(
                self.RETANGULO,
                linha(),
                3,
                max_iteracoes=1,
            )

    def test_areas_reais_em_coordenadas_utm_com_decimais(self):
        casos = [
            (
                "1 ha",
                "POLYGON Z((550000.123 9520000.456 100,550100.123 9520000.456 110,550100.123 9520100.456 90,550000.123 9520100.456 130,550000.123 9520000.456 100))",
                2,
                10000.0,
            ),
            (
                "6 ha",
                "POLYGON((550000.123 9520000.456,550300.123 9520000.456,550300.123 9520200.456,550000.123 9520200.456,550000.123 9520000.456))",
                3,
                60000.0,
            ),
            (
                "10 ha irregular",
                "POLYGON((550000.123 9520000.456,550600.123 9520000.456,550500.123 9520200.456,550100.123 9520200.456,550000.123 9520000.456))",
                5,
                100000.0,
            ),
            (
                "100 ha",
                "POLYGON((550000.123 9520000.456,551000.123 9520000.456,551000.123 9521000.456,550000.123 9521000.456,550000.123 9520000.456))",
                5,
                1000000.0,
            ),
        ]
        referencia = (QgsPointXY(549900.5, 9519900.25), QgsPointXY(550100.75, 9521200.875))
        for nome, wkt, partes, area_esperada in casos:
            with self.subTest(nome=nome):
                poligono = converter_poligono_2d(geometria(wkt), nome)
                resultado = dividir_geometria_partes_iguais(
                    poligono, referencia, partes
                )
                self.assertAlmostEqual(resultado.area_original, area_esperada, delta=1e-8)
                self.assertLessEqual(resultado.validacao.maior_erro_absoluto, 0.01)
                self.assertLessEqual(
                    resultado.validacao.diferenca_area_total,
                    resultado.validacao.tolerancia_topologica,
                )
                self.assertLessEqual(
                    resultado.validacao.area_sobreposta,
                    resultado.validacao.tolerancia_topologica,
                )
                self.assertLessEqual(
                    resultado.validacao.area_diferenca_simetrica,
                    resultado.validacao.tolerancia_topologica,
                )

    def test_magnitude_utm_nao_altera_areas_ou_cortes(self):
        perto_origem = geometria(
            "POLYGON((0.123 0.456,300.123 0.456,300.123 200.456,"
            "0.123 200.456,0.123 0.456))"
        )
        em_utm = QgsGeometry(perto_origem)
        em_utm.translate(550000, 9520000)
        linha_local = (QgsPointXY(-100.25, -50.75), QgsPointXY(350.5, 260.875))
        linha_utm = tuple(
            QgsPointXY(p.x() + 550000, p.y() + 9520000) for p in linha_local
        )
        local = dividir_geometria_partes_iguais(
            perto_origem, linha_local, 3
        )
        utm = dividir_geometria_partes_iguais(em_utm, linha_utm, 3)
        for area_local, area_utm in zip(local.validacao.areas, utm.validacao.areas):
            self.assertAlmostEqual(area_local, area_utm, delta=1e-9)
        for parcela_local, parcela_utm in zip(local.parcelas, utm.parcelas):
            comparavel = QgsGeometry(parcela_utm)
            comparavel.translate(-550000, -9520000)
            self.assertLessEqual(parcela_local.hausdorffDistance(comparavel), 1e-8)

    def test_validacao_rejeita_sobreposicao_e_vazio_reais(self):
        original = geometria("POLYGON((0 0,10 0,10 10,0 10,0 0))")
        sobrepostas = (
            geometria("POLYGON((0 0,6 0,6 10,0 10,0 0))"),
            geometria("POLYGON((4 0,10 0,10 10,4 10,4 0))"),
        )
        with self.assertRaisesRegex(ErroDivisaoPoligonos, "sobreposição indevida") as erro:
            validar_particionamento(
                original,
                sobrepostas,
                60.0,
                "Feição 9; SRC de trabalho EPSG:31984",
                "validação representativa",
            )
        mensagem = str(erro.exception)
        for trecho in (
            "Feição 9",
            "EPSG:31984",
            "Área original=",
            "área desejada=",
            "áreas efetivas=",
            "soma=",
            "diferença absoluta=",
            "diferença relativa=",
            "tolerância de área=",
            "tolerância topológica=",
            "sobreposição=",
            "diferença simétrica=",
            "Etapa: validação representativa",
        ):
            self.assertIn(trecho, mensagem)

        com_vazio = (
            geometria("POLYGON((0 0,4 0,4 10,0 10,0 0))"),
            geometria("POLYGON((6 0,10 0,10 10,6 10,6 0))"),
        )
        with self.assertRaisesRegex(ErroDivisaoPoligonos, "soma das áreas"):
            validar_particionamento(original, com_vazio, 40.0)

    def test_residuo_numerico_utm_e_erro_individual_automatico(self):
        original = geometria(
            "POLYGON((550000 9520000,550100 9520000,550100 9520100,"
            "550000 9520100,550000 9520000))"
        )
        residuo_area = 8.58e-8
        meia_largura = residuo_area / 100.0 / 2.0
        corte = 550050.0
        esquerda = geometria(
            f"POLYGON((550000 9520000,{corte - meia_largura:.15f} 9520000,"
            f"{corte - meia_largura:.15f} 9520100,550000 9520100,550000 9520000))"
        )
        direita = geometria(
            f"POLYGON(({corte + meia_largura:.15f} 9520000,550100 9520000,"
            f"550100 9520100,{corte + meia_largura:.15f} 9520100,"
            f"{corte + meia_largura:.15f} 9520000))"
        )
        tolerancia = tolerancia_topologica_automatica(original)
        self.assertGreater(tolerancia, residuo_area)
        self.assertLess(tolerancia, ERRO_AREA_QUALIDADE_M2)
        validacao = validar_particionamento(
            original, (esquerda, direita), 5000.0,
            "Resíduo numérico representativo",
        )
        self.assertGreater(validacao.area_diferenca_simetrica, 0.0)
        self.assertLessEqual(
            validacao.area_diferenca_simetrica,
            validacao.tolerancia_topologica,
        )
        self.assertLessEqual(
            validacao.maior_erro_absoluto, ERRO_AREA_QUALIDADE_M2
        )

    def test_area_manual_aproximada_6_55_ha_sem_parametro_de_precisao(self):
        largura = 327.64112041618835
        original = geometria(
            "POLYGON((550000 9520000,"
            f"{550000 + largura:.15f} 9520000,"
            f"{550000 + largura:.15f} 9520200,"
            "550000 9520200,550000 9520000))"
        )
        resultado = dividir_geometria_partes_iguais(
            original,
            (QgsPointXY(549900, 9519900), QgsPointXY(550500, 9520300)),
            2,
        )
        self.assertAlmostEqual(resultado.area_original, 65528.22408323767, delta=1e-6)
        self.assertLessEqual(
            resultado.validacao.maior_erro_absoluto, ERRO_AREA_QUALIDADE_M2
        )

    def test_area_desejada_e_porcentagens_preservam_area_e_identificacao(self):
        poligono = geometria(
            "POLYGON((550000 9520000,550300 9520000,550300 9520200,"
            "550000 9520200,550000 9520000))"
        )
        referencia = linha(549900, 9519900, 549900, 9520300)
        por_area = dividir_geometria_area_desejada(
            poligono, referencia, 20000.0
        )
        self.assertEqual(len(por_area.parcelas), 2)
        self.assertAlmostEqual(por_area.validacao.areas[0], 20000.0, delta=0.01)
        self.assertAlmostEqual(por_area.validacao.areas[1], 40000.0, delta=0.01)
        self.assertAlmostEqual(sum(por_area.validacao.areas), 60000.0, delta=1e-8)
        self.assertLessEqual(
            por_area.validacao.area_sobreposta,
            por_area.validacao.tolerancia_topologica,
        )
        self.assertLessEqual(
            por_area.validacao.area_diferenca_simetrica,
            por_area.validacao.tolerancia_topologica,
        )

        for porcentagem, esperada in ((30.0, 18000.0), (12.5, 7500.0), (50.0, 30000.0)):
            with self.subTest(porcentagem=porcentagem):
                resultado = dividir_geometria_porcentagem(
                    poligono, referencia, porcentagem
                )
                self.assertAlmostEqual(
                    resultado.validacao.areas[0], esperada, delta=0.01
                )
                self.assertAlmostEqual(
                    resultado.validacao.areas[1], 60000.0 - esperada, delta=0.01
                )
                self.assertLessEqual(
                    resultado.validacao.maior_erro_absoluto,
                    ERRO_AREA_QUALIDADE_M2,
                )

    def test_area_maior_que_metade_irregular_linha_inclinada_e_3d(self):
        irregular_z = converter_poligono_2d(
            geometria(
                "POLYGON Z((550000 9520000 100,550400 9520000 110,"
                "550350 9520200 95,550100 9520250 120,550000 9520000 100))"
            ),
            "Imóvel rural irregular",
        )
        resultado = dividir_geometria_area_desejada(
            irregular_z,
            (QgsPointXY(549900, 9519900), QgsPointXY(550500, 9520300)),
            irregular_z.area() * 0.7,
        )
        self.assertEqual(len(resultado.parcelas), 2)
        self.assertAlmostEqual(
            resultado.validacao.areas[0], irregular_z.area() * 0.7, delta=0.01
        )
        self.assertAlmostEqual(
            sum(resultado.validacao.areas), irregular_z.area(), delta=1e-8
        )
        self.assertTrue(all(not QgsWkbTypes.hasZ(p.wkbType()) for p in resultado.parcelas))

    def test_inversao_muda_lado_sem_mudar_identificacao_da_parcela_desejada(self):
        poligono = geometria("POLYGON((0 0,100 0,100 20,0 20,0 0))")
        referencia = linha(0, -10, 0, 30)
        for funcao, valor in (
            (dividir_geometria_area_desejada, 600.0),
            (dividir_geometria_porcentagem, 30.0),
        ):
            with self.subTest(funcao=funcao.__name__):
                normal = funcao(poligono, referencia, valor, False)
                invertido = funcao(poligono, referencia, valor, True)
                self.assertAlmostEqual(normal.validacao.areas[0], 600.0, delta=0.01)
                self.assertAlmostEqual(invertido.validacao.areas[0], 600.0, delta=0.01)
                self.assertGreater(
                    normal.parcelas[0].boundingBox().center().x(),
                    normal.parcelas[1].boundingBox().center().x(),
                )
                self.assertLess(
                    invertido.parcelas[0].boundingBox().center().x(),
                    invertido.parcelas[1].boundingBox().center().x(),
                )

    def test_parcelas_sucessivas_exemplos_10_12_e_5_hectares(self):
        casos = (
            (500.0, 200.0, (30000.0, 30000.0, 30000.0, 10000.0), True),
            (600.0, 200.0, (30000.0, 30000.0, 30000.0, 30000.0), False),
            (250.0, 200.0, (30000.0, 20000.0), True),
        )
        for largura, altura, esperadas, possui_remanescente in casos:
            with self.subTest(area=largura * altura):
                poligono = geometria(
                    f"POLYGON((0 0,{largura} 0,{largura} {altura},"
                    f"0 {altura},0 0))"
                )
                resultado = dividir_geometria_area_desejada(
                    poligono,
                    linha(-10, -10, -10, altura + 10),
                    30000.0,
                    parcelas_sucessivas=True,
                )
                self.assertEqual(len(resultado.parcelas), len(esperadas))
                self.assertEqual(resultado.possui_remanescente, possui_remanescente)
                self.assertEqual(len(resultado.cortes), len(esperadas) - 1)
                for obtida, esperada in zip(resultado.validacao.areas, esperadas):
                    self.assertAlmostEqual(obtida, esperada, delta=0.01)
                self.assertAlmostEqual(
                    sum(resultado.validacao.areas), largura * altura, delta=0.01
                )

    def test_parcelas_sucessivas_residuo_numerico_e_remanescente_real(self):
        referencia = linha(-10, -10, -10, 210)
        residuo_numerico = geometria(
            "POLYGON((0 0,600.0000000000025 0,600.0000000000025 200,"
            "0 200,0 0))"
        )
        exata = dividir_geometria_area_desejada(
            residuo_numerico,
            referencia,
            30000.0,
            parcelas_sucessivas=True,
        )
        self.assertEqual(len(exata.parcelas), 4)
        self.assertFalse(exata.possui_remanescente)

        sobra_real = geometria(
            "POLYGON((0 0,600.0005 0,600.0005 200,0 200,0 0))"
        )
        resultado = dividir_geometria_area_desejada(
            sobra_real,
            referencia,
            30000.0,
            parcelas_sucessivas=True,
        )
        self.assertEqual(len(resultado.parcelas), 5)
        self.assertTrue(resultado.possui_remanescente)
        self.assertAlmostEqual(resultado.validacao.areas[-1], 0.1, delta=0.01)

    def test_parcelas_sucessivas_impedimentos_de_seguranca_e_limite(self):
        sobra_insegura = geometria(
            "POLYGON((0 0,600.000025 0,600.000025 200,0 200,0 0))"
        )
        with self.assertRaisesRegex(ErroDivisaoPoligonos, "representada com segurança"):
            dividir_geometria_area_desejada(
                sobra_insegura,
                linha(-10, -10, -10, 210),
                30000.0,
                parcelas_sucessivas=True,
            )
        muitas = geometria("POLYGON((0 0,2000 0,2000 1,0 1,0 0))")
        with self.assertRaisesRegex(ErroDivisaoPoligonos, "limite operacional"):
            dividir_geometria_area_desejada(
                muitas,
                linha(-1, -1, -1, 2),
                1.0,
                parcelas_sucessivas=True,
            )
        with self.assertRaisesRegex(ErroDivisaoPoligonos, "limite operacional"):
            dividir_geometria_area_desejada(
                muitas,
                linha(-1, -1, -1, 2),
                1e-320,
                parcelas_sucessivas=True,
            )

    def test_interpolacao_z_preserva_vertices_e_compartilha_xyz(self):
        original = geometria(
            "POLYGON Z((0 0 0,100 0 100,100 100 200,0 100 -50,0 0 0))"
        )
        interpolador = InterpoladorAltitudesPoligono(original)
        esquerda_2d = geometria(
            "POLYGON((0 0,50 0,50 100,0 100,0 0))"
        )
        direita_2d = geometria(
            "POLYGON((50 0,100 0,100 100,50 100,50 0))"
        )
        esquerda = interpolador.reconstruir(esquerda_2d)
        direita = interpolador.reconstruir(direita_2d)
        self.assertTrue(QgsWkbTypes.hasZ(esquerda.geometria.wkbType()))
        self.assertEqual(len(esquerda.novos_vertices | direita.novos_vertices), 2)

        def xyz_por_xy(geom):
            return {
                (round(p.x(), 9), round(p.y(), 9)): p.z()
                for p in geom.vertices()
            }

        xyz_esquerda = xyz_por_xy(esquerda.geometria)
        xyz_direita = xyz_por_xy(direita.geometria)
        self.assertEqual(xyz_esquerda[(0.0, 0.0)], 0.0)
        self.assertEqual(xyz_esquerda[(0.0, 100.0)], -50.0)
        self.assertEqual(xyz_esquerda[(50.0, 0.0)], 50.0)
        self.assertEqual(xyz_esquerda[(50.0, 100.0)], 75.0)
        self.assertEqual(xyz_esquerda[(50.0, 0.0)], xyz_direita[(50.0, 0.0)])
        self.assertEqual(
            xyz_esquerda[(50.0, 100.0)], xyz_direita[(50.0, 100.0)]
        )

    def test_interpolacao_z_rejeita_2d_nan_e_vertice_sem_segmento(self):
        with self.assertRaisesRegex(ErroDivisaoPoligonos, "requer altitudes"):
            InterpoladorAltitudesPoligono(self.RETANGULO)

        poligono_nan = QgsPolygon()
        poligono_nan.setExteriorRing(
            QgsLineString(
                [
                    QgsPoint(0, 0, 0),
                    QgsPoint(10, 0, math.nan),
                    QgsPoint(10, 10, 2),
                    QgsPoint(0, 10, 3),
                    QgsPoint(0, 0, 0),
                ]
            )
        )
        with self.assertRaisesRegex(ErroDivisaoPoligonos, "requer altitudes"):
            InterpoladorAltitudesPoligono(QgsGeometry(poligono_nan))

        interpolador = InterpoladorAltitudesPoligono(
            geometria("POLYGON Z((0 0 1,10 0 2,10 10 3,0 10 4,0 0 1))")
        )
        with self.assertRaisesRegex(ErroDivisaoPoligonos, "associar um novo vértice"):
            interpolador.reconstruir(
                geometria("POLYGON((0 0,5 0,5 5,0 5,0 0))")
            )

    def test_rejeita_areas_porcentagens_e_valores_nao_finitos(self):
        for valor in (0.0, -1.0, math.inf, math.nan):
            with self.subTest(area=valor), self.assertRaisesRegex(
                ErroDivisaoPoligonos, "positiva e finita"
            ):
                dividir_geometria_area_desejada(
                    self.RETANGULO, linha(), valor
                )
        for valor in (120.0, 121.0):
            with self.subTest(area=valor), self.assertRaisesRegex(
                ErroDivisaoPoligonos, "inferior"
            ):
                dividir_geometria_area_desejada(
                    self.RETANGULO, linha(), valor
                )
        for valor in (0.0, -1.0, 100.0, 101.0, math.inf, math.nan):
            with self.subTest(porcentagem=valor), self.assertRaisesRegex(
                ErroDivisaoPoligonos, "maior que zero e menor que 100"
            ):
                dividir_geometria_porcentagem(
                    self.RETANGULO, linha(), valor
                )


class AlgoritmoDivisaoTest(unittest.TestCase):
    def setUp(self):
        QgsProject.instance().clear()

    def tearDown(self):
        QgsProject.instance().clear()

    def test_src_geografico_atributos_campos_medidos_e_original_preservado(self):
        poligonos = criar_camada(
            "Polygon",
            ["POLYGON((-47.91 -15.81,-47.90 -15.81,-47.90 -15.80,-47.91 -15.80,-47.91 -15.81))"],
            "EPSG:4674",
            [
                ("nome", QMetaType.Type.QString),
                ("area_utm_m2", QMetaType.Type.Double),
                ("area_elip_m2", QMetaType.Type.Double),
            ],
            [["Gleba", 999.0, 998.0]],
        )
        referencia = criar_camada(
            "LineString",
            ["LINESTRING(-47.92 -15.82,-47.92 -15.79)"],
            "EPSG:4674",
        )
        wkt_original = next(poligonos.getFeatures()).geometry().asWkt(17)
        saida, _ = executar(poligonos, referencia, NUMERO_PARTES=3)
        self.assertEqual(saida.crs().authid(), "EPSG:4674")
        self.assertEqual(saida.featureCount(), 3)
        nomes = saida.fields().names()
        self.assertIn("nome", nomes)
        self.assertEqual(nomes.count("area_utm_m2_div"), 1)
        self.assertNotIn("area_elip_m2", nomes)
        for feicao in saida.getFeatures():
            self.assertEqual(feicao["nome"], "Gleba")
            self.assertGreater(feicao["area_utm_m2_div"], 0)
            self.assertAlmostEqual(
                feicao["area_utm_ha_div"], feicao["area_utm_m2_div"] / 10000
            )
            self.assertAlmostEqual(feicao["percentual"], 100 / 3, delta=0.01)
        self.assertEqual(next(poligonos.getFeatures()).geometry().asWkt(17), wkt_original)
        self.assertEqual(next(poligonos.getFeatures())["area_utm_m2"], 999.0)

    def test_polygonz_linestringz_em_epsg_31984_condicao_do_relato_manual(self):
        poligonos = criar_camada(
            "PolygonZ",
            [
                "POLYGON Z((550000.123 9520000.456 100,"
                "550100.123 9520000.456 112,"
                "550100.123 9520100.456 95,"
                "550000.123 9520100.456 128,"
                "550000.123 9520000.456 100))"
            ],
            "EPSG:31984",
        )
        referencia = criar_camada(
            "LineStringZ",
            [
                "LINESTRING Z(549900.5 9519900.25 20,"
                "550100.75 9521200.875 800)"
            ],
            "EPSG:31984",
        )
        original = next(poligonos.getFeatures()).geometry().asWkt(17)
        for partes in (2, 3):
            with self.subTest(partes=partes):
                feedback = QgsProcessingFeedback()
                saida, _ = executar(
                    poligonos,
                    referencia,
                    feedback=feedback,
                    NUMERO_PARTES=partes,
                )
                areas = [f["area_utm_m2_div"] for f in saida.getFeatures()]
                self.assertEqual(len(areas), partes)
                self.assertAlmostEqual(sum(areas), 10000.0, delta=1e-8)
                self.assertLessEqual(
                    max(abs(area - 10000.0 / partes) for area in areas), 0.01
                )
                self.assertFalse(QgsWkbTypes.hasZ(saida.wkbType()))
                self.assertIn("Divisão horizontal realizada", feedback.textLog())
        saida_area, _ = executar(
            poligonos,
            referencia,
            METODO_DIVISAO=1,
            AREA_DESEJADA=3000.0,
            INVERTER_LADO=True,
        )
        feicoes_area = sorted(
            saida_area.getFeatures(), key=lambda feicao: feicao["parcela_id"]
        )
        self.assertFalse(QgsWkbTypes.hasZ(saida_area.wkbType()))
        self.assertAlmostEqual(feicoes_area[0]["area_utm_m2_div"], 3000.0, delta=0.01)
        self.assertAlmostEqual(feicoes_area[1]["area_utm_m2_div"], 7000.0, delta=0.01)
        self.assertEqual(next(poligonos.getFeatures()).geometry().asWkt(17), original)

    def test_linha_em_src_diferente(self):
        poligonos = criar_camada(
            "Polygon",
            ["POLYGON((500000 8200000,500120 8200000,500120 8200060,500000 8200060,500000 8200000))"],
        )
        crs_utm = QgsCoordinateReferenceSystem("EPSG:31983")
        crs_geo = QgsCoordinateReferenceSystem("EPSG:4674")
        transformacao = QgsCoordinateTransform(
            crs_utm, crs_geo, QgsProject.instance().transformContext()
        )
        p1 = transformacao.transform(QgsPointXY(499900, 8199900))
        p2 = transformacao.transform(QgsPointXY(499900, 8200100))
        referencia = criar_camada(
            "LineString",
            [f"LINESTRING({p1.x()} {p1.y()},{p2.x()} {p2.y()})"],
            "EPSG:4674",
        )
        saida, _ = executar(poligonos, referencia, NUMERO_PARTES=4)
        self.assertEqual(saida.featureCount(), 4)
        self.assertEqual(saida.crs().authid(), "EPSG:31983")

    def test_multiplas_linhas_selecao_e_conflito_de_campos(self):
        poligonos = criar_camada(
            "Polygon", ["POLYGON((0 0,10 0,10 10,0 10,0 0))"]
        )
        referencias = criar_camada(
            "LineString",
            ["LINESTRING(0 0,0 10)", "LINESTRING(20 0,20 10)"],
        )
        with self.assertRaisesRegex(Exception, "Selecione apenas uma linha"):
            executar(poligonos, referencias)

        QgsProject.instance().addMapLayer(referencias)
        primeiro_id = next(referencias.getFeatures()).id()
        referencias.selectByIds([primeiro_id])
        definicao = QgsProcessingFeatureSourceDefinition(referencias.id(), True)
        saida, _ = executar(poligonos, definicao)
        self.assertEqual(saida.featureCount(), 2)

        conflito = criar_camada(
            "Polygon",
            ["POLYGON((0 0,10 0,10 10,0 10,0 0))"],
            campos=[("percentual", QMetaType.Type.Double)],
            atributos=[[50.0]],
        )
        with self.assertRaisesRegex(Exception, "conflita com um campo de resultado"):
            executar(conflito, referencias, LINHA_REFERENCIA=definicao)

    def test_multiplos_poligonos_individuais_selecao_e_validacao_antes_da_saida(self):
        poligonos = criar_camada(
            "Polygon",
            [
                "POLYGON((0 0,10 0,10 10,0 10,0 0))",
                "POLYGON((20 0,30 0,30 10,20 10,20 0))",
            ],
            campos=[("nome", QMetaType.Type.QString)],
            atributos=[["A"], ["B"]],
        )
        referencia = criar_camada(
            "LineString", ["LINESTRING(0 0,0 10)"]
        )
        saida, _ = executar(poligonos, referencia)
        self.assertEqual(saida.featureCount(), 4)
        por_origem = {}
        for feicao in saida.getFeatures():
            por_origem.setdefault(feicao["origem_fid"], []).append(
                feicao["parcela_id"]
            )
        self.assertEqual(len(por_origem), 2)
        self.assertTrue(all(sorted(ids) == [1, 2] for ids in por_origem.values()))

        QgsProject.instance().addMapLayer(poligonos)
        selecionada = list(poligonos.getFeatures())[1]
        poligonos.selectByIds([selecionada.id()])
        definicao = QgsProcessingFeatureSourceDefinition(poligonos.id(), True)
        saida_selecionada, _ = executar(definicao, referencia)
        self.assertEqual(saida_selecionada.featureCount(), 2)
        self.assertEqual(
            {f["nome"] for f in saida_selecionada.getFeatures()}, {"B"}
        )

        com_invalida = criar_camada(
            "Polygon",
            [
                "POLYGON((0 0,10 0,10 10,0 10,0 0))",
                "POLYGON((20 0,30 10,20 10,30 0,20 0))",
            ],
        )
        with diretorio_temporario_qgis() as pasta:
            destino = Path(pasta) / "nao_criar.gpkg"
            with self.assertRaisesRegex(Exception, "geometria inválida"):
                executar(com_invalida, referencia, OUTPUT=str(destino))
            self.assertFalse(destino.exists())

    def test_saida_geopackage(self):
        poligonos = criar_camada(
            "Polygon", ["POLYGON((0 0,10 0,10 10,0 10,0 0))"]
        )
        referencia = criar_camada(
            "LineString", ["LINESTRING(0 0,0 10)"]
        )
        with diretorio_temporario_qgis() as pasta:
            destino = Path(pasta) / "parcelas.gpkg"
            saida, contexto = executar(poligonos, referencia, OUTPUT=str(destino))
            self.assertTrue(destino.exists())
            self.assertEqual(saida.featureCount(), 2)
            saida.setDataSource("", "Parcelas encerradas", "ogr")
            del saida, contexto

    def test_carregamento_temporario_manual_contexto_e_execucoes_consecutivas(self):
        largura = 327.64112041618835
        poligonos = criar_camada(
            "Polygon",
            [
                "POLYGON((550000 9520000,"
                f"{550000 + largura:.15f} 9520000,"
                f"{550000 + largura:.15f} 9520200,"
                "550000 9520200,550000 9520000))"
            ],
            "EPSG:31984",
        )
        referencia = criar_camada(
            "LineString",
            ["LINESTRING(549900 9519900,549900 9520300)"],
            "EPSG:31984",
        )
        ids = []
        for _ in range(2):
            definicao_saida = QgsProcessingOutputLayerDefinition(
                QgsProcessing.TEMPORARY_OUTPUT, QgsProject.instance()
            )
            saida, contexto = executar(
                poligonos,
                referencia,
                METODO_DIVISAO=1,
                AREA_DESEJADA=10000.0,
                PARCELAS_SUCESSIVAS=True,
                OUTPUT=definicao_saida,
            )
            ids.append(saida.id())
            self.assertTrue(saida.isValid())
            self.assertEqual(saida.featureCount(), 7)
            self.assertEqual(saida.wkbType(), QgsWkbTypes.Polygon)
            self.assertEqual(
                sorted(f["parcela_id"] for f in saida.getFeatures()),
                list(range(1, 8)),
            )
            self.assertIn("area_utm_m2_div", saida.fields().names())
            self.assertIn("remanescente", saida.fields().names())
            self.assertIs(contexto.getMapLayer(saida.id()), saida)
            self.assertIn(saida.id(), contexto.layersToLoadOnCompletion())
            detalhes = contexto.layersToLoadOnCompletion()[saida.id()]
            self.assertIs(detalhes.project, QgsProject.instance())
            self.assertNotEqual(saida.id(), "memory:Polígonos resultantes")
        self.assertNotEqual(ids[0], ids[1])

        with diretorio_temporario_qgis() as pasta:
            destino = Path(pasta) / "parcelas_655ha.gpkg"
            saida, contexto = executar(
                poligonos,
                referencia,
                METODO_DIVISAO=1,
                AREA_DESEJADA=10000.0,
                PARCELAS_SUCESSIVAS=True,
                OUTPUT=str(destino),
            )
            self.assertTrue(destino.exists())
            self.assertTrue(saida.isValid())
            self.assertEqual(saida.featureCount(), 7)
            self.assertEqual(saida.crs().authid(), "EPSG:31984")
            self.assertIn("area_utm_m2_div", saida.fields().names())
            saida.setDataSource("", "Carregamento encerrado", "ogr")
            del saida, contexto

    def test_carregamento_temporario_elipsoidal_e_sgl_registrado_no_contexto(self):
        poligonos = criar_camada(
            "PolygonZ",
            [
                "POLYGON Z((550000 8200000 0,550500 8200000 110,"
                "550500 8200300 220,550000 8200300 -40,550000 8200000 0))"
            ],
            "EPSG:31983",
        )
        referencia = criar_camada(
            "LineString", ["LINESTRING(549900 8199900,549900 8200400)"], "EPSG:31983"
        )
        for metodo, campo, tipo_saida in (
            (1, "area_elip_m2_div", QgsWkbTypes.Polygon),
            (2, "area_sgl_m2_div", QgsWkbTypes.PolygonZ),
        ):
            with self.subTest(metodo=metodo):
                definicao_saida = QgsProcessingOutputLayerDefinition(
                    QgsProcessing.TEMPORARY_OUTPUT, QgsProject.instance()
                )
                saida, contexto = executar(
                    poligonos,
                    referencia,
                    METODO_DIVISAO=2,
                    PORCENTAGEM=30.0,
                    METODO_CALCULO=metodo,
                    OUTPUT=definicao_saida,
                )
                self.assertTrue(saida.isValid())
                self.assertEqual(saida.featureCount(), 2)
                self.assertEqual(saida.wkbType(), tipo_saida)
                self.assertIn(campo, saida.fields().names())
                self.assertIs(contexto.getMapLayer(saida.id()), saida)
                self.assertIn(saida.id(), contexto.layersToLoadOnCompletion())

    def test_saida_dividir_integra_diretamente_com_medir_camadas(self):
        poligonos = criar_camada(
            "Polygon",
            ["POLYGON((500000 8200000,500100 8200000,500100 8200100,500000 8200100,500000 8200000))"],
        )
        referencia = criar_camada(
            "LineString", ["LINESTRING(499900 8199900,499900 8200200)"]
        )
        saida, _ = executar(poligonos, referencia)
        areas_div = {
            feicao.id(): (
                feicao["area_utm_m2_div"], feicao["area_utm_ha_div"]
            )
            for feicao in saida.getFeatures()
        }
        planos = preparar_plano_camadas_dinamicas(
            [saida], "m", "m2", 4, True, False
        )
        aplicar_plano_camadas_dinamicas(planos)
        self.assertTrue(
            saida.expressionField(saida.fields().indexOf("area_utm_m2"))
        )
        self.assertTrue(
            saida.expressionField(saida.fields().indexOf("perim_utm_m"))
        )
        self.assertTrue(saida.labelsEnabled())
        self.assertEqual(saida.fields().names().count("area_utm_m2"), 1)
        self.assertEqual(saida.fields().names().count("area_utm_m2_div"), 1)
        for feicao in saida.getFeatures():
            self.assertEqual(
                feicao["area_utm_m2_div"], areas_div[feicao.id()][0]
            )
            self.assertEqual(
                feicao["area_utm_ha_div"], areas_div[feicao.id()][1]
            )
            self.assertAlmostEqual(feicao["area_utm_m2"], 5000.0, delta=0.01)

        primeira = next(saida.getFeatures())
        geometria_editada = QgsGeometry.fromWkt(
            "POLYGON((500000 8200000,500025 8200000,500025 8200100,"
            "500000 8200100,500000 8200000))"
        )
        saida.dataProvider().changeGeometryValues(
            {primeira.id(): geometria_editada}
        )
        atualizada = saida.getFeature(primeira.id())
        self.assertAlmostEqual(atualizada["area_utm_m2"], 2500.0, delta=0.01)
        self.assertEqual(
            atualizada["area_utm_m2_div"], areas_div[primeira.id()][0]
        )
        self.assertEqual(
            atualizada["area_utm_ha_div"], areas_div[primeira.id()][1]
        )

        with diretorio_temporario_qgis() as pasta:
            destino = Path(pasta) / "integracao.gpkg"
            persistida, contexto = executar(
                poligonos, referencia, OUTPUT=str(destino)
            )
            plano_persistido = preparar_plano_camadas_dinamicas(
                [persistida], "m", "m2", 4, False, False
            )
            aplicar_plano_camadas_dinamicas(plano_persistido)
            self.assertTrue(
                persistida.expressionField(
                    persistida.fields().indexOf("area_utm_m2")
                )
            )
            self.assertIn("area_utm_m2_div", persistida.fields().names())
            self.assertIn("area_utm_ha_div", persistida.fields().names())
            persistida.setDataSource("", "Integração encerrada", "ogr")
            del persistida, contexto

    def test_campos_div_coexistem_com_medicao_elipsoidal_e_sgl_em_memoria_e_gpkg(self):
        poligonos = criar_camada(
            "PolygonZ",
            [
                "POLYGON Z((550000 8200000 0,550500 8200000 110,"
                "550500 8200300 220,550000 8200300 -40,550000 8200000 0))"
            ],
            "EPSG:31983",
        )
        referencia = criar_camada(
            "LineString", ["LINESTRING(549900 8199900,549900 8200400)"], "EPSG:31983"
        )
        funcoes_ja_registradas = (
            QgsExpression.functionIndex("geo_agrimensor_elip_measure") >= 0
            and QgsExpression.functionIndex("geo_agrimensor_sgl_measure") >= 0
        )
        if not funcoes_ja_registradas:
            self.assertTrue(registrar_funcao_elipsoidal())
        try:
            with diretorio_temporario_qgis() as pasta:
                for indice_metodo, metodo, campo_div, campo_medicao in (
                    (1, "elip", "area_elip_m2_div", "area_elip_m2"),
                    (2, "sgl", "area_sgl_m2_div", "area_sgl_m2"),
                ):
                    for formato in ("temporario", "gpkg"):
                        with self.subTest(metodo=metodo, formato=formato):
                            alteracoes = {
                                "METODO_CALCULO": indice_metodo,
                                "NUMERO_PARTES": 2,
                            }
                            if formato == "gpkg":
                                alteracoes["OUTPUT"] = str(
                                    Path(pasta) / f"integracao_{metodo}.gpkg"
                                )
                            saida, contexto = executar(
                                poligonos, referencia, **alteracoes
                            )
                            valores_div = {
                                f["parcela_id"]: f[campo_div]
                                for f in saida.getFeatures()
                            }
                            self.assertIn(campo_div, saida.fields().names())
                            self.assertNotIn(campo_medicao, saida.fields().names())
                            planos = preparar_plano_camadas_dinamicas(
                                [saida], "m", "m2", 8, False, False, metodo
                            )
                            aplicar_plano_camadas_dinamicas(planos)
                            self.assertIn(campo_div, saida.fields().names())
                            self.assertIn(campo_medicao, saida.fields().names())
                            self.assertFalse(
                                saida.expressionField(
                                    saida.fields().indexOf(campo_div)
                                )
                            )
                            self.assertTrue(
                                saida.expressionField(
                                    saida.fields().indexOf(campo_medicao)
                                )
                            )
                            for feicao in saida.getFeatures():
                                self.assertEqual(
                                    feicao[campo_div],
                                    valores_div[feicao["parcela_id"]],
                                )
                                self.assertAlmostEqual(
                                    feicao[campo_medicao],
                                    feicao[campo_div],
                                    delta=0.01,
                                )
                            if formato == "gpkg":
                                saida.setDataSource(
                                    "", f"Integração {metodo} encerrada", "ogr"
                                )
                            del saida, contexto
        finally:
            if not funcoes_ja_registradas:
                remover_funcao_elipsoidal()

    def test_quatro_combinacoes_2d_3d_saida_2d_e_originais_preservados(self):
        wkt_poligono_2d = "POLYGON((0 0,10 0,10 10,0 10,0 0))"
        wkt_poligono_z = (
            "POLYGON Z((0 0 100,10 0 110,10 10 90,0 10 130,0 0 100))"
        )
        wkt_linha_2d = "LINESTRING(0 0,0 10)"
        wkt_linha_z = "LINESTRING Z(0 0 50,0 10 500)"
        resultados = []
        for tipo_poligono, wkt_poligono in (
            ("Polygon", wkt_poligono_2d),
            ("PolygonZ", wkt_poligono_z),
        ):
            for tipo_linha, wkt_linha in (
                ("LineString", wkt_linha_2d),
                ("LineStringZ", wkt_linha_z),
            ):
                with self.subTest(poligono=tipo_poligono, linha=tipo_linha):
                    poligonos = criar_camada(tipo_poligono, [wkt_poligono])
                    referencia = criar_camada(tipo_linha, [wkt_linha])
                    original_poligono = next(poligonos.getFeatures()).geometry().asWkt(17)
                    original_linha = next(referencia.getFeatures()).geometry().asWkt(17)
                    feedback = QgsProcessingFeedback()
                    saida, _ = executar(
                        poligonos, referencia, feedback=feedback, NUMERO_PARTES=3
                    )
                    self.assertFalse(QgsWkbTypes.hasZ(saida.wkbType()))
                    self.assertTrue(
                        all(
                            not QgsWkbTypes.hasZ(f.geometry().wkbType())
                            for f in saida.getFeatures()
                        )
                    )
                    self.assertEqual(
                        next(poligonos.getFeatures()).geometry().asWkt(17),
                        original_poligono,
                    )
                    self.assertEqual(
                        next(referencia.getFeatures()).geometry().asWkt(17),
                        original_linha,
                    )
                    if "Z" in (tipo_poligono + tipo_linha):
                        self.assertIn(
                            "Divisão horizontal realizada",
                            feedback.textLog(),
                        )
                    resultados.append(
                        [f["area_utm_m2_div"] for f in saida.getFeatures()]
                    )
        for areas in resultados[1:]:
            for atual, referencia in zip(areas, resultados[0]):
                self.assertAlmostEqual(atual, referencia, delta=1e-9)

    def test_area_m2_hectares_equivalentes_e_log_completo(self):
        poligonos = criar_camada(
            "Polygon",
            ["POLYGON((550000 9520000,550300 9520000,550300 9520200,550000 9520200,550000 9520000))"],
            "EPSG:31984",
        )
        referencia = criar_camada(
            "LineString",
            ["LINESTRING(549900 9519900,549900 9520300)"],
            "EPSG:31984",
        )
        resultados = []
        for valor, unidade in ((20000.0, 0), (2.0, 1)):
            feedback = QgsProcessingFeedback()
            saida, _ = executar(
                poligonos,
                referencia,
                feedback=feedback,
                METODO_DIVISAO=1,
                AREA_DESEJADA=valor,
                UNIDADE_AREA=unidade,
            )
            feicoes = sorted(saida.getFeatures(), key=lambda f: f["parcela_id"])
            areas = [f["area_utm_m2_div"] for f in feicoes]
            percentuais = [f["percentual"] for f in feicoes]
            self.assertEqual([f["parcela_id"] for f in feicoes], [1, 2])
            self.assertAlmostEqual(areas[0], 20000.0, delta=0.01)
            self.assertAlmostEqual(areas[1], 40000.0, delta=0.01)
            self.assertAlmostEqual(percentuais[0], 100 / 3, delta=1e-6)
            self.assertAlmostEqual(percentuais[1], 200 / 3, delta=1e-6)
            log = feedback.textLog()
            for trecho in (
                "Método de divisão: Área desejada",
                "SRC de trabalho: EPSG:31984",
                "área original=",
                "área desejada=20000",
                "área efetiva da parcela=",
                "área remanescente=",
                "maior erro absoluto=",
                "validação geométrica=aprovada",
            ):
                self.assertIn(trecho, log)
            resultados.append(areas)
        for primeira, segunda in zip(*resultados):
            self.assertAlmostEqual(primeira, segunda, delta=1e-9)

    def test_porcentagem_invertida_atributos_e_integracao_medir_camadas(self):
        poligonos = criar_camada(
            "Polygon",
            ["POLYGON((500000 8200000,500100 8200000,500100 8200100,500000 8200100,500000 8200000))"],
        )
        referencia = criar_camada(
            "LineString", ["LINESTRING(499900 8199900,499900 8200200)"]
        )
        feedback = QgsProcessingFeedback()
        saida, _ = executar(
            poligonos,
            referencia,
            feedback=feedback,
            METODO_DIVISAO=2,
            PORCENTAGEM=30.0,
            INVERTER_LADO=True,
        )
        feicoes = sorted(saida.getFeatures(), key=lambda f: f["parcela_id"])
        self.assertAlmostEqual(feicoes[0]["area_utm_m2_div"], 3000.0, delta=0.01)
        self.assertAlmostEqual(feicoes[1]["area_utm_m2_div"], 7000.0, delta=0.01)
        self.assertAlmostEqual(feicoes[0]["percentual"], 30.0, delta=1e-6)
        self.assertAlmostEqual(feicoes[1]["percentual"], 70.0, delta=1e-6)
        self.assertLess(
            feicoes[0].geometry().boundingBox().center().x(),
            feicoes[1].geometry().boundingBox().center().x(),
        )
        self.assertIn("porcentagem solicitada=30%", feedback.textLog())
        planos = preparar_plano_camadas_dinamicas(
            [saida], "m", "m2", 4, False, False
        )
        aplicar_plano_camadas_dinamicas(planos)
        self.assertTrue(
            saida.expressionField(saida.fields().indexOf("area_utm_m2"))
        )
        self.assertAlmostEqual(
            sorted(saida.getFeatures(), key=lambda f: f["parcela_id"])[0]["area_utm_m2"],
            3000.0,
            delta=0.01,
        )

    def test_area_invalida_em_uma_feicao_nao_cria_saida_parcial(self):
        poligonos = criar_camada(
            "Polygon",
            [
                "POLYGON((0 0,20 0,20 10,0 10,0 0))",
                "POLYGON((30 0,35 0,35 10,30 10,30 0))",
            ],
        )
        referencia = criar_camada("LineString", ["LINESTRING(0 -10,0 20)"])
        with diretorio_temporario_qgis() as pasta:
            destino = Path(pasta) / "sem_parcial.gpkg"
            with self.assertRaisesRegex(Exception, "inferior"):
                executar(
                    poligonos,
                    referencia,
                    METODO_DIVISAO=1,
                    AREA_DESEJADA=100.0,
                    OUTPUT=str(destino),
                )
            self.assertFalse(destino.exists())

    def test_parcelas_sucessivas_cartesianas_unidades_atributos_log_e_inversao(self):
        poligonos = criar_camada(
            "Polygon",
            [
                "POLYGON((550000 9520000,550500 9520000,550500 9520200,"
                "550000 9520200,550000 9520000))"
            ],
            "EPSG:31984",
            [("nome", QMetaType.Type.QString)],
            [["Imóvel teste"]],
        )
        referencia = criar_camada(
            "LineString",
            ["LINESTRING(549900 9519900,549900 9520300)"],
            "EPSG:31984",
        )
        resultados = []
        for valor, unidade in ((30000.0, 0), (3.0, 1)):
            feedback = QgsProcessingFeedback()
            saida, contexto = executar(
                poligonos,
                referencia,
                feedback=feedback,
                METODO_DIVISAO=1,
                AREA_DESEJADA=valor,
                UNIDADE_AREA=unidade,
                PARCELAS_SUCESSIVAS=True,
            )
            feicoes = sorted(saida.getFeatures(), key=lambda f: f["parcela_id"])
            areas = [f["area_utm_m2_div"] for f in feicoes]
            resultados.append(areas)
            self.assertEqual(len(feicoes), 4)
            self.assertEqual([f["parcela_id"] for f in feicoes], [1, 2, 3, 4])
            self.assertEqual([f["nome"] for f in feicoes], ["Imóvel teste"] * 4)
            self.assertEqual(
                [bool(f["remanescente"]) for f in feicoes],
                [False, False, False, True],
            )
            for obtida, esperada in zip(
                areas, (30000.0, 30000.0, 30000.0, 10000.0)
            ):
                self.assertAlmostEqual(obtida, esperada, delta=0.01)
            self.assertAlmostEqual(
                sum(f["percentual"] for f in feicoes), 100.0, delta=1e-9
            )
            log = feedback.textLog()
            self.assertIn("Parcelas sucessivas: sim", log)
            self.assertIn("parcelas completas=3", log)
            self.assertIn("remanescente=sim", log)
            self.assertIn("área do remanescente=10000", log)
            self.assertIsNotNone(contexto)
        for area_m2, area_ha in zip(*resultados):
            self.assertAlmostEqual(area_m2, area_ha, delta=0.01)

        invertida, contexto_invertida = executar(
            poligonos,
            referencia,
            METODO_DIVISAO=1,
            AREA_DESEJADA=30000.0,
            PARCELAS_SUCESSIVAS=True,
            INVERTER_LADO=True,
        )
        normal, contexto_normal = executar(
            poligonos,
            referencia,
            METODO_DIVISAO=1,
            AREA_DESEJADA=30000.0,
            PARCELAS_SUCESSIVAS=True,
        )
        normal_f = sorted(normal.getFeatures(), key=lambda f: f["parcela_id"])
        invertida_f = sorted(
            invertida.getFeatures(), key=lambda f: f["parcela_id"]
        )
        self.assertGreater(
            normal_f[0].geometry().boundingBox().center().x(),
            normal_f[-1].geometry().boundingBox().center().x(),
        )
        self.assertLess(
            invertida_f[0].geometry().boundingBox().center().x(),
            invertida_f[-1].geometry().boundingBox().center().x(),
        )
        self.assertTrue(bool(normal_f[-1]["remanescente"]))
        self.assertTrue(bool(invertida_f[-1]["remanescente"]))
        self.assertIsNotNone(contexto_normal)
        self.assertIsNotNone(contexto_invertida)

    def test_parcelas_sucessivas_elipsoidais_3d_linha_inclinada_e_medir_camadas(self):
        poligonos = criar_camada(
            "PolygonZ",
            [
                "POLYGON Z((550000 8200000 100,550500 8200000 110,"
                "550450 8200250 90,550100 8200300 120,550000 8200000 100))"
            ],
            "EPSG:31983",
        )
        referencia = criar_camada(
            "LineStringZ",
            ["LINESTRING Z(549800 8199800 5,550100 8200400 50)"],
            "EPSG:31983",
        )
        original = next(poligonos.getFeatures()).geometry()
        area_original = medir_geometria_elipsoidal(
            original,
            poligonos.crs(),
            "area",
            QgsProject.instance().transformContext(),
        )
        area_desejada = area_original / 3.5
        saida, contexto = executar(
            poligonos,
            referencia,
            METODO_DIVISAO=1,
            AREA_DESEJADA=area_desejada,
            METODO_CALCULO=1,
            PARCELAS_SUCESSIVAS=True,
        )
        feicoes = sorted(saida.getFeatures(), key=lambda f: f["parcela_id"])
        self.assertEqual(len(feicoes), 4)
        self.assertFalse(QgsWkbTypes.hasZ(saida.wkbType()))
        self.assertIn("area_elip_m2_div", saida.fields().names())
        self.assertNotIn("area_utm_m2_div", saida.fields().names())
        for feicao in feicoes[:3]:
            self.assertAlmostEqual(
                feicao["area_elip_m2_div"], area_desejada, delta=0.01
            )
        self.assertAlmostEqual(
            feicoes[-1]["area_elip_m2_div"], area_desejada / 2.0, delta=0.01
        )
        self.assertEqual(
            [bool(f["remanescente"]) for f in feicoes],
            [False, False, False, True],
        )
        self.assertAlmostEqual(
            sum(f["area_elip_m2_div"] for f in feicoes), area_original, delta=0.01
        )
        planos = preparar_plano_camadas_dinamicas(
            [saida], "m", "m2", 4, False, False, "elip"
        )
        aplicar_plano_camadas_dinamicas(planos)
        self.assertTrue(
            saida.expressionField(saida.fields().indexOf("area_elip_m2"))
        )
        self.assertIn("area_elip_m2_div", saida.fields().names())
        self.assertIn("remanescente", saida.fields().names())
        self.assertIsNotNone(contexto)

    def test_parcelas_sucessivas_desmarcada_preserva_contrato_e_conflito_de_campo(self):
        poligonos = criar_camada(
            "Polygon", ["POLYGON((0 0,100 0,100 100,0 100,0 0))"]
        )
        referencia = criar_camada("LineString", ["LINESTRING(0 -10,0 110)"])
        saida, _ = executar(
            poligonos,
            referencia,
            METODO_DIVISAO=1,
            AREA_DESEJADA=3000.0,
            PARCELAS_SUCESSIVAS=False,
        )
        self.assertEqual(saida.featureCount(), 2)
        self.assertNotIn("remanescente", saida.fields().names())

        com_conflito = criar_camada(
            "Polygon",
            ["POLYGON((0 0,100 0,100 100,0 100,0 0))"],
            campos=[("remanescente", QMetaType.Type.QString)],
            atributos=[["original"]],
        )
        with self.assertRaisesRegex(Exception, "conflita com um campo de resultado"):
            executar(
                com_conflito,
                referencia,
                METODO_DIVISAO=1,
                AREA_DESEJADA=3000.0,
                PARCELAS_SUCESSIVAS=True,
            )

    def test_conflito_de_campo_div_e_rejeicao_previa_de_shapefile(self):
        referencia = criar_camada("LineString", ["LINESTRING(0 -10,0 110)"])
        com_conflito = criar_camada(
            "Polygon",
            ["POLYGON((0 0,100 0,100 100,0 100,0 0))"],
            campos=[("area_utm_m2_div", QMetaType.Type.QString)],
            atributos=[["não sobrescrever"]],
        )
        with self.assertRaisesRegex(Exception, "conflita com um campo de resultado"):
            executar(com_conflito, referencia)

        sem_conflito = criar_camada(
            "Polygon", ["POLYGON((0 0,100 0,100 100,0 100,0 0))"]
        )
        with diretorio_temporario_qgis() as pasta:
            destino = Path(pasta) / "parcelas.shp"
            with self.assertRaisesRegex(Exception, "não preserva.*_div"):
                executar(sem_conflito, referencia, OUTPUT=str(destino))
            self.assertFalse(destino.exists())

    def test_elipsoidal_partes_iguais_geografico_referencia_independente(self):
        wkt = (
            "POLYGON((-47.91 -15.81,-47.89 -15.81,-47.89 -15.79,"
            "-47.91 -15.79,-47.91 -15.81))"
        )
        poligonos = criar_camada("Polygon", [wkt], "EPSG:4674")
        referencia = criar_camada(
            "LineString", ["LINESTRING(-47.92 -15.82,-47.92 -15.78)"], "EPSG:4674"
        )
        original = next(poligonos.getFeatures()).geometry().asWkt(17)
        projeto = QgsProject.instance()
        projeto.setEllipsoid("WGS84")
        projeto.setAreaUnits(Qgis.AreaUnit.Hectares)
        projeto.setDistanceUnits(Qgis.DistanceUnit.Feet)
        feedback = QgsProcessingFeedback()
        saida, _ = executar(
            poligonos,
            referencia,
            feedback=feedback,
            METODO_CALCULO=1,
            NUMERO_PARTES=3,
        )
        self.assertEqual(saida.featureCount(), 3)
        self.assertIn("area_elip_m2_div", saida.fields().names())
        self.assertIn("area_elip_ha_div", saida.fields().names())
        self.assertNotIn("area_utm_m2_div", saida.fields().names())
        area_original_independente = area_elipsoidal_pyproj(
            QgsGeometry.fromWkt(wkt), QgsCoordinateReferenceSystem("EPSG:4674")
        )
        areas = []
        for feicao in saida.getFeatures():
            independente = area_elipsoidal_pyproj(feicao.geometry(), saida.crs())
            self.assertAlmostEqual(feicao["area_elip_m2_div"], independente, delta=0.05)
            self.assertAlmostEqual(
                feicao["area_elip_m2_div"], area_original_independente / 3.0, delta=0.01
            )
            areas.append(feicao["area_elip_m2_div"])
        self.assertAlmostEqual(sum(areas), area_original_independente, delta=0.01)
        self.assertEqual(next(poligonos.getFeatures()).geometry().asWkt(17), original)
        log = feedback.textLog()
        self.assertIn("Método de cálculo da área: Elipsoidal", log)
        self.assertIn("Elipsoide: GRS80", log)
        self.assertIn("soma das áreas=", log)

    def test_elipsoidal_em_latitudes_distintas(self):
        crs = QgsCoordinateReferenceSystem("EPSG:4674")
        for latitude in (-4.0, -29.0):
            with self.subTest(latitude=latitude):
                sul = latitude - 0.01
                norte = latitude + 0.01
                wkt = (
                    f"POLYGON((-39 {sul},-38.98 {sul},-38.98 {norte},"
                    f"-39 {norte},-39 {sul}))"
                )
                poligonos = criar_camada("Polygon", [wkt], "EPSG:4674")
                referencia = criar_camada(
                    "LineString",
                    [f"LINESTRING(-39.01 {sul - 0.01},-39.01 {norte + 0.01})"],
                    "EPSG:4674",
                )
                saida, contexto = executar(
                    poligonos,
                    referencia,
                    METODO_CALCULO=1,
                    NUMERO_PARTES=2,
                )
                area_original = area_elipsoidal_pyproj(
                    QgsGeometry.fromWkt(wkt), crs
                )
                areas = [f["area_elip_m2_div"] for f in saida.getFeatures()]
                self.assertEqual(len(areas), 2)
                for area in areas:
                    self.assertAlmostEqual(area, area_original / 2.0, delta=0.01)
                self.assertAlmostEqual(sum(areas), area_original, delta=0.01)
                self.assertIsNotNone(contexto)

    def test_elipsoidal_area_unidades_porcentagem_inversao_e_linha_outro_src(self):
        poligonos = criar_camada(
            "Polygon",
            ["POLYGON((200000 8200000,210000 8200000,210000 8210000,200000 8210000,200000 8200000))"],
            "EPSG:31983",
        )
        crs_utm = QgsCoordinateReferenceSystem("EPSG:31983")
        crs_geo = QgsCoordinateReferenceSystem("EPSG:4674")
        transformacao = QgsCoordinateTransform(
            crs_utm, crs_geo, QgsProject.instance().transformContext()
        )
        p1 = transformacao.transform(QgsPointXY(100000, 8100000))
        p2 = transformacao.transform(QgsPointXY(100000, 8300000))
        referencia = criar_camada(
            "LineString",
            [f"LINESTRING({p1.x()} {p1.y()},{p2.x()} {p2.y()})"],
            "EPSG:4674",
        )
        resultados = []
        for valor, unidade in ((20000000.0, 0), (2000.0, 1)):
            saida, _ = executar(
                poligonos,
                referencia,
                METODO_DIVISAO=1,
                AREA_DESEJADA=valor,
                UNIDADE_AREA=unidade,
                METODO_CALCULO=1,
            )
            feicoes = sorted(saida.getFeatures(), key=lambda f: f["parcela_id"])
            self.assertAlmostEqual(feicoes[0]["area_elip_m2_div"], 20000000.0, delta=0.01)
            resultados.append([f["area_elip_m2_div"] for f in feicoes])
        for a, b in zip(*resultados):
            self.assertAlmostEqual(a, b, delta=0.01)

        normal, contexto_normal = executar(
            poligonos,
            referencia,
            METODO_DIVISAO=2,
            PORCENTAGEM=30.0,
            METODO_CALCULO=1,
        )
        invertida, contexto_invertida = executar(
            poligonos,
            referencia,
            METODO_DIVISAO=2,
            PORCENTAGEM=30.0,
            METODO_CALCULO=1,
            INVERTER_LADO=True,
        )
        normal_f = sorted(normal.getFeatures(), key=lambda f: f["parcela_id"])
        invertida_f = sorted(invertida.getFeatures(), key=lambda f: f["parcela_id"])
        self.assertAlmostEqual(normal_f[0]["percentual"], 30.0, delta=1e-6)
        self.assertAlmostEqual(invertida_f[0]["percentual"], 30.0, delta=1e-6)
        self.assertGreater(
            normal_f[0].geometry().boundingBox().center().x(),
            normal_f[1].geometry().boundingBox().center().x(),
        )
        self.assertLess(
            invertida_f[0].geometry().boundingBox().center().x(),
            invertida_f[1].geometry().boundingBox().center().x(),
        )
        self.assertIsNotNone(contexto_normal)
        self.assertIsNotNone(contexto_invertida)

    def test_elipsoidal_objetivo_altera_corte_e_conserva_com_novos_vertices(self):
        crs = QgsCoordinateReferenceSystem("EPSG:31983")
        poligono = geometria(
            "POLYGON((200000 8200000,210000 8200000,210000 8210000,"
            "200000 8210000,200000 8200000))"
        )
        referencia = (
            QgsPointXY(100000, 8100000),
            QgsPointXY(100000, 8300000),
        )
        medir = lambda geom: medir_geometria_elipsoidal(
            geom, crs, "area", QgsProject.instance().transformContext()
        )
        cartesiano = dividir_geometria_partes_iguais(
            poligono, referencia, 2
        )
        elipsoidal = dividir_geometria_partes_iguais(
            poligono, referencia, 2, medir_area=medir
        )
        diferenca_corte = abs(elipsoidal.cortes[0] - cartesiano.cortes[0])
        self.assertGreater(diferenca_corte, 0.1)
        self.assertLessEqual(
            elipsoidal.validacao.maior_erro_absoluto, ERRO_AREA_QUALIDADE_M2
        )
        self.assertLessEqual(
            elipsoidal.validacao.diferenca_area_total, ERRO_AREA_QUALIDADE_M2
        )
        self.assertGreater(
            sum(1 for _ in elipsoidal.parcelas[0].vertices()),
            4,
        )
        for parcela, area_qgis in zip(
            elipsoidal.parcelas, elipsoidal.validacao.areas
        ):
            self.assertAlmostEqual(
                area_qgis, area_elipsoidal_pyproj(parcela, crs), delta=0.05
            )

    def test_elipsoidal_irregular_com_anel_2d_3d_e_integracao_medir(self):
        poligonos = criar_camada(
            "PolygonZ",
            [
                "POLYGON Z((550000 8200000 100,550300 8200000 110,"
                "550350 8200200 90,550100 8200250 120,550000 8200000 100),"
                "(550120 8200080 100,550180 8200080 100,550180 8200140 100,"
                "550120 8200140 100,550120 8200080 100))"
            ],
            "EPSG:31983",
        )
        referencia = criar_camada(
            "LineStringZ",
            ["LINESTRING Z(549900 8199900 5,549900 8200300 50)"],
            "EPSG:31983",
        )
        original = next(poligonos.getFeatures()).geometry().asWkt(17)
        saida, _ = executar(
            poligonos,
            referencia,
            METODO_DIVISAO=2,
            PORCENTAGEM=30.0,
            METODO_CALCULO=1,
        )
        self.assertFalse(QgsWkbTypes.hasZ(saida.wkbType()))
        self.assertTrue(
            any(len(f.geometry().asPolygon()) > 1 for f in saida.getFeatures())
        )
        self.assertEqual(next(poligonos.getFeatures()).geometry().asWkt(17), original)
        planos = preparar_plano_camadas_dinamicas(
            [saida], "m", "m2", 4, False, False, "elip"
        )
        aplicar_plano_camadas_dinamicas(planos)
        self.assertTrue(
            saida.expressionField(saida.fields().indexOf("area_elip_m2"))
        )
        self.assertIn("area_elip_m2_div", saida.fields().names())

    def test_sgl_partes_iguais_polygonz_interpolacao_referencia_e_medir(self):
        poligonos = criar_camada(
            "PolygonZ",
            [
                "POLYGON Z((550000 8200000 0,550500 8200000 110,"
                "550500 8200300 220,550000 8200300 -40,550000 8200000 0))"
            ],
            "EPSG:31983",
        )
        referencia = criar_camada(
            "LineString",
            ["LINESTRING(549900 8199900,549900 8200400)"],
            "EPSG:31983",
        )
        original_wkt = next(poligonos.getFeatures()).geometry().asWkt(17)
        feedback = QgsProcessingFeedback()
        saida, contexto = executar(
            poligonos,
            referencia,
            feedback=feedback,
            METODO_CALCULO=2,
            NUMERO_PARTES=2,
        )
        feicoes = sorted(saida.getFeatures(), key=lambda f: f["parcela_id"])
        self.assertEqual(len(feicoes), 2)
        self.assertTrue(QgsWkbTypes.hasZ(saida.wkbType()))
        self.assertIn("area_sgl_m2_div", saida.fields().names())
        self.assertIn("area_sgl_ha_div", saida.fields().names())
        self.assertNotIn("area_utm_m2_div", saida.fields().names())
        self.assertNotIn("area_elip_m2_div", saida.fields().names())
        areas_antes = []
        for feicao in feicoes:
            independente = area_sgl_pyproj(feicao.geometry(), saida.crs())
            self.assertAlmostEqual(feicao["area_sgl_m2_div"], independente, delta=0.01)
            areas_antes.append(feicao["area_sgl_m2_div"])
        self.assertLessEqual(abs(areas_antes[0] - areas_antes[1]), 0.01)

        vertices = []
        for feicao in feicoes:
            vertices.append(
                {
                    (round(p.x(), 7), round(p.y(), 7)): p.z()
                    for p in feicao.geometry().vertices()
                }
            )
        compartilhados = set(vertices[0]) & set(vertices[1])
        self.assertGreaterEqual(len(compartilhados), 2)
        for chave in compartilhados:
            self.assertEqual(vertices[0][chave], vertices[1][chave])
            self.assertTrue(math.isfinite(vertices[0][chave]))
        vertices_saida = vertices[0] | vertices[1]
        vertices_originais = {
            (round(p.x(), 7), round(p.y(), 7)): p.z()
            for p in next(poligonos.getFeatures()).geometry().vertices()
        }
        for chave, altitude in vertices_originais.items():
            self.assertIn(chave, vertices_saida)
            self.assertEqual(vertices_saida[chave], altitude)

        cartesiana, contexto_cartesiano = executar(
            poligonos, referencia, METODO_CALCULO=0, NUMERO_PARTES=2
        )
        primeira_sgl = feicoes[0].geometry().boundingBox().xMinimum()
        primeira_utm = sorted(
            cartesiana.getFeatures(), key=lambda f: f["parcela_id"]
        )[0].geometry().boundingBox().xMinimum()
        self.assertGreater(abs(primeira_sgl - primeira_utm), 1e-5)

        recalculadas = sorted(
            medicao.area_m2 for medicao in medir_camada(saida, "sgl").medicoes
        )
        for anterior, recalculada in zip(sorted(areas_antes), recalculadas):
            self.assertAlmostEqual(anterior, recalculada, delta=0.01)
        self.assertEqual(next(poligonos.getFeatures()).geometry().asWkt(17), original_wkt)
        log = feedback.textLog()
        self.assertIn("SGL — Padrão INCRA", log)
        self.assertIn("SIRGAS 2000 / GRS80", log)
        self.assertIn("altitudes interpoladas=", log)
        self.assertIn("não são altitudes levantadas", log)
        self.assertIsNotNone(contexto)
        self.assertIsNotNone(contexto_cartesiano)

    def test_sgl_area_unidades_porcentagem_sucessivas_e_inversao(self):
        poligonos = criar_camada(
            "PolygonZ",
            [
                "POLYGON Z((550000 8200000 80,550600 8200000 80,"
                "550600 8200300 80,550000 8200300 80,550000 8200000 80))"
            ],
            "EPSG:31983",
        )
        referencia = criar_camada(
            "LineStringZ",
            ["LINESTRING Z(549900 8199900 999,550050 8200400 -999)"],
            "EPSG:31983",
        )
        area_original = medir_geometria_sgl(
            next(poligonos.getFeatures()).geometry(),
            poligonos.crs(),
            "area",
        ).area_m2
        resultados = []
        for valor, unidade in ((50000.0, 0), (5.0, 1)):
            saida, contexto = executar(
                poligonos,
                referencia,
                METODO_DIVISAO=1,
                AREA_DESEJADA=valor,
                UNIDADE_AREA=unidade,
                METODO_CALCULO=2,
            )
            feicoes = sorted(saida.getFeatures(), key=lambda f: f["parcela_id"])
            self.assertAlmostEqual(feicoes[0]["area_sgl_m2_div"], 50000.0, delta=0.01)
            resultados.append([f["area_sgl_m2_div"] for f in feicoes])
            self.assertIsNotNone(contexto)
        for area_m2, area_ha in zip(*resultados):
            self.assertAlmostEqual(area_m2, area_ha, delta=0.01)

        percentual, contexto_percentual = executar(
            poligonos,
            referencia,
            METODO_DIVISAO=2,
            PORCENTAGEM=30.0,
            METODO_CALCULO=2,
        )
        percentual_f = sorted(
            percentual.getFeatures(), key=lambda f: f["parcela_id"]
        )
        self.assertAlmostEqual(percentual_f[0]["percentual"], 30.0, delta=1e-6)

        desejada = area_original / 4.5
        normal, contexto_normal = executar(
            poligonos,
            referencia,
            METODO_DIVISAO=1,
            AREA_DESEJADA=desejada,
            PARCELAS_SUCESSIVAS=True,
            METODO_CALCULO=2,
        )
        invertida, contexto_invertida = executar(
            poligonos,
            referencia,
            METODO_DIVISAO=1,
            AREA_DESEJADA=desejada,
            PARCELAS_SUCESSIVAS=True,
            METODO_CALCULO=2,
            INVERTER_LADO=True,
        )
        normal_f = sorted(normal.getFeatures(), key=lambda f: f["parcela_id"])
        invertida_f = sorted(
            invertida.getFeatures(), key=lambda f: f["parcela_id"]
        )
        self.assertEqual(len(normal_f), 5)
        self.assertEqual(
            [bool(f["remanescente"]) for f in normal_f],
            [False, False, False, False, True],
        )
        for feicao in normal_f[:4]:
            self.assertAlmostEqual(feicao["area_sgl_m2_div"], desejada, delta=0.01)
        self.assertAlmostEqual(normal_f[-1]["area_sgl_m2_div"], desejada / 2, delta=0.01)
        self.assertGreater(
            normal_f[0].geometry().boundingBox().center().x(),
            normal_f[-1].geometry().boundingBox().center().x(),
        )
        self.assertLess(
            invertida_f[0].geometry().boundingBox().center().x(),
            invertida_f[-1].geometry().boundingBox().center().x(),
        )
        self.assertTrue(bool(invertida_f[-1]["remanescente"]))
        self.assertIsNotNone(contexto_percentual)
        self.assertIsNotNone(contexto_normal)
        self.assertIsNotNone(contexto_invertida)

    def test_sgl_geografico_latitudes_anel_interno_e_linha_2d(self):
        for latitude in (-4.0, -29.0):
            with self.subTest(latitude=latitude):
                sul, norte = latitude - 0.001, latitude + 0.001
                poligonos = criar_camada(
                    "PolygonZ",
                    [
                        f"POLYGON Z((-39 {sul} 100,-38.998 {sul} 100,"
                        f"-38.998 {norte} 100,-39 {norte} 100,-39 {sul} 100))"
                    ],
                    "EPSG:4674",
                )
                referencia = criar_camada(
                    "LineString",
                    [f"LINESTRING(-39.01 {sul - 0.01},-39.01 {norte + 0.01})"],
                    "EPSG:4674",
                )
                saida, contexto = executar(
                    poligonos,
                    referencia,
                    METODO_CALCULO=2,
                    NUMERO_PARTES=2,
                )
                self.assertEqual(saida.crs().authid(), "EPSG:4674")
                self.assertTrue(QgsWkbTypes.hasZ(saida.wkbType()))
                for feicao in saida.getFeatures():
                    self.assertAlmostEqual(
                        feicao["area_sgl_m2_div"],
                        area_sgl_pyproj(feicao.geometry(), saida.crs()),
                        delta=0.01,
                    )
                self.assertIsNotNone(contexto)

        poligonos_anel = criar_camada(
            "PolygonZ",
            [
                "POLYGON Z((550000 8200000 10,550060 8200000 80,"
                "550060 8200040 160,550000 8200040 30,550000 8200000 10),"
                "(550008 8200010 40,550018 8200010 50,550018 8200020 70,"
                "550008 8200020 60,550008 8200010 40))"
            ],
            "EPSG:31983",
        )
        referencia_anel = criar_camada(
            "LineString", ["LINESTRING(549990 8199990,549990 8200050)"], "EPSG:31983"
        )
        original = next(poligonos_anel.getFeatures()).geometry()
        area_original = medir_geometria_sgl(
            original, poligonos_anel.crs(), "area"
        ).area_m2
        saida_anel, contexto_anel = executar(
            poligonos_anel,
            referencia_anel,
            METODO_DIVISAO=1,
            AREA_DESEJADA=area_original * 0.2,
            METODO_CALCULO=2,
        )
        self.assertTrue(
            any(
                f.geometry().constGet().numInteriorRings() == 1
                for f in saida_anel.getFeatures()
            )
        )
        self.assertIsNotNone(contexto_anel)

    def test_sgl_rejeita_poligono_2d_com_mensagem_objetiva(self):
        poligonos = criar_camada(
            "Polygon", ["POLYGON((0 0,100 0,100 100,0 100,0 0))"]
        )
        referencia = criar_camada("LineString", ["LINESTRING(0 -10,0 110)"])
        with self.assertRaisesRegex(
            Exception, "O método SGL requer altitudes elipsoidais"
        ):
            executar(poligonos, referencia, METODO_CALCULO=2)

    def test_parametros_nativos_padrao_e_avancados(self):
        algoritmo = DividirPoligonosAlgorithm()
        algoritmo.initAlgorithm()
        nomes_parametros = [
            parametro.name() for parametro in algoritmo.parameterDefinitions()
        ]
        self.assertEqual(
            set(nomes_parametros),
            {
                "POLIGONOS",
                "LINHA_REFERENCIA",
                "METODO_DIVISAO",
                "NUMERO_PARTES",
                "AREA_DESEJADA",
                "UNIDADE_AREA",
                "PARCELAS_SUCESSIVAS",
                "PORCENTAGEM",
                "METODO_CALCULO",
                "INVERTER_LADO",
                "OUTPUT",
            },
        )
        self.assertEqual(
            algoritmo.parameterDefinition("NUMERO_PARTES").defaultValue(), 2
        )
        self.assertEqual(
            algoritmo.parameterDefinition("METODO_DIVISAO").defaultValue(), 0
        )
        self.assertEqual(
            algoritmo.parameterDefinition("METODO_CALCULO").defaultValue(), 0
        )
        self.assertEqual(
            algoritmo.parameterDefinition("METODO_CALCULO").options(),
            ["Cartesiano / UTM", "Elipsoidal", "SGL — Padrão INCRA"],
        )
        self.assertEqual(
            algoritmo.CAMPOS_AREA,
            {
                "utm": ("area_utm_m2_div", "area_utm_ha_div"),
                "elip": ("area_elip_m2_div", "area_elip_ha_div"),
                "sgl": ("area_sgl_m2_div", "area_sgl_ha_div"),
            },
        )
        self.assertIn("campos de área terminados em _div", algoritmo.shortHelpString())
        self.assertFalse(
            algoritmo.parameterDefinition("PARCELAS_SUCESSIVAS").defaultValue()
        )
        self.assertLess(
            nomes_parametros.index("UNIDADE_AREA"),
            nomes_parametros.index("PARCELAS_SUCESSIVAS"),
        )
        self.assertLess(
            nomes_parametros.index("PARCELAS_SUCESSIVAS"),
            nomes_parametros.index("PORCENTAGEM"),
        )
        self.assertLess(
            nomes_parametros.index("PORCENTAGEM"),
            nomes_parametros.index("METODO_CALCULO"),
        )
        self.assertLess(
            nomes_parametros.index("METODO_CALCULO"),
            nomes_parametros.index("INVERTER_LADO"),
        )
        self.assertIsNone(algoritmo.parameterDefinition("TOLERANCIA_AREA"))
        self.assertIsNone(algoritmo.parameterDefinition("AUTORIZAR_SAIDA_2D"))

    def test_interface_dinamica_visibilidade_rotulos_valores_e_lote(self):
        import sys

        caminho_plugins = str(
            Path(QgsApplication.pkgDataPath()) / "python" / "plugins"
        )
        inserido = caminho_plugins not in sys.path
        if inserido:
            sys.path.insert(0, caminho_plugins)
        algoritmo = DividirPoligonosAlgorithm()
        algoritmo.initAlgorithm()
        dialogo = None
        try:
            dialogo = algoritmo.createCustomParametersWidget()
            painel = dialogo.mainWidget()
            self.assertEqual(
                painel.parametros_condicionais_visiveis(), {"NUMERO_PARTES"}
            )
            self.assertIsNotNone(dialogo.runAsBatchButton)

            wrapper_metodo = painel.wrappers["METODO_DIVISAO"]
            wrapper_area = painel.wrappers["AREA_DESEJADA"]
            wrapper_partes = painel.wrappers["NUMERO_PARTES"]
            wrapper_porcentagem = painel.wrappers["PORCENTAGEM"]
            wrapper_sucessivas = painel.wrappers["PARCELAS_SUCESSIVAS"]
            wrapper_calculo = painel.wrappers["METODO_CALCULO"]
            wrapper_calculo.setParameterValue(1, painel.processing_context)
            wrapper_partes.setParameterValue(7, painel.processing_context)
            wrapper_metodo.setParameterValue(1, painel.processing_context)
            APP.processEvents()
            self.assertEqual(
                painel.parametros_condicionais_visiveis(),
                {"AREA_DESEJADA", "UNIDADE_AREA", "PARCELAS_SUCESSIVAS"},
            )
            wrapper_area.setParameterValue(2.5, painel.processing_context)
            wrapper_sucessivas.setParameterValue(True, painel.processing_context)
            wrapper_metodo.setParameterValue(2, painel.processing_context)
            APP.processEvents()
            self.assertEqual(
                painel.parametros_condicionais_visiveis(), {"PORCENTAGEM"}
            )
            wrapper_porcentagem.setParameterValue(37.5, painel.processing_context)

            for nome in (
                "NUMERO_PARTES",
                "AREA_DESEJADA",
                "UNIDADE_AREA",
                "PARCELAS_SUCESSIVAS",
            ):
                widget, rotulo = painel._widget_e_rotulo(painel.wrappers[nome])
                self.assertTrue(widget.isHidden())
                if rotulo is not None:
                    self.assertTrue(rotulo.isHidden())

            wrapper_metodo.setParameterValue(0, painel.processing_context)
            APP.processEvents()
            self.assertEqual(
                painel.parametros_condicionais_visiveis(), {"NUMERO_PARTES"}
            )
            self.assertEqual(wrapper_partes.parameterValue(), 7)
            wrapper_metodo.setParameterValue(1, painel.processing_context)
            APP.processEvents()
            self.assertEqual(wrapper_area.parameterValue(), 2.5)
            wrapper_metodo.setParameterValue(2, painel.processing_context)
            APP.processEvents()
            self.assertEqual(wrapper_porcentagem.parameterValue(), 37.5)
            self.assertEqual(wrapper_calculo.parameterValue(), 1)
            wrapper_metodo.setParameterValue(1, painel.processing_context)
            APP.processEvents()
            self.assertTrue(wrapper_sucessivas.parameterValue())
        finally:
            if dialogo is not None:
                dialogo.close()
                dialogo.deleteLater()
                APP.processEvents()
            if inserido:
                sys.path.remove(caminho_plugins)

    def test_parametros_ocultos_invalidos_nao_interferem_no_metodo_ativo(self):
        poligonos = criar_camada(
            "Polygon", ["POLYGON((0 0,100 0,100 100,0 100,0 0))"]
        )
        referencia = criar_camada("LineString", ["LINESTRING(0 -10,0 110)"])
        saida_iguais, _ = executar(
            poligonos,
            referencia,
            METODO_DIVISAO=0,
            NUMERO_PARTES=2,
            AREA_DESEJADA=math.nan,
            PORCENTAGEM=math.nan,
            PARCELAS_SUCESSIVAS=True,
        )
        self.assertEqual(saida_iguais.featureCount(), 2)
        self.assertNotIn("remanescente", saida_iguais.fields().names())
        saida_area, _ = executar(
            poligonos,
            referencia,
            METODO_DIVISAO=1,
            NUMERO_PARTES=1,
            AREA_DESEJADA=2500.0,
            PORCENTAGEM=math.nan,
        )
        self.assertEqual(saida_area.featureCount(), 2)
        saida_percentual, _ = executar(
            poligonos,
            referencia,
            METODO_DIVISAO=2,
            NUMERO_PARTES=1,
            AREA_DESEJADA=math.nan,
            PORCENTAGEM=25.0,
            PARCELAS_SUCESSIVAS=True,
        )
        self.assertEqual(saida_percentual.featureCount(), 2)
        self.assertNotIn("remanescente", saida_percentual.fields().names())

    def test_registro_processing(self):
        plugin = GeoAgrimensorPlugin(None)
        plugin.initGui()
        try:
            algoritmo = APP.processingRegistry().algorithmById(
                "geo_agrimensor:dividir_poligonos"
            )
            self.assertIsNotNone(algoritmo)
            self.assertEqual(algoritmo.group(), "GeoTools")
        finally:
            plugin.unload()

    def test_execucao_pela_api_processing_recupera_saida_temporaria(self):
        import sys

        caminho_plugins = str(
            Path(QgsApplication.pkgDataPath()) / "python" / "plugins"
        )
        inserido = caminho_plugins not in sys.path
        if inserido:
            sys.path.insert(0, caminho_plugins)
        import processing

        plugin = GeoAgrimensorPlugin(None)
        plugin.initGui()
        try:
            poligonos = criar_camada(
                "Polygon",
                ["POLYGON((0 0,100 0,100 100,0 100,0 0))"],
            )
            referencia = criar_camada(
                "LineString", ["LINESTRING(0 -10,0 110)"]
            )
            contexto = QgsProcessingContext()
            contexto.setProject(QgsProject.instance())
            resultado = processing.run(
                "geo_agrimensor:dividir_poligonos",
                {
                    "POLIGONOS": poligonos,
                    "LINHA_REFERENCIA": referencia,
                    "METODO_DIVISAO": 0,
                    "NUMERO_PARTES": 2,
                    "AREA_DESEJADA": 1.0,
                    "UNIDADE_AREA": 0,
                    "PARCELAS_SUCESSIVAS": False,
                    "PORCENTAGEM": 50.0,
                    "METODO_CALCULO": 0,
                    "INVERTER_LADO": False,
                    "OUTPUT": QgsProcessingOutputLayerDefinition(
                        QgsProcessing.TEMPORARY_OUTPUT, QgsProject.instance()
                    ),
                },
                context=contexto,
            )
            identificador = resultado["OUTPUT"]
            camada = (
                identificador
                if isinstance(identificador, QgsVectorLayer)
                else contexto.getMapLayer(str(identificador))
            )
            self.assertIsNotNone(camada)
            self.assertTrue(camada.isValid())
            self.assertEqual(camada.featureCount(), 2)
            self.assertIn(camada.id(), contexto.layersToLoadOnCompletion())
        finally:
            plugin.unload()
            if inserido:
                sys.path.remove(caminho_plugins)


if __name__ == "__main__":
    unittest.main(verbosity=2)
