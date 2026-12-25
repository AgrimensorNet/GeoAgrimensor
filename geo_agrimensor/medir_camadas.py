"""Núcleo reutilizável de medição cartesiana/UTM e elipsoidal."""

from dataclasses import dataclass
import math

from qgis.PyQt.QtCore import QMetaType, Qt
from qgis.PyQt.QtGui import QColor, QFont
from qgis.core import (
    QgsCoordinateReferenceSystem,
    QgsCoordinateTransform,
    QgsCsException,
    QgsDistanceArea,
    QgsGeometry,
    QgsField,
    QgsPalLayerSettings,
    QgsPointXY,
    QgsProject,
    Qgis,
    QgsTextBufferSettings,
    QgsTextFormat,
    QgsVectorLayerSimpleLabeling,
    QgsWkbTypes,
)

from .utm_crs import (
    ErroDefinicaoSrcUtm,
    identificar_fuso_hemisferio,
    obter_src_sirgas_utm,
)
from .medir_camadas_sgl import ErroMedicaoSgl, medir_geometria_sgl


FATORES_DISTANCIA = {
    "m": 1.0,
    "km": 0.001,
    "cm": 100.0,
    "mm": 1000.0,
    "ft": 3.280839895013123,
}
FATORES_AREA = {
    "m2": 1.0,
    "ha": 0.0001,
    "km2": 0.000001,
    "ac": 0.00024710538146716534,
}
PROPRIEDADE_RAIZ = "geo_agrimensor/medicao"
PROPRIEDADE_BASE = f"{PROPRIEDADE_RAIZ}/utm"
ELIPSOIDE_MEDICAO = "GRS80"


class ErroMedicaoCamadas(Exception):
    """Erro esperado de validação ou medição."""


@dataclass(frozen=True)
class MedicaoFeicao:
    feature_id: int
    area_m2: float = None
    perimetro_m: float = None
    comprimento_m: float = None


@dataclass(frozen=True)
class ResultadoMedicaoCamada:
    nome_camada: str
    crs_calculo: QgsCoordinateReferenceSystem
    tipo_geometria: str
    medicoes: tuple
    metodo: str = "utm"
    elipsoide: str = ""
    origem_altura: str = ""
    estimada: bool = False


@dataclass(frozen=True)
class PlanoCampoVirtual:
    grandeza: str
    nome: str
    expressao: str
    precisao: int
    nome_anterior: str = ""
    substituir_existente: bool = False
    existente_virtual: bool = False


@dataclass(frozen=True)
class PlanoCamadaDinamica:
    camada: object
    resultado: ResultadoMedicaoCamada
    campos: tuple
    criar_rotulos: bool
    substituir_rotulos: bool
    unidade_distancia: str
    unidade_area: str
    precisao: int
    origem_altura: str = ""
    altura_constante: float = None


def nome_campo_medicao(grandeza, metodo, unidade):
    """Gera o contrato simples grandeza_metodo_unidade."""
    grandezas = {"area", "perim", "comp"}
    if grandeza not in grandezas:
        raise ValueError("Grandeza de medição inválida.")
    partes = (grandeza, metodo, unidade)
    if any(
        not parte
        or any(not (caractere.isascii() and (caractere.isalnum() or caractere == "_")) for caractere in parte)
        for parte in partes
    ):
        raise ValueError("Identificador de campo inválido.")
    return "_".join(partes)


def converter_distancia(valor_metros, unidade):
    try:
        return valor_metros * FATORES_DISTANCIA[unidade]
    except KeyError as erro:
        raise ValueError("Unidade de distância inválida.") from erro


def converter_area(valor_m2, unidade):
    try:
        return valor_m2 * FATORES_AREA[unidade]
    except KeyError as erro:
        raise ValueError("Unidade de área inválida.") from erro


def formatar_medicao(valor, precisao):
    if not 0 <= precisao <= 12:
        raise ValueError("A precisão deve estar entre 0 e 12.")
    return f"{valor:.{precisao}f}"


