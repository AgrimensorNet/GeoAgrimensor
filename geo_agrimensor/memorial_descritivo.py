"""Núcleo geométrico e cartográfico do Memorial Descritivo."""

from dataclasses import dataclass
from decimal import Decimal, ROUND_HALF_UP
from itertools import islice
import math

from qgis.core import (
    QgsCoordinateReferenceSystem,
    QgsCoordinateTransform,
    QgsCsException,
    QgsGeometry,
    QgsLineString,
    QgsPoint,
    QgsPointXY,
    QgsPolygon,
    QgsProject,
    QgsWkbTypes,
)

from .medir_camadas import (
    ErroMedicaoCamadas,
    converter_area,
    criar_medidor_elipsoidal,
    medir_poligono_cartesiano,
)
from .medir_camadas_sgl import ErroMedicaoSgl, medir_geometria_sgl
from .utm_crs import (
    ErroDefinicaoSrcUtm,
    identificar_fuso_hemisferio,
    obter_src_sirgas_utm,
)


SIRGAS_2000_GEOGRAFICO = "EPSG:4674"


class ErroMemorialDescritivo(Exception):
    """Erro esperado de entrada ou transformação do Memorial Descritivo."""


@dataclass(frozen=True)
class VerticeMemorial:
    """Um vértice preservado na geometria original e nas apresentações."""

    indice_original: int
    x: float
    y: float
    z: float | None
    longitude: float | None = None
    latitude: float | None = None
    este: float | None = None
    norte: float | None = None


@dataclass(frozen=True)
class ReferenciasMemorial:
    geografico: QgsCoordinateReferenceSystem
    utm: QgsCoordinateReferenceSystem
    fuso: int
    hemisferio: str

    # Parâmetros fixos dos SRCs SIRGAS 2000 / UTM aceitos pelo Memorial.
    sistema_geodesico = "SIRGAS 2000"
    elipsoide = "GRS80"
    projecao = "UTM (Transversa de Mercator)"
    fator_escala_meridiano_central = 0.9996

    @property
    def meridiano_central_graus(self):
        return 6 * self.fuso - 183


@dataclass(frozen=True)
class ConvergenciaMemorial:
    longitude_centroide: float
    latitude_centroide: float
    graus: float


def _pontos_anel_externo(geometria):
    poligono = geometria.constGet()
    if poligono is None or poligono.exteriorRing() is None:
        raise ErroMemorialDescritivo("O polígono não possui perímetro externo.")
    if poligono.numInteriorRings() > 0:
        raise ErroMemorialDescritivo(
            "Polígonos com anéis internos não são suportados nesta etapa."
        )
    return list(poligono.exteriorRing().points())


def extrair_vertices(geometria):
    """Valida Polygon/PolygonZ simples e devolve o anel sem o fecho duplicado."""
    if not isinstance(geometria, QgsGeometry) or geometria.isNull() or geometria.isEmpty():
        raise ErroMemorialDescritivo("A geometria está vazia.")
    tipo = geometria.wkbType()
    if QgsWkbTypes.isMultiType(tipo):
        raise ErroMemorialDescritivo(
            "Multipolígonos, inclusive com partes desconectadas, não são suportados."
        )
    if tipo not in (QgsWkbTypes.Polygon, QgsWkbTypes.PolygonZ):
        if QgsWkbTypes.isCurvedType(tipo):
            raise ErroMemorialDescritivo("Geometrias curvas não são suportadas.")
        raise ErroMemorialDescritivo("A geometria deve ser Polygon ou PolygonZ.")
    if not geometria.isGeosValid():
        raise ErroMemorialDescritivo(
            "O polígono é inválido. Corrija a geometria na camada de origem."
        )
    if not math.isfinite(geometria.area()) or geometria.area() <= 0:
        raise ErroMemorialDescritivo("O polígono deve possuir área positiva.")

    pontos = _pontos_anel_externo(geometria)
    if len(pontos) >= 2 and pontos[0].x() == pontos[-1].x() and pontos[0].y() == pontos[-1].y():
        pontos.pop()
    if len(pontos) < 3:
        raise ErroMemorialDescritivo("O perímetro deve possuir ao menos três vértices.")

    possui_z = QgsWkbTypes.hasZ(tipo)
    vertices = []
    for indice, ponto in enumerate(pontos):
        coordenadas = (ponto.x(), ponto.y())
        if not all(math.isfinite(valor) for valor in coordenadas):
            raise ErroMemorialDescritivo("O polígono possui coordenadas não finitas.")
        z = ponto.z() if possui_z else None
        seguinte = pontos[(indice + 1) % len(pontos)]
        if ponto.x() == seguinte.x() and ponto.y() == seguinte.y():
            raise ErroMemorialDescritivo(
                f"O segmento após o vértice {indice + 1} é degenerado."
            )
        vertices.append(VerticeMemorial(indice, ponto.x(), ponto.y(), z))
    return tuple(vertices)


