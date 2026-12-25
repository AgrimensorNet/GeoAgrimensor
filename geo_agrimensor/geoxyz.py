"""Regras técnicas da importação GeoXYZ, independentes do diálogo."""

import math
from pathlib import Path

from qgis.PyQt.QtCore import QMetaType, Qt
from qgis.PyQt.QtGui import QColor, QFont
from qgis.core import (
    QgsCoordinateReferenceSystem,
    QgsCoordinateTransform,
    QgsCsException,
    QgsFeature,
    QgsField,
    QgsGeometry,
    QgsPoint,
    QgsPointXY,
    QgsPalLayerSettings,
    QgsProject,
    QgsTextBufferSettings,
    QgsTextFormat,
    Qgis,
    QgsVectorFileWriter,
    QgsVectorLayer,
    QgsVectorLayerSimpleLabeling,
    QgsWkbTypes,
)

from .utm_crs import (
    ErroDefinicaoSrcUtm,
    identificar_fuso_hemisferio,
    obter_src_sirgas_utm,
)


class ErroGeoXYZ(Exception):
    """Erro esperado de entrada ou criação da camada GeoXYZ."""


class ErroExportacaoGeoXYZ(Exception):
    """Erro esperado de validação da exportação GeoXYZ."""


def converter_numero_individual(texto, nome, obrigatorio=True):
    """Converte ponto ou vírgula decimal, rejeitando representações ambíguas."""
    valor = texto.strip()
    if not valor:
        if obrigatorio:
            raise ErroGeoXYZ(f"Informe a coordenada {nome}.")
        return None
    if "." in valor and "," in valor:
        raise ErroGeoXYZ(
            f"A coordenada {nome} usa separadores decimais ambíguos."
        )
    try:
        numero = float(valor.replace(",", "."))
    except ValueError as erro:
        raise ErroGeoXYZ(f"A coordenada {nome} não é um número válido.") from erro
    if not math.isfinite(numero):
        raise ErroGeoXYZ(f"A coordenada {nome} deve ser finita.")
    return numero


def geometria_de_coordenadas(texto_x, texto_y, texto_z=""):
    """Cria Point 2D ou PointZ sem inventar altitude."""
    x = converter_numero_individual(texto_x, "X")
    y = converter_numero_individual(texto_y, "Y")
    z = converter_numero_individual(texto_z, "Z", obrigatorio=False)
    if z is None:
        return QgsGeometry.fromPointXY(QgsPointXY(x, y))
    return QgsGeometry(QgsPoint(x, y, z))


def geometria_de_wkt(texto):
    """Interpreta WKT nativamente e aceita exclusivamente Point ou PointZ."""
    if not texto.strip():
        raise ErroGeoXYZ("Informe a geometria WKT.")
    geometria = QgsGeometry.fromWkt(texto)
    if geometria.isNull() or geometria.isEmpty():
        raise ErroGeoXYZ("A geometria WKT é inválida ou vazia.")

    tipo = geometria.wkbType()
    if (
        QgsWkbTypes.geometryType(tipo) != Qgis.GeometryType.Point
        or QgsWkbTypes.isMultiType(tipo)
    ):
        raise ErroGeoXYZ("A geometria deve conter exatamente um ponto.")
    if QgsWkbTypes.hasM(tipo):
        raise ErroGeoXYZ("Geometrias com dimensão M não são aceitas.")
    if tipo not in (Qgis.WkbType.Point, Qgis.WkbType.PointZ):
        raise ErroGeoXYZ("A geometria deve ser Point 2D ou PointZ.")

    ponto = geometria.constGet()
    coordenadas = [ponto.x(), ponto.y()]
    if QgsWkbTypes.hasZ(tipo):
        coordenadas.append(ponto.z())
    if not all(math.isfinite(valor) for valor in coordenadas):
        raise ErroGeoXYZ("A geometria possui coordenadas inválidas.")
    return geometria


