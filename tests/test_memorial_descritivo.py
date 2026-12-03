"""Testes focados da etapa inicial do Memorial Descritivo."""

from dataclasses import replace
from io import BytesIO
from pathlib import Path
import gc
import math
import unittest
from unittest.mock import patch
from xml.etree import ElementTree as ET
from zipfile import ZIP_STORED, ZipFile

from qgis.PyQt.QtCore import QDate, QEvent, QItemSelectionModel, Qt
from qgis.PyQt.QtGui import QImage, QKeyEvent
from qgis.PyQt.QtTest import QTest
from qgis.PyQt.QtWidgets import QLineEdit, QMainWindow, QMessageBox
from qgis.core import (
    QgsApplication,
    QgsCoordinateReferenceSystem,
    QgsCoordinateTransform,
    QgsFeature,
    QgsGeometry,
    QgsLineString,
    QgsPoint,
    QgsPointXY,
    QgsProject,
    QgsVectorLayer,
    QgsWkbTypes,
)
from qgis.gui import QgsMapCanvas, QgsMapMouseEvent, QgsMapTool, QgsMessageBar

from geo_agrimensor.algorithms.memorial_descritivo import (
    MemorialDescritivoAlgorithm,
)
from geo_agrimensor.memorial_descritivo import (
    ErroMemorialDescritivo,
    VerticeMemorial,
    agrupar_confrontantes,
    calcular_convergencia_meridiana,
    calcular_medicao_cartesiana,
    calcular_medicao_elipsoidal,
    calcular_medicao_sgl,
    extrair_vertices,
    formatar_azimute_gms,
    formatar_convergencia_gms,
    formatar_gms,
    formatar_numero_brasileiro,
    formatar_numero_brasileiro,
    identificadores,
    ordenar_vertices,
    selecionar_feicao,
    transformar_para_sirgas,
)
from geo_agrimensor.medir_camadas import medir_camada
from geo_agrimensor.medir_camadas_sgl import medir_geometria_sgl
from geo_agrimensor.memorial_descritivo_dialog import MemorialDescritivoDialog
from geo_agrimensor.memorial_html import renderizar_html
from geo_agrimensor.memorial_analitico_html import renderizar_analitico_html
from geo_agrimensor.memorial_odt import renderizar_odt, _NS
from geo_agrimensor.memorial_ods import Numero, renderizar_ods
from geo_agrimensor.memorial_xlsx import renderizar_xlsx
from geo_agrimensor.plugin import GeoAgrimensorPlugin

from tests.qgis_test_app import APP, diretorio_temporario_qgis


class IfaceFalsa:
    def __init__(self):
        self._janela = QMainWindow()
        self._canvas = QgsMapCanvas(self._janela)
        self._mensagens = QgsMessageBar(self._janela)
        self._ativa = None

    def mainWindow(self):
        return self._janela

    def mapCanvas(self):
        return self._canvas

    def messageBar(self):
        return self._mensagens

    def activeLayer(self):
        return self._ativa


def geometria_2d(pontos, aneis_internos=None):
    externo = [QgsPointXY(x, y) for x, y in pontos]
    if externo[0] != externo[-1]:
        externo.append(externo[0])
    aneis = [externo]
    for anel in aneis_internos or []:
        interno = [QgsPointXY(x, y) for x, y in anel]
        if interno[0] != interno[-1]:
            interno.append(interno[0])
        aneis.append(interno)
    return QgsGeometry.fromPolygonXY(aneis)


def geometria_z(pontos):
    anel = [QgsPoint(x, y, z) for x, y, z in pontos]
    if (anel[0].x(), anel[0].y(), anel[0].z()) != (
        anel[-1].x(), anel[-1].y(), anel[-1].z()
    ):
        anel.append(QgsPoint(anel[0].x(), anel[0].y(), anel[0].z()))
    return QgsGeometry.fromWkt(
        "POLYGON Z ((" + ", ".join(f"{p.x()} {p.y()} {p.z()}" for p in anel) + "))"
    )


def criar_camada(geometrias, crs="EPSG:4674", nome="Imóvel"):
    possui_z = any(QgsWkbTypes.hasZ(g.wkbType()) for g in geometrias)
    camada = QgsVectorLayer(
        f"{'PolygonZ' if possui_z else 'Polygon'}?crs={crs}&field=nome:string",
        nome,
        "memory",
    )
    feicoes = []
    for indice, geometria in enumerate(geometrias, start=1):
        feicao = QgsFeature(camada.fields())
        feicao.setGeometry(geometria)
        feicao.setAttributes([f"Imóvel {indice}"])
        feicoes.append(feicao)
    camada.dataProvider().addFeatures(feicoes)
    return camada


