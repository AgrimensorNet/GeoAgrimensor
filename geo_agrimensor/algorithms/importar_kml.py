"""Importação local de geometrias KML/KMZ com o driver LIBKML do GDAL."""

from collections import defaultdict
from pathlib import Path
from uuid import uuid4
from zlib import error as ErroCompactacao
from zipfile import BadZipFile, ZipFile

from osgeo import gdal
from qgis import utils
from qgis.PyQt import sip
from qgis.PyQt.QtCore import QByteArray, QMetaType, QXmlStreamReader, QXmlStreamWriter
from qgis.PyQt.QtGui import QIcon
from qgis.core import (
    Qgis,
    QgsCoordinateReferenceSystem,
    QgsCoordinateTransform,
    QgsCsException,
    QgsFeature,
    QgsFeatureSink,
    QgsField,
    QgsFields,
    QgsGeometry,
    QgsProcessing,
    QgsProcessingAlgorithm,
    QgsProcessingException,
    QgsProcessingLayerPostProcessorInterface,
    QgsProcessingParameterCrs,
    QgsProcessingParameterFeatureSink,
    QgsProcessingParameterFile,
    QgsWkbTypes,
)

_LIMITE = 64 * 1024 * 1024
_TIPOS = {
    Qgis.GeometryType.Point: ("POINTS", "Pontos", Qgis.WkbType.MultiPoint, Qgis.ProcessingSourceType.VectorPoint),
    Qgis.GeometryType.Line: ("LINES", "Linhas", Qgis.WkbType.MultiLineString, Qgis.ProcessingSourceType.VectorLine),
    Qgis.GeometryType.Polygon: ("POLYGONS", "Polígonos", Qgis.WkbType.MultiPolygon, Qgis.ProcessingSourceType.VectorPolygon),
}


def _xml_local(dados):
    """Lê o XML sem resolver recursos externos e entrega apenas conteúdo local ao GDAL."""
    leitor = QXmlStreamReader(dados)
    saida = QByteArray()
    escritor = QXmlStreamWriter(saida)
    token = QXmlStreamReader.TokenType
    raiz = False
    while not leitor.atEnd():
        tipo = leitor.readNext()
        if tipo in (token.DTD, token.EntityReference):
            raise QgsProcessingException("KML inválido: DTD e entidades XML não são permitidas.")
        if tipo in (token.ProcessingInstruction, token.Comment):
            continue
        if tipo == token.StartElement:
            nome = str(leitor.name())
            if not raiz:
                if nome != "kml":
                    raise QgsProcessingException("Arquivo inválido: a raiz do documento deve ser kml.")
                raiz = True
            if nome in {"NetworkLink", "Link", "Url", "href", "styleUrl"}:
                leitor.skipCurrentElement()
                continue
            if nome == "SchemaData":
                escritor.writeStartElement(str(leitor.namespaceUri()), nome)
                for atributo in leitor.attributes():
                    if str(atributo.name()) != "schemaUrl" or str(atributo.value()).startswith("#"):
                        escritor.writeAttribute(atributo)
                continue
        if tipo != token.Invalid:
            escritor.writeCurrentToken(leitor)
    if leitor.hasError() or not raiz:
        raise QgsProcessingException(f"XML inválido: {leitor.errorString()}")
    return bytes(saida)


def _ler_kml(caminho):
    if caminho.suffix.lower() == ".kmz":
        with ZipFile(caminho) as arquivo:
            entradas = [i for i in arquivo.infolist()
                        if not i.is_dir() and i.filename.lower().endswith(".kml")]
            principais = [i for i in entradas if i.filename.lower() == "doc.kml"]
            if not entradas:
                raise QgsProcessingException("KMZ vazio ou sem documento KML.")
            if len(principais) != 1 and len(entradas) != 1:
                raise QgsProcessingException("KMZ ambíguo: indique o documento principal como doc.kml.")
            entrada = (principais or entradas)[0]
            if entrada.file_size > _LIMITE:
                raise QgsProcessingException("O documento KML excede 64 MiB.")
            with arquivo.open(entrada) as fluxo:
                dados = fluxo.read(_LIMITE + 1)
    else:
        with caminho.open("rb") as fluxo:
            dados = fluxo.read(_LIMITE + 1)
    if not dados.strip():
        raise QgsProcessingException("O documento KML está vazio.")
    if len(dados) > _LIMITE:
        raise QgsProcessingException("O documento KML excede 64 MiB.")
    return _xml_local(dados)


