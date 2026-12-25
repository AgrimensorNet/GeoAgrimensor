"""Núcleo autoral para divisão cartesiana de polígonos por área."""

from dataclasses import dataclass
import math
import re

from qgis.core import (
    Qgis,
    QgsCoordinateReferenceSystem,
    QgsCoordinateTransform,
    QgsCsException,
    QgsGeometry,
    QgsLineString,
    QgsPoint,
    QgsPointXY,
    QgsPolygon,
    QgsWkbTypes,
)

from .medir_camadas import eh_src_utm_metrico
from .utm_crs import (
    ErroDefinicaoSrcUtm,
    identificar_fuso_hemisferio,
    obter_src_sirgas_utm,
)


MAX_ITERACOES_CORTE = 100
ERRO_AREA_QUALIDADE_M2 = 0.01
MAX_PARCELAS_SUCESSIVAS = 1000
_PADRAO_CAMPO_MEDICAO = re.compile(
    r"^(?:area_(?:utm|elip|sgl)_(?:m2|ha|km2|ac)|"
    r"(?:perim|comp)_(?:utm|elip|sgl)_(?:m|km|cm|mm|ft))$",
    re.IGNORECASE,
)


class ErroDivisaoPoligonos(Exception):
    """Erro esperado de validação, convergência ou integridade da divisão."""


@dataclass(frozen=True)
class ValidacaoParticionamento:
    areas: tuple
    maior_erro_absoluto: float
    diferenca_area_total: float
    area_sobreposta: float
    area_diferenca_simetrica: float
    tolerancia_topologica: float
    diferenca_area_geometrica: float = 0.0
    area_original: float = 0.0


@dataclass(frozen=True)
class ResultadoDivisaoGeometria:
    parcelas: tuple
    cortes: tuple
    area_original: float
    area_desejada: float
    validacao: ValidacaoParticionamento
    areas_desejadas: tuple = ()
    possui_remanescente: bool = False


@dataclass(frozen=True)
class ResultadoInterpolacaoZ:
    geometria: QgsGeometry
    novos_vertices: frozenset = frozenset()


def eh_campo_medicao_geo_agrimensor(nome):
    """Reconhece somente o contrato público de campos do Medir Camadas."""
    return bool(_PADRAO_CAMPO_MEDICAO.fullmatch(nome or ""))


def _cancelado(cancelar):
    if cancelar is not None and cancelar():
        raise ErroDivisaoPoligonos("Operação cancelada pelo usuário.")


def _validar_vertices_finitos(geometria, descricao):
    for vertice in geometria.vertices():
        if not math.isfinite(vertice.x()) or not math.isfinite(vertice.y()):
            raise ErroDivisaoPoligonos(f"{descricao}: coordenadas não finitas.")


def validar_poligono_entrada(geometria, feature_id):
    """Valida um polígono simples sem corrigir ou simplificar sua geometria."""
    prefixo = f"Feição {feature_id}"
    if geometria is None or geometria.isNull() or geometria.isEmpty():
        raise ErroDivisaoPoligonos(f"{prefixo}: geometria vazia.")
    if QgsWkbTypes.geometryType(geometria.wkbType()) != Qgis.GeometryType.Polygon:
        raise ErroDivisaoPoligonos(f"{prefixo}: geometria não poligonal.")
    if QgsWkbTypes.isMultiType(geometria.wkbType()):
        raise ErroDivisaoPoligonos(
            f"{prefixo}: polígonos multiparte desconectados não são suportados."
        )
    if QgsWkbTypes.isCurvedType(geometria.wkbType()):
        raise ErroDivisaoPoligonos(
            f"{prefixo}: geometrias curvas não são suportadas nesta etapa."
        )
    if not geometria.isGeosValid():
        raise ErroDivisaoPoligonos(f"{prefixo}: geometria inválida.")
    _validar_vertices_finitos(geometria, prefixo)
    if not math.isfinite(geometria.area()) or geometria.area() <= 0:
        raise ErroDivisaoPoligonos(f"{prefixo}: geometria sem área positiva.")
    return QgsGeometry(geometria)


