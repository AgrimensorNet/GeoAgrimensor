"""Núcleo autoral do método SGL definido no Manual Técnico do INCRA."""

from dataclasses import dataclass
import math

from qgis.core import (
    QgsCoordinateReferenceSystem,
    QgsCoordinateTransform,
    QgsCsException,
    QgsGeometry,
    QgsPointXY,
    QgsProject,
    QgsWkbTypes,
    Qgis,
)


A_GRS80 = 6378137.0
INV_F_GRS80 = 298.257222101
F_GRS80 = 1.0 / INV_F_GRS80
E2_GRS80 = F_GRS80 * (2.0 - F_GRS80)


class ErroMedicaoSgl(Exception):
    """Erro técnico ou de validação do cálculo SGL."""


@dataclass(frozen=True)
class ResultadoSgl:
    area_m2: float = None
    distancia_m: float = None
    origem_geocentrica: tuple = ()
    distancias_segmentos_m: tuple[float, ...] = ()


def geodesica_para_geocentrica(latitude, longitude, altura):
    """Converte SIRGAS 2000 geodésico para cartesiano geocêntrico (GRS80)."""
    valores = (latitude, longitude, altura)
    if not all(math.isfinite(v) for v in valores):
        raise ErroMedicaoSgl("Coordenada geodésica ou altura não finita.")
    if not -90.0 <= latitude <= 90.0 or not -180.0 <= longitude <= 180.0:
        raise ErroMedicaoSgl("Coordenada geodésica fora do domínio.")
    phi = math.radians(latitude)
    lam = math.radians(longitude)
    sen_phi = math.sin(phi)
    n = A_GRS80 / math.sqrt(1.0 - E2_GRS80 * sen_phi * sen_phi)
    x = (n + altura) * math.cos(phi) * math.cos(lam)
    y = (n + altura) * math.cos(phi) * math.sin(lam)
    z = (n * (1.0 - E2_GRS80) + altura) * sen_phi
    return x, y, z


def geocentrica_para_geodesica(x, y, z):
    """Obtém latitude, longitude e altura GRS80 para definir a origem do SGL."""
    if not all(math.isfinite(v) for v in (x, y, z)):
        raise ErroMedicaoSgl("Coordenada geocêntrica não finita.")
    p = math.hypot(x, y)
    if p == 0.0 and z == 0.0:
        raise ErroMedicaoSgl("Origem geocêntrica inválida.")
    lam = math.atan2(y, x)
    phi = math.atan2(z, p * (1.0 - E2_GRS80))
    altura = 0.0
    for _ in range(15):
        sen_phi = math.sin(phi)
        n = A_GRS80 / math.sqrt(1.0 - E2_GRS80 * sen_phi * sen_phi)
        cos_phi = math.cos(phi)
        altura = p / cos_phi - n if abs(cos_phi) > 1e-15 else z / sen_phi - n * (1.0 - E2_GRS80)
        novo = math.atan2(z, p * (1.0 - E2_GRS80 * n / (n + altura)))
        if abs(novo - phi) < 1e-14:
            phi = novo
            break
        phi = novo
    return math.degrees(phi), math.degrees(lam), altura


def geocentrica_para_local(ponto, origem):
    """Aplica a matriz oficial do item 3.8.1 do Manual Técnico."""
    x0, y0, z0 = origem
    phi0_graus, lam0_graus, _ = geocentrica_para_geodesica(x0, y0, z0)
    phi0 = math.radians(phi0_graus)
    lam0 = math.radians(lam0_graus)
    dx, dy, dz = ponto[0] - x0, ponto[1] - y0, ponto[2] - z0
    e = -math.sin(lam0) * dx + math.cos(lam0) * dy
    n = (
        -math.sin(phi0) * math.cos(lam0) * dx
        - math.sin(phi0) * math.sin(lam0) * dy
        + math.cos(phi0) * dz
    )
    u = (
        math.cos(phi0) * math.cos(lam0) * dx
        + math.cos(phi0) * math.sin(lam0) * dy
        + math.sin(phi0) * dz
    )
    return e, n, u


def distancia_horizontal(ponto_a, ponto_b, altura_a, altura_b):
    """Equação oficial do item 3.8.4, sem arredondamentos intermediários."""
    espacial2 = sum((a - b) ** 2 for a, b in zip(ponto_a, ponto_b))
    horizontal2 = espacial2 - (altura_a - altura_b) ** 2
    tolerancia = max(1.0, espacial2) * 1e-13
    if horizontal2 < -tolerancia:
        raise ErroMedicaoSgl("Distância horizontal numericamente inválida.")
    return math.sqrt(max(0.0, horizontal2))


def _aneis_geometria(geometria):
    tipo = QgsWkbTypes.geometryType(geometria.wkbType())
    abstrata = geometria.constGet()
    geometrias = (
        [abstrata.geometryN(i) for i in range(abstrata.numGeometries())]
        if geometria.isMultipart()
        else [abstrata]
    )
    if tipo == QgsWkbTypes.PolygonGeometry:
        partes = []
        for poligono in geometrias:
            aneis = [list(poligono.exteriorRing().points())]
            aneis.extend(
                list(poligono.interiorRing(i).points())
                for i in range(poligono.numInteriorRings())
            )
            partes.append(aneis)
        return partes, True
    if tipo == QgsWkbTypes.LineGeometry:
        return [[list(linha.points())] for linha in geometrias], False
    raise ErroMedicaoSgl("Somente linhas e polígonos podem ser medidos em SGL.")