def eh_src_utm_metrico(crs):
    return (
        crs.isValid()
        and crs.type() in (Qgis.CrsType.Projected, Qgis.CrsType.DerivedProjected)
        and crs.mapUnits() == Qgis.DistanceUnit.Meters
        and crs.projectionAcronym().casefold() == "utm"
    )


def _validar_geometria(camada, feicao, tipo_esperado):
    geometria = feicao.geometry()
    prefixo = f'Camada "{camada.name()}", feição {feicao.id()}'
    if geometria.isNull() or geometria.isEmpty():
        raise ErroMedicaoCamadas(f"{prefixo}: geometria vazia.")
    if QgsWkbTypes.geometryType(geometria.wkbType()) != tipo_esperado:
        raise ErroMedicaoCamadas(f"{prefixo}: tipo de geometria incompatível.")
    if not geometria.isGeosValid():
        raise ErroMedicaoCamadas(f"{prefixo}: geometria inválida.")
    for vertice in geometria.vertices():
        if not math.isfinite(vertice.x()) or not math.isfinite(vertice.y()):
            raise ErroMedicaoCamadas(f"{prefixo}: coordenadas não finitas.")
    return geometria


def determinar_crs_calculo(camada, feicoes, geometrias):
    """Determina um SRC UTM comum pela localização das feições."""
    origem = camada.crs()
    if not origem.isValid():
        raise ErroMedicaoCamadas(f'Camada "{camada.name()}": SRC inválido.')
    if origem.type() in {
        Qgis.CrsType.Unknown,
        Qgis.CrsType.Geocentric,
        Qgis.CrsType.Vertical,
        Qgis.CrsType.Temporal,
    }:
        raise ErroMedicaoCamadas(
            f'Camada "{camada.name()}": SRC incompatível com medição horizontal.'
        )
    if eh_src_utm_metrico(origem):
        return origem

    geografico = QgsCoordinateReferenceSystem("EPSG:4674")
    try:
        transformacao = QgsCoordinateTransform(
            origem, geografico, camada.transformContext()
        )
        fusos = set()
        for feicao, geometria in zip(feicoes, geometrias):
            caixa = geometria.boundingBox()
            cantos = (
                QgsPointXY(caixa.xMinimum(), caixa.yMinimum()),
                QgsPointXY(caixa.xMinimum(), caixa.yMaximum()),
                QgsPointXY(caixa.xMaximum(), caixa.yMinimum()),
                QgsPointXY(caixa.xMaximum(), caixa.yMaximum()),
            )
            for canto in cantos:
                convertido = transformacao.transform(canto)
                fusos.add(identificar_fuso_hemisferio(convertido.x(), convertido.y()))
    except (QgsCsException, ErroDefinicaoSrcUtm) as erro:
        raise ErroMedicaoCamadas(
            f'Camada "{camada.name()}": não foi possível determinar o fuso UTM.'
        ) from erro
    if len(fusos) != 1:
        raise ErroMedicaoCamadas(
            f'Camada "{camada.name()}": as feições abrangem fusos ou hemisférios diferentes.'
        )
    fuso, hemisferio = next(iter(fusos))
    try:
        return obter_src_sirgas_utm(fuso, hemisferio)
    except ErroDefinicaoSrcUtm as erro:
        raise ErroMedicaoCamadas(f'Camada "{camada.name()}": {erro}') from erro


def criar_medidor_elipsoidal(crs_origem, contexto=None):
    """Configura a medição horizontal em GRS80 com SRC explícito."""
    if not isinstance(crs_origem, QgsCoordinateReferenceSystem) or not crs_origem.isValid():
        raise ErroMedicaoCamadas("SRC inválido para medição elipsoidal.")
    distancia = QgsDistanceArea()
    distancia.setSourceCrs(
        crs_origem, contexto or QgsProject.instance().transformContext()
    )
    if not distancia.setEllipsoid(ELIPSOIDE_MEDICAO):
        raise ErroMedicaoCamadas("O elipsoide GRS80 não está disponível.")
    return distancia