def _transformar(vertices, origem, destino, contexto):
    if not origem.isValid():
        raise ErroMemorialDescritivo("O SRC original da camada é inválido.")
    try:
        transformacao = QgsCoordinateTransform(origem, destino, contexto)
        pontos = tuple(
            transformacao.transform(QgsPointXY(v.x, v.y)) for v in vertices
        )
        if not all(
            math.isfinite(ponto.x()) and math.isfinite(ponto.y())
            for ponto in pontos
        ):
            raise QgsCsException("A transformação produziu coordenadas não finitas.")
        return pontos
    except Exception as erro:
        raise ErroMemorialDescritivo(
            f"Não foi possível transformar as coordenadas de {origem.authid()} "
            f"para {destino.authid()}."
        ) from erro


def transformar_para_sirgas(vertices, crs_origem, contexto=None):
    """Transforma horizontalmente para SIRGAS 2000 geográfico e UTM adequado."""
    if not vertices:
        raise ErroMemorialDescritivo("Não há vértices para transformar.")
    contexto = contexto or QgsProject.instance().transformContext()
    geografico = QgsCoordinateReferenceSystem(SIRGAS_2000_GEOGRAFICO)
    if not geografico.isValid():
        raise ErroMemorialDescritivo("O SRC SIRGAS 2000 (EPSG:4674) não está disponível.")
    pontos_geo = _transformar(vertices, crs_origem, geografico, contexto)
    try:
        fusos = {
            identificar_fuso_hemisferio(ponto.x(), ponto.y())
            for ponto in pontos_geo
        }
        if len(fusos) != 1:
            raise ErroMemorialDescritivo(
                "O perímetro abrange fusos ou hemisférios UTM diferentes."
            )
        fuso, hemisferio = next(iter(fusos))
        utm = obter_src_sirgas_utm(fuso, hemisferio)
    except ErroDefinicaoSrcUtm as erro:
        raise ErroMemorialDescritivo(str(erro)) from erro
    pontos_utm = _transformar(vertices, crs_origem, utm, contexto)
    completos = tuple(
        VerticeMemorial(
            v.indice_original, v.x, v.y, v.z,
            geo.x(), geo.y(), plano.x(), plano.y(),
        )
        for v, geo, plano in zip(vertices, pontos_geo, pontos_utm)
    )
    return completos, ReferenciasMemorial(geografico, utm, fuso, hemisferio)


def area_assinada_plana(vertices):
    origem_este = vertices[0].este
    origem_norte = vertices[0].norte
    return sum(
        (vertices[i].este - origem_este)
        * (vertices[(i + 1) % len(vertices)].norte - origem_norte)
        - (vertices[(i + 1) % len(vertices)].este - origem_este)
        * (vertices[i].norte - origem_norte)
        for i in range(len(vertices))
    ) / 2.0


def calcular_convergencia_meridiana(vertices, referencias, contexto=None):
    """Avalia a convergência PROJ no centroide calculado no plano UTM."""
    pontos = [QgsPointXY(v.este, v.norte) for v in vertices]
    if len(pontos) < 3:
        raise ErroMemorialDescritivo("Não foi possível determinar o centroide UTM.")
    centroide = QgsGeometry.fromPolygonXY([pontos + [pontos[0]]]).centroid()
    if centroide.isEmpty():
        raise ErroMemorialDescritivo("Não foi possível determinar o centroide UTM.")
    try:
        inversa = QgsCoordinateTransform(
            referencias.utm, referencias.geografico,
            contexto or QgsProject.instance().transformContext(),
        )
        geo = inversa.transform(centroide.asPoint())
        fatores = referencias.utm.factors(QgsPoint(geo.x(), geo.y()))
    except QgsCsException as erro:
        raise ErroMemorialDescritivo("Falha na transformação do centroide UTM.") from erro
    # Convenção PROJ: positiva a leste do meridiano central no hemisfério norte.
    graus = fatores.meridianConvergence()
    if not fatores.isValid() or not math.isfinite(graus):
        raise ErroMemorialDescritivo("Convergência meridiana indisponível no centroide.")
    return ConvergenciaMemorial(geo.x(), geo.y(), graus)