class NucleoMemorialTest(unittest.TestCase):
    def test_agrupamento_linear_preserva_grafia_e_brancos_separam_grupos(self):
        nomes = ["João da Silva", " JOÃO  DA SILVA ", "joão da silva",
                 "Estrada Municipal", "Maria da Silva", "João da Silva"]
        self.assertEqual(agrupar_confrontantes(enumerate(nomes)), (
            ("João da Silva", (0, 1, 2)), ("Estrada Municipal", (3,)),
            ("Maria da Silva", (4,)), ("João da Silva", (5,)),
        ))
        self.assertEqual(agrupar_confrontantes(enumerate(["Maria", "   ", "Maria"])),
                         (("Maria", (0,)), ("Maria", (2,))))
        self.assertEqual(agrupar_confrontantes(enumerate(["", "   "])), ())

    def _convergencia_em_utm(self, este, norte, epsg):
        geometria = geometria_2d([
            (este - 100, norte - 40), (este + 200, norte - 40),
            (este - 100, norte + 80),
        ])
        vertices, referencias = transformar_para_sirgas(
            extrair_vertices(geometria), QgsCoordinateReferenceSystem(epsg)
        )
        return referencias, calcular_convergencia_meridiana(vertices, referencias)

    def test_convergencia_meridiano_central_e_sinal_nos_dois_hemisferios(self):
        for epsg, norte, fuso, hemisferio, sinal_leste in (
            ("EPSG:31984", 9500000, 24, "S", -1),
            ("EPSG:31976", 500000, 22, "N", 1),
        ):
            with self.subTest(epsg=epsg):
                referencias, central = self._convergencia_em_utm(500000, norte, epsg)
                meridiano = -39 if fuso == 24 else -51
                self.assertEqual((referencias.fuso, referencias.hemisferio), (fuso, hemisferio))
                self.assertEqual(referencias.meridiano_central_graus, meridiano)
                self.assertEqual(referencias.fator_escala_meridiano_central, 0.9996)
                self.assertAlmostEqual(central.longitude_centroide, meridiano)
                self.assertAlmostEqual(central.graus, 0, delta=1e-8)
                _, leste = self._convergencia_em_utm(600000, norte, epsg)
                _, oeste = self._convergencia_em_utm(400000, norte, epsg)
                self.assertGreater(sinal_leste * leste.graus, 0)
                self.assertLess(sinal_leste * oeste.graus, 0)

    def test_convergencia_confere_com_pyproj_no_centroide_utm(self):
        try:
            from pyproj import Proj, Transformer
        except ImportError:
            self.skipTest("PyProj indisponível")
        epsg = "EPSG:31984"
        proj = Proj(epsg)
        inversa = Transformer.from_crs(epsg, "EPSG:4674", always_xy=True)
        for este in (400000, 500000, 600000):
            with self.subTest(este=este):
                _, resultado = self._convergencia_em_utm(este, 9500000, epsg)
                lon, lat = inversa.transform(este, 9500000)
                self.assertAlmostEqual(resultado.longitude_centroide, lon, delta=1e-10)
                self.assertAlmostEqual(resultado.latitude_centroide, lat, delta=1e-10)
                esperado = proj.get_factors(lon, lat).meridian_convergence
                self.assertAlmostEqual(resultado.graus, esperado, delta=1e-8)

    def test_formatacao_assinada_da_convergencia(self):
        self.assertEqual(formatar_convergencia_gms(1.5), '+01°30\'00,00"')
        self.assertEqual(formatar_convergencia_gms(-1.5), '−01°30\'00,00"')
        self.assertEqual(formatar_convergencia_gms(0), '+00°00\'00,00"')
        self.assertEqual(formatar_convergencia_gms(59.6 / 3600, 0), '+00°01\'00"')

    def test_sgl_concorda_com_medir_camadas_e_fecha_nos_dois_sentidos(self):
        pontos = [(-38.60, -4.35, 0), (-38.55, -4.35, -2),
                  (-38.55, -4.30, 5), (-38.60, -4.30, 8)]
        geometria = geometria_z(pontos)
        camada = criar_camada([geometria])
        vertices, _ = transformar_para_sirgas(extrair_vertices(geometria), camada.crs())
        direto = calcular_medicao_sgl(vertices)
        inverso = calcular_medicao_sgl(vertices[:1] + vertices[:0:-1])
        referencia = medir_camada(camada, "sgl").medicoes[0]
        self.assertAlmostEqual(direto.area_m2, referencia.area_m2, delta=1e-6)
        self.assertAlmostEqual(direto.area_ha, referencia.area_m2 / 10000)
        self.assertAlmostEqual(direto.perimetro_m, referencia.perimetro_m, delta=1e-8)
        self.assertEqual(direto.perimetro_m, sum(direto.distancias_m))
        self.assertEqual(len(direto.distancias_m), 4)
        linha = QgsGeometry(QgsLineString([QgsPoint(*pontos[-1]), QgsPoint(*pontos[0])]))
        fechamento = medir_geometria_sgl(linha, camada.crs(), "comp").distancia_m
        self.assertAlmostEqual(direto.distancias_m[-1], fechamento, delta=1e-8)
        self.assertEqual(inverso.distancias_m, direto.distancias_m[::-1])
        self.assertAlmostEqual(inverso.area_m2, direto.area_m2, delta=1e-6)
        self.assertAlmostEqual(inverso.perimetro_m, direto.perimetro_m, delta=1e-8)
        for invalido in (None, math.nan, math.inf):
            with self.subTest(z=invalido), self.assertRaisesRegex(
                ErroMemorialDescritivo, "altitudes elipsoidais finitas"
            ):
                calcular_medicao_sgl((replace(vertices[0], z=invalido), *vertices[1:]))

    def test_elipsoidal_2d_e_3d_conferem_com_medir_camadas(self):
        pontos = [(-39, -5), (-38, -5), (-38, -4), (-39, -4)]
        medicao_2d = None
        for geometria in (
            geometria_2d(pontos),
            geometria_z([(x, y, z) for (x, y), z in zip(pontos, (0, -2, 75, 120))]),
        ):
            camada = criar_camada([geometria])
            vertices, _ = transformar_para_sirgas(extrair_vertices(geometria), camada.crs())
            resultado = calcular_medicao_elipsoidal(vertices)
            referencia = medir_camada(camada, "elip").medicoes[0]
            self.assertAlmostEqual(resultado.area_m2, referencia.area_m2)
            self.assertAlmostEqual(resultado.area_ha, referencia.area_m2 / 10000)
            self.assertAlmostEqual(resultado.perimetro_m, referencia.perimetro_m)
            self.assertAlmostEqual(resultado.perimetro_m, sum(d for _, d in resultado.segmentos))
            if medicao_2d is None:
                medicao_2d = resultado
            else:
                self.assertEqual(resultado, medicao_2d)

    def test_elipsoidal_grs80_com_referencia_pyproj_nos_dois_sentidos(self):
        try:
            from pyproj import Geod
        except ImportError:
            self.skipTest("PyProj indisponível")
        geod = Geod(ellps="GRS80")
        camada = criar_camada([geometria_2d([(-39, -5), (-38, -5), (-38, -4), (-39, -4)])])
        vertices, _ = transformar_para_sirgas(
            extrair_vertices(next(camada.getFeatures()).geometry()), camada.crs()
        )
        for sequencia in (vertices, vertices[:1] + vertices[:0:-1]):
            resultado = calcular_medicao_elipsoidal(sequencia)
            area, perimetro = geod.polygon_area_perimeter(
                [v.longitude for v in sequencia], [v.latitude for v in sequencia]
            )
            self.assertAlmostEqual(resultado.area_m2, abs(area), delta=0.05)
            self.assertAlmostEqual(resultado.perimetro_m, perimetro, delta=0.001)
            self.assertEqual(len(resultado.segmentos), len(sequencia))
            for i, (azimute, distancia) in enumerate(resultado.segmentos):
                inicio, fim = sequencia[i], sequencia[(i + 1) % len(sequencia)]
                esperado, _, metros = geod.inv(
                    inicio.longitude, inicio.latitude, fim.longitude, fim.latitude
                )
                self.assertAlmostEqual(azimute, esperado % 360, delta=1e-8)
                self.assertAlmostEqual(distancia, metros, delta=0.001)

    def test_azimutes_cardeais_e_quadrantes_com_fechamento(self):
        pontos = [(0, 0), (0, 4), (1, 5), (5, 5), (6, 4), (6, 0), (5, -1), (1, -1)]
        vertices = tuple(
            VerticeMemorial(i, x, y, None, este=x, norte=y)
            for i, (x, y) in enumerate(pontos)
        )
        medicao = calcular_medicao_cartesiana(vertices)
        self.assertEqual(
            tuple(az for az, _ in medicao.segmentos),
            (0, 45, 90, 135, 180, 225, 270, 315),
        )
        self.assertEqual(medicao.segmentos[-1][1], math.sqrt(2))
        self.assertAlmostEqual(
            medicao.perimetro_m, sum(d for _, d in medicao.segmentos)
        )
        inversa = calcular_medicao_cartesiana(vertices[:1] + vertices[:0:-1])
        self.assertEqual(
            inversa.segmentos,
            tuple(((az + 180) % 360, d) for az, d in reversed(medicao.segmentos)),
        )
        self.assertEqual(inversa.area_m2, medicao.area_m2)
        self.assertAlmostEqual(inversa.perimetro_m, medicao.perimetro_m)

    def test_retangulo_2d_e_3d_conferem_com_medir_camadas(self):
        pontos = [(500000, 9524000), (500040, 9524000),
                  (500040, 9524030), (500000, 9524030)]
        for geometria in (
            geometria_2d(pontos),
            geometria_z([(x, y, z) for (x, y), z in zip(pontos, (0, -5, 90, 200))]),
        ):
            with self.subTest(tipo=geometria.wkbType()):
                camada = criar_camada([geometria], "EPSG:31984")
                vertices, _ = transformar_para_sirgas(
                    extrair_vertices(geometria), camada.crs()
                )
                medicao = calcular_medicao_cartesiana(vertices)
                referencia = medir_camada(camada).medicoes[0]
                self.assertEqual(medicao.area_m2, 1200)
                self.assertAlmostEqual(medicao.area_ha, 0.12)
                self.assertEqual(medicao.perimetro_m, 140)
                self.assertEqual(medicao.area_m2, referencia.area_m2)
                self.assertEqual(medicao.perimetro_m, referencia.perimetro_m)

    def test_azimute_gms_com_arredondamento_circular(self):
        self.assertEqual(formatar_azimute_gms(45.5), '045°30\'00,00"')
        self.assertEqual(formatar_azimute_gms(360 - 0.004 / 3600), '000°00\'00,00"')
        self.assertEqual(formatar_azimute_gms(10 + 59.6 / 3600, 0), '010°01\'00"')

    def test_extrai_retangulo_sem_duplicar_fecho_e_preserva_original(self):
        geometria = geometria_2d([(0, 0), (10, 0), (10, 5), (0, 5)])
        wkt = geometria.asWkt(17)
        vertices = extrair_vertices(geometria)
        self.assertEqual(len(vertices), 4)
        self.assertEqual(
            [(v.x, v.y) for v in vertices],
            [(0, 0), (10, 0), (10, 5), (0, 5)],
        )
        self.assertEqual(geometria.asWkt(17), wkt)

    def test_irregular_concavo_e_colinear_sao_preservados(self):
        pontos = [(0, 0), (2, 0), (4, 0), (4, 4), (2, 2), (0, 4)]
        vertices = extrair_vertices(geometria_2d(pontos))
        self.assertEqual([(v.x, v.y) for v in vertices], pontos)
        self.assertEqual(len(vertices), 6)

    def test_polygonz_preserva_zero_negativo_e_alturas_distintas(self):
        geometria = geometria_z(
            [(0, 0, 0), (10, 0, -2.5), (10, 10, 50.125), (0, 10, 8)]
        )
        vertices = extrair_vertices(geometria)
        self.assertEqual([v.z for v in vertices], [0, -2.5, 50.125, 8])
        self.assertTrue(all(v.z is not None for v in vertices))

    def test_poligono_2d_nao_cria_altitudes(self):
        vertices = extrair_vertices(
            geometria_2d([(0, 0), (1, 0), (1, 1), (0, 1)])
        )
        self.assertEqual([v.z for v in vertices], [None] * 4)

    def test_rejeita_vazia_invalida_anel_interno_e_segmento_degenerado(self):
        casos = [
            QgsGeometry(),
            QgsGeometry.fromWkt("POLYGON ((0 0, 2 2, 0 2, 2 0, 0 0))"),
            geometria_2d(
                [(0, 0), (10, 0), (10, 10), (0, 10)],
                [[(2, 2), (3, 2), (3, 3), (2, 3)]],
            ),
            QgsGeometry.fromWkt(
                "POLYGON ((0 0, 2 0, 2 0, 2 2, 0 2, 0 0))"
            ),
        ]
        for geometria in casos:
            with self.subTest(wkt=geometria.asWkt()), self.assertRaises(
                ErroMemorialDescritivo
            ):
                extrair_vertices(geometria)

    def test_rejeita_multipoligono_curva_e_tipo_nao_poligonal(self):
        casos = [
            QgsGeometry.fromWkt(
                "MULTIPOLYGON (((0 0, 1 0, 1 1, 0 0)), ((3 3, 4 3, 4 4, 3 3)))"
            ),
            QgsGeometry.fromWkt(
                "CURVEPOLYGON (CIRCULARSTRING (0 0, 1 1, 2 0, 1 -1, 0 0))"
            ),
            QgsGeometry.fromWkt("LINESTRING (0 0, 1 1)"),
        ]
        for geometria in casos:
            with self.subTest(tipo=geometria.wkbType()), self.assertRaises(
                ErroMemorialDescritivo
            ):
                extrair_vertices(geometria)

    def test_identificadores_personalizados_e_unicos(self):
        self.assertEqual(
            identificadores(4), ("P-001", "P-002", "P-003", "P-004")
        )
        self.assertEqual(identificadores(3, "V", 1, 2), ("V01", "V02", "V03"))
        self.assertEqual(identificadores(2, "M-", 100, 1), ("M-100", "M-101"))
        self.assertEqual(identificadores(2, "Pt", 0, 1), ("Pt0", "Pt1"))

    def test_ordena_norte_com_desempate_oeste_e_preserva_inicio_ao_inverter(self):
        vertices = (
            VerticeMemorial(0, 0, 0, None, -38.0, -5.0, 500000, 9447000),
            VerticeMemorial(1, 0, 0, None, -37.9, -4.0, 510000, 9558000),
            VerticeMemorial(2, 0, 0, None, -38.1, -4.0, 490000, 9558000),
            VerticeMemorial(3, 0, 0, None, -38.2, -5.0, 480000, 9447000),
        )
        horario = ordenar_vertices(vertices, "norte", "horario")
        anti = ordenar_vertices(vertices, "norte", "anti_horario")
        self.assertEqual(horario[0].indice_original, 2)
        self.assertEqual(anti[0].indice_original, 2)
        self.assertEqual(
            [v.indice_original for v in horario[1:]],
            list(reversed([v.indice_original for v in anti[1:]])),
        )

    def test_ordem_original_e_escolha_rotacionam_sem_mudar_segmentos(self):
        vertices = tuple(
            VerticeMemorial(i, 0, 0, None, -40 + i, -5, i, i % 2)
            for i in range(4)
        )
        original = ordenar_vertices(vertices, "original", "anti_horario")
        escolhido = ordenar_vertices(vertices, "escolher", "anti_horario", 2)
        self.assertEqual(original[0].indice_original, 0)
        self.assertEqual(escolhido[0].indice_original, 2)
        self.assertEqual(
            {v.indice_original for v in escolhido},
            {0, 1, 2, 3},
        )

    def test_transforma_src_geografico_e_projetado_para_sirgas_utm(self):
        geo = extrair_vertices(
            geometria_2d(
                [(-38.60, -4.35), (-38.55, -4.35), (-38.55, -4.30), (-38.60, -4.30)]
            )
        )
        completos, referencias = transformar_para_sirgas(
            geo, QgsCoordinateReferenceSystem("EPSG:4674")
        )
        self.assertEqual(referencias.utm.authid(), "EPSG:31984")
        self.assertAlmostEqual(completos[0].longitude, -38.60, places=9)
        self.assertTrue(math.isfinite(completos[0].este))

        utm = tuple(
            VerticeMemorial(i, p.este, p.norte, None)
            for i, p in enumerate(completos)
        )
        reconvertidos, referencias_utm = transformar_para_sirgas(
            utm, referencias.utm
        )
        self.assertEqual(referencias_utm.utm.authid(), "EPSG:31984")
        self.assertAlmostEqual(reconvertidos[0].longitude, -38.60, places=6)

    def test_rejeita_perimetro_em_fusos_diferentes(self):
        vertices = extrair_vertices(
            geometria_2d([(-42.1, -5), (-41.9, -5), (-41.9, -4.9), (-42.1, -4.9)])
        )
        with self.assertRaisesRegex(ErroMemorialDescritivo, "fusos"):
            transformar_para_sirgas(
                vertices, QgsCoordinateReferenceSystem("EPSG:4674")
            )

    def test_formatacao_brasileira_gms_e_arredondamento(self):
        self.assertEqual(formatar_numero_brasileiro(549020.72, 2), "549.020,72")
        self.assertEqual(formatar_numero_brasileiro(-12.5, 3), "-12,500")
        self.assertEqual(formatar_gms(-38.5, "longitude", 4), '038°30\'00,0000" W')
        valor = 10 + 59 / 60 + 59.99996 / 3600
        self.assertEqual(formatar_gms(valor, "latitude", 4), '11°00\'00,0000" N')

    def test_selecao_uma_feicao_e_preservacao_da_camada(self):
        geometrias = [
            geometria_2d([(-38.6, -4.3), (-38.5, -4.3), (-38.5, -4.2), (-38.6, -4.2)]),
            geometria_2d([(-38.4, -4.3), (-38.3, -4.3), (-38.3, -4.2), (-38.4, -4.2)]),
        ]
        camada = criar_camada(geometrias)
        antes = [(f.geometry().asWkt(17), f.attributes()) for f in camada.getFeatures()]
        ids = [f.id() for f in camada.getFeatures()]
        with self.assertRaisesRegex(ErroMemorialDescritivo, "Selecione um único"):
            selecionar_feicao(camada)
        camada.selectByIds([ids[1]])
        self.assertEqual(selecionar_feicao(camada).id(), ids[1])
        camada.selectByIds(ids)
        with self.assertRaisesRegex(ErroMemorialDescritivo, "um imóvel por vez"):
            selecionar_feicao(camada)
        depois = [(f.geometry().asWkt(17), f.attributes()) for f in camada.getFeatures()]
        self.assertEqual(depois, antes)