def validar_geometria_e_src(geometria, crs):
    """Valida SRC e limites angulares quando as coordenadas são geográficas."""
    if not isinstance(crs, QgsCoordinateReferenceSystem) or not crs.isValid():
        raise ErroGeoXYZ("Selecione um SRC de entrada válido.")
    if crs.type() in {
        Qgis.CrsType.Unknown,
        Qgis.CrsType.Geocentric,
        Qgis.CrsType.Vertical,
        Qgis.CrsType.Temporal,
    }:
        raise ErroGeoXYZ("Selecione um SRC com componente horizontal compatível.")
    ponto = geometria.constGet()
    if crs.isGeographic():
        if ponto.x() < -180.0 or ponto.x() > 180.0:
            raise ErroGeoXYZ("A longitude deve estar entre -180° e 180°.")
        if ponto.y() < -90.0 or ponto.y() > 90.0:
            raise ErroGeoXYZ("A latitude deve estar entre -90° e 90°.")


def texto_previa(geometria):
    """Representa a geometria com a precisão máxima do WKT do QGIS."""
    return geometria.asWkt(17)


def criar_camada_resultado(geometria, crs, nome_ponto="", descricao=""):
    """Cria uma camada completa em memória, ainda sem adicioná-la ao projeto."""
    validar_geometria_e_src(geometria, crs)
    tipo = "PointZ" if QgsWkbTypes.hasZ(geometria.wkbType()) else "Point"
    camada = QgsVectorLayer(tipo, "GeoXYZ", "memory")
    if not camada.isValid():
        raise ErroGeoXYZ("Não foi possível criar a camada de pontos.")
    camada.setCrs(crs)
    provedor = camada.dataProvider()
    if not provedor.addAttributes(
        [
            QgsField("Nome", QMetaType.Type.QString),
            QgsField("Descrição", QMetaType.Type.QString),
        ]
    ):
        raise ErroGeoXYZ("Não foi possível criar os atributos da camada.")
    camada.updateFields()
    feicao = QgsFeature(camada.fields())
    feicao.setGeometry(geometria)
    feicao.setAttributes([nome_ponto, descricao])
    if not provedor.addFeature(feicao):
        raise ErroGeoXYZ("Não foi possível adicionar o ponto à camada.")
    camada.updateExtents()
    return camada


def salvar_camada_geopackage(camada, caminho, project=None):
    """Grava uma camada validada em um novo GeoPackage."""
    destino = Path(caminho)
    if destino.suffix.lower() != ".gpkg":
        destino = destino.with_suffix(".gpkg")
    opcoes = QgsVectorFileWriter.SaveVectorOptions()
    opcoes.driverName = "GPKG"
    opcoes.layerName = "GeoXYZ"
    opcoes.actionOnExistingFile = QgsVectorFileWriter.ActionOnExistingFile.CreateOrOverwriteFile
    contexto = (project or QgsProject.instance()).transformContext()
    resultado = QgsVectorFileWriter.writeAsVectorFormatV3(
        camada, str(destino), contexto, opcoes
    )
    if resultado[0] != QgsVectorFileWriter.WriterError.NoError:
        detalhe = resultado[1] or "erro desconhecido"
        raise ErroGeoXYZ(f"Não foi possível salvar o GeoPackage: {detalhe}")
    saida = QgsVectorLayer(f"{destino}|layername=GeoXYZ", "GeoXYZ", "ogr")
    if not saida.isValid() or saida.featureCount() != 1:
        raise ErroGeoXYZ("O GeoPackage criado não pôde ser validado.")
    return saida, str(destino)


def aplicar_rotulagem_nome(camada):
    """Aplica rótulo editável pelo QGIS sem alterar feições ou simbologia."""
    if camada.fields().indexOf("Nome") < 0:
        raise ErroGeoXYZ('A camada não possui o campo "Nome" para rotulagem.')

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
    configuracao.fieldName = "Nome"
    configuracao.isExpression = False
    configuracao.placement = Qgis.LabelPlacement.AroundPoint
    configuracao.dist = 2.0
    configuracao.distUnits = Qgis.RenderUnit.Millimeters
    configuracao.setFormat(formato)

    camada.setLabeling(QgsVectorLayerSimpleLabeling(configuracao))
    camada.setLabelsEnabled(True)
    camada.triggerRepaint()