def ordenar_vertices(vertices, inicio="norte", sentido="horario", indice_escolhido=None):
    """Rotaciona e orienta o anel sem mudar suas ligações topológicas."""
    if not vertices:
        raise ErroMemorialDescritivo("Não há vértices para ordenar.")
    if inicio == "original":
        posicao = 0
    elif inicio == "escolher":
        if indice_escolhido is None or not 0 <= indice_escolhido < len(vertices):
            raise ErroMemorialDescritivo("Escolha um vértice inicial válido.")
        posicao = indice_escolhido
    elif inicio == "norte":
        # Empate: vértice mais a oeste; persistindo, a ordem original.
        posicao = min(
            range(len(vertices)),
            key=lambda i: (-vertices[i].latitude, vertices[i].longitude, i),
        )
    else:
        raise ErroMemorialDescritivo("Modo de vértice inicial desconhecido.")

    ordenados = list(vertices[posicao:]) + list(vertices[:posicao])
    horario_atual = area_assinada_plana(ordenados) < 0
    horario_desejado = sentido == "horario"
    if sentido not in ("horario", "anti_horario"):
        raise ErroMemorialDescritivo("Sentido de descrição desconhecido.")
    if horario_atual != horario_desejado:
        ordenados = [ordenados[0]] + list(reversed(ordenados[1:]))
    return tuple(ordenados)


@dataclass(frozen=True)
class MedicaoMemorial:
    segmentos: tuple[tuple[float, float], ...]  # (azimute em graus, distância em m)
    area_m2: float
    area_ha: float
    perimetro_m: float


@dataclass(frozen=True)
class MedicaoSglMemorial:
    distancias_m: tuple[float, ...]
    area_m2: float
    area_ha: float
    perimetro_m: float


def possui_altitudes_validas(vertices):
    return bool(vertices) and all(v.z is not None and math.isfinite(v.z) for v in vertices)


def calcular_medicao_sgl(vertices, contexto=None):
    """Mede o anel em SGL com as altitudes elipsoidais originais."""
    if not possui_altitudes_validas(vertices):
        raise ErroMemorialDescritivo(
            "O método SGL exige altitudes elipsoidais finitas, em metros, em todos os vértices."
        )
    pontos = [QgsPoint(v.longitude, v.latitude, v.z) for v in vertices]
    poligono = QgsPolygon()
    poligono.setExteriorRing(QgsLineString(pontos + [pontos[0]]))
    geometria = QgsGeometry(poligono)
    crs = QgsCoordinateReferenceSystem(SIRGAS_2000_GEOGRAFICO)
    try:
        area = medir_geometria_sgl(geometria, crs, "area", contexto=contexto).area_m2
        perimetro = medir_geometria_sgl(
            geometria, crs, "perim", contexto=contexto, detalhar_segmentos=True
        )
    except ErroMedicaoSgl as erro:
        raise ErroMemorialDescritivo(str(erro)) from erro
    return MedicaoSglMemorial(
        perimetro.distancias_segmentos_m, area, converter_area(area, "ha"),
        perimetro.distancia_m,
    )


def calcular_medicao_cartesiana(vertices):
    """Mede a sequência orientada usando apenas as coordenadas UTM horizontais."""
    pontos = [QgsPointXY(v.este, v.norte) for v in vertices]
    if len(pontos) < 3:
        raise ErroMemorialDescritivo("O perímetro deve possuir ao menos três vértices.")
    fechados = pontos + [pontos[0]]
    segmentos = []
    for inicio, fim in zip(fechados, fechados[1:]):
        delta_e = fim.x() - inicio.x()
        delta_n = fim.y() - inicio.y()
        distancia = math.hypot(delta_e, delta_n)
        if not math.isfinite(distancia) or distancia == 0:
            raise ErroMemorialDescritivo("O perímetro possui segmento inválido em UTM.")
        segmentos.append((_normalizar_azimute(math.atan2(delta_e, delta_n)), distancia))
    area, perimetro = medir_poligono_cartesiano(QgsGeometry.fromPolygonXY([fechados]))
    if not math.isfinite(area) or area <= 0 or not math.isfinite(perimetro):
        raise ErroMemorialDescritivo("A área ou o perímetro em UTM é inválido.")
    return MedicaoMemorial(
        tuple(segmentos), area, converter_area(area, "ha"), perimetro
    )


def _normalizar_azimute(radianos):
    azimute = math.degrees(radianos) % 360.0
    return 0.0 if azimute == 360.0 else azimute