def medir_geometria_elipsoidal(geometria, crs_origem, grandeza, contexto=None):
    """Mede horizontalmente com QgsDistanceArea e GRS80 explícitos."""
    if geometria is None or geometria.isNull() or geometria.isEmpty():
        raise ErroMedicaoCamadas("Geometria vazia para medição elipsoidal.")
    distancia = criar_medidor_elipsoidal(crs_origem, contexto)
    try:
        if grandeza == "area":
            valor = distancia.measureArea(geometria)
        elif grandeza == "perim":
            valor = distancia.measurePerimeter(geometria)
        elif grandeza == "comp":
            valor = distancia.measureLength(geometria)
        else:
            raise ErroMedicaoCamadas("Grandeza elipsoidal inválida.")
    except QgsCsException as erro:
        raise ErroMedicaoCamadas("Falha na transformação da medição elipsoidal.") from erro
    if not math.isfinite(valor):
        raise ErroMedicaoCamadas("Resultado elipsoidal inválido.")
    return valor


def medir_poligono_cartesiano(geometria):
    """Retorna área e perímetro planos nas unidades do SRC da geometria."""
    return geometria.area(), geometria.length()


def medir_camada(
    camada,
    metodo="utm",
    origem_altura="z",
    altura_constante=None,
    confirmar_altura_elipsoidal=False,
):
    """Valida e mede integralmente uma camada sem alterar seus dados."""
    if camada is None or not camada.isValid():
        raise ErroMedicaoCamadas("A camada de medição é inválida.")
    tipo = QgsWkbTypes.geometryType(camada.wkbType())
    if tipo == Qgis.GeometryType.Line:
        tipo_nome = "linha"
    elif tipo == Qgis.GeometryType.Polygon:
        tipo_nome = "poligono"
    else:
        raise ErroMedicaoCamadas(
            f'Camada "{camada.name()}": somente linhas e polígonos são aceitos.'
        )

    feicoes = list(camada.getFeatures())
    if not feicoes:
        raise ErroMedicaoCamadas(f'Camada "{camada.name()}": não possui feições.')
    geometrias = [_validar_geometria(camada, f, tipo) for f in feicoes]
    origem = camada.crs()
    if metodo == "utm":
        crs_calculo = determinar_crs_calculo(camada, feicoes, geometrias)
        transformacao = None
        if origem != crs_calculo:
            transformacao = QgsCoordinateTransform(
                origem, crs_calculo, camada.transformContext()
            )
    elif metodo in {"elip", "sgl"}:
        if not origem.isValid():
            raise ErroMedicaoCamadas(f'Camada "{camada.name()}": SRC inválido.')
        crs_calculo = origem
        transformacao = None
    else:
        raise ErroMedicaoCamadas("Método de medição inválido.")

    medicoes = []
    for feicao, original in zip(feicoes, geometrias):
        geometria = QgsGeometry(original)
        if transformacao is not None:
            try:
                estado = geometria.transform(transformacao)
            except QgsCsException as erro:
                raise ErroMedicaoCamadas(
                    f'Camada "{camada.name()}", feição {feicao.id()}: falha de transformação.'
                ) from erro
            if estado != Qgis.GeometryOperationResult.Success:
                raise ErroMedicaoCamadas(
                    f'Camada "{camada.name()}", feição {feicao.id()}: falha de transformação.'
                )
        for vertice in geometria.vertices():
            if not math.isfinite(vertice.x()) or not math.isfinite(vertice.y()):
                raise ErroMedicaoCamadas(
                    f'Camada "{camada.name()}", feição {feicao.id()}: transformação inválida.'
                )
        if tipo_nome == "poligono":
            if metodo == "elip":
                area = medir_geometria_elipsoidal(
                    geometria, origem, "area", camada.transformContext()
                )
                perimetro = medir_geometria_elipsoidal(
                    geometria, origem, "perim", camada.transformContext()
                )
            elif metodo == "sgl":
                try:
                    area = medir_geometria_sgl(
                        geometria, origem, "area", origem_altura,
                        altura_constante, camada.transformContext()
                    ).area_m2
                    perimetro = medir_geometria_sgl(
                        geometria, origem, "perim", origem_altura,
                        altura_constante, camada.transformContext()
                    ).distancia_m
                except ErroMedicaoSgl as erro:
                    raise ErroMedicaoCamadas(
                        f'Camada "{camada.name()}", feição {feicao.id()}: {erro}'
                    ) from erro
            else:
                area, perimetro = medir_poligono_cartesiano(geometria)
            if not math.isfinite(area) or not math.isfinite(perimetro):
                raise ErroMedicaoCamadas(
                    f'Camada "{camada.name()}", feição {feicao.id()}: medição inválida.'
                )
            medicoes.append(MedicaoFeicao(feicao.id(), area, perimetro, None))
        else:
            if metodo == "sgl":
                try:
                    comprimento = medir_geometria_sgl(
                        geometria, origem, "comp", origem_altura,
                        altura_constante, camada.transformContext()
                    ).distancia_m
                except ErroMedicaoSgl as erro:
                    raise ErroMedicaoCamadas(
                        f'Camada "{camada.name()}", feição {feicao.id()}: {erro}'
                    ) from erro
            else:
                comprimento = (
                    medir_geometria_elipsoidal(
                    geometria, origem, "comp", camada.transformContext()
                    )
                    if metodo == "elip"
                    else geometria.length()
                )
            if not math.isfinite(comprimento):
                raise ErroMedicaoCamadas(
                    f'Camada "{camada.name()}", feição {feicao.id()}: medição inválida.'
                )
            medicoes.append(MedicaoFeicao(feicao.id(), None, None, comprimento))
    return ResultadoMedicaoCamada(
        camada.name(),
        crs_calculo,
        tipo_nome,
        tuple(medicoes),
        metodo,
        ELIPSOIDE_MEDICAO if metodo in {"elip", "sgl"} else "",
        origem_altura if metodo == "sgl" else "",
        metodo == "sgl" and origem_altura == "constante",
    )