def validar_linha_referencia(geometria, feature_id):
    """Retorna os dois pontos de uma única linha reta e não degenerada."""
    prefixo = f"Linha de referência, feição {feature_id}"
    if geometria is None or geometria.isNull() or geometria.isEmpty():
        raise ErroDivisaoPoligonos(f"{prefixo}: geometria vazia.")
    if QgsWkbTypes.geometryType(geometria.wkbType()) != Qgis.GeometryType.Line:
        raise ErroDivisaoPoligonos(f"{prefixo}: geometria não linear.")
    if QgsWkbTypes.isMultiType(geometria.wkbType()):
        raise ErroDivisaoPoligonos(f"{prefixo}: a linha deve ser simples.")
    if QgsWkbTypes.isCurvedType(geometria.wkbType()):
        raise ErroDivisaoPoligonos(f"{prefixo}: linhas curvas não são suportadas.")
    pontos = [QgsPointXY(ponto.x(), ponto.y()) for ponto in geometria.vertices()]
    if len(pontos) != 2:
        raise ErroDivisaoPoligonos(
            f"{prefixo}: informe uma linha reta definida por exatamente dois pontos."
        )
    if not all(
        math.isfinite(valor)
        for ponto in pontos
        for valor in (ponto.x(), ponto.y())
    ):
        raise ErroDivisaoPoligonos(f"{prefixo}: coordenadas não finitas.")
    if math.hypot(
        pontos[1].x() - pontos[0].x(), pontos[1].y() - pontos[0].y()
    ) <= 0:
        raise ErroDivisaoPoligonos(f"{prefixo}: linha degenerada.")
    if not geometria.isGeosValid():
        raise ErroDivisaoPoligonos(f"{prefixo}: geometria inválida.")
    return tuple(pontos)


def transformar_geometria(geometria, origem, destino, contexto, descricao):
    """Transforma uma cópia e rejeita qualquer resultado não finito."""
    resultado = QgsGeometry(geometria)
    if origem != destino:
        try:
            estado = resultado.transform(
                QgsCoordinateTransform(origem, destino, contexto)
            )
        except QgsCsException as erro:
            raise ErroDivisaoPoligonos(
                f"{descricao}: falha na transformação de SRC."
            ) from erro
        if estado != Qgis.GeometryOperationResult.Success:
            raise ErroDivisaoPoligonos(
                f"{descricao}: falha na transformação de SRC."
            )
    _validar_vertices_finitos(resultado, descricao)
    return resultado


def converter_poligono_2d(geometria, descricao):
    """Converte um polígono linear já validado para Polygon 2D."""
    convertidas = geometria.coerceToType(Qgis.WkbType.Polygon)
    if len(convertidas) != 1 or convertidas[0].isNull():
        raise ErroDivisaoPoligonos(f"{descricao}: falha ao converter para Polygon 2D.")
    return convertidas[0]