def calcular_medicao_elipsoidal(vertices, contexto=None):
    """Mede o anel em SIRGAS 2000 e resolve cada segmento direcionado em GRS80."""
    pontos = [QgsPointXY(v.longitude, v.latitude) for v in vertices]
    if len(pontos) < 3:
        raise ErroMemorialDescritivo("O perímetro deve possuir ao menos três vértices.")
    fechados = pontos + [pontos[0]]
    poligono = QgsGeometry.fromPolygonXY([fechados])
    try:
        medidor = criar_medidor_elipsoidal(
            QgsCoordinateReferenceSystem(SIRGAS_2000_GEOGRAFICO), contexto
        )
        area = medidor.measureArea(poligono)
        perimetro = medidor.measurePerimeter(poligono)
        segmentos = []
        for inicio, fim in zip(fechados, fechados[1:]):
            distancia = medidor.measureLine(inicio, fim)
            azimute = medidor.bearing(inicio, fim)
            if not math.isfinite(distancia) or distancia <= 0 or not math.isfinite(azimute):
                raise ErroMemorialDescritivo("O perímetro possui segmento geodésico inválido.")
            segmentos.append((_normalizar_azimute(azimute), distancia))
    except (ErroMedicaoCamadas, QgsCsException) as erro:
        raise ErroMemorialDescritivo(f"Falha na medição elipsoidal: {erro}") from erro
    if not math.isfinite(area) or area <= 0 or not math.isfinite(perimetro):
        raise ErroMemorialDescritivo("A área ou o perímetro elipsoidal é inválido.")
    return MedicaoMemorial(tuple(segmentos), area, converter_area(area, "ha"), perimetro)


def chave_segmento(inicio, fim):
    """Identifica a aresta pelos extremos originais, em qualquer sentido."""
    return frozenset((v.x, v.y, float(v.z).hex() if v.z is not None else None)
                     for v in (inicio, fim))


def agrupar_confrontantes(segmentos, *, incluir_brancos=False):
    """Agrupa pares (segmento, nome) em ordem linear; brancos separam grupos."""
    grupos = []
    anterior = None
    for segmento, nome in segmentos:
        comparavel = " ".join(nome.split()).casefold()
        if comparavel or incluir_brancos:
            if comparavel != anterior:
                grupos.append((nome if comparavel else "", []))
            grupos[-1][1].append(segmento)
        anterior = comparavel
    return tuple((nome, tuple(lados)) for nome, lados in grupos)


def identificadores(quantidade, prefixo="P-", numero_inicial=1, digitos=3):
    if quantidade < 1 or digitos < 1:
        raise ErroMemorialDescritivo("Quantidade e dígitos devem ser positivos.")
    return tuple(
        f"{prefixo}{numero:0{digitos}d}"
        for numero in range(numero_inicial, numero_inicial + quantidade)
    )


def formatar_numero_brasileiro(valor, casas=2, milhares=True):
    texto = f"{valor:,.{casas}f}" if milhares else f"{valor:.{casas}f}"
    return texto.translate(str.maketrans({",": ".", ".": ","}))


def formatar_gms(valor, eixo, casas_segundos=4):
    """Formata graus decimais em GMS, com propagação exata do arredondamento."""
    hemisferio = ("E" if valor >= 0 else "W") if eixo == "longitude" else ("N" if valor >= 0 else "S")
    largura_graus = 3 if eixo == "longitude" else 2
    return f"{_formatar_gms(valor, casas_segundos, largura_graus)} {hemisferio}"


def formatar_azimute_gms(valor, casas_segundos=2):
    return _formatar_gms(valor, casas_segundos, 3, ciclico=True)


def formatar_convergencia_gms(valor, casas_segundos=2):
    sinal = "−" if valor < 0 else "+"
    return sinal + _formatar_gms(valor, casas_segundos, 2)


def _formatar_gms(valor, casas_segundos, largura_graus, ciclico=False):
    escala = Decimal(10) ** casas_segundos
    total = (Decimal(str(abs(valor))) * Decimal(3600) * escala).quantize(
        Decimal("1"), rounding=ROUND_HALF_UP
    )
    total = int(total)
    if ciclico:
        total %= 360 * 3600 * int(escala)
    graus, resto = divmod(total, 3600 * int(escala))
    minutos, segundos_int = divmod(resto, 60 * int(escala))
    segundos = Decimal(segundos_int) / escala
    texto_segundos = f"{segundos:.{casas_segundos}f}".replace(".", ",")
    largura = 2 + (1 + casas_segundos if casas_segundos else 0)
    texto_segundos = texto_segundos.zfill(largura)
    return f"{graus:0{largura_graus}d}°{minutos:02d}'{texto_segundos}\""


def selecionar_feicao(camada):
    """Aplica a regra de uma única feição sem modificar a seleção da camada."""
    if camada is None:
        raise ErroMemorialDescritivo("Selecione uma camada de polígonos.")
    if not camada.crs().isValid():
        raise ErroMemorialDescritivo("A camada selecionada não possui SRC válido.")
    selecionadas = camada.selectedFeatures()
    if len(selecionadas) > 1:
        raise ErroMemorialDescritivo(
            "A ferramenta trabalha com um imóvel por vez. Selecione somente um polígono."
        )
    if len(selecionadas) == 1:
        return selecionadas[0]
    feicoes = list(islice(camada.getFeatures(), 2))
    if len(feicoes) == 1:
        return feicoes[0]
    raise ErroMemorialDescritivo(
        "A camada possui várias feições. Selecione um único polígono no mapa."
    )