def _crs_expressao(crs):
    definicao = crs.authid() or crs.toWkt()
    return definicao.replace("'", "''")


def expressao_medicao_dinamica(
    camada, crs_calculo, grandeza, fator, precisao, metodo="utm",
    origem_altura="z", altura_constante=None,
):
    """Reproduz o cálculo plano e limita a avaliação ao domínio do SRC."""
    origem = _crs_expressao(camada.crs())
    destino = _crs_expressao(crs_calculo)
    if metodo == "elip":
        return (
            "CASE WHEN $geometry IS NULL OR is_empty($geometry) "
            "OR NOT is_valid($geometry) THEN NULL ELSE "
            f"geo_agrimensor_elip_measure($geometry, '{origem}', '{grandeza}') "
            f"* {fator!r} END"
        )
    if metodo == "sgl":
        altura = "NULL" if altura_constante is None else repr(float(altura_constante))
        return (
            "CASE WHEN $geometry IS NULL OR is_empty($geometry) "
            "OR NOT is_valid($geometry) THEN NULL ELSE "
            f"geo_agrimensor_sgl_measure($geometry, '{origem}', '{grandeza}', "
            f"'{origem_altura}', {altura}) * {fator!r} END"
        )
    geometria_calculo = (
        "$geometry"
        if camada.crs() == crs_calculo
        else f"transform($geometry, '{origem}', '{destino}')"
    )
    geometria_geo = f"transform($geometry, '{origem}', 'EPSG:4674')"
    limites = crs_calculo.bounds()
    calculo = {
        "area": f"area(@g_calc) * {fator!r}",
        "perim": f"perimeter(@g_calc) * {fator!r}",
        "comp": f"length(@g_calc) * {fator!r}",
    }[grandeza]
    return (
        f"with_variable('g_calc', {geometria_calculo}, "
        f"with_variable('g_geo', {geometria_geo}, "
        "CASE WHEN $geometry IS NULL OR is_empty($geometry) "
        "OR NOT is_valid($geometry) "
        f"OR x_min(@g_geo) < {limites.xMinimum()!r} "
        f"OR x_max(@g_geo) > {limites.xMaximum()!r} "
        f"OR y_min(@g_geo) < {limites.yMinimum()!r} "
        f"OR y_max(@g_geo) > {limites.yMaximum()!r} "
        f"THEN NULL ELSE {calculo} END))"
    )