class InterpoladorAltitudesPoligono:
    """Reconstrói PolygonZ associando cada XY ao limite 3D original."""

    MENSAGEM_Z_AUSENTE = (
        "O método SGL requer altitudes elipsoidais nos vértices do polígono. "
        "Utilize uma geometria com Z ou selecione outro método de cálculo."
    )

    def __init__(self, geometria, descricao="Polígono"):
        if not QgsWkbTypes.hasZ(geometria.wkbType()):
            raise ErroDivisaoPoligonos(self.MENSAGEM_Z_AUSENTE)
        abstrata = geometria.constGet()
        if abstrata is None or QgsWkbTypes.geometryType(geometria.wkbType()) != Qgis.GeometryType.Polygon:
            raise ErroDivisaoPoligonos(f"{descricao}: geometria poligonal inválida.")
        if geometria.isMultipart():
            raise ErroDivisaoPoligonos(
                f"{descricao}: polígonos multiparte desconectados não são suportados."
            )
        aneis = [list(abstrata.exteriorRing().points())]
        aneis.extend(
            list(abstrata.interiorRing(indice).points())
            for indice in range(abstrata.numInteriorRings())
        )
        pontos = [ponto for anel in aneis for ponto in anel]
        if not pontos or any(
            not all(math.isfinite(valor) for valor in (ponto.x(), ponto.y(), ponto.z()))
            for ponto in pontos
        ):
            raise ErroDivisaoPoligonos(self.MENSAGEM_Z_AUSENTE)
        caixa = geometria.boundingBox()
        escala = max(caixa.width(), caixa.height(), 1.0)
        maior_coordenada = max(
            1.0,
            *(abs(valor) for ponto in pontos for valor in (ponto.x(), ponto.y())),
        )
        self.tolerancia_xy = max(
            escala * 1e-12,
            math.ulp(maior_coordenada) * 256.0,
            1e-10,
        )
        self._vertices = tuple(
            (ponto.x(), ponto.y(), ponto.z())
            for anel in aneis
            for ponto in anel[:-1]
        )
        self._segmentos = tuple(
            (
                (anel[indice].x(), anel[indice].y(), anel[indice].z()),
                (
                    anel[indice + 1].x(),
                    anel[indice + 1].y(),
                    anel[indice + 1].z(),
                ),
            )
            for anel in aneis
            for indice in range(len(anel) - 1)
        )
        self._cache = {}

    def chave_xy(self, x, y):
        return (
            round(x / self.tolerancia_xy),
            round(y / self.tolerancia_xy),
        )

    def _altitude(self, x, y):
        chave_cache = (x, y)
        armazenado = self._cache.get(chave_cache)
        if armazenado is not None:
            return armazenado
        tolerancia2 = self.tolerancia_xy * self.tolerancia_xy
        vertices = [
            (z, math.hypot(x - vx, y - vy))
            for vx, vy, z in self._vertices
            if (x - vx) ** 2 + (y - vy) ** 2 <= tolerancia2
        ]
        if vertices:
            z = min(vertices, key=lambda item: item[1])[0]
            resultado = (z, False)
            self._cache[chave_cache] = resultado
            return resultado

        candidatos = []
        for (ax, ay, az), (bx, by, bz) in self._segmentos:
            dx, dy = bx - ax, by - ay
            comprimento2 = dx * dx + dy * dy
            if comprimento2 <= 0:
                continue
            t = ((x - ax) * dx + (y - ay) * dy) / comprimento2
            tolerancia_t = self.tolerancia_xy / math.sqrt(comprimento2)
            if t < -tolerancia_t or t > 1.0 + tolerancia_t:
                continue
            t_limitado = min(1.0, max(0.0, t))
            px, py = ax + t_limitado * dx, ay + t_limitado * dy
            distancia = math.hypot(x - px, y - py)
            if distancia <= self.tolerancia_xy:
                candidatos.append((distancia, az + t_limitado * (bz - az)))
        if not candidatos:
            raise ErroDivisaoPoligonos(
                "Não foi possível associar um novo vértice ao segmento original "
                "para interpolar sua altitude com segurança."
            )
        candidatos.sort(key=lambda item: item[0])
        z = candidatos[0][1]
        tolerancia_z = max(1e-9, math.ulp(max(1.0, abs(z))) * 64.0)
        if any(abs(candidato[1] - z) > tolerancia_z for candidato in candidatos):
            raise ErroDivisaoPoligonos(
                "Um novo vértice possui associações altimétricas inconsistentes "
                "com os segmentos originais."
            )
        resultado = (z, True)
        self._cache[chave_cache] = resultado
        return resultado

    def reconstruir(self, geometria_2d):
        """Devolve PolygonZ e as chaves dos novos vértices interpolados."""
        if geometria_2d.isMultipart():
            raise ErroDivisaoPoligonos(
                "A reconstrução altimétrica não aceita parcelas descontínuas."
            )
        aneis_2d = geometria_2d.asPolygon()
        if not aneis_2d:
            raise ErroDivisaoPoligonos(
                "Não foi possível reconstruir a geometria 3D da parcela."
            )
        aneis_z = []
        novos = set()
        for anel in aneis_2d:
            pontos_z = []
            for ponto in anel:
                z, novo = self._altitude(ponto.x(), ponto.y())
                pontos_z.append(QgsPoint(ponto.x(), ponto.y(), z))
                if novo:
                    novos.add(self.chave_xy(ponto.x(), ponto.y()))
            aneis_z.append(pontos_z)
        poligono = QgsPolygon()
        poligono.setExteriorRing(QgsLineString(aneis_z[0]))
        for anel_interno in aneis_z[1:]:
            poligono.addInteriorRing(QgsLineString(anel_interno))
        resultado = QgsGeometry(poligono)
        if resultado.isNull() or not QgsWkbTypes.hasZ(resultado.wkbType()):
            raise ErroDivisaoPoligonos(
                "Não foi possível gerar PolygonZ com altitudes interpoladas."
            )
        if not resultado.isGeosValid():
            raise ErroDivisaoPoligonos(
                "A reconstrução altimétrica produziu geometria inválida."
            )
        return ResultadoInterpolacaoZ(resultado, frozenset(novos))


def converter_linha_2d(geometria, descricao):
    """Converte uma linha simples já validada para LineString 2D."""
    convertidas = geometria.coerceToType(Qgis.WkbType.LineString)
    if len(convertidas) != 1 or convertidas[0].isNull():
        raise ErroDivisaoPoligonos(f"{descricao}: falha ao converter para LineString 2D.")
    return convertidas[0]


def determinar_crs_trabalho(crs_origem, geometrias, contexto):
    """Seleciona um único SRC UTM métrico pela extensão real das feições."""
    if not crs_origem.isValid():
        raise ErroDivisaoPoligonos("A camada de polígonos possui SRC inválido.")
    if crs_origem.type() in {
        Qgis.CrsType.Unknown,
        Qgis.CrsType.Geocentric,
        Qgis.CrsType.Vertical,
        Qgis.CrsType.Temporal,
    }:
        raise ErroDivisaoPoligonos(
            "O SRC da camada é incompatível com cálculo horizontal."
        )
    if eh_src_utm_metrico(crs_origem):
        return crs_origem

    geografico = QgsCoordinateReferenceSystem("EPSG:4674")
    if not geografico.isValid():
        raise ErroDivisaoPoligonos(
            "O SRC geográfico SIRGAS 2000 (EPSG:4674) não está disponível."
        )
    try:
        transformacao = QgsCoordinateTransform(crs_origem, geografico, contexto)
        fusos = set()
        for geometria in geometrias:
            caixa = geometria.boundingBox()
            for ponto in (
                QgsPointXY(caixa.xMinimum(), caixa.yMinimum()),
                QgsPointXY(caixa.xMinimum(), caixa.yMaximum()),
                QgsPointXY(caixa.xMaximum(), caixa.yMinimum()),
                QgsPointXY(caixa.xMaximum(), caixa.yMaximum()),
            ):
                convertido = transformacao.transform(ponto)
                fusos.add(
                    identificar_fuso_hemisferio(convertido.x(), convertido.y())
                )
    except (QgsCsException, ErroDefinicaoSrcUtm) as erro:
        raise ErroDivisaoPoligonos(
            "Não foi possível determinar um fuso UTM para os polígonos."
        ) from erro
    if len(fusos) != 1:
        raise ErroDivisaoPoligonos(
            "Os polígonos abrangem fusos ou hemisférios UTM diferentes."
        )
    try:
        return obter_src_sirgas_utm(*next(iter(fusos)))
    except ErroDefinicaoSrcUtm as erro:
        raise ErroDivisaoPoligonos(str(erro)) from erro