def _partes(geometria):
    if geometria.isEmpty():
        return
    if geometria.isMultipart():
        for parte in geometria.asGeometryCollection():
            yield from _partes(parte)
    elif geometria.type() in _TIPOS:
        yield geometria


def _ler_feicoes(dados, feedback):
    caminho = f"/vsimem/{uuid4().hex}.kml"
    grupos = defaultdict(list)
    gdal.FileFromMemBuffer(caminho, dados)
    fonte = None
    try:
        fonte = gdal.OpenEx(caminho, gdal.OF_VECTOR, allowed_drivers=["LIBKML"])
        if fonte is None:
            raise QgsProcessingException("KML inválido ou driver LIBKML indisponível.")
        for camada in fonte:
            for registro in camada:
                if feedback.isCanceled():
                    return {}
                original = registro.GetGeometryRef()
                if original is None:
                    continue
                geometria = QgsGeometry()
                geometria.fromWkb(bytes(original.ExportToIsoWkb()))
                atributos = registro.items()
                partes = defaultdict(list)
                for parte in _partes(geometria):
                    partes[parte.type()].append(parte)
                for tipo, itens in partes.items():
                    grupos[tipo].append((itens, atributos))
    finally:
        fonte = None
        gdal.Unlink(caminho)
    return grupos


class _EnquadrarImportacao(QgsProcessingLayerPostProcessorInterface):
    # O QGIS assume o objeto C++, mas o callback Python precisa sobreviver
    # até o Processing terminar de carregar as camadas no projeto.
    _pendentes = set()

    def __init__(self, destinos):
        super().__init__()
        self.destinos = destinos
        self._pendentes.difference_update(
            [item for item in self._pendentes if sip.isdeleted(item)]
        )
        self._pendentes.add(self)

    def postProcessLayer(self, layer, context, feedback):
        try:
            if feedback.isCanceled() or utils.iface is None:
                return
            canvas = utils.iface.mapCanvas()
            if canvas is None:
                return
            mapa = canvas.mapSettings()
            conjunta = None
            for destino in self.destinos:
                projeto = context.layerToLoadOnCompletionDetails(destino).project
                camada = context.getMapLayer(destino)
                if projeto is None or camada is None or projeto.mapLayer(camada.id()) is None:
                    return
                if camada.featureCount() == 0:
                    continue
                transformacao = QgsCoordinateTransform(
                    camada.crs(), mapa.destinationCrs(), mapa.transformContext()
                )
                try:
                    # transformBoundingBox reduz caixas de largura ou altura zero
                    # a um ponto. Para linhas, transformar os dois extremos.
                    extensao = camada.extent()
                    if extensao.isEmpty():
                        caixa = transformacao.transform(extensao)
                    else:
                        caixa = transformacao.transformBoundingBox(extensao)
                except QgsCsException:
                    feedback.pushWarning("Não foi possível enquadrar as camadas no SRC do mapa.")
                    return
                if not caixa.isFinite():
                    return
                if conjunta is None:
                    conjunta = caixa
                else:
                    conjunta.combineExtentWith(caixa)

            if conjunta is None:
                return
            tamanho = max(conjunta.width(), conjunta.height())
            if tamanho == 0:
                canvas.setCenter(conjunta.center())
                canvas.zoomScale(1000)
            else:
                if conjunta.isEmpty():
                    conjunta.grow(tamanho * 0.025)
                canvas.zoomToFeatureExtent(conjunta)
            canvas.refresh()
        finally:
            self._pendentes.discard(self)