def _base_metodo(metodo):
    return f"{PROPRIEDADE_RAIZ}/{metodo}"


def _chave_campo(grandeza, metodo="utm"):
    return f"{_base_metodo(metodo)}/{grandeza}_field"


def _assinatura_rotulagem(camada):
    if camada.labeling() is None:
        return ""
    configuracao = camada.labeling().settings()
    formato = configuracao.format()
    buffer = formato.buffer()
    return "|".join(
        str(valor)
        for valor in (
            configuracao.fieldName,
            configuracao.isExpression,
            int(configuracao.placement),
            int(configuracao.multilineAlign),
            formato.font().family(),
            formato.size(),
            formato.color().name(),
            buffer.enabled(),
            buffer.size(),
            buffer.color().name(),
        )
    )


def _validar_substituicao_campo_fisico(camada, indice, nome):
    """Garante que apenas um atributo comum e removível seja substituído."""
    origem = camada.fields().fieldOrigin(indice)
    if origem == Qgis.FieldOrigin.Join:
        raise ErroMedicaoCamadas(
            f'Camada "{camada.name()}": o campo "{nome}" vem de uma junção '
            "e não pode ser substituído."
        )
    if origem not in (Qgis.FieldOrigin.Provider, Qgis.FieldOrigin.Edit):
        raise ErroMedicaoCamadas(
            f'Camada "{camada.name()}": a origem do campo "{nome}" não '
            "permite substituição segura."
        )
    campo = camada.fields()[indice]
    if int(campo.constraints().constraints()):
        raise ErroMedicaoCamadas(
            f'Camada "{camada.name()}": o campo protegido "{nome}" possui '
            "restrições e não será substituído."
        )
    if origem == Qgis.FieldOrigin.Provider:
        indice_provedor = camada.fields().fieldOriginIndex(indice)
        if indice_provedor in camada.dataProvider().pkAttributeIndexes():
            raise ErroMedicaoCamadas(
                f'Camada "{camada.name()}": o campo de chave primária "{nome}" '
                "não pode ser substituído."
            )
        if not (
            camada.dataProvider().capabilities()
            & Qgis.VectorProviderCapability.DeleteAttributes
        ):
            raise ErroMedicaoCamadas(
                f'Camada "{camada.name()}": o provedor não permite substituir '
                f'o campo físico "{nome}".'
            )
    if camada.readOnly():
        raise ErroMedicaoCamadas(
            f'Camada "{camada.name()}": a camada é somente leitura e o campo '
            f'"{nome}" não pode ser substituído.'
        )