class InterfaceMemorialTest(unittest.TestCase):
    def test_exportacao_integrada_dos_onze_formatos(self):
        _, dialogo = self._dialogo_com_camada(z=True)
        self.addCleanup(dialogo.close)
        self._clicar_vertice(dialogo, 2)
        dialogo.sentido.setCurrentIndex(1)
        dialogo.prefixo.setText("V")
        dialogo.numero_inicial.setValue(7)
        dialogo.casas_utm.setValue(3)
        dialogo.casas_gms.setValue(4)
        dialogo.casas_distancia.setValue(4)
        dialogo.casas_z.setValue(1)
        nome = "Sítio Açúcar & Café <Norte>"
        dialogo.aba_dados.campos["denominacao"].setText(nome)
        dialogo.aba_dados.campos["nome_tecnico"].setText("João da Conceição")
        for i in (0, 1):
            dialogo.tabela.item(i, 9).setText("Estrada São José")

        aba = dialogo.aba_exportacao
        for opcao in (
            aba.gerar_memorial, aba.gerar_txt, aba.odt_memorial, aba.gerar_analitico,
            aba.odt_analitico, aba.ods_analitico, aba.xlsx_analitico, aba.gerar_sintetico,
            aba.odt_sintetico, aba.ods_sintetico, aba.xlsx_sintetico,
        ):
            opcao.setChecked(True)
        formatos = {
            "memorial_descritivo": ("html", "txt", "odt"),
            "calculo_analitico": ("html", "odt", "ods", "xlsx"),
            "memorial_sintetico": ("html", "odt", "ods", "xlsx"),
        }
        ns_xlsx = {"s": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
        for metodo, geograficas, z, azimute in ((0, 0, True, 2), (1, 1, False, 1), (2, 1, True, 0)):
            with self.subTest(metodo=metodo), diretorio_temporario_qgis() as pasta:
                dialogo.metodo_calculo.setCurrentIndex(metodo)
                dialogo.representacao.setCurrentIndex(geograficas)
                dialogo.incluir_altitudes.setChecked(z)
                dialogo.azimutes_exibidos.setCurrentIndex(azimute)
                aba.pasta.setText(pasta)
                aba.gerar.click()
                raiz = Path(pasta)
                self.assertEqual({p.name for p in raiz.iterdir()}, {
                    f"{documento}.{ext}" for documento, extensoes in formatos.items() for ext in extensoes
                }, aba.mensagem.text())

                def corpo_html(documento):
                    html = (raiz / f"{documento}.html").read_text(encoding="utf-8")
                    return ET.fromstring("<body>" + html.split("<body>", 1)[1].split("</body>", 1)[0]
                                         + "</body>")

                def ler_xml(documento, extensao, entrada):
                    with ZipFile(raiz / f"{documento}.{extensao}") as pacote:
                        self.assertIsNone(pacote.testzip())
                        return ET.fromstring(pacote.read(entrada))

                memorial = "memorial_descritivo"
                html = corpo_html(memorial)
                txt = (raiz / f"{memorial}.txt").read_text(encoding="utf-8")
                odt = ler_xml(memorial, "odt", "content.xml")
                perimetro = "".join(html.find("p[@class='perimetro']").itertext())
                self.assertIn(perimetro, txt)
                self.assertIn(perimetro, "".join(odt.itertext()))
                self.assertEqual(perimetro.count("Estrada São José"), 1)
                self.assertTrue(perimetro.endswith("ponto inicial da descrição deste perímetro."))
                self.assertEqual(" e h " in perimetro, z)
                for texto in ("".join(html.itertext()), txt, "".join(odt.itertext())):
                    for campo in (nome, "JOÃO DA CONCEIÇÃO", "Sem CCIR", "Sem Matrícula"):
                        self.assertIn(campo, texto)
                    self.assertNotIn("Inscrição imobiliária", texto)

                for documento, sintetico in (("calculo_analitico", False), ("memorial_sintetico", True)):
                    colunas, dados, complementos = dialogo._preparar_ods(sintetico)
                    exibicao = [
                        tuple(v.exibicao if isinstance(v, Numero) else v for v in linha)
                        for linha in dados
                    ]
                    html = corpo_html(documento)
                    odt = ler_xml(documento, "odt", "content.xml")
                    ods = ler_xml(documento, "ods", "content.xml")
                    xlsx = ler_xml(documento, "xlsx", "xl/worksheets/sheet1.xml")
                    self.assertEqual([
                        tuple("".join(c.itertext()) for c in linha)
                        for linha in html.findall(".//tbody/tr")
                    ], exibicao)
                    linhas_odt = odt.findall(".//table:table/table:table-row", _NS)
                    self.assertEqual([
                        tuple("".join(c.itertext()) for c in linha) for linha in linhas_odt
                    ], exibicao)
                    linhas_ods = ods.findall(".//table:table/table:table-row", _NS)
                    linhas_xlsx = xlsx.findall("s:sheetData/s:row", ns_xlsx)
                    inicio_ods = 0 if sintetico else len(complementos[0]) + 1
                    corpo_ods = linhas_ods[inicio_ods:inicio_ods + len(dados)]
                    inicio_xlsx = 3 if sintetico else len(complementos[0]) + 2
                    corpo_xlsx = linhas_xlsx[inicio_xlsx:inicio_xlsx + len(dados)]
                    for linha_ods, linha_xlsx, esperados in zip(
                        corpo_ods, corpo_xlsx, dados, strict=True
                    ):
                        for cel_ods, cel_xlsx, esperado in zip(linha_ods, linha_xlsx, esperados, strict=True):
                            if isinstance(esperado, Numero):
                                self.assertEqual(cel_xlsx.get("t"), "n")
                                self.assertEqual(float(cel_xlsx.findtext("s:v", namespaces=ns_xlsx)),
                                                 esperado.valor)
                                self.assertEqual(float(cel_ods.get(f"{{{_NS['office']}}}value")),
                                                 esperado.valor)
                                self.assertEqual("".join(cel_ods.itertext()), esperado.exibicao)
                            else:
                                self.assertEqual(cel_xlsx.get("t"), "inlineStr")
                                self.assertEqual(cel_xlsx.findtext("s:is/s:t", namespaces=ns_xlsx),
                                                 esperado)
                                self.assertEqual("".join(cel_ods.itertext()), esperado)
                    inicio = dialogo.tabela.item(0, 0).text()
                    if sintetico:
                        self.assertTrue(exibicao[-1][colunas.index("Lado")].endswith("/" + inicio))
                        self.assertNotIn(nome, "".join(html.itertext()))
                    else:
                        self.assertEqual(exibicao[-1][1], inicio)
                        for rotulo, valor in complementos[1]:
                            for raiz_xml in (html, odt, ods):
                                self.assertIn(valor.exibicao, "".join(raiz_xml.itertext()))
                            self.assertIn(rotulo, "".join(xlsx.itertext()))
                        self.assertEqual(
                            [float(c.text) for c in xlsx.findall(".//s:v", ns_xlsx)][-3:],
                            [v.valor for _, v in complementos[1]],
                        )

    def test_exportacao_abre_pasta_e_relata_falha_parcial(self):
        _, dialogo = self._dialogo_com_camada()
        self.addCleanup(dialogo.close)
        aba = dialogo.aba_exportacao
        modulo = "geo_agrimensor.memorial_exportacao"
        with diretorio_temporario_qgis() as pasta:
            raiz = Path(pasta)
            aba.pasta.setText(pasta)
            aba.abrir_pasta.setChecked(True)
            aba.gerar_memorial.setChecked(False)
            aba.xlsx_analitico.setChecked(True)
            aba.logo.setText(str(raiz / "imagem_inexistente.png"))
            with patch(f"{modulo}.QDesktopServices.openUrl") as abrir:
                aba.gerar.click()
            abrir.assert_not_called()
            self.assertIn("logomarca", aba.mensagem.text())
            self.assertEqual(list(raiz.iterdir()), [])
            aba.logo.clear()

            from geo_agrimensor.memorial_exportacao import _salvar_documento

            def salvar(destino, conteudo):
                if destino.suffix == ".xlsx":
                    raise OSError("falha simulada na gravação")
                _salvar_documento(destino, conteudo)

            aba.gerar_analitico.setChecked(True)
            with patch(f"{modulo}._salvar_documento", side_effect=salvar), patch(
                f"{modulo}.QDesktopServices.openUrl"
            ) as abrir:
                aba.gerar.click()
            abrir.assert_not_called()
            self.assertEqual({p.name for p in raiz.iterdir()}, {"calculo_analitico.html"})
            for texto in ("falha simulada na gravação", "Arquivos já gerados", "calculo_analitico.html"):
                self.assertIn(texto, aba.mensagem.text())

            aba.gerar_analitico.setChecked(False)
            with patch(f"{modulo}.QDesktopServices.openUrl", return_value=False) as abrir:
                aba.gerar.click()
            abrir.assert_called_once()
            self.assertEqual(Path(abrir.call_args.args[0].toLocalFile()), raiz)
            self.assertTrue((raiz / "calculo_analitico.xlsx").is_file())
            self.assertIn("A pasta não pôde ser aberta", aba.mensagem.text())

    def test_xlsx_exportacao_individual_combinada_e_sobrescrita(self):
        _, dialogo = self._dialogo_com_camada(z=True)
        self.addCleanup(dialogo.close)
        dialogo.aba_dados.campos["denominacao"].setText("Sítio João & Irmãos")
        dialogo.prefixo.clear()
        dialogo.casas_utm.setValue(1)
        dialogo.casas_z.setValue(3)
        dialogo.casas_distancia.setValue(3)
        dialogo.metodo_calculo.setCurrentIndex(2)
        aba = dialogo.aba_exportacao
        ns = {"s": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}

        with diretorio_temporario_qgis() as pasta:
            pasta = Path(pasta)
            aba.pasta.setText(str(pasta))
            aba.gerar_memorial.setChecked(False)
            aba.xlsx_sintetico.setChecked(True)
            self.assertTrue(aba.nome_sintetico.isEnabled())
            self.assertFalse(aba.nome_analitico.isEnabled())
            aba.gerar_documento()
            sintetico = pasta / "memorial_sintetico.xlsx"
            self.assertEqual(list(pasta.iterdir()), [sintetico])
            antes = sintetico.read_bytes()
            with ZipFile(sintetico) as pacote:
                self.assertIsNone(pacote.testzip())
                folha = ET.fromstring(pacote.read("xl/worksheets/sheet1.xml"))
                estilos = ET.fromstring(pacote.read("xl/styles.xml"))
                self.assertNotIn("xl/media/logo.png", pacote.namelist())
            mesclas = {m.get("ref") for m in folha.findall(".//s:mergeCell", ns)}
            self.assertEqual(mesclas, {"A1:H1", "A2:A3", "B2:D2", "E2:E3", "F2:G2", "H2:H3"})
            linhas = folha.findall(".//s:row", ns)
            self.assertEqual(len(linhas), 7)
            primeira = linhas[3].findall("s:c", ns)
            ultima = linhas[-1].findall("s:c", ns)
            _, vertices, medicoes = dialogo._medicoes
            self.assertEqual(primeira[0].get("t"), "inlineStr")
            self.assertEqual(primeira[0].findtext("s:is/s:t", namespaces=ns), "001")
            self.assertEqual(ultima[4].findtext("s:is/s:t", namespaces=ns), "004/001")
            self.assertEqual(primeira[1].get("t"), "n")
            self.assertEqual(float(primeira[1].findtext("s:v", namespaces=ns)), vertices[0].este)
            self.assertEqual(float(primeira[3].findtext("s:v", namespaces=ns)), vertices[0].z)
            self.assertEqual(float(ultima[-1].findtext("s:v", namespaces=ns)),
                             medicoes["sgl"].distancias_m[-1])
            self.assertIsNone(folha.find(".//s:f", ns))
            fontes = {f.get("val") for f in estilos.findall("s:fonts/s:font/s:name", ns)}
            self.assertEqual(fontes, {"Arial"})
            xfs = estilos.findall("s:cellXfs/s:xf", ns)
            formatos = {x.get("numFmtId"): x.get("formatCode")
                        for x in estilos.findall("s:numFmts/s:numFmt", ns)}
            for coluna, formato in ((1, "#,##0.0"), (3, "#,##0.000"), (7, "#,##0.000")):
                xf = xfs[int(primeira[coluna].get("s"))]
                self.assertEqual(formatos[xf.get("numFmtId")], formato)
                self.assertEqual(xf.find("s:alignment", ns).get("horizontal"), "center")
                self.assertEqual(estilos.findall("s:borders/s:border", ns)[int(xf.get("borderId"))]
                                 .find("s:bottom", ns).get("style"), "thin")
            cabecalho = xfs[int(linhas[1][0].get("s"))]
            self.assertEqual(estilos.findall("s:fills/s:fill", ns)[int(cabecalho.get("fillId"))]
                             .find("s:patternFill/s:fgColor", ns).get("rgb"), "FFEEEEEE")

            dialogo.representacao.setCurrentIndex(1)
            dialogo.incluir_altitudes.setChecked(False)
            dialogo.azimutes_exibidos.setCurrentIndex(1)
            aba.xlsx_analitico.setChecked(True)
            aba.ods_analitico.setChecked(True)
            aba.gerar_analitico.setChecked(True)
            aba.odt_analitico.setChecked(True)
            aba.gerar_txt.setChecked(True)
            aba.nome_analitico.setText("calculo_analitico.xlsx")
            logo = pasta / "logo.png"
            imagem = QImage(320, 160, QImage.Format_RGB32)
            imagem.fill(Qt.blue)
            self.assertTrue(imagem.save(str(logo)))
            aba.logo.setText(str(logo))
            alvo = "geo_agrimensor.memorial_exportacao.QMessageBox.question"
            analitico = pasta / "calculo_analitico.xlsx"
            with patch(alvo, return_value=QMessageBox.No):
                aba.gerar_documento()
            self.assertFalse(analitico.exists())
            self.assertEqual(sintetico.read_bytes(), antes)
            with patch(alvo, return_value=QMessageBox.Yes):
                aba.gerar_documento()
            self.assertEqual({p.name for p in pasta.iterdir()}, {
                "calculo_analitico.html", "calculo_analitico.odt", "calculo_analitico.ods",
                analitico.name, sintetico.name, "logo.png", "memorial_descritivo.txt",
            })
            with ZipFile(sintetico) as pacote:
                folha = ET.fromstring(pacote.read("xl/worksheets/sheet1.xml"))
                textos = " ".join(folha.itertext())
                self.assertNotIn("xl/media/logo.png", pacote.namelist())
                self.assertNotIn("Altura (h)", textos)
                self.assertNotIn("Plano", textos)
                self.assertNotIn("Sítio", textos)
                self.assertIn("Verdadeiro", textos)
                self.assertIn("°", folha.findtext(".//s:c[@r='B4']/s:is/s:t", namespaces=ns))
            with ZipFile(analitico) as pacote:
                self.assertIsNone(pacote.testzip())
                self.assertTrue(pacote.read("xl/media/logo.png").startswith(b"\x89PNG"))
                for parte in pacote.namelist():
                    if parte.endswith((".xml", ".rels")):
                        ET.fromstring(pacote.read(parte))
                folha = ET.fromstring(pacote.read("xl/worksheets/sheet1.xml"))
                estilos = ET.fromstring(pacote.read("xl/styles.xml"))
            self.assertIn("Sítio João & Irmãos", " ".join(folha.itertext()))
            pagina = folha.find("s:pageSetup", ns)
            self.assertEqual((pagina.get("paperSize"), pagina.get("orientation")), ("9", "landscape"))
            self.assertEqual({f.get("val") for f in estilos.findall("s:fonts/s:font/s:name", ns)},
                             {"Times New Roman"})
            medicoes_sgl = medicoes["sgl"]
            valores = [float(v.text) for v in folha.findall(".//s:v", ns)]
            self.assertEqual(valores[-3:], [medicoes_sgl.perimetro_m,
                                          medicoes_sgl.area_m2, medicoes_sgl.area_ha])

    def test_xlsx_abertura_edicao_e_planilha_extensa(self):
        try:
            from openpyxl import load_workbook
        except ImportError:
            self.skipTest("Leitor independente openpyxl indisponível no ambiente de testes.")
        _, dialogo = self._dialogo_com_camada()
        self.addCleanup(dialogo.close)
        dialogo.azimutes_exibidos.setCurrentIndex(0)
        for metodo in (0, 1):
            with self.subTest(metodo=metodo):
                dialogo.metodo_calculo.setCurrentIndex(metodo)
                colunas, linhas, complementos = dialogo._preparar_ods(False)
                analitico = renderizar_xlsx((colunas, linhas * 125, complementos))
                livro = load_workbook(BytesIO(analitico))
                folha = livro.active
                cabecalho = next(r for r in folha.iter_rows() if r[0].value == "Estação")
                self.assertEqual(tuple(c.value for c in cabecalho), colunas)
                linha_dados = cabecalho[0].row + 1
                self.assertEqual(folha.cell(linha_dados + 499, 2).value,
                                 folha.cell(linha_dados, 1).value)
                self.assertEqual(folha.cell(linha_dados, 3).data_type, "n")
                self.assertEqual(folha.cell(linha_dados, 3).value, linhas[0][2].valor)
                self.assertEqual(folha.cell(linha_dados, 5).data_type, "s")
                folha.cell(linha_dados, 3, 123.456)
                with BytesIO() as saida:
                    livro.save(saida)
                    editado = load_workbook(saida)
                    self.assertEqual(editado.active.cell(linha_dados, 3).value, 123.456)
                    editado.close()
                livro.close()

    def test_ods_tipos_precisao_cabecalhos_e_exportacao_combinada(self):
        _, dialogo = self._dialogo_com_camada(z=True)
        self.addCleanup(dialogo.close)
        dialogo.aba_dados.campos["denominacao"].setText("Sítio João & Irmãos")
        dialogo.prefixo.clear()
        dialogo.casas_utm.setValue(1)
        dialogo.casas_z.setValue(3)
        dialogo.casas_distancia.setValue(3)
        dialogo.metodo_calculo.setCurrentIndex(2)
        aba = dialogo.aba_exportacao
        ns = {**_NS, "number": "urn:oasis:names:tc:opendocument:xmlns:datastyle:1.0"}
        tipo = f"{{{ns['office']}}}value-type"
        valor = f"{{{ns['office']}}}value"
        estilo = f"{{{ns['table']}}}style-name"

        with diretorio_temporario_qgis() as pasta:
            pasta = Path(pasta)
            aba.pasta.setText(str(pasta))
            aba.gerar_memorial.setChecked(False)
            aba.ods_sintetico.setChecked(True)
            aba.gerar_documento()
            sintetico = pasta / "memorial_sintetico.ods"
            self.assertEqual(list(pasta.iterdir()), [sintetico])
            with ZipFile(sintetico) as pacote:
                self.assertIsNone(pacote.testzip())
                self.assertEqual(pacote.infolist()[0].filename, "mimetype")
                self.assertEqual(pacote.infolist()[0].compress_type, ZIP_STORED)
                self.assertEqual(pacote.read("mimetype"),
                                 b"application/vnd.oasis.opendocument.spreadsheet")
                raiz = ET.fromstring(pacote.read("content.xml"))
                folha = raiz.find(".//office:spreadsheet/table:table", ns)
                self.assertEqual(len(folha.findall("table:table-header-rows/table:table-row", ns)), 3)
                self.assertTrue(folha.findall(".//table:covered-table-cell", ns))
                self.assertIn("Arial", pacote.read("content.xml").decode())
                self.assertNotIn("Observação:", "".join(folha.itertext()))
                self.assertNotIn("Pictures/logo.png", pacote.namelist())
                linhas = folha.findall("table:table-row", ns)
                celulas = linhas[0].findall("table:table-cell", ns)
                self.assertEqual(celulas[0].get(tipo), "string")
                self.assertEqual(celulas[0].findtext("text:p", namespaces=ns), "001")
                self.assertEqual(celulas[1].get(tipo), "float")
                _, vertices, medicoes = dialogo._medicoes
                self.assertEqual(float(celulas[1].get(valor)), vertices[0].este)
                self.assertEqual(celulas[1].get(estilo), "N1")
                self.assertEqual(float(celulas[3].get(valor)), vertices[0].z)
                self.assertEqual(celulas[3].get(estilo), "N3")
                self.assertEqual(float(celulas[-1].get(valor)), medicoes["sgl"].distancias_m[0])
                self.assertIn("004/001", "".join(linhas[-1].itertext()))
                self.assertFalse(any(f"{{{ns['table']}}}formula" in c.attrib
                                     for c in folha.iter()))
                formatos = raiz.findall(".//number:number", ns)
                self.assertIn("1", {n.get(f"{{{ns['number']}}}decimal-places") for n in formatos})

            dialogo.representacao.setCurrentIndex(1)
            dialogo.incluir_altitudes.setChecked(False)
            dialogo.azimutes_exibidos.setCurrentIndex(1)
            aba.ods_analitico.setChecked(True)
            aba.gerar_analitico.setChecked(True)
            aba.odt_analitico.setChecked(True)
            logo = pasta / "logo.png"
            imagem = QImage(24, 12, QImage.Format_RGB32)
            imagem.fill(Qt.blue)
            self.assertTrue(imagem.save(str(logo)))
            aba.logo.setText(str(logo))
            alvo = "geo_agrimensor.memorial_exportacao.QMessageBox.question"
            with patch(alvo, return_value=QMessageBox.No):
                aba.gerar_documento()
            self.assertFalse((pasta / "calculo_analitico.ods").exists())
            with patch(alvo, return_value=QMessageBox.Yes):
                aba.gerar_documento()
            self.assertTrue((pasta / "calculo_analitico.html").exists())
            self.assertTrue((pasta / "calculo_analitico.odt").exists())
            with ZipFile(sintetico) as pacote:
                raiz = ET.fromstring(pacote.read("content.xml"))
                linha = raiz.find(".//table:table/table:table-row", ns)
                celulas = linha.findall("table:table-cell", ns)
                self.assertEqual(celulas[1].get(tipo), "string")
                self.assertIn("°", celulas[1].findtext("text:p", namespaces=ns))
                self.assertNotIn("Altura (h)", "".join(raiz.itertext()))
                self.assertNotIn("Plano", "".join(raiz.itertext()))
                self.assertIn("Verdadeiro", "".join(raiz.itertext()))
            with ZipFile(pasta / "calculo_analitico.ods") as pacote:
                raiz = ET.fromstring(pacote.read("content.xml"))
                self.assertIn("Sítio João & Irmãos", "".join(raiz.itertext()))
                self.assertIn("Pictures/logo.png", pacote.namelist())
                pagina = ET.fromstring(pacote.read("styles.xml")).find(
                    ".//style:page-layout-properties", ns
                )
                self.assertEqual(pagina.get(f"{{{ns['style']}}}print-orientation"), "landscape")
                medidas = [float(c.get(valor)) for c in raiz.findall(".//table:table-cell", ns)
                            if c.get(tipo) == "float"]
                self.assertEqual(medidas[-3:], [
                    medicoes["sgl"].perimetro_m, medicoes["sgl"].area_m2, medicoes["sgl"].area_ha,
                ])

    def test_ods_analitico_muitas_linhas(self):
        _, dialogo = self._dialogo_com_camada()
        self.addCleanup(dialogo.close)
        colunas, linhas, complementos = dialogo._preparar_ods(False)
        with ZipFile(BytesIO(renderizar_ods((colunas, linhas * 125, complementos)))) as pacote:
            raiz = ET.fromstring(pacote.read("content.xml"))
            folha = raiz.find(".//office:spreadsheet/table:table", _NS)
            self.assertTrue(folha.find("table:table-header-rows", _NS) is not None)
            self.assertEqual(
                sum(len(linha.findall("table:table-cell", _NS)) == len(colunas)
                    for linha in folha.findall("table:table-row", _NS)), 500,
            )

    def test_odt_individual_e_simultaneo_com_documentos_editaveis(self):
        _, dialogo = self._dialogo_com_camada(z=True)
        self.addCleanup(dialogo.close)
        dialogo.aba_dados.campos["denominacao"].setText("Sítio João & Irmãos")
        dialogo.aba_dados.descricao.setPlainText("Descrição histórica.\nOutra linha.")
        dialogo.aba_dados.campos["nome_tecnico"].setText("José Araújo")
        aba = dialogo.aba_exportacao
        with diretorio_temporario_qgis() as pasta:
            pasta = Path(pasta)
            aba.pasta.setText(str(pasta))
            logo = pasta / "logo.png"
            imagem = QImage(20, 10, QImage.Format_RGB32)
            imagem.fill(Qt.blue)
            self.assertTrue(imagem.save(str(logo)))
            aba.logo.setText(str(logo))
            aba.gerar_memorial.setChecked(False)
            aba.odt_sintetico.setChecked(True)
            self.assertTrue(aba.nome_sintetico.isEnabled())
            aba.gerar_documento()
            sintetico = pasta / "memorial_sintetico.odt"
            self.assertTrue(sintetico.exists(), aba.mensagem.text())
            self.assertFalse((pasta / "memorial_descritivo.odt").exists())
            aba.gerar_memorial.setChecked(True)
            aba.gerar_txt.setChecked(True)
            aba.odt_memorial.setChecked(True)
            aba.odt_analitico.setChecked(True)
            alvo = "geo_agrimensor.memorial_exportacao.QMessageBox.question"
            with patch(alvo, return_value=QMessageBox.Yes) as confirmar:
                aba.gerar_documento()
            confirmar.assert_called_once()
            for nome, orientacao, fonte in (
                ("memorial_descritivo", "portrait", "Times New Roman"),
                ("calculo_analitico", "landscape", "Times New Roman"),
                ("memorial_sintetico", "landscape", "Arial"),
            ):
                with ZipFile(pasta / f"{nome}.odt") as pacote:
                    self.assertIsNone(pacote.testzip())
                    self.assertEqual(pacote.infolist()[0].filename, "mimetype")
                    self.assertEqual(pacote.infolist()[0].compress_type, ZIP_STORED)
                    self.assertEqual(pacote.read("mimetype"), b"application/vnd.oasis.opendocument.text")
                    manifesto = ET.fromstring(pacote.read("META-INF/manifest.xml"))
                    self.assertTrue(manifesto.findall("manifest:file-entry", _NS))
                    estilo = ET.fromstring(pacote.read("styles.xml"))
                    pagina = estilo.find(".//style:page-layout-properties", _NS)
                    self.assertEqual(pagina.get(f'{{{_NS["style"]}}}print-orientation'), orientacao)
                    self.assertIn(fonte, pacote.read("styles.xml").decode("utf-8"))
                    raiz = ET.fromstring(pacote.read("content.xml"))
                    texto = " ".join(raiz.itertext())
                    self.assertIn("°", texto)
                    self.assertIsNotNone(raiz.find(".//table:table-cell/text:p", _NS))
                    if nome == "memorial_sintetico":
                        corpo = raiz.find("office:body/office:text", _NS)
                        self.assertEqual([e.tag for e in corpo], [f'{{{_NS["table"]}}}table'])
                        self.assertTrue(raiz.findall(".//table:covered-table-cell", _NS))
                        self.assertEqual(len(raiz.findall(".//table:table-header-rows/table:table-row", _NS)), 3)
                        self.assertIn("P-004/P-001", texto)
                        self.assertNotIn("Pictures/logo.png", pacote.namelist())
                    else:
                        self.assertIn("Sítio João & Irmãos", texto)
                        self.assertIsNotNone(raiz.find(".//draw:image", _NS))
                        self.assertIn("Pictures/logo.png", pacote.namelist())
                    if nome == "memorial_descritivo":
                        self.assertIn("ponto inicial da descrição deste perímetro.", texto)
                        self.assertIn("JOSÉ ARAÚJO", texto)
                        self.assertIsNotNone(raiz.find(".//text:line-break", _NS))
                        self.assertIn("text-underline-style", pacote.read("styles.xml").decode())
                    if nome == "calculo_analitico":
                        self.assertIn("Altura (h) [m]", texto)
                        self.assertIn("Área Total", texto)
            self.assertTrue((pasta / "memorial_descritivo.html").exists())
            self.assertTrue((pasta / "memorial_descritivo.txt").exists())

    def test_odt_analitico_com_muitas_linhas_e_cabecalho_repetivel(self):
        _, dialogo = self._dialogo_com_camada()
        self.addCleanup(dialogo.close)
        conteudo = dialogo._preparar_analitico()
        grande = replace(conteudo, linhas=conteudo.linhas * 75)
        dados = renderizar_odt(grande, None, renderizar_analitico_html, "analitico")
        with ZipFile(BytesIO(dados)) as pacote:
            raiz = ET.fromstring(pacote.read("content.xml"))
            tabela = raiz.find(".//table:table", _NS)
            self.assertEqual(len(tabela.findall("table:table-row", _NS)), 300)
            self.assertEqual(len(tabela.findall("table:table-header-rows/table:table-row", _NS)), 1)
            caracteres = " ".join(tabela.itertext())
            self.assertIn("Longitude", caracteres)
            self.assertNotIn("Altura (h) [m]", caracteres)

    def test_memorial_txt_isolado_e_junto_dos_tres_html(self):
        _, dialogo = self._dialogo_com_camada()
        self.addCleanup(dialogo.close)
        dialogo.aba_dados.campos["denominacao"].setText("Sítio São José & Irmãos")
        dialogo.aba_dados.campos["nome_tecnico"].setText("José de Araújo")
        dialogo.aba_dados.descricao.setPlainText("Área histórica.\nDescrição complementar.")
        dialogo.tabela.item(0, 9).setText("João & Filhos")
        dialogo.tabela.item(1, 9).setText("João & Filhos")
        with diretorio_temporario_qgis() as pasta:
            pasta = Path(pasta)
            aba = dialogo.aba_exportacao
            aba.pasta.setText(str(pasta))
            aba.logo.setText(str(pasta / "inexistente.png"))
            aba.gerar_memorial.setChecked(False)
            aba.gerar_txt.setChecked(True)
            aba.gerar_documento()
            destino = pasta / "memorial_descritivo.txt"
            self.assertEqual(list(pasta.iterdir()), [destino])
            dados = destino.read_bytes()
            texto = dados.decode("utf-8")
            self.assertTrue(texto.startswith("MEMORIAL DESCRITIVO\n"))
            self.assertIn("Imóvel: Sítio São José & Irmãos", texto)
            self.assertIn("Área (ha):", texto)
            self.assertIn("Perímetro (m):", texto)
            self.assertIn("Área histórica.\nDescrição complementar.", texto)
            self.assertEqual(texto.count("confrontando com João & Filhos"), 1)
            self.assertEqual(texto.count("Azimute Plano de"), 4)
            self.assertIn("ponto inicial da descrição deste perímetro.", texto)
            self.assertIn("Método de cálculo: Cartesiano / UTM.", texto)
            self.assertIn("JOSÉ DE ARAÚJO\nRESPONSÁVEL TÉCNICO", texto)
            self.assertIn("°", texto)
            self.assertNotRegex(texto, r"<[^>]+>|&amp;|\*\*")
            aba.logo.clear()
            aba.gerar_memorial.setChecked(True)
            aba.gerar_analitico.setChecked(True)
            aba.gerar_sintetico.setChecked(True)
            alvo = "geo_agrimensor.memorial_exportacao.QMessageBox.question"
            with patch(alvo, return_value=QMessageBox.No):
                aba.gerar_documento()
            self.assertEqual(list(pasta.iterdir()), [destino])
            with patch(alvo, return_value=QMessageBox.Yes):
                aba.gerar_documento()
            self.assertEqual(destino.read_bytes(), dados)
            self.assertEqual({p.name for p in pasta.iterdir()}, {
                destino.name, "memorial_descritivo.html", "calculo_analitico.html",
                "memorial_sintetico.html",
            })
            self.assertEqual((pasta / "memorial_descritivo.html").read_bytes(),
                             renderizar_html(dialogo._preparar_documento()).encode("utf-8"))

    def test_sintetico_reutiliza_tabela_e_exporta_sozinho_ou_em_conjunto(self):
        _, dialogo = self._dialogo_com_camada(z=True)
        self.addCleanup(dialogo.close)
        self._clicar_vertice(dialogo, 2)
        dialogo.sentido.setCurrentIndex(1)
        dialogo.casas_utm.setValue(3)
        dialogo.casas_gms.setValue(1)
        dialogo.casas_z.setValue(3)
        dialogo.casas_azimute.setValue(1)
        dialogo.casas_distancia.setValue(3)
        tabela = dialogo.tabela
        tabela.item(0, 9).setText("Confrontante omitido")
        for representacao, rotulos in (
            (0, ("Leste (m)", "Norte (m)")), (1, ("Longitude", "Latitude")),
        ):
            dialogo.representacao.setCurrentIndex(representacao)
            for escolha, azimutes, colunas in (
                (0, ("Plano",), (6,)), (1, ("Verdadeiro",), (7,)),
                (2, ("Plano", "Verdadeiro"), (6, 7)),
            ):
                dialogo.azimutes_exibidos.setCurrentIndex(escolha)
                coordenadas, exibidos, linhas = dialogo._preparar_sintetico()
                self.assertEqual(coordenadas, (*rotulos, "Altura (h) [m]"))
                self.assertEqual(exibidos, azimutes)
                self.assertEqual(linhas, tuple(
                    tuple(tabela.item(i, c).text() for c in (0, 1, 2, 3, 5, *colunas, 8))
                    for i in range(tabela.rowCount())
                ))
                self.assertEqual(linhas[-1][4], f"{linhas[-1][0]}/{linhas[0][0]}")
        dialogo.incluir_altitudes.setChecked(False)
        self.assertEqual(dialogo._preparar_sintetico()[0], ("Longitude", "Latitude"))

        with diretorio_temporario_qgis() as pasta:
            pasta = Path(pasta)
            aba = dialogo.aba_exportacao
            aba.pasta.setText(str(pasta))
            aba.gerar_memorial.setChecked(False)
            aba.gerar_sintetico.setChecked(True)
            aba.logo.setText(str(pasta / "logo_ausente.png"))
            aba.gerar_documento()
            destino = pasta / "memorial_sintetico.html"
            self.assertEqual(list(pasta.iterdir()), [destino])
            html = destino.read_text(encoding="utf-8")
            corpo = html.split("<body>", 1)[1].split("</body>", 1)[0].strip()
            self.assertTrue(corpo.startswith("<table>") and corpo.endswith("</table>"))
            self.assertIn('<th colspan="7">MEMORIAL DESCRITIVO SINTÉTICO</th>', corpo)
            self.assertIn('<th colspan="2">Coordenadas</th>', corpo)
            self.assertIn('<th colspan="2">Azimutes</th>', corpo)
            self.assertNotIn("Confrontante omitido", corpo)
            self.assertNotIn("<img", corpo)
            aba.logo.clear()
            aba.gerar_memorial.setChecked(True)
            aba.gerar_analitico.setChecked(True)
            alvo = "geo_agrimensor.memorial_exportacao.QMessageBox.question"
            with patch(alvo, return_value=QMessageBox.No) as confirmar:
                aba.gerar_documento()
            confirmar.assert_called_once()
            self.assertEqual(list(pasta.iterdir()), [destino])
            with patch(alvo, return_value=QMessageBox.Yes):
                aba.gerar_documento()
            self.assertEqual({p.name for p in pasta.iterdir()}, {
                "memorial_sintetico.html", "memorial_descritivo.html", "calculo_analitico.html",
            })

    def test_analitico_coordenadas_cota_azimutes_totais_e_fechamento(self):
        _, dialogo = self._dialogo_com_camada(z=True)
        self.addCleanup(dialogo.close)
        self._clicar_vertice(dialogo, 2)
        dialogo.sentido.setCurrentIndex(1)
        dialogo.casas_utm.setValue(3)
        dialogo.casas_gms.setValue(1)
        dialogo.casas_z.setValue(3)
        dialogo.casas_azimute.setValue(1)
        dialogo.casas_distancia.setValue(3)
        dialogo.casas_area_m2.setValue(1)
        dialogo.casas_area_ha.setValue(5)
        tabela = dialogo.tabela
        for indice, metodo in enumerate(("utm", "elip", "sgl")):
            dialogo.metodo_calculo.setCurrentIndex(indice)
            for escolha, esperado in (
                (0, ("Azimute Plano",)), (1, ("Azimute Verdadeiro",)),
                (2, ("Azimute Plano", "Azimute Verdadeiro")),
            ):
                dialogo.azimutes_exibidos.setCurrentIndex(escolha)
                conteudo = dialogo._preparar_analitico()
                self.assertEqual(conteudo.colunas, (
                    "Estação", "Vante", "Leste (m)", "Norte (m)", "Altura (h) [m]",
                    *esperado, "Distância (m)", "Longitude", "Latitude",
                ))
                self.assertNotIn("A coluna h apresenta o Z da geometria.", conteudo.observacao)
                _, vertices, medicoes = dialogo._medicoes
                for i, (linha, vertice) in enumerate(zip(conteudo.linhas, vertices)):
                    self.assertEqual(linha[:2], (tabela.item(i, 0).text(), tabela.item(i, 4).text()))
                    self.assertEqual(linha[2:5], (
                        formatar_numero_brasileiro(vertice.este, 3),
                        formatar_numero_brasileiro(vertice.norte, 3),
                        formatar_numero_brasileiro(vertice.z, 3),
                    ))
                    self.assertEqual(linha[-2:], (
                        formatar_gms(vertice.longitude, "longitude", 1),
                        formatar_gms(vertice.latitude, "latitude", 1),
                    ))
                    self.assertEqual(linha[5:-3], tuple(
                        tabela.item(i, 6 if c == "Azimute Plano" else 7).text()
                        for c in esperado
                    ))
                    self.assertEqual(linha[-3], tabela.item(i, 8).text())
                self.assertEqual(len(conteudo.linhas), len(vertices))
                self.assertEqual(conteudo.linhas[-1][1], conteudo.linhas[0][0])
                medicao = medicoes[metodo]
                self.assertEqual(tuple(v for _, v in conteudo.totais), (
                    formatar_numero_brasileiro(medicao.perimetro_m, 3),
                    formatar_numero_brasileiro(medicao.area_m2, 1),
                    formatar_numero_brasileiro(medicao.area_ha, 5),
                ))
            dialogo.representacao.setCurrentIndex(1)
            self.assertEqual(dialogo._preparar_analitico(), conteudo)
            dialogo.representacao.setCurrentIndex(0)
        self.assertIn("-2,000", [linha[4] for linha in conteudo.linhas])
        self.assertIn("0,000", [linha[4] for linha in conteudo.linhas])
        dialogo.incluir_altitudes.setChecked(False)
        self.assertNotIn("Altura (h) [m]", dialogo._preparar_analitico().colunas)

    def test_analitico_planimetrico_exportacao_individual_e_simultanea(self):
        _, dialogo = self._dialogo_com_camada()
        self.addCleanup(dialogo.close)
        dialogo.aba_dados.campos["denominacao"].setText("Sítio <Açu>")
        self.assertNotIn("Altura (h) [m]", dialogo._preparar_analitico().colunas)
        with diretorio_temporario_qgis() as pasta:
            pasta = Path(pasta)
            aba = dialogo.aba_exportacao
            grupo = aba.gerar_memorial.parent()
            self.assertIs(grupo, aba.gerar_analitico.parent())
            self.assertEqual(grupo.title(), "Documentos")
            self.assertIs(grupo.layout().itemAtPosition(0, 1).widget(), aba.gerar_memorial)
            self.assertIs(grupo.layout().itemAtPosition(1, 1).widget(), aba.gerar_analitico)
            self.assertIs(grupo.layout().itemAtPosition(0, 2).widget(), aba.gerar_txt)
            self.assertIsNone(grupo.layout().itemAtPosition(1, 2))
            self.assertIsNone(grupo.layout().itemAtPosition(2, 2))
            self.assertEqual(aba.gerar.text(), "Gerar documentos")
            aba.pasta.setText(str(pasta))
            aba.gerar_memorial.setChecked(False)
            aba.gerar_analitico.setChecked(True)
            with patch(
                "geo_agrimensor.memorial_descritivo_dialog.calcular_medicao_cartesiana",
                side_effect=AssertionError("A exportação recalculou a geometria"),
            ):
                aba.gerar_documento()
            analitico = pasta / "calculo_analitico.html"
            memorial = pasta / "memorial_descritivo.html"
            self.assertFalse(memorial.exists())
            html = analitico.read_text(encoding="utf-8")
            self.assertIn("Sítio &lt;Açu&gt;", html)
            self.assertIn("A4 landscape", html)
            self.assertIn("<thead>", html)
            self.assertRegex(html, r"<strong>Área Total:</strong> [^<]+ m² / [^<]+ ha")
            self.assertIn("<div><strong>Perímetro:</strong>", html)
            self.assertIn("<div><strong>Observação:</strong>", html)
            self.assertIn("<div><strong>Imóvel:</strong> Sítio &lt;Açu&gt;</div>\n", html)
            self.assertNotIn("Município-UF:", html)
            self.assertNotIn("text-decoration: underline", html)
            self.assertNotIn("Assinatura", html)

            aba.gerar_memorial.setChecked(True)
            aba.nome.setText("CALCULO_ANALITICO")
            aba.gerar_documento()
            self.assertIn("nomes de arquivos distintos", aba.mensagem.text())
            aba.nome.setText(memorial.name)
            alvo = "geo_agrimensor.memorial_exportacao.QMessageBox.question"
            with patch(alvo, return_value=QMessageBox.No):
                aba.gerar_documento()
            self.assertFalse(memorial.exists())
            self.assertEqual(analitico.read_text(encoding="utf-8"), html)
            with patch(alvo, return_value=QMessageBox.Yes) as confirmar:
                aba.gerar_documento()
            confirmar.assert_called_once()
            self.assertIn("MEMORIAL DESCRITIVO", memorial.read_text(encoding="utf-8"))
            self.assertIn(analitico.name, aba.mensagem.text())
            self.assertIn(memorial.name, aba.mensagem.text())

    def _iniciar_escolha_no_mapa(self, dialogo):
        canvas = self.iface.mapCanvas()
        camada = dialogo.camada.currentLayer()
        destino = QgsCoordinateReferenceSystem("EPSG:31984")
        canvas.setDestinationCrs(destino)
        transformacao = QgsCoordinateTransform(camada.crs(), destino, dialogo.projeto)
        extensao = transformacao.transformBoundingBox(camada.extent())
        extensao.scale(1.5)
        canvas.resize(720, 540)
        canvas.setExtent(extensao)
        dialogo.modo_inicio.setCurrentIndex(2)
        dialogo.botao_selecionar_vertice.click()
        self.assertIsNotNone(dialogo._selecao_mapa, dialogo.mensagem.text())
        return canvas, transformacao, dialogo._selecao_mapa

    def _clicar_vertice(self, dialogo, indice):
        canvas, transformacao, ferramenta = self._iniciar_escolha_no_mapa(dialogo)
        vertice = dialogo._vertices[indice]
        posicao = ferramenta.toCanvasCoordinates(transformacao.transform(vertice.x, vertice.y))
        evento = QgsMapMouseEvent(
            canvas, QEvent.MouseButtonRelease, posicao, Qt.LeftButton
        )
        ferramenta.canvasReleaseEvent(evento)
        self.assertIsNone(dialogo._selecao_mapa)

    def test_selecao_no_mapa_destaca_e_restaura_ao_cancelar_ou_editar(self):
        camada, dialogo = self._dialogo_com_camada()
        self.addCleanup(dialogo.close)
        canvas = self.iface.mapCanvas()
        anterior = QgsMapTool(canvas)
        canvas.setMapTool(anterior)
        dialogo.show()
        self.assertTrue(dialogo.botao_selecionar_vertice.isHidden())
        self._clicar_vertice(dialogo, 1)
        tabela = dialogo.tabela
        self.assertEqual(tabela.item(0, 0).text(), "P-001")
        self.assertEqual(tabela.item(0, 0).data(Qt.UserRole), 1)
        self.assertIs(canvas.mapTool(), anterior)
        self.assertTrue(dialogo.isVisible())

        canvas, transformacao, ferramenta = self._iniciar_escolha_no_mapa(dialogo)
        self.assertFalse(dialogo.isVisible())
        self.assertEqual(ferramenta._vertices.numberOfVertices(), 4)
        a, b = dialogo._vertices[:2]
        meio = ferramenta.toCanvasCoordinates(transformacao.transform(
            (a.x + b.x) / 2, (a.y + b.y) / 2
        ))
        ferramenta.canvasReleaseEvent(QgsMapMouseEvent(
            canvas, QEvent.MouseButtonRelease, meio, Qt.LeftButton
        ))
        self.assertIs(canvas.mapTool(), ferramenta)
        alvo = ferramenta.toCanvasCoordinates(transformacao.transform(a.x, a.y))
        ferramenta.canvasMoveEvent(QgsMapMouseEvent(canvas, QEvent.MouseMove, alvo))
        self.assertEqual(ferramenta._cursor.numberOfVertices(), 1)
        ferramenta.keyPressEvent(QKeyEvent(QEvent.KeyPress, Qt.Key_Escape, Qt.NoModifier))
        self.assertEqual(tabela.item(0, 0).data(Qt.UserRole), 1)
        self.assertIsNone(ferramenta._cursor)
        self.assertIs(canvas.mapTool(), anterior)
        self.assertTrue(dialogo.isVisible())

        self._iniciar_escolha_no_mapa(dialogo)
        camada.startEditing()
        camada.deleteFeature(next(camada.getFeatures()).id())
        self.assertIs(canvas.mapTool(), anterior)
        self.assertTrue(dialogo.isVisible())
        self.assertEqual(tabela.rowCount(), 0)

    def test_abas_preservam_formulario_e_geometria(self):
        _, dialogo = self._dialogo_com_camada()
        self.addCleanup(dialogo.close)
        abas = dialogo.abas
        self.assertEqual([abas.tabText(i) for i in range(abas.count())], [
            "Geometria e confrontações", "Dados do imóvel e responsável técnico",
            "Gerar documentos",
        ])
        self.assertEqual(abas.currentIndex(), 0)
        tabela = dialogo.tabela
        tabela.item(0, 9).setText("Estrada Municipal")
        medicao = dialogo.resumo_medicao.text()
        abas.setCurrentIndex(1)
        formulario = dialogo.aba_dados
        formulario.campos["denominacao"].setText("Sítio Lagoa")
        formulario.campos["conselho_profissional"].setText("CFT")
        formulario.campos["registro_profissional"].setText("001234")
        formulario.campos["local_emissao"].setText("Fortaleza")
        formulario.descricao.setPlainText("Primeira linha\nSegunda linha")
        abas.setCurrentIndex(0)
        self.assertEqual(dialogo.resumo_medicao.text(), medicao)
        self.assertEqual(tabela.item(0, 9).text(), "Estrada Municipal")
        abas.setCurrentIndex(1)
        dados = formulario.dados()
        self.assertEqual(dados["denominacao"], "Sítio Lagoa")
        self.assertEqual(dados["conselho_profissional"], "CFT")
        self.assertEqual(dados["registro_profissional"], "001234")
        self.assertEqual(dados["local_emissao"], "Fortaleza")
        self.assertEqual(dados["descricao_complementar"], "Primeira linha\nSegunda linha")

    def test_campos_condicionais_e_padroes_documentais(self):
        _, dialogo = self._dialogo_com_camada()
        self.addCleanup(dialogo.close)
        dialogo.abas.setCurrentIndex(1)
        formulario = dialogo.aba_dados
        campos = formulario.campos

        def conferir_visibilidade(tipo):
            for layout, chave, tipo_campo in formulario._condicionais:
                self.assertEqual(campos[chave].isHidden(), tipo != tipo_campo)
                self.assertEqual(layout.labelForField(campos[chave]).isHidden(),
                                 tipo != tipo_campo)

        conferir_visibilidade("rural")
        campos["matriculas"].setText("  ")
        self.assertEqual(formulario.dados()["matriculas"], "Sem Matrícula")
        self.assertEqual(formulario.dados()["codigo_incra"], "Sem CCIR")
        self.assertEqual(formulario.dados()["municipio"], "")
        self.assertEqual(campos["codigo_incra"].text(), "")
        campos["codigo_incra"].setText("00123")
        campos["credenciamento_incra"].setText("ABC")
        formulario.tipo.setCurrentIndex(1)
        conferir_visibilidade("urbano")
        campos["inscricao_imobiliaria"].setText("00456")
        self.assertEqual(formulario.dados()["inscricao_imobiliaria"], "00456")
        self.assertNotIn("codigo_incra", formulario.dados())
        self.assertNotIn("credenciamento_incra", formulario.dados())
        formulario.tipo.setCurrentIndex(0)
        conferir_visibilidade("rural")
        campos["matriculas"].setText("10.001 e 10.002")
        self.assertEqual(formulario.dados()["matriculas"], "10.001 e 10.002")
        self.assertEqual(formulario.dados()["codigo_incra"], "00123")
        self.assertEqual(formulario.dados()["credenciamento_incra"], "ABC")
        self.assertNotIn("inscricao_imobiliaria", formulario.dados())
        formulario.tipo.setCurrentIndex(1)
        self.assertEqual(formulario.dados()["inscricao_imobiliaria"], "00456")

    def test_data_emissao_inicial_e_editavel(self):
        _, dialogo = self._dialogo_com_camada()
        self.addCleanup(dialogo.close)
        formulario = dialogo.aba_dados
        self.assertEqual(formulario.data_emissao.date(), QDate.currentDate())
        escolhida = QDate(2025, 7, 9)
        formulario.data_emissao.setDate(escolhida)
        dialogo.abas.setCurrentIndex(1)
        self.assertEqual(formulario.dados()["data_emissao"], escolhida.toPyDate())

    def test_html_rural_agrupamento_fechamento_utf8_e_sobrescrita(self):
        _, dialogo = self._dialogo_com_camada()
        self.addCleanup(dialogo.close)
        dialogo.aba_dados.campos["denominacao"].setText("Sítio <Lagoa> & Irmãos")
        dialogo.aba_dados.campos["local_emissao"].setText("Fortaleza")
        dialogo.aba_dados.data_emissao.setDate(QDate(2026, 3, 9))
        for chave, valor in (
            ("nome_tecnico", "José & Silva"), ("conselho_profissional", "CFT"),
            ("registro_profissional", "00123"), ("rt", "RT-42"),
            ("titulo_profissional", "Título interno"),
        ):
            dialogo.aba_dados.campos[chave].setText(valor)
        dialogo.aba_dados.descricao.setPlainText("Linha 1\n<script>linha 2</script>")
        for linha, nome in enumerate(("João & Filhos", " JOÃO  & FILHOS ", "", "João & Filhos")):
            dialogo.tabela.item(linha, 9).setText(nome)
        dialogo.abas.setCurrentIndex(2)
        aba = dialogo.aba_exportacao
        with diretorio_temporario_qgis() as pasta:
            destino = Path(pasta) / "memorial.html"
            aba.pasta.setText(pasta)
            aba.nome.setText("memorial")
            aba.gerar.click()
            html = destino.read_bytes().decode("utf-8")
            self.assertIn('<meta charset="UTF-8">', html)
            self.assertIn("Sítio &lt;Lagoa&gt; &amp; Irmãos", html)
            self.assertIn("Linha 1\n&lt;script&gt;linha 2&lt;/script&gt;", html)
            self.assertIn("Sem CCIR", html)
            self.assertIn("Sem Matrícula", html)
            self.assertNotIn("Inscrição imobiliária", html)
            self.assertNotIn("Comarca:", html)
            self.assertNotIn("data:image/", html)
            self.assertEqual(html.count("confrontando com <strong>João &amp; Filhos</strong>"), 2)
            self.assertEqual(html.count("Azimute Plano de "), 4)
            self.assertEqual(html.count('<p class="perimetro">'), 1)
            self.assertIn("até o vértice <strong>P-001</strong>", html)
            self.assertIn("ponto inicial da descrição deste perímetro.</p>", html)
            self.assertIn("<h1>MEMORIAL DESCRITIVO</h1>", html)
            self.assertIn("<table ", html)
            self.assertIn("Área (ha):", html)
            self.assertNotIn("<h2>", html)
            self.assertEqual(html.count("Sítio &lt;Lagoa&gt; &amp; Irmãos"), 1)
            self.assertIn("Fortaleza, 9 de março de 2026", html)
            self.assertIn("<div>JOSÉ &amp; SILVA</div>", html)
            self.assertIn("<div>00123 - CFT</div>", html)
            self.assertIn('<div class="rt">RT: RT-42</div>', html)
            self.assertNotIn("Título interno", html)
            self.assertIn("E " + dialogo.tabela.item(0, 1).text(), html)
            dialogo.aba_dados.campos["denominacao"].setText("Alterado")
            alvo = "geo_agrimensor.memorial_exportacao.QMessageBox.question"
            with patch(alvo, return_value=QMessageBox.No) as confirmar:
                aba.gerar.click()
            confirmar.assert_called_once()
            self.assertEqual(destino.read_bytes().decode("utf-8"), html)
            with patch(alvo, return_value=QMessageBox.Yes):
                aba.gerar.click()
            self.assertIn("Alterado", destino.read_text(encoding="utf-8"))
        self._clicar_vertice(dialogo, 2)
        dialogo.sentido.setCurrentIndex(1)
        conteudo = dialogo._preparar_documento()
        segmentos = [s for _, grupo in conteudo.grupos for s in grupo]
        self.assertEqual(segmentos[0].origem, dialogo.tabela.item(0, 0).text())
        self.assertIn(dialogo.tabela.item(0, 1).text(), segmentos[0].coordenadas)
        self.assertEqual(segmentos[0].azimute, dialogo.tabela.item(0, 6).text())
        self.assertEqual(segmentos[-1].destino, segmentos[0].origem)

    def test_html_urbano_logo_e_azimute_conforme_metodo_sem_recalcular(self):
        _, dialogo = self._dialogo_com_camada(z=True)
        self.addCleanup(dialogo.close)
        dialogo.aba_dados.tipo.setCurrentIndex(1)
        dialogo.aba_dados.campos["inscricao_imobiliaria"].setText("00053")
        dialogo.representacao.setCurrentIndex(1)
        dialogo.azimutes_exibidos.setCurrentIndex(0)
        dialogo.casas_distancia.setValue(3)
        with diretorio_temporario_qgis() as pasta:
            logo = Path(pasta) / "logo.png"
            imagem = QImage(8, 8, QImage.Format_RGB32)
            imagem.fill(Qt.blue)
            self.assertTrue(imagem.save(str(logo)))
            aba = dialogo.aba_exportacao
            aba.pasta.setText(pasta)
            aba.logo.setText(str(logo))
            for indice, metodo, azimute in (
                (0, "Cartesiano / UTM", "Azimute Plano"),
                (1, "Elipsoidal (GRS80)", "Azimute Verdadeiro"),
                (2, "SGL — Padrão INCRA", "Azimute Verdadeiro"),
            ):
                dialogo.metodo_calculo.setCurrentIndex(indice)
                aba.nome.setText(f"metodo_{indice}.html")
                with patch(
                    "geo_agrimensor.memorial_descritivo_dialog.calcular_medicao_elipsoidal",
                    side_effect=AssertionError("A exportação recalculou a geometria"),
                ):
                    aba.gerar_documento()
                html = (Path(pasta) / f"metodo_{indice}.html").read_text(encoding="utf-8")
                self.assertIn(metodo, html)
                self.assertEqual(html.count(f"{azimute} de "), 4)
                self.assertIn("Inscrição imobiliária:</strong> 00053", html)
                self.assertNotIn("Sem CCIR", html)
                self.assertIn("longitude ", html)
                self.assertIn(" e h ", html)
                self.assertIn("Área (m²):", html)
                self.assertNotIn("Área (ha):", html)
                self.assertIn("data:image/png;base64,", html)
                self.assertIn(dialogo.tabela.item(0, 8).text() + " m até o vértice", html)
            dialogo.incluir_altitudes.setChecked(False)
            self.assertNotIn(" e h ", renderizar_html(dialogo._preparar_documento()))

    def test_html_bloqueia_medicao_invalida(self):
        _, dialogo = self._dialogo_com_camada()
        self.addCleanup(dialogo.close)
        dialogo.metodo_calculo.setCurrentIndex(2)
        with diretorio_temporario_qgis() as pasta:
            aba = dialogo.aba_exportacao
            aba.pasta.setText(pasta)
            aba.gerar_documento()
            self.assertIn("medições válidas", aba.mensagem.text())
            self.assertEqual(list(Path(pasta).iterdir()), [])

    def test_edicao_individual_atribuicao_em_lote_sugestoes_e_limpeza(self):
        _, dialogo = self._dialogo_com_camada()
        self.addCleanup(dialogo.close)
        dialogo.show()
        tabela = dialogo.tabela
        self.assertFalse(tabela.item(0, 0).flags() & Qt.ItemIsEditable)
        primeiro = tabela.item(0, 9)
        self.assertTrue(primeiro.flags() & Qt.ItemIsEditable)
        tabela.setCurrentItem(primeiro)
        tabela.editItem(primeiro)
        editor = tabela.findChild(QLineEdit)
        self.assertIsNotNone(editor)
        editor.setText("João da Silva")
        QTest.keyClick(editor, Qt.Key_Return)
        APP.processEvents()
        self.assertEqual(primeiro.text(), "João da Silva")
        self.assertEqual(dialogo.nomes_confrontantes(), ["João da Silva"])
        for linha in (1, 3):
            tabela.selectionModel().select(
                tabela.model().index(linha, 0),
                QItemSelectionModel.Select | QItemSelectionModel.Rows,
            )
        with patch(
            "geo_agrimensor.memorial_descritivo_dialog.QInputDialog.getItem",
            return_value=("Estrada", True),
        ) as entrada:
            dialogo._atribuir_confrontantes()
        self.assertIn("João da Silva", entrada.call_args.args[3])
        self.assertEqual([tabela.item(i, 9).text() for i in (1, 3)], ["Estrada", "Estrada"])
        dialogo._limpar_confrontantes()
        self.assertTrue(all(not tabela.item(i, 9).text() for i in (1, 3)))
        self.assertIn("Estrada", dialogo.nomes_confrontantes())

    def test_confrontantes_seguem_segmentos_ao_mudar_apresentacao_e_ordem(self):
        _, dialogo = self._dialogo_com_camada(z=True)
        self.addCleanup(dialogo.close)
        tabela = dialogo.tabela
        for linha in range(4):
            tabela.item(linha, 9).setText(f"Nome {linha}")

        def associacoes():
            return {tabela.item(i, 9).data(Qt.UserRole): tabela.item(i, 9).text()
                    for i in range(tabela.rowCount())}

        originais = associacoes()
        self.assertEqual(len(originais), 4)
        dialogo.sentido.setCurrentIndex(1)
        self._clicar_vertice(dialogo, 2)
        dialogo.prefixo.setText("V")
        dialogo.numero_inicial.setValue(10)
        dialogo.metodo_calculo.setCurrentIndex(2)
        dialogo.representacao.setCurrentIndex(1)
        self.assertEqual(associacoes(), originais)
        self.assertEqual(
            [nome for nome, _ in dialogo.grupos_confrontantes()],
            [tabela.item(i, 9).text() for i in range(4)],
        )

    def test_geometria_editada_preserva_apenas_arestas_identicas_e_troca_limpa(self):
        camada, dialogo = self._dialogo_com_camada()
        self.addCleanup(dialogo.close)
        tabela = dialogo.tabela
        for linha in range(4):
            tabela.item(linha, 9).setText(f"Lado {linha}")
        camada.startEditing()
        editada = geometria_2d([
            (-38.59, -4.35), (-38.55, -4.35), (-38.55, -4.30), (-38.60, -4.30),
        ])
        camada.changeGeometry(next(camada.getFeatures()).id(), editada)
        self.assertEqual(sum(bool(tabela.item(i, 9).text()) for i in range(4)), 2)
        self.assertIn("perdidas nesta sessão: 2", dialogo.mensagem.text())
        outra_feicao = QgsFeature(camada.fields())
        outra_feicao.setGeometry(editada)
        self.assertTrue(camada.addFeature(outra_feicao))
        camada.selectByIds([outra_feicao.id()])
        self.assertTrue(all(not tabela.item(i, 9).text() for i in range(4)))
        self.assertIn("perdidas nesta sessão: 4", dialogo.mensagem.text())
        tabela.item(0, 9).setText("Novo confrontante")
        outra = criar_camada([editada], nome="Outra camada")
        QgsProject.instance().addMapLayer(outra)
        dialogo.camada.setLayer(outra)
        self.assertTrue(all(not tabela.item(i, 9).text() for i in range(4)))
        self.assertIn("perdidas nesta sessão: 5", dialogo.mensagem.text())
        self.assertEqual(dialogo.nomes_confrontantes(), [])

    def setUp(self):
        gc.collect()
        QgsProject.instance().clear()
        self.iface = IfaceFalsa()

    def tearDown(self):
        QgsProject.instance().clear()

    def _dialogo_com_camada(self, z=False):
        geometria = (
            geometria_z(
                [(-38.60, -4.35, 0), (-38.55, -4.35, -2), (-38.55, -4.30, 5), (-38.60, -4.30, 8)]
            )
            if z
            else geometria_2d(
                [(-38.60, -4.35), (-38.55, -4.35), (-38.55, -4.30), (-38.60, -4.30)]
            )
        )
        camada = criar_camada([geometria])
        QgsProject.instance().addMapLayer(camada)
        self.iface._ativa = camada
        return camada, MemorialDescritivoDialog(self.iface)

    def test_interface_inicial_tabela_segmentos_e_resumo(self):
        camada, dialogo = self._dialogo_com_camada()
        self.assertEqual(dialogo.tabela.rowCount(), 4)
        self.assertEqual(dialogo.tabela.item(0, 0).text(), "P-001")
        self.assertEqual(dialogo.tabela.item(3, 4).text(), "P-001")
        self.assertEqual(dialogo.tabela.item(3, 5).text(), "P-004/P-001")
        self.assertEqual(dialogo.resumo_vertices.text(), "4")
        self.assertEqual(dialogo.resumo_segmentos.text(), "4")
        self.assertIn("EPSG:31984", dialogo.resumo_src_utm.text())
        self.assertFalse(dialogo.incluir_altitudes.isEnabled())
        self.assertTrue(dialogo.tabela.isColumnHidden(3))
        dialogo.close()

    def test_resumo_cartografico_atualiza_sem_alterar_medicoes(self):
        camada, dialogo = self._dialogo_com_camada(z=True)
        self.addCleanup(dialogo.close)
        self.assertTrue(dialogo.resumo_cartografia.isHidden())
        dialogo.show()
        primeira = dialogo._convergencia
        for indice in range(3):
            dialogo.metodo_calculo.setCurrentIndex(indice)
            resumo = dialogo.resumo_medicao.text()
            fila = [dialogo.tabela.item(0, coluna).text() for coluna in (6, 7, 8)]
            dialogo.link_cartografia.linkActivated.emit("expandir")
            self.assertTrue(dialogo.resumo_cartografia.isVisible())
            self.assertIn("SIRGAS 2000 / GRS80", dialogo.resumo_cartografia.text())
            self.assertIn("Fuso 24 · Hemisfério Sul", dialogo.resumo_cartografia.text())
            self.assertIn("0,9996", dialogo.resumo_cartografia.text())
            self.assertIs(dialogo._convergencia, primeira)
            self.assertEqual(dialogo.resumo_medicao.text(), resumo)
            self.assertEqual(
                [dialogo.tabela.item(0, coluna).text() for coluna in (6, 7, 8)], fila
            )
            dialogo.link_cartografia.linkActivated.emit("recolher")
        camada.startEditing()
        camada.changeGeometry(next(camada.getFeatures()).id(), geometria_z([
            (-39.5, -4.35, 0), (-39.45, -4.35, -2),
            (-39.45, -4.30, 5), (-39.5, -4.30, 8),
        ]))
        self.assertLess(primeira.graus, 0)
        self.assertGreater(dialogo._convergencia.graus, 0)
        self.assertIn(
            formatar_convergencia_gms(dialogo._convergencia.graus),
            dialogo.resumo_cartografia.text(),
        )

    def test_apresentacao_reutiliza_resultados_e_edicao_atualiza_medicao(self):
        camada, dialogo = self._dialogo_com_camada(z=True)
        self.addCleanup(dialogo.close)
        tabela = dialogo.tabela
        self.assertEqual(tabela.columnCount(), 10)
        self.assertEqual(
            [dialogo.casas_azimute.value(), dialogo.casas_distancia.value(),
             dialogo.casas_area_m2.value(), dialogo.casas_area_ha.value()],
            [2, 2, 2, 4],
        )
        ultimo = tabela.rowCount() - 1
        distancia = tabela.item(ultimo, 8).text()
        resumo = dialogo.resumo_medicao.text()
        with patch(
            "geo_agrimensor.memorial_descritivo_dialog.calcular_medicao_cartesiana",
            wraps=calcular_medicao_cartesiana,
        ) as calcular:
            dialogo.representacao.setCurrentIndex(1)
            dialogo.incluir_altitudes.setChecked(False)
            self.assertEqual(tabela.item(ultimo, 8).text(), distancia)
            self.assertEqual(dialogo.resumo_medicao.text(), resumo)
            dialogo.casas_distancia.setValue(3)
            self.assertRegex(tabela.item(ultimo, 8).text(), r",\d{3}$")
            self.assertRegex(dialogo.resumo_medicao.text(), r",\d{3} m$")
            dialogo.casas_azimute.setValue(0)
            self.assertRegex(tabela.item(ultimo, 6).text(), r"'\d{2}" + '"$')
            dialogo.casas_area_ha.setValue(1)
            self.assertRegex(dialogo.resumo_medicao.text(), r",\d ha\)")
            dialogo.prefixo.setText("V")
            calcular.assert_not_called()
            dialogo.sentido.setCurrentIndex(1)
            calcular.assert_called_once()
            antes = dialogo.resumo_medicao.text()
            camada.startEditing()
            camada.changeGeometry(
                next(camada.getFeatures()).id(),
                geometria_z([(-38.6, -4.35, 0), (-38.5, -4.35, 0),
                             (-38.5, -4.30, 0), (-38.6, -4.30, 0)]),
            )
            self.assertEqual(calcular.call_count, 2)
            self.assertNotEqual(dialogo.resumo_medicao.text(), antes)

    def test_metodo_e_colunas_de_azimute_sao_independentes(self):
        camada, dialogo = self._dialogo_com_camada()
        self.addCleanup(dialogo.close)
        tabela = dialogo.tabela
        projeto = QgsProject.instance()
        projeto.setEllipsoid("NONE")
        antes = next(camada.getFeatures()).geometry().asWkt()
        self.assertEqual(dialogo.metodo_calculo.currentData(), "utm")
        self.assertEqual(dialogo.azimutes_exibidos.currentData(), "ambos")
        self.assertFalse(tabela.isColumnHidden(6))
        self.assertFalse(tabela.isColumnHidden(7))
        distancia_utm = tabela.item(0, 8).text()
        azimutes = [tabela.item(0, i).text() for i in (6, 7)]
        dialogo.metodo_calculo.setCurrentIndex(1)
        distancia_elip = tabela.item(0, 8).text()
        self.assertNotEqual(distancia_utm, distancia_elip)
        self.assertIn("GRS80", dialogo.resumo_medicao.text())
        self.assertEqual([tabela.item(0, i).text() for i in (6, 7)], azimutes)
        dialogo.azimutes_exibidos.setCurrentIndex(0)
        self.assertTrue(tabela.isColumnHidden(7))
        dialogo.azimutes_exibidos.setCurrentIndex(1)
        self.assertTrue(tabela.isColumnHidden(6))
        self.assertFalse(tabela.isColumnHidden(7))
        dialogo.representacao.setCurrentIndex(1)
        self.assertEqual(tabela.item(0, 8).text(), distancia_elip)
        dialogo.metodo_calculo.setCurrentIndex(0)
        self.assertEqual(tabela.item(0, 8).text(), distancia_utm)
        self.assertEqual(next(camada.getFeatures()).geometry().asWkt(), antes)

    def test_sgl_alternancia_exibicao_de_z_e_limpeza_ao_trocar_para_2d(self):
        camada, dialogo = self._dialogo_com_camada(z=True)
        self.addCleanup(dialogo.close)
        tabela = dialogo.tabela
        azimutes = [tabela.item(0, i).text() for i in (6, 7)]
        resumos = []
        for indice in (0, 1, 2):
            dialogo.metodo_calculo.setCurrentIndex(indice)
            resumos.append(dialogo.resumo_medicao.text().split("|", 1)[1])
            self.assertEqual([tabela.item(0, i).text() for i in (6, 7)], azimutes)
        self.assertEqual(len(set(resumos)), 3)
        distancia = tabela.item(0, 8).text()
        dialogo.incluir_altitudes.setChecked(False)
        self.assertTrue(tabela.isColumnHidden(3))
        self.assertEqual(tabela.item(0, 8).text(), distancia)
        self.assertTrue(dialogo.resumo_medicao.text().endswith(resumos[-1]))
        plano = criar_camada([geometria_2d([
            (-38.60, -4.35), (-38.55, -4.35), (-38.55, -4.30), (-38.60, -4.30)
        ])], nome="Imóvel 2D")
        QgsProject.instance().addMapLayer(plano)
        dialogo.camada.setLayer(plano)
        self.assertEqual(tabela.rowCount(), 0)
        self.assertEqual(dialogo.resumo_medicao.text(), "—")
        self.assertIn("altitudes elipsoidais", dialogo.mensagem.text())
        for indice in (0, 1):
            dialogo.metodo_calculo.setCurrentIndex(indice)
            self.assertEqual(tabela.rowCount(), 4)
            self.assertNotEqual(dialogo.resumo_medicao.text(), "—")

    def test_atualizacao_imediata_identificacao_inicio_sentido_e_gms(self):
        _, dialogo = self._dialogo_com_camada()
        dialogo.prefixo.setText("V")
        dialogo.numero_inicial.setValue(10)
        dialogo.digitos.setValue(2)
        self.assertEqual(dialogo.tabela.item(0, 0).text(), "V10")
        self._clicar_vertice(dialogo, 1)
        self.assertEqual(dialogo.tabela.item(0, 0).data(256), 1)
        primeiro = dialogo.tabela.item(0, 0).data(256)
        dialogo.sentido.setCurrentIndex(1)
        self.assertEqual(dialogo.tabela.item(0, 0).data(256), primeiro)
        dialogo.representacao.setCurrentIndex(1)
        self.assertEqual(dialogo.tabela.horizontalHeaderItem(1).text(), "Longitude")
        self.assertIn("°", dialogo.tabela.item(0, 1).text())
        self.assertFalse(dialogo.casas_utm.isVisible())
        dialogo.close()

    def test_polygonz_altitude_pode_ser_ocultada_sem_perder_valor(self):
        _, dialogo = self._dialogo_com_camada(z=True)
        self.assertTrue(dialogo.incluir_altitudes.isEnabled())
        self.assertEqual(dialogo.tabela.item(0, 3).text(), "8,00")
        valores = [v.z for v in dialogo._vertices]
        dialogo.incluir_altitudes.setChecked(False)
        self.assertTrue(dialogo.tabela.isColumnHidden(3))
        self.assertEqual([v.z for v in dialogo._vertices], valores)
        dialogo.close()

    def test_edicao_geometrica_atualiza_e_remocao_limpa_dados(self):
        camada, dialogo = self._dialogo_com_camada()
        feicao = next(camada.getFeatures())
        nova = geometria_2d(
            [(-38.60, -4.35), (-38.55, -4.35), (-38.52, -4.32), (-38.55, -4.30), (-38.60, -4.30)]
        )
        camada.startEditing()
        camada.changeGeometry(feicao.id(), nova)
        self.assertEqual(dialogo.tabela.rowCount(), 5)
        camada.deleteFeature(feicao.id())
        self.assertEqual(dialogo.tabela.rowCount(), 0)
        self.assertIn("removida", dialogo.mensagem.text())
        camada.rollBack()
        dialogo.close()

    def test_remocao_da_camada_invalida_o_resultado(self):
        camada, dialogo = self._dialogo_com_camada()
        self.assertEqual(dialogo.tabela.rowCount(), 4)
        QgsProject.instance().removeMapLayer(camada.id())
        self.assertEqual(dialogo.tabela.rowCount(), 0)
        self.assertIn("removida do projeto", dialogo.mensagem.text())
        dialogo.close()

    def test_registro_sexta_ferramenta_dialogo_unico_e_remocao(self):
        camada = criar_camada(
            [geometria_2d([(-38.6, -4.3), (-38.5, -4.3), (-38.5, -4.2), (-38.6, -4.2)])]
        )
        QgsProject.instance().addMapLayer(camada)
        self.iface._ativa = camada
        plugin = GeoAgrimensorPlugin(self.iface)
        plugin.initGui()
        try:
            self.assertEqual(
                plugin.toolbar.actions()[-1].objectName(),
                "GeoAgrimensorMemorialDescritivoAction",
            )
            self.assertIs(plugin.menu_geotools.actions()[-1], plugin.action_memorial_descritivo)
            plugin.action_memorial_descritivo.trigger()
            primeiro = plugin.memorial_descritivo_dialog
            plugin.action_memorial_descritivo.trigger()
            self.assertIs(plugin.memorial_descritivo_dialog, primeiro)
            algoritmo = QgsApplication.processingRegistry().algorithmById(
                "geo_agrimensor:memorial_descritivo"
            )
            self.assertIsNotNone(algoritmo)
            self.assertEqual(algoritmo.group(), "GeoTools")
            self.assertTrue(
                algoritmo.flags() & algoritmo.FlagNoThreading
            )
        finally:
            dialogo = plugin.memorial_descritivo_dialog
            plugin.unload()
        self.assertIsNone(plugin.action_memorial_descritivo)
        self.assertIsNone(plugin.memorial_descritivo_dialog)
        self.assertFalse(dialogo.isVisible())
        self.assertIsNone(
            QgsApplication.processingRegistry().algorithmById(
                "geo_agrimensor:memorial_descritivo"
            )
        )

    def test_algoritmo_processing_abre_mesma_interface(self):
        chamadas = []
        algoritmo = MemorialDescritivoAlgorithm(lambda: chamadas.append(True))
        algoritmo.initAlgorithm()
        resultado = algoritmo.processAlgorithm({}, None, type("F", (), {"pushInfo": lambda self, texto: None})())
        self.assertEqual(resultado, {})
        self.assertEqual(chamadas, [True])


if __name__ == "__main__":
    unittest.main(verbosity=2)