class ImportarKmlAlgorithm(QgsProcessingAlgorithm):
    def name(self):
        return "importar_kml"

    def displayName(self):
        return "Importar KML/KMZ"

    def group(self):
        return "GeoTools"

    def groupId(self):
        return "geotools"

    def icon(self):
        return QIcon(str(Path(__file__).parents[1] / "icons/importar_kml.svg"))

    def createInstance(self):
        return ImportarKmlAlgorithm()

    def shortHelpString(self):
        return (
            "Importa os elementos locais do KML ou do documento principal do KMZ "
            "(doc.kml ou KML único). Links e recursos externos são ignorados. "
            "As coordenadas WGS 84 são transformadas para o SRC escolhido. "
            "Cada tipo presente gera uma camada própria. Para salvar em arquivo, "
            "escolha um destino distinto para cada camada."
        )

    def initAlgorithm(self, config=None):
        self.addParameter(QgsProcessingParameterFile(
            "INPUT", "Arquivo KML ou KMZ", fileFilter="KML e KMZ (*.kml *.kmz)"
        ))
        self.addParameter(QgsProcessingParameterCrs(
            "CRS", "SRC de destino", defaultValue="EPSG:4326"
        ))
        for chave, titulo, _, tipo in _TIPOS.values():
            self.addParameter(QgsProcessingParameterFeatureSink(
                chave, titulo, type=tipo, optional=True, createByDefault=True,
            ))

    def processAlgorithm(self, parameters, context, feedback):
        caminho = Path(self.parameterAsFile(parameters, "INPUT", context))
        if caminho.suffix.lower() not in {".kml", ".kmz"}:
            raise QgsProcessingException("Selecione um arquivo KML ou KMZ.")
        crs = self.parameterAsCrs(parameters, "CRS", context)
        if not crs.isValid():
            raise QgsProcessingException("Selecione um SRC de destino válido.")
        try:
            grupos = _ler_feicoes(_ler_kml(caminho), feedback)
        except (OSError, BadZipFile, RuntimeError, ValueError,
                LookupError, NotImplementedError, RecursionError, ErroCompactacao) as erro:
            raise QgsProcessingException(f"Arquivo KML/KMZ inválido ou ilegível: {erro}") from erro
        if feedback.isCanceled():
            return {}
        if not grupos:
            raise QgsProcessingException("O arquivo não contém pontos, linhas ou polígonos.")
        transformar = QgsCoordinateTransform(
            QgsCoordinateReferenceSystem("EPSG:4326"), crs, context.transformContext()
        )
        parameters = dict(parameters)
        resultados = {}
        for tipo, registros in grupos.items():
            chave, titulo, wkb, _ = _TIPOS[tipo]
            if not parameters.setdefault(chave, QgsProcessing.TEMPORARY_OUTPUT):
                continue
            nomes = dict.fromkeys(nome for _, attrs in registros for nome in attrs)
            campos = QgsFields()
            for nome in nomes:
                campos.append(QgsField(nome, QMetaType.Type.QString))
            tem_z = any(parte.constGet().is3D() for itens, _ in registros for parte in itens)
            if tem_z:
                wkb = QgsWkbTypes.addZ(wkb)
            sink, destino = self.parameterAsSink(parameters, chave, context, campos, wkb, crs)
            if sink is None:
                raise QgsProcessingException(f"Não foi possível criar a camada {titulo}.")
            for itens, atributos in registros:
                if feedback.isCanceled():
                    return resultados
                for parte in itens:
                    if tem_z and not parte.constGet().is3D():
                        parte.get().addZValue(0)
                geometria = QgsGeometry.collectGeometry(itens)
                try:
                    if geometria.transform(transformar) != Qgis.GeometryOperationResult.Success:
                        raise QgsProcessingException("Falha na transformação das coordenadas.")
                except QgsCsException as erro:
                    raise QgsProcessingException(f"Não foi possível reprojetar {titulo}: {erro}") from erro
                feicao = QgsFeature(campos)
                feicao.setGeometry(geometria)
                feicao.setAttributes([atributos.get(nome) for nome in nomes])
                if not sink.addFeature(feicao, QgsFeatureSink.Flag.FastInsert):
                    raise QgsProcessingException(f"Falha ao gravar {titulo}: {sink.lastError()}")
            sink.finalize()
            resultados[chave] = destino

        # O Processing adiciona todas as camadas antes de chamar o pós-processador.
        destinos = [d for d in resultados.values() if context.willLoadLayerOnCompletion(d)]
        if destinos and not feedback.isCanceled():
            detalhes = context.layerToLoadOnCompletionDetails(destinos[0])
            detalhes.setPostProcessor(_EnquadrarImportacao(destinos))
        return resultados