def preparar_plano_camadas_dinamicas(
    camadas,
    unidade_distancia,
    unidade_area,
    precisao,
    criar_rotulos=True,
    confirmar_substituicao_rotulos=False,
    metodo="utm",
    origem_altura="z",
    altura_constante=None,
    confirmar_altura_elipsoidal=False,
    substituir_campos_existentes=True,
):
    """Valida todas as camadas e conflitos antes de qualquer alteração."""
    if not camadas:
        raise ErroMedicaoCamadas("Selecione uma ou mais camadas.")
    if unidade_distancia not in FATORES_DISTANCIA:
        raise ErroMedicaoCamadas("Unidade de distância inválida.")
    if unidade_area not in FATORES_AREA:
        raise ErroMedicaoCamadas("Unidade de área inválida.")
    if not 0 <= precisao <= 12:
        raise ErroMedicaoCamadas("A precisão deve estar entre 0 e 12.")

    planos = []
    for camada in camadas:
        resultado = medir_camada(
            camada, metodo, origem_altura, altura_constante,
            confirmar_altura_elipsoidal
        )
        especificacoes = []
        if resultado.tipo_geometria == "poligono":
            especificacoes.extend(
                [
                    ("area", unidade_area, FATORES_AREA[unidade_area]),
                    (
                        "perim",
                        unidade_distancia,
                        FATORES_DISTANCIA[unidade_distancia],
                    ),
                ]
            )
        else:
            especificacoes.append(
                (
                    "comp",
                    unidade_distancia,
                    FATORES_DISTANCIA[unidade_distancia],
                )
            )

        campos = []
        for grandeza, unidade, fator in especificacoes:
            nome = nome_campo_medicao(grandeza, metodo, unidade)
            nome_anterior = str(
                camada.customProperty(_chave_campo(grandeza, metodo), "")
            )
            indice_desejado = camada.fields().indexOf(nome)
            gerenciado = (
                indice_desejado >= 0
                and nome == nome_anterior
                and bool(camada.expressionField(indice_desejado))
            )
            substituir_existente = indice_desejado >= 0 and not gerenciado
            existente_virtual = bool(
                indice_desejado >= 0
                and camada.expressionField(indice_desejado)
            )
            if substituir_existente and not substituir_campos_existentes:
                raise ErroMedicaoCamadas(
                    f'Camada "{camada.name()}": o campo de medição "{nome}" '
                    "já existe. Ative a opção avançada \"Substituir campos "
                    "de medição existentes\" para convertê-lo em campo virtual "
                    "dinâmico."
                )
            if substituir_existente and not existente_virtual:
                _validar_substituicao_campo_fisico(camada, indice_desejado, nome)
            if nome_anterior and nome_anterior != nome:
                indice_anterior = camada.fields().indexOf(nome_anterior)
                if not (
                    indice_anterior >= 0
                    and camada.expressionField(indice_anterior)
                ):
                    # Campos materializados por exportação/reprojeção são
                    # dados comuns e devem permanecer intactos.
                    nome_anterior = ""
            elif nome_anterior and indice_desejado < 0:
                nome_anterior = ""
            expressao = expressao_medicao_dinamica(
                camada,
                resultado.crs_calculo,
                grandeza,
                fator,
                precisao,
                metodo,
                origem_altura,
                altura_constante,
            )
            campos.append(
                PlanoCampoVirtual(
                    grandeza,
                    nome,
                    expressao,
                    precisao,
                    nome_anterior,
                    substituir_existente,
                    existente_virtual,
                )
            )

        marcador_rotulagem = bool(
            camada.customProperty(f"{PROPRIEDADE_RAIZ}/labeling", False)
            or camada.customProperty(f"{PROPRIEDADE_BASE}/labeling", False)
        )
        assinatura_salva = str(
            camada.customProperty(
                f"{PROPRIEDADE_RAIZ}/labeling_signature",
                camada.customProperty(
                    f"{PROPRIEDADE_BASE}/labeling_signature", ""
                ),
            )
        )
        rotulagem_gerenciada = (
            marcador_rotulagem
            and assinatura_salva
            and assinatura_salva == _assinatura_rotulagem(camada)
        )
        if (
            criar_rotulos
            and camada.labeling() is not None
            and not rotulagem_gerenciada
            and not confirmar_substituicao_rotulos
        ):
            raise ErroMedicaoCamadas(
                f'Camada "{camada.name()}": possui rotulagem não gerenciada. '
                "Confirme explicitamente a substituição da rotulagem existente."
            )
        planos.append(
            PlanoCamadaDinamica(
                camada,
                resultado,
                tuple(campos),
                criar_rotulos or rotulagem_gerenciada,
                confirmar_substituicao_rotulos,
                unidade_distancia,
                unidade_area,
                precisao,
                origem_altura if metodo == "sgl" else "",
                altura_constante if metodo == "sgl" else None,
            )
        )
    return tuple(planos)