def _validar_ponto_exportacao(feicao):
    geometria = feicao.geometry()
    if geometria.isNull() or geometria.isEmpty():
        raise ErroExportacaoGeoXYZ(
            f"A feição {feicao.id()} possui geometria vazia."
        )
    tipo = geometria.wkbType()
    if tipo not in (Qgis.WkbType.Point, Qgis.WkbType.PointZ):
        raise ErroExportacaoGeoXYZ(
            f"A feição {feicao.id()} não possui geometria Point ou PointZ compatível."
        )
    ponto = geometria.constGet()
    if not math.isfinite(ponto.x()) or not math.isfinite(ponto.y()):
        raise ErroExportacaoGeoXYZ(
            f"A feição {feicao.id()} possui coordenadas inválidas."
        )
    return geometria, ponto


def determinar_src_exportacao(
    camada, feicoes, modo, project=None, crs_personalizado=None
):
    """Resolve um único SRC horizontal para todos os pontos selecionados."""
    projeto = project or QgsProject.instance()
    origem = camada.crs()
    if not origem.isValid():
        raise ErroExportacaoGeoXYZ("O SRC original da camada é inválido.")
    if modo == "original":
        destino = origem
    elif modo == "projeto":
        destino = projeto.crs()
    elif modo == "geografico":
        destino = QgsCoordinateReferenceSystem("EPSG:4674")
    elif modo == "personalizado":
        destino = crs_personalizado
    elif modo == "utm":
        geografico = QgsCoordinateReferenceSystem("EPSG:4674")
        if not geografico.isValid():
            raise ErroExportacaoGeoXYZ("O SRC SIRGAS 2000 (EPSG:4674) não está disponível.")
        try:
            transformacao = QgsCoordinateTransform(
                origem, geografico, projeto.transformContext()
            )
            fusos = set()
            for feicao in feicoes:
                _, ponto = _validar_ponto_exportacao(feicao)
                ponto_geo = transformacao.transform(ponto.x(), ponto.y())
                fusos.add(identificar_fuso_hemisferio(ponto_geo.x(), ponto_geo.y()))
        except (QgsCsException, ErroDefinicaoSrcUtm) as erro:
            raise ErroExportacaoGeoXYZ(
                "Não foi possível identificar o fuso UTM dos pontos selecionados."
            ) from erro
        if len(fusos) != 1:
            raise ErroExportacaoGeoXYZ(
                "Os pontos estão em fusos ou hemisférios diferentes. "
                "Selecione um SRC personalizado comum."
            )
        fuso, hemisferio = next(iter(fusos))
        try:
            destino = obter_src_sirgas_utm(fuso, hemisferio)
        except ErroDefinicaoSrcUtm as erro:
            raise ErroExportacaoGeoXYZ(str(erro)) from erro
    else:
        raise ErroExportacaoGeoXYZ("A opção de SRC de saída é inválida.")

    if not isinstance(destino, QgsCoordinateReferenceSystem) or not destino.isValid():
        raise ErroExportacaoGeoXYZ("O SRC de saída é inválido.")
    if destino.type() in {
        Qgis.CrsType.Unknown,
        Qgis.CrsType.Geocentric,
        Qgis.CrsType.Vertical,
        Qgis.CrsType.Temporal,
    }:
        raise ErroExportacaoGeoXYZ("Selecione um SRC de saída horizontal compatível.")
    return destino