def _projecao(ponto, vetor):
    return ponto.x() * vetor[0] + ponto.y() * vetor[1]


def _ponto_projetado(valor_u, valor_n, vetor_u, vetor_n):
    return QgsPointXY(
        valor_u * vetor_u[0] + valor_n * vetor_n[0],
        valor_u * vetor_u[1] + valor_n * vetor_n[1],
    )


def _mascara_faixa(u_min, u_max, n_min, n_max, vetor_u, vetor_n):
    pontos = [
        _ponto_projetado(u_min, n_min, vetor_u, vetor_n),
        _ponto_projetado(u_max, n_min, vetor_u, vetor_n),
        _ponto_projetado(u_max, n_max, vetor_u, vetor_n),
        _ponto_projetado(u_min, n_max, vetor_u, vetor_n),
    ]
    pontos.append(pontos[0])
    return QgsGeometry.fromPolygonXY([pontos])


def _parcela_simples(geometria, descricao):
    if geometria is None or geometria.isNull() or geometria.isEmpty():
        raise ErroDivisaoPoligonos(f"{descricao}: parcela vazia.")
    if QgsWkbTypes.geometryType(geometria.wkbType()) != Qgis.GeometryType.Polygon:
        raise ErroDivisaoPoligonos(f"{descricao}: resultado não poligonal.")
    if geometria.isMultipart():
        componentes = [
            parte
            for parte in geometria.asGeometryCollection()
            if not parte.isNull() and not parte.isEmpty()
        ]
        if len(componentes) != 1:
            raise ErroDivisaoPoligonos(
                f"{descricao}: a orientação produz parcela descontínua; "
                "utilize outra orientação de corte."
            )
        geometria = componentes[0]
    if not geometria.isGeosValid():
        raise ErroDivisaoPoligonos(f"{descricao}: parcela geometricamente inválida.")
    area = geometria.area()
    if not math.isfinite(area) or area <= 0:
        raise ErroDivisaoPoligonos(f"{descricao}: parcela sem área positiva.")
    _validar_vertices_finitos(geometria, descricao)
    return geometria


def _transladar(geometria, deslocamento_x, deslocamento_y, descricao):
    resultado = QgsGeometry(geometria)
    estado = resultado.translate(deslocamento_x, deslocamento_y)
    if estado != Qgis.GeometryOperationResult.Success:
        raise ErroDivisaoPoligonos(f"{descricao}: falha na translação geométrica.")
    _validar_vertices_finitos(resultado, descricao)
    return resultado


def _coordenadas_locais(original, parcelas=()):
    """Translada cópias para perto da origem sem alterar escala ou orientação."""
    centro = original.boundingBox().center()
    if not math.isfinite(centro.x()) or not math.isfinite(centro.y()):
        raise ErroDivisaoPoligonos("Não foi possível definir a origem numérica local.")
    local_original = _transladar(
        original, -centro.x(), -centro.y(), "Geometria original"
    )
    locais = tuple(
        _transladar(parcela, -centro.x(), -centro.y(), "Parcela")
        for parcela in parcelas
    )
    return centro, local_original, locais


def _diagnostico_validacao(
    descricao,
    etapa,
    area_original,
    area_desejada,
    areas,
    tolerancia_area,
    tolerancia_topologica,
    area_sobreposta,
    area_diferenca_simetrica,
    diferenca_area_geometrica=0.0,
):
    soma = sum(areas)
    diferenca = abs(soma - area_original)
    relativa = diferenca / area_original if area_original > 0 else math.inf
    areas_texto = ", ".join(f"{area:.17g}" for area in areas)
    if isinstance(area_desejada, (tuple, list)):
        desejadas_texto = "[" + ", ".join(
            f"{area:.17g}" for area in area_desejada
        ) + "]"
    else:
        desejadas_texto = f"{area_desejada:.17g}"
    return (
        f"{descricao}. Etapa: {etapa}. "
        f"Área original={area_original:.17g} m²; "
        f"área desejada={desejadas_texto} m²; "
        f"áreas efetivas=[{areas_texto}] m²; "
        f"soma={soma:.17g} m²; diferença absoluta={diferenca:.17g} m²; "
        f"diferença relativa={relativa:.17g}; "
        f"tolerância de área={tolerancia_area:.17g} m²; "
        f"tolerância topológica={tolerancia_topologica:.17g} m²; "
        f"sobreposição={area_sobreposta:.17g} m²; "
        f"diferença simétrica={area_diferenca_simetrica:.17g} m²."
        f" Diferença geométrica cartesiana={diferenca_area_geometrica:.17g} m²."
    )