def _expressao_rotulo(plano):
    campos = {campo.grandeza: campo.nome for campo in plano.campos}

    def numero(nome):
        return (
            f"replace(format_number(\"{nome}\", {plano.precisao}, 'en', true, false), '.', ',')"
        )

    sufixo = "'\\nSGL — Estimado'" if plano.resultado.estimada else "''"
    if plano.resultado.tipo_geometria == "poligono":
        base = (
            f"concat('Área: ', {numero(campos['area'])}, ' {plano.unidade_area}', "
            f"'\\n', 'Perímetro: ', {numero(campos['perim'])}, "
            f"' {plano.unidade_distancia}')"
        )
    else:
        base = (
        f"concat('Comprimento: ', {numero(campos['comp'])}, "
        f"' {plano.unidade_distancia}')"
        )
    return f"concat({base}, {sufixo})"


def _aplicar_rotulagem_medicao(plano):
    formato = QgsTextFormat()
    formato.setFont(QFont("Arial"))
    formato.setSize(10.0)
    formato.setSizeUnit(Qgis.RenderUnit.Points)
    formato.setColor(QColor(Qt.GlobalColor.black))
    buffer = QgsTextBufferSettings()
    buffer.setEnabled(True)
    buffer.setColor(QColor(Qt.GlobalColor.white))
    buffer.setSize(1.0)
    buffer.setSizeUnit(Qgis.RenderUnit.Millimeters)
    formato.setBuffer(buffer)

    configuracao = QgsPalLayerSettings()
    configuracao.enabled = True
    configuracao.fieldName = _expressao_rotulo(plano)
    configuracao.isExpression = True
    configuracao.multilineAlign = Qgis.LabelMultiLineAlignment.Center
    if plano.resultado.tipo_geometria == "poligono":
        configuracao.placement = Qgis.LabelPlacement.OverPoint
        configuracao.quadOffset = Qgis.LabelQuadrantPosition.Over
        configuracao.centroidInside = True
        configuracao.centroidWhole = False
        configuracao.fitInPolygonOnly = False
        configuracao.dist = 0.0
    else:
        configuracao.placement = Qgis.LabelPlacement.Line
    configuracao.setFormat(formato)
    plano.camada.setLabeling(QgsVectorLayerSimpleLabeling(configuracao))
    plano.camada.setLabelsEnabled(True)
    plano.camada.setCustomProperty(f"{PROPRIEDADE_RAIZ}/labeling", True)
    plano.camada.setCustomProperty(
        f"{_base_metodo(plano.resultado.metodo)}/labeling", True
    )
    plano.camada.setCustomProperty(
        f"{PROPRIEDADE_RAIZ}/labeling_signature",
        _assinatura_rotulagem(plano.camada),
    )