def _altitude_exportacao(feicao, ponto, origem_altitude, campo_altitude):
    if origem_altitude == "sem":
        return None
    if origem_altitude == "geometria":
        if not QgsWkbTypes.hasZ(feicao.geometry().wkbType()):
            raise ErroExportacaoGeoXYZ(
                f"A feição {feicao.id()} não possui altitude na geometria."
            )
        altitude = ponto.z()
    elif origem_altitude == "atributo":
        indice = feicao.fields().indexOf(campo_altitude)
        if indice < 0:
            raise ErroExportacaoGeoXYZ("Selecione um campo de altitude válido.")
        valor = feicao.attribute(indice)
        if valor is None or isinstance(valor, bool) or str(valor).strip() == "":
            raise ErroExportacaoGeoXYZ(
                f"A feição {feicao.id()} possui altitude vazia no campo {campo_altitude}."
            )
        try:
            altitude = float(str(valor).strip().replace(",", "."))
        except ValueError as erro:
            raise ErroExportacaoGeoXYZ(
                f"A feição {feicao.id()} possui altitude inválida no campo {campo_altitude}."
            ) from erro
    else:
        raise ErroExportacaoGeoXYZ("A origem da altitude é inválida.")
    if not math.isfinite(altitude):
        raise ErroExportacaoGeoXYZ(
            f"A feição {feicao.id()} possui altitude inválida."
        )
    return altitude


def _formatar_coordenada(valor, casas=None):
    if casas is None:
        return repr(float(valor))
    return f"{valor:.{casas}f}"


def gerar_wkt_exportacao(
    camada,
    feicoes,
    crs_saida,
    origem_altitude="geometria",
    campo_altitude="",
    casas_xy=None,
    casas_z=None,
    project=None,
):
    """Gera uma linha Point/PointZ por feição, ordenada por ID."""
    if camada is None:
        raise ErroExportacaoGeoXYZ("Selecione uma camada de pontos.")
    feicoes = sorted(list(feicoes), key=lambda feicao: feicao.id())
    if not feicoes:
        raise ErroExportacaoGeoXYZ("Selecione um ou mais pontos no mapa.")
    if not crs_saida.isValid():
        raise ErroExportacaoGeoXYZ("O SRC de saída é inválido.")
    if casas_xy is not None and not 0 <= casas_xy <= 15:
        raise ErroExportacaoGeoXYZ("A precisão X/Y deve estar entre 0 e 15 casas.")
    if casas_z is not None and not 0 <= casas_z <= 15:
        raise ErroExportacaoGeoXYZ("A precisão Z deve estar entre 0 e 15 casas.")

    projeto = project or QgsProject.instance()
    origem = camada.crs()
    if not origem.isValid():
        raise ErroExportacaoGeoXYZ("O SRC original da camada é inváido.")
    try:
        transformacao = QgsCoordinateTransform(
            origem, crs_saida, projeto.transformContext()
        )
    except QgsCsException as erro:
        raise ErroExportacaoGeoXYZ("Falha ao preparar a transformação de SRC.") from erro

    linhas = []
    for feicao in feicoes:
        _, ponto = _validar_ponto_exportacao(feicao)
        try:
            horizontal = transformacao.transform(ponto.x(), ponto.y())
        except QgsCsException as erro:
            raise ErroExportacaoGeoXYZ(
                f"Falha ao transformar a feição {feicao.id()}."
            ) from erro
        if not math.isfinite(horizontal.x()) or not math.isfinite(horizontal.y()):
            raise ErroExportacaoGeoXYZ(
                f"A transformação da feição {feicao.id()} resultou em coordenadas inválidas."
            )
        if crs_saida.isGeographic() and (
            horizontal.x() < -180.0
            or horizontal.x() > 180.0
            or horizontal.y() < -90.0
            or horizontal.y() > 90.0
        ):
            raise ErroExportacaoGeoXYZ(
                f"A feição {feicao.id()} está fora dos limites de longitude/latitude."
            )
        altitude = _altitude_exportacao(
            feicao, ponto, origem_altitude, campo_altitude
        )
        x = _formatar_coordenada(horizontal.x(), casas_xy)
        y = _formatar_coordenada(horizontal.y(), casas_xy)
        if altitude is None:
            linhas.append(f"Point ({x} {y})")
        else:
            z = _formatar_coordenada(altitude, casas_z)
            linhas.append(f"Point Z ({x} {y} {z})")
    return "\n".join(linhas)