def tolerancia_topologica_automatica(geometria, area_local=None):
    """Estima o piso numérico de operações GEOS sem tolerar erros métricos reais."""
    vertices = list(geometria.vertices())
    if not vertices:
        raise ErroDivisaoPoligonos("Geometria sem vértices para validação numérica.")
    maior_coordenada = max(
        1.0,
        *(abs(valor) for ponto in vertices for valor in (ponto.x(), ponto.y())),
    )
    resolucao_coordenada = math.ulp(maior_coordenada)
    perimetro = geometria.length()
    area = geometria.area() if area_local is None else area_local
    propagacao_vertices = perimetro * resolucao_coordenada * max(8, len(vertices))
    return max(1e-8, area * 1e-12, propagacao_vertices)


def validar_particionamento(
    original,
    parcelas,
    area_desejada,
    descricao="Divisão",
    etapa="validação topológica",
    medir_area=None,
    original_medicao=None,
    parcelas_medicao=None,
):
    """Valida separadamente topologia cartesiana e áreas do método ativo."""
    if not parcelas:
        raise ErroDivisaoPoligonos("A divisão não gerou parcelas.")
    _, original_local, parcelas_locais = _coordenadas_locais(original, parcelas)
    area_original_geometrica = original_local.area()
    tolerancia_topologica = tolerancia_topologica_automatica(
        original, area_original_geometrica
    )
    tolerancia_area = ERRO_AREA_QUALIDADE_M2
    if medir_area is None:
        area_original = area_original_geometrica
        areas = tuple(parcela.area() for parcela in parcelas_locais)
    else:
        geometria_original_medicao = (
            original if original_medicao is None else original_medicao
        )
        geometrias_parcelas_medicao = (
            parcelas if parcelas_medicao is None else parcelas_medicao
        )
        if len(geometrias_parcelas_medicao) != len(parcelas):
            raise ErroDivisaoPoligonos(
                "A quantidade de geometrias para medição difere das parcelas."
            )
        area_original = medir_area(geometria_original_medicao)
        areas = tuple(medir_area(parcela) for parcela in geometrias_parcelas_medicao)
        if not math.isfinite(area_original) or area_original <= 0:
            raise ErroDivisaoPoligonos(
                "A área original medida deve ser positiva e finita."
            )
    if isinstance(area_desejada, (tuple, list)):
        areas_esperadas = tuple(area_desejada)
    else:
        areas_esperadas = (area_desejada,) * len(areas)
    if len(areas_esperadas) != len(areas):
        raise ErroDivisaoPoligonos(
            "A quantidade de áreas esperadas difere da quantidade de parcelas."
        )
    if any(not math.isfinite(area) or area <= 0 for area in areas_esperadas):
        raise ErroDivisaoPoligonos(
            "As áreas esperadas devem ser positivas e finitas."
        )
    erros = tuple(
        abs(area - esperada)
        for area, esperada in zip(areas, areas_esperadas)
    )
    maior_erro = max(erros)

    area_sobreposta = 0.0
    for indice, primeira in enumerate(parcelas_locais):
        for segunda in parcelas_locais[indice + 1 :]:
            intersecao = primeira.intersection(segunda)
            if intersecao is not None and not intersecao.isNull():
                area_sobreposta += intersecao.area()

    uniao = QgsGeometry.unaryUnion(list(parcelas_locais))
    if uniao is None or uniao.isNull() or uniao.isEmpty() or not uniao.isGeosValid():
        raise ErroDivisaoPoligonos(
            f"{descricao}. Etapa: {etapa}. Não foi possível validar a união das parcelas."
        )
    diferenca_total = abs(sum(areas) - area_original)
    diferenca_area_geometrica = abs(
        sum(parcela.area() for parcela in parcelas_locais)
        - area_original_geometrica
    )
    diferenca_simetrica = uniao.symDifference(original_local)
    area_diferenca_simetrica = (
        0.0
        if diferenca_simetrica is None
        or diferenca_simetrica.isNull()
        or diferenca_simetrica.isEmpty()
        else diferenca_simetrica.area()
    )
    diagnostico = _diagnostico_validacao(
        descricao,
        etapa,
        area_original,
        areas_esperadas,
        areas,
        tolerancia_area,
        tolerancia_topologica,
        area_sobreposta,
        area_diferenca_simetrica,
        diferenca_area_geometrica,
    )
    if maior_erro > tolerancia_area:
        raise ErroDivisaoPoligonos(
            "A tolerância de área não foi atingida. " + diagnostico
        )
    if area_sobreposta > tolerancia_topologica:
        raise ErroDivisaoPoligonos(
            "A validação detectou sobreposição indevida entre parcelas. "
            + diagnostico
        )
    if diferenca_total > tolerancia_area * len(areas):
        raise ErroDivisaoPoligonos(
            "A soma das áreas medidas difere da área original. " + diagnostico
        )
    if diferenca_area_geometrica > tolerancia_topologica:
        raise ErroDivisaoPoligonos(
            "A soma das áreas geométricas das parcelas difere da geometria original. "
            + diagnostico
        )
    if area_diferenca_simetrica > tolerancia_topologica:
        raise ErroDivisaoPoligonos(
            "A união das parcelas não recompõe integralmente o polígono original. "
            + diagnostico
        )
    return ValidacaoParticionamento(
        areas,
        maior_erro,
        diferenca_total,
        area_sobreposta,
        area_diferenca_simetrica,
        tolerancia_topologica,
        diferenca_area_geometrica,
        area_original,
    )