def aplicar_plano_camadas_dinamicas(planos):
    """Cria/atualiza os campos virtuais e a rotulagem previamente validados."""
    resumos = []
    for plano in planos:
        acoes = []
        exige_edicao = any(
            campo.substituir_existente and not campo.existente_virtual
            for campo in plano.campos
        )
        iniciou_edicao = False
        adicionados = []
        if exige_edicao and not plano.camada.isEditable():
            if not plano.camada.startEditing():
                raise ErroMedicaoCamadas(
                    f'Camada "{plano.camada.name()}": não foi possível iniciar '
                    "a edição necessária para substituir os campos de medição."
                )
            iniciou_edicao = True
        try:
            for campo in plano.campos:
                if campo.nome_anterior and campo.nome_anterior != campo.nome:
                    indice_anterior = plano.camada.fields().indexOf(campo.nome_anterior)
                    if (
                        indice_anterior >= 0
                        and plano.camada.expressionField(indice_anterior)
                    ):
                        plano.camada.removeExpressionField(indice_anterior)
                        acoes.append(f"removido {campo.nome_anterior}")

                definicao = QgsField(
                    campo.nome,
                    QMetaType.Type.Double,
                    "double",
                    20,
                    campo.precisao,
                )
                indice = plano.camada.fields().indexOf(campo.nome)
                if indice >= 0:
                    if campo.substituir_existente and not campo.existente_virtual:
                        if not plano.camada.deleteAttribute(indice):
                            raise ErroMedicaoCamadas(
                                f'Camada "{plano.camada.name()}": falha ao substituir '
                                f'o campo físico "{campo.nome}".'
                            )
                    else:
                        plano.camada.removeExpressionField(indice)
                    acao = "substituído" if campo.substituir_existente else "atualizado"
                else:
                    acao = "criado"
                novo_indice = plano.camada.addExpressionField(
                    campo.expressao, definicao
                )
                if novo_indice < 0:
                    raise ErroMedicaoCamadas(
                        f'Camada "{plano.camada.name()}": falha ao criar ou atualizar '
                        f'o campo "{campo.nome}".'
                    )
                adicionados.append(campo.nome)
                acoes.append(f"{acao} {campo.nome}")

            if iniciou_edicao and not plano.camada.commitChanges():
                erros = "; ".join(plano.camada.commitErrors())
                raise ErroMedicaoCamadas(
                    f'Camada "{plano.camada.name()}": falha ao confirmar a '
                    f"substituição dos campos. {erros}"
                )
        except Exception:
            for nome_adicionado in reversed(adicionados):
                indice_adicionado = plano.camada.fields().indexOf(nome_adicionado)
                if (
                    indice_adicionado >= 0
                    and plano.camada.expressionField(indice_adicionado)
                ):
                    plano.camada.removeExpressionField(indice_adicionado)
            if iniciou_edicao and plano.camada.isEditable():
                plano.camada.rollBack()
            raise

        for campo in plano.campos:
            plano.camada.setCustomProperty(
                _chave_campo(campo.grandeza, plano.resultado.metodo), campo.nome
            )

        plano.camada.setCustomProperty(
            f"{_base_metodo(plano.resultado.metodo)}/crs",
            _crs_expressao(plano.resultado.crs_calculo),
        )
        plano.camada.setCustomProperty(
            f"{_base_metodo(plano.resultado.metodo)}/precision", plano.precisao
        )
        if plano.resultado.metodo == "sgl":
            base_sgl = _base_metodo("sgl")
            plano.camada.setCustomProperty(
                f"{base_sgl}/altitude_source", plano.origem_altura
            )
            plano.camada.setCustomProperty(
                f"{base_sgl}/constant_height",
                plano.altura_constante if plano.altura_constante is not None else "",
            )
            plano.camada.setCustomProperty(
                f"{base_sgl}/estimated", plano.resultado.estimada
            )
            for campo in plano.campos:
                indice = plano.camada.fields().indexOf(campo.nome)
                alias = (
                    f"{campo.nome} — SGL estimado"
                    if plano.resultado.estimada
                    else ""
                )
                plano.camada.setFieldAlias(indice, alias)
        if plano.criar_rotulos:
            _aplicar_rotulagem_medicao(plano)
            acoes.append("rotulagem atualizada")
        plano.camada.triggerRepaint()
        resumos.append(f'Camada "{plano.camada.name()}": ' + "; ".join(acoes))
    return tuple(resumos)