def _pontos_sirgas(geometria, crs_origem, contexto, origem_altura, altura_constante):
    if not crs_origem.isValid():
        raise ErroMedicaoSgl("SRC de origem inválido para medição SGL.")
    if crs_origem.type() in {
        Qgis.CrsType.Unknown,
        Qgis.CrsType.Geocentric,
        Qgis.CrsType.Vertical,
        Qgis.CrsType.Temporal,
    }:
        raise ErroMedicaoSgl("SRC incompatível com transformação horizontal SGL.")
    destino = QgsCoordinateReferenceSystem("EPSG:4674")
    transformacao = QgsCoordinateTransform(crs_origem, destino, contexto)
    estrutura, poligono = _aneis_geometria(geometria)
    resultado = []
    try:
        for parte in estrutura:
            aneis = []
            for anel in parte:
                pontos = []
                for ponto in anel:
                    convertido = transformacao.transform(QgsPointXY(ponto.x(), ponto.y()))
                    if origem_altura == "z":
                        altura = ponto.z()
                        if not QgsWkbTypes.hasZ(geometria.wkbType()) or not math.isfinite(altura):
                            raise ErroMedicaoSgl(
                                "O método SGL requer geometrias com alturas "
                                "elipsoidais nos vértices."
                            )
                    else:
                        altura = altura_constante
                    if not all(math.isfinite(v) for v in (convertido.x(), convertido.y(), altura)):
                        if not math.isfinite(altura):
                            raise ErroMedicaoSgl(
                                "O método SGL requer geometrias com alturas "
                                "elipsoidais nos vértices."
                            )
                        raise ErroMedicaoSgl("Coordenada horizontal não finita.")
                    geo = geodesica_para_geocentrica(convertido.y(), convertido.x(), altura)
                    pontos.append((geo, altura))
                aneis.append(pontos)
            resultado.append(aneis)
    except QgsCsException as erro:
        raise ErroMedicaoSgl("Falha ao transformar coordenadas horizontais para SIRGAS 2000.") from erro
    return resultado, poligono


def medir_geometria_sgl(
    geometria,
    crs_origem,
    grandeza,
    origem_altura="z",
    altura_constante=None,
    contexto=None,
    *,
    detalhar_segmentos=False,
):
    """Mede uma geometria com uma única origem SGL para todas as partes/anéis."""
    if geometria is None or geometria.isNull() or geometria.isEmpty():
        raise ErroMedicaoSgl("Geometria vazia para medição SGL.")
    if not geometria.isGeosValid():
        raise ErroMedicaoSgl("Geometria inválida para medição SGL.")
    if origem_altura not in {"z", "constante"}:
        raise ErroMedicaoSgl("Origem da altura elipsoidal inválida.")
    if origem_altura == "constante" and (
        altura_constante is None or not math.isfinite(float(altura_constante))
    ):
        raise ErroMedicaoSgl("Informe uma altura elipsoidal constante válida.")
    estrutura, poligono = _pontos_sirgas(
        geometria,
        crs_origem,
        contexto or QgsProject.instance().transformContext(),
        origem_altura,
        float(altura_constante) if altura_constante is not None else None,
    )
    vertices = [item[0] for parte in estrutura for anel in parte for item in anel[:-1] or anel]
    if not vertices:
        raise ErroMedicaoSgl("Geometria sem vértices válidos para medição SGL.")
    origem = tuple(sum(p[i] for p in vertices) / len(vertices) for i in range(3))

    distancias_segmentos = ()
    if grandeza == "area":
        if not poligono:
            raise ErroMedicaoSgl("Área SGL exige geometria poligonal.")
        area_total = 0.0
        for parte in estrutura:
            for indice, anel in enumerate(parte):
                locais = [geocentrica_para_local(item[0], origem) for item in anel]
                area = abs(sum(
                    locais[i][0] * locais[i + 1][1] - locais[i + 1][0] * locais[i][1]
                    for i in range(len(locais) - 1)
                ) / 2.0)
                area_total += area if indice == 0 else -area
        valor = area_total
    elif grandeza in {"perim", "comp"}:
        distancias = (
            distancia_horizontal(a[0], b[0], a[1], b[1])
            for parte in estrutura
            for anel in parte
            for a, b in zip(anel, anel[1:])
        )
        if detalhar_segmentos:
            distancias_segmentos = tuple(distancias)
            distancias = distancias_segmentos
        valor = sum(distancias)
    else:
        raise ErroMedicaoSgl("Grandeza SGL inválida.")
    if not math.isfinite(valor) or valor < 0.0:
        raise ErroMedicaoSgl("Resultado SGL inválido.")
    return ResultadoSgl(
        valor if grandeza == "area" else None,
        valor if grandeza != "area" else None,
        origem,
        distancias_segmentos,
    )