def _dividir_geometria_com_areas(
    geometria,
    pontos_linha,
    resolver_areas,
    inverter=False,
    cancelar=None,
    max_iteracoes=MAX_ITERACOES_CORTE,
    descricao="Divisão",
    medir_area=None,
    medir_faixas_individuais=False,
):
    """Divide em faixas usando uma sequência comum de áreas-alvo."""
    if max_iteracoes < 1:
        raise ErroDivisaoPoligonos("O limite de iterações deve ser positivo.")
    _cancelado(cancelar)

    origem_local, geometria_local, _ = _coordenadas_locais(geometria)
    p0 = QgsPointXY(
        pontos_linha[0].x() - origem_local.x(),
        pontos_linha[0].y() - origem_local.y(),
    )
    p1 = QgsPointXY(
        pontos_linha[1].x() - origem_local.x(),
        pontos_linha[1].y() - origem_local.y(),
    )
    dx = p1.x() - p0.x()
    dy = p1.y() - p0.y()
    comprimento = math.hypot(dx, dy)
    if not math.isfinite(comprimento) or comprimento <= 0:
        raise ErroDivisaoPoligonos("A linha de referência é degenerada.")
    vetor_u = (dx / comprimento, dy / comprimento)
    vetor_n = (-vetor_u[1], vetor_u[0])

    vertices = [QgsPointXY(p.x(), p.y()) for p in geometria_local.vertices()]
    valores_u = [_projecao(p, vetor_u) for p in vertices]
    valores_n = [_projecao(p, vetor_n) for p in vertices]
    u_min_real, u_max_real = min(valores_u), max(valores_u)
    n_min_real, n_max_real = min(valores_n), max(valores_n)
    escala = max(u_max_real - u_min_real, n_max_real - n_min_real, 1.0)
    margem = escala * 2.0 + 1.0
    u_min, u_max = u_min_real - margem, u_max_real + margem
    n_externo_min, n_externo_max = n_min_real - margem, n_max_real + margem

    area_original = (
        medir_area(geometria) if medir_area is not None else geometria_local.area()
    )
    if not math.isfinite(area_original) or area_original <= 0:
        raise ErroDivisaoPoligonos(
            "A área original medida deve ser positiva e finita."
        )
    areas_desejadas = tuple(resolver_areas(area_original))
    if len(areas_desejadas) < 2:
        raise ErroDivisaoPoligonos("A divisão deve produzir ao menos duas parcelas.")
    if any(not math.isfinite(area) or area <= 0 for area in areas_desejadas):
        raise ErroDivisaoPoligonos(
            "As áreas das parcelas devem ser positivas e finitas."
        )
    if abs(sum(areas_desejadas) - area_original) > max(
        ERRO_AREA_QUALIDADE_M2,
        math.ulp(area_original) * 64.0,
    ):
        raise ErroDivisaoPoligonos(
            "A soma das áreas solicitadas difere da área original."
        )
    areas_busca = (
        tuple(reversed(areas_desejadas)) if inverter else areas_desejadas
    )
    # A convergência ocorre no sistema local para não depender da magnitude
    # absoluta das coordenadas UTM. A validação final ainda considera o piso
    # numérico da geometria devolvida em suas coordenadas originais.
    piso_topologico = tolerancia_topologica_automatica(
        geometria_local, geometria_local.area()
    )
    if medir_area is None:
        tolerancia_busca = min(
            ERRO_AREA_QUALIDADE_M2 / 4.0,
            max(1e-9, piso_topologico / 4.0, math.ulp(area_original) * 64.0),
        )
    else:
        # QgsDistanceArea inclui transformações e trigonometria elipsoidal;
        # reservar 1/4 do critério de qualidade evita exigir da busca uma
        # resolução inferior à representação numérica dessas operações,
        # mantendo margem para a transformação final da geometria.
        tolerancia_busca = ERRO_AREA_QUALIDADE_M2 / 4.0
    cortes = []
    limite_anterior = n_min_real
    for indice in range(1, len(areas_busca)):
        _cancelado(cancelar)
        alvo = (
            areas_busca[indice - 1]
            if medir_faixas_individuais
            else sum(areas_busca[:indice])
        )
        inferior = limite_anterior if medir_faixas_individuais else n_min_real
        superior = n_max_real
        corte = None
        ultimo_erro = math.inf
        for _ in range(max_iteracoes):
            _cancelado(cancelar)
            candidato = (inferior + superior) / 2.0
            mascara = _mascara_faixa(
                u_min,
                u_max,
                limite_anterior if medir_faixas_individuais else n_externo_min,
                candidato,
                vetor_u,
                vetor_n,
            )
            geometria_acumulada = geometria_local.intersection(mascara)
            if medir_area is None:
                acumulada = geometria_acumulada.area()
            else:
                acumulada = medir_area(
                    _transladar(
                        geometria_acumulada,
                        origem_local.x(),
                        origem_local.y(),
                        "Geometria intermediária",
                    )
                )
            if not math.isfinite(acumulada):
                raise ErroDivisaoPoligonos(
                    "A operação geométrica produziu uma área não finita."
                )
            ultimo_erro = abs(acumulada - alvo)
            if ultimo_erro <= tolerancia_busca:
                corte = candidato
                break
            if acumulada < alvo:
                inferior = candidato
            else:
                superior = candidato
        if corte is None:
            raise ErroDivisaoPoligonos(
                f"O corte {indice} não convergiu após {max_iteracoes} iterações; "
                f"erro acumulado {ultimo_erro:.12g} m²."
            )
        cortes.append(corte)
        limite_anterior = corte

    limites = [n_externo_min, *cortes, n_externo_max]
    parcelas = []
    for indice in range(len(areas_busca)):
        _cancelado(cancelar)
        mascara = _mascara_faixa(
            u_min,
            u_max,
            limites[indice],
            limites[indice + 1],
            vetor_u,
            vetor_n,
        )
        parcela = _parcela_simples(
            geometria_local.intersection(mascara), f"Parcela {indice + 1}"
        )
        parcelas.append(parcela)

    if inverter:
        parcelas.reverse()
    if medir_area is None:
        validacao = validar_particionamento(
            geometria_local,
            parcelas,
            areas_desejadas,
            descricao,
            "divisão em coordenadas locais",
        )
    parcelas_finais = tuple(
        _transladar(
            parcela,
            origem_local.x(),
            origem_local.y(),
            f"Parcela {indice}",
        )
        for indice, parcela in enumerate(parcelas, start=1)
    )
    if medir_area is not None:
        validacao = validar_particionamento(
            geometria,
            parcelas_finais,
            areas_desejadas,
            descricao,
            "divisão no SRC de trabalho",
            medir_area,
        )
    return ResultadoDivisaoGeometria(
        parcelas_finais,
        tuple(cortes),
        area_original,
        areas_desejadas[0],
        validacao,
        areas_desejadas,
    )


def dividir_geometria_partes_iguais(
    geometria,
    pontos_linha,
    numero_partes,
    inverter=False,
    cancelar=None,
    max_iteracoes=MAX_ITERACOES_CORTE,
    descricao="Divisão",
    medir_area=None,
    medir_faixas_individuais=False,
):
    """Divide um polígono 2D em partes de áreas iguais."""
    if (
        not isinstance(numero_partes, int)
        or isinstance(numero_partes, bool)
        or numero_partes < 2
    ):
        raise ErroDivisaoPoligonos(
            "O número de partes iguais deve ser inteiro e maior que 1."
        )
    return _dividir_geometria_com_areas(
        geometria,
        pontos_linha,
        lambda area_original: (area_original / numero_partes,) * numero_partes,
        inverter,
        cancelar,
        max_iteracoes,
        descricao,
        medir_area,
        medir_faixas_individuais,
    )


def dividir_geometria_area_desejada(
    geometria,
    pontos_linha,
    area_desejada_m2,
    inverter=False,
    cancelar=None,
    max_iteracoes=MAX_ITERACOES_CORTE,
    descricao="Divisão",
    medir_area=None,
    parcelas_sucessivas=False,
    medir_faixas_individuais=False,
):
    """Gera uma ou várias parcelas com a área solicitada e o remanescente."""
    if not math.isfinite(area_desejada_m2) or area_desejada_m2 <= 0:
        raise ErroDivisaoPoligonos(
            "A área desejada deve ser positiva e finita."
        )

    def resolver(area_original):
        if area_desejada_m2 >= area_original:
            raise ErroDivisaoPoligonos(
                "A área desejada deve ser inferior à área total de cada feição."
            )
        if not parcelas_sucessivas:
            remanescente = area_original - area_desejada_m2
            if not math.isfinite(remanescente) or remanescente <= 0:
                raise ErroDivisaoPoligonos(
                    "A área remanescente deve ser positiva e finita."
                )
            return area_desejada_m2, remanescente

        razao = area_original / area_desejada_m2
        if not math.isfinite(razao):
            raise ErroDivisaoPoligonos(
                "A divisão exigiria uma quantidade de parcelas superior ao "
                f"limite operacional de {MAX_PARCELAS_SUCESSIVAS} parcelas por "
                "feição. Informe uma área desejada maior."
            )
        inteiro_proximo = round(razao)
        tolerancia_razao = max(
            math.ulp(razao) * 64.0,
            math.ulp(area_original) * 64.0 / area_desejada_m2,
            math.ulp(area_desejada_m2) * 64.0
            * max(1, inteiro_proximo) / area_desejada_m2,
        )
        if abs(razao - inteiro_proximo) <= tolerancia_razao:
            quantidade_completas = int(inteiro_proximo)
            remanescente = 0.0
        else:
            quantidade_completas = math.floor(razao)
            if quantidade_completas > MAX_PARCELAS_SUCESSIVAS:
                raise ErroDivisaoPoligonos(
                    "A divisão exigiria ao menos "
                    f"{quantidade_completas} parcelas e ultrapassa o limite "
                    f"operacional de {MAX_PARCELAS_SUCESSIVAS} parcelas por "
                    "feição. Informe uma área desejada maior."
                )
            total_completas = math.fsum(
                [area_desejada_m2] * quantidade_completas
            )
            remanescente = area_original - total_completas

        if quantidade_completas > MAX_PARCELAS_SUCESSIVAS:
            raise ErroDivisaoPoligonos(
                "A divisão exigiria "
                f"{quantidade_completas} parcelas e ultrapassa o limite operacional "
                f"de {MAX_PARCELAS_SUCESSIVAS} parcelas por feição. Informe uma "
                "área desejada maior."
            )

        tolerancia_residuo = max(
            math.ulp(area_original),
            math.ulp(area_desejada_m2) * max(1, quantidade_completas),
            math.ulp(area_desejada_m2 * quantidade_completas),
        ) * 64.0
        if abs(remanescente) <= tolerancia_residuo:
            remanescente = 0.0
        if not math.isfinite(remanescente) or remanescente < 0:
            raise ErroDivisaoPoligonos(
                "Não foi possível determinar com segurança a área remanescente."
            )
        if 0 < remanescente <= ERRO_AREA_QUALIDADE_M2:
            raise ErroDivisaoPoligonos(
                "A área remanescente real é igual ou inferior ao limite interno "
                "de erro de 0,01 m² e não pode ser representada com segurança."
            )

        quantidade_total = quantidade_completas + (1 if remanescente > 0 else 0)
        if quantidade_total > MAX_PARCELAS_SUCESSIVAS:
            raise ErroDivisaoPoligonos(
                "A divisão exigiria "
                f"{quantidade_total} parcelas e ultrapassa o limite operacional "
                f"de {MAX_PARCELAS_SUCESSIVAS} parcelas por feição. Informe uma "
                "área desejada maior."
            )
        areas = [area_desejada_m2] * quantidade_completas
        if remanescente > 0:
            areas.append(remanescente)
        return tuple(areas)

    resultado = _dividir_geometria_com_areas(
        geometria,
        pontos_linha,
        resolver,
        inverter,
        cancelar,
        max_iteracoes,
        descricao,
        medir_area,
        medir_faixas_individuais,
    )
    if not parcelas_sucessivas:
        return resultado
    possui_remanescente = (
        len(resultado.areas_desejadas) > 1
        and not math.isclose(
            resultado.areas_desejadas[-1],
            area_desejada_m2,
            rel_tol=0.0,
            abs_tol=max(
                math.ulp(resultado.area_original),
                math.ulp(area_desejada_m2),
            ) * 64.0,
        )
    )
    return ResultadoDivisaoGeometria(
        resultado.parcelas,
        resultado.cortes,
        resultado.area_original,
        resultado.area_desejada,
        resultado.validacao,
        resultado.areas_desejadas,
        possui_remanescente,
    )


def dividir_geometria_porcentagem(
    geometria,
    pontos_linha,
    porcentagem,
    inverter=False,
    cancelar=None,
    max_iteracoes=MAX_ITERACOES_CORTE,
    descricao="Divisão",
    medir_area=None,
    medir_faixas_individuais=False,
):
    """Destaca uma parcela correspondente à porcentagem da área total."""
    if not math.isfinite(porcentagem) or not 0 < porcentagem < 100:
        raise ErroDivisaoPoligonos(
            "A porcentagem deve ser finita, maior que zero e menor que 100."
        )
    return _dividir_geometria_com_areas(
        geometria,
        pontos_linha,
        lambda area_original: (
            area_original * porcentagem / 100.0,
            area_original * (100.0 - porcentagem) / 100.0,
        ),
        inverter,
        cancelar,
        max_iteracoes,
        descricao,
        medir_area,
        medir_faixas_individuais,
    )
