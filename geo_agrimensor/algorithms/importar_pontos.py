"""Algoritmo Processing para criar pontos a partir de uma tabela."""

import math
from pathlib import Path
import re

from qgis.PyQt import sip
from qgis.PyQt.QtCore import QMetaType, Qt
from qgis.PyQt.QtGui import QColor, QIcon
from qgis.core import (
    Qgis,
    QgsCoordinateReferenceSystem,
    QgsFeature,
    QgsFeatureSink,
    QgsField,
    QgsFields,
    QgsGeometry,
    QgsPalLayerSettings,
    QgsPoint,
    QgsPointXY,
    QgsProcessing,
    QgsProcessingAlgorithm,
    QgsProcessingException,
    QgsProcessingLayerPostProcessorInterface,
    QgsProcessingParameterCrs,
    QgsProcessingParameterEnum,
    QgsProcessingParameterFeatureSink,
    QgsProcessingParameterFeatureSource,
    QgsProcessingParameterField,
    QgsProject,
    QgsTextBufferSettings,
    QgsVectorLayerSimpleLabeling,
    QgsWkbTypes,
)

from .column_mapping import sugerir_campo


_GMS_PATTERN = re.compile(
    r"^(?P<graus>\+?\d{1,3})\s+(?P<minutos>\d{1,2})\s+"
    r"(?P<segundos>\d{1,2}(?:[.,]\d+)?)\s*(?P<hemisferio>[NSEWO])$",
    re.IGNORECASE,
)


def _rotular_codigo(camada, campo):
    configuracao = QgsPalLayerSettings()
    configuracao.enabled = True
    configuracao.fieldName = campo
    configuracao.isExpression = False
    configuracao.placement = Qgis.LabelPlacement.AroundPoint
    formato = configuracao.format()
    buffer = QgsTextBufferSettings()
    buffer.setEnabled(True)
    buffer.setColor(QColor(Qt.white))
    buffer.setSize(0.8)
    buffer.setSizeUnit(Qgis.RenderUnit.Millimeters)
    formato.setBuffer(buffer)
    configuracao.setFormat(formato)
    camada.setLabeling(QgsVectorLayerSimpleLabeling(configuracao))
    camada.setLabelsEnabled(True)
    camada.triggerRepaint()


class _RotulagemCodigo(QgsProcessingLayerPostProcessorInterface):
    # O QGIS assume a propriedade do objeto C++, mas o callback Python
    # precisa permanecer vivo até a carga da camada no projeto.
    _pendentes = set()

    def __init__(self, campo):
        super().__init__()
        self.campo = campo
        self._pendentes.difference_update(
            [item for item in self._pendentes if sip.isdeleted(item)]
        )
        self._pendentes.add(self)

    def postProcessLayer(self, layer, context, feedback):
        try:
            _rotular_codigo(layer, self.campo)
        finally:
            self._pendentes.discard(self)


class ImportarPontosAlgorithm(QgsProcessingAlgorithm):
    """Converte registros tabulares em Point ou PointZ sem reprojetar."""

    INPUT = "INPUT"
    X_FIELD = "X_FIELD"
    Y_FIELD = "Y_FIELD"
    Z_FIELD = "Z_FIELD"
    CODE_FIELD = "CODE_FIELD"
    DECIMAL_SEPARATOR = "DECIMAL_SEPARATOR"
    CRS = "CRS"
    OUTPUT = "OUTPUT"

    def name(self):
        return "importar_pontos"

    def displayName(self):
        return "Importar Pontos"

    def group(self):
        return "GeoTools"

    def groupId(self):
        return "geotools"

    def shortHelpString(self):
        return (
            "Cria uma camada de pontos a partir de uma tabela TXT, CSV, XLS, "
            "XLSX, ODS ou de uma tabela/camada aberta no QGIS. Para arquivos "
            "de texto, configure delimitador, cabeçalho, codificação e "
            "separador decimal ao carregar a tabela no QGIS. Para planilhas "
            "com mais de uma aba, carregue a aba desejada.\n\n"
            "Selecione os campos X e Y e, opcionalmente, Z. Para rotular os pontos, "
            "selecione o campo Código. Carregue os códigos como texto para preservar "
            "zeros à esquerda. Se X ou Y ficar "
            "sem seleção, a ferramenta usa uma sugestão apenas quando o "
            "nome do campo for inequívoco. O SRC informado deve descrever as "
            "coordenadas de entrada; nenhuma reprojeção é realizada. A "
            "saída preserva todos os atributos e gera Point ou PointZ. "
            "Coordenadas geográficas em graus, minutos e segundos (GMS) são "
            "aceitas com hemisférios N, S, E, W ou O e exigem um SRC geográfico."
        )

    def icon(self):
        caminho = Path(__file__).parents[1] / "icons" / "importar_pontos.svg"
        return QIcon(str(caminho))

    def createInstance(self):
        return ImportarPontosAlgorithm()

    def initAlgorithm(self, config=None):
        self.addParameter(
            QgsProcessingParameterFeatureSource(
                self.INPUT,
                "Tabela de pontos",
                [QgsProcessing.TypeVector],
            )
        )
        self.addParameter(
            QgsProcessingParameterField(
                self.X_FIELD,
                "Coordenada X / Este / Longitude",
                parentLayerParameterName=self.INPUT,
            )
        )
        self.addParameter(
            QgsProcessingParameterField(
                self.Y_FIELD,
                "Coordenada Y / Norte / Latitude",
                parentLayerParameterName=self.INPUT,
            )
        )
        self.addParameter(
            QgsProcessingParameterField(
                self.Z_FIELD,
                "Coordenada Z / Altitude",
                parentLayerParameterName=self.INPUT,
                optional=True,
            )
        )
        self.addParameter(
            QgsProcessingParameterField(
                self.CODE_FIELD,
                "Código",
                parentLayerParameterName=self.INPUT,
                optional=True,
            )
        )
        separador = QgsProcessingParameterEnum(
            self.DECIMAL_SEPARATOR,
            "Separador decimal de coordenadas textuais",
            options=["Detectar quando inequívoco", "Ponto (.)", "Vírgula (,)"] ,
            defaultValue=0,
        )
        separador.setFlags(separador.flags() | separador.FlagAdvanced)
        self.addParameter(separador)

        projeto_crs = QgsProject.instance().crs()
        padrao_crs = projeto_crs if projeto_crs.isValid() else None
        self.addParameter(
            QgsProcessingParameterCrs(
                self.CRS,
                "Sistema de Referência de Coordenadas (SRC)",
                defaultValue=padrao_crs,
            )
        )
        self.addParameter(
            QgsProcessingParameterFeatureSink(
                self.OUTPUT,
                "Camada de pontos de saída",
                QgsProcessing.TypeVectorPoint,
            )
        )

    def checkParameterValues(self, parameters, context):
        # Projetos anteriores podem omitir X ou Y quando o nome é inequívoco.
        if not parameters.get(self.X_FIELD) or not parameters.get(self.Y_FIELD):
            source = self.parameterAsSource(parameters, self.INPUT, context)
            if source is not None:
                parameters = dict(parameters)
                nomes = source.fields().names()
                for chave, papel in ((self.X_FIELD, "X"), (self.Y_FIELD, "Y")):
                    if not parameters.get(chave):
                        sugestao = sugerir_campo(nomes, papel)
                        if sugestao:
                            parameters[chave] = sugestao
        return super().checkParameterValues(parameters, context)

    @staticmethod
    def _resolver_campo(selecionado, nomes, papel, obrigatorio):
        if selecionado:
            if selecionado not in nomes:
                raise QgsProcessingException(
                    f'O campo selecionado para {papel} não existe: "{selecionado}".'
                )
            return selecionado

        sugerido = sugerir_campo(nomes, papel)
        if sugerido:
            return sugerido
        if obrigatorio:
            raise QgsProcessingException(
                f"Selecione o campo {papel}. Não foi possível identificá-lo "
                "de forma inequívoca pelos nomes da tabela."
            )
        return None

    @staticmethod
    def _texto_valor(valor):
        if valor is None:
            return ""
        return str(valor).strip()

    @classmethod
    def _detectar_separadores(cls, registros, indices):
        separadores = []
        ambiguos = []
        for indice in indices:
            encontrados = set()
            ultimo_identificador = None
            for identificador, atributos in registros:
                ultimo_identificador = identificador
                texto = cls._texto_valor(atributos[indice])
                if not texto:
                    continue
                tem_ponto = "." in texto
                tem_virgula = "," in texto
                if tem_ponto and tem_virgula:
                    ambiguos.append(str(identificador))
                elif tem_ponto:
                    encontrados.add(".")
                elif tem_virgula:
                    encontrados.add(",")
            if len(encontrados) > 1:
                ambiguos.append(str(ultimo_identificador))
            separadores.append(next(iter(encontrados), "."))
        if ambiguos:
            detalhe = ", ".join(ambiguos[:10])
            sufixo = f" Registros: {detalhe}." if detalhe else ""
            raise QgsProcessingException(
                "O separador decimal é ambíguo. Selecione Ponto ou Vírgula "
                f"explicitamente nos parâmetros avançados.{sufixo}"
            )
        return separadores

    @staticmethod
    def _parece_gms(texto):
        return bool(
            re.match(r"^\s*\+?\d{1,3}(?:\s+|[°º])", texto)
            and re.search(r"[NSEWO]\s*$", texto, re.IGNORECASE)
        )

    @classmethod
    def _converter_gms(cls, texto, papel, separador):
        normalizado = (
            texto.replace("°", " ")
            .replace("º", " ")
            .replace("'", " ")
            .replace('"', " ")
            .replace("′", " ")
            .replace("″", " ")
        )
        normalizado = " ".join(normalizado.split())
        correspondencia = _GMS_PATTERN.fullmatch(normalizado)
        if correspondencia is None:
            raise ValueError(f'coordenada GMS malformada: "{texto}"')

        hemisferio = correspondencia.group("hemisferio").upper()
        permitidos = {"E", "W", "O"} if papel == "X" else {"N", "S"}
        if papel not in {"X", "Y"} or hemisferio not in permitidos:
            eixo = "longitude" if papel == "X" else "latitude"
            raise ValueError(f'hemisfério incompatível com {eixo}: "{hemisferio}"')

        segundos_texto = correspondencia.group("segundos")
        outro = "," if separador == "." else "."
        if outro in segundos_texto:
            raise ValueError(
                f'separador decimal incompatível nos segundos: "{segundos_texto}"'
            )
        segundos = float(
            segundos_texto.replace(",", ".") if separador == "," else segundos_texto
        )
        graus = int(correspondencia.group("graus"))
        minutos = int(correspondencia.group("minutos"))
        limite = 180 if papel == "X" else 90
        if minutos >= 60 or segundos >= 60:
            raise ValueError("minutos e segundos GMS devem ser menores que 60")
        if graus > limite or (graus == limite and (minutos or segundos)):
            eixo = "longitude" if papel == "X" else "latitude"
            raise ValueError(f"{eixo} GMS fora do limite de {limite} graus")

        numero = graus + minutos / 60.0 + segundos / 3600.0
        if hemisferio in {"S", "W", "O"}:
            numero = -numero
        return numero

    @classmethod
    def _converter_coordenada(cls, valor, separador, papel):
        if value_is_null(valor):
            raise ValueError("valor vazio")
        if isinstance(valor, bool):
            raise ValueError("valor lógico")
        if isinstance(valor, (int, float)):
            numero = float(valor)
        else:
            texto = cls._texto_valor(valor)
            if not texto:
                raise ValueError("valor vazio")
            if cls._parece_gms(texto):
                return cls._converter_gms(texto, papel, separador)
            outro = "," if separador == "." else "."
            if outro in texto:
                raise ValueError(f'separador decimal incompatível em "{texto}"')
            normalizado = texto.replace(",", ".") if separador == "," else texto
            try:
                numero = float(normalizado)
            except (TypeError, ValueError) as erro:
                raise ValueError(f'valor não numérico: "{texto}"') from erro
        if not math.isfinite(numero):
            raise ValueError("valor infinito ou NaN")
        return numero

    def processAlgorithm(self, parameters, context, feedback):
        source = self.parameterAsSource(parameters, self.INPUT, context)
        if source is None:
            raise QgsProcessingException("Não foi possível abrir a tabela de pontos.")

        crs = self.parameterAsCrs(parameters, self.CRS, context)
        if not isinstance(crs, QgsCoordinateReferenceSystem) or not crs.isValid():
            raise QgsProcessingException("Selecione um SRC válido para as coordenadas de entrada.")

        campos = source.fields()
        nomes = campos.names()
        campo_x = self._resolver_campo(
            self.parameterAsString(parameters, self.X_FIELD, context), nomes, "X", True
        )
        campo_y = self._resolver_campo(
            self.parameterAsString(parameters, self.Y_FIELD, context), nomes, "Y", True
        )
        # Z permanece realmente opcional: deixá-lo em branco sempre produz 2D.
        # Quando selecionado, o seletor nativo já apresenta o nome real.
        campo_z_selecionado = self.parameterAsString(parameters, self.Z_FIELD, context)
        campo_z = self._resolver_campo(
            campo_z_selecionado, nomes, "Z", False
        ) if campo_z_selecionado else None
        campo_codigo = self.parameterAsString(parameters, self.CODE_FIELD, context)
        if campo_codigo:
            campo_codigo = self._resolver_campo(campo_codigo, nomes, "Código", False)
        usados = [campo_x, campo_y] + ([campo_z] if campo_z else [])
        if len(set(usados)) != len(usados):
            raise QgsProcessingException("X, Y e Z devem usar campos diferentes.")

        indices = [campos.indexOf(nome) for nome in usados]
        registros = [(feature.id(), feature.attributes()) for feature in source.getFeatures()]
        opcao_separador = self.parameterAsEnum(parameters, self.DECIMAL_SEPARATOR, context)
        separador = {1: ".", 2: ","}.get(opcao_separador)
        if separador is None:
            separadores = self._detectar_separadores(registros, indices)
        else:
            separadores = [separador] * len(indices)

        usa_gms = any(
            self._parece_gms(self._texto_valor(atributos[indice]))
            for _, atributos in registros
            for indice in indices[:2]
        )
        if usa_gms and not crs.isGeographic():
            raise QgsProcessingException(
                "As coordenadas selecionadas estão em graus, minutos e segundos. "
                "Selecione um SRC geográfico compatível, como SIRGAS 2000 — EPSG:4674."
            )

        coordenadas = []
        erros = []
        for identificador, atributos in registros:
            valores = []
            for papel, indice, separador_campo in zip(
                ("X", "Y", "Z"), indices, separadores
            ):
                try:
                    valores.append(
                        self._converter_coordenada(
                            atributos[indice], separador_campo, papel
                        )
                    )
                except ValueError as erro:
                    erros.append(f"registro/feição {identificador}, campo {papel}: {erro}")
            coordenadas.append(valores)

        if erros:
            exibidos = erros[:20]
            restante = len(erros) - len(exibidos)
            mensagem = "\n".join(exibidos)
            if restante:
                mensagem += f"\n... e mais {restante} erro(s)."
            raise QgsProcessingException(
                "A saída não foi criada porque existem coordenadas inválidas:\n" + mensagem
            )

        possui_z = campo_z is not None
        tipo_geometria = QgsWkbTypes.PointZ if possui_z else QgsWkbTypes.Point
        campos_saida = QgsFields(campos)
        indice_codigo = campos.indexOf(campo_codigo) if campo_codigo else -1
        converter_codigo = (
            indice_codigo >= 0
            and campos.at(indice_codigo).type() != QMetaType.Type.QString
        )
        if converter_codigo:
            campos_saida = QgsFields()
            for indice, campo in enumerate(campos):
                if indice == indice_codigo:
                    campo = QgsField(campo_codigo, QMetaType.Type.QString)
                campos_saida.append(campo)

        (sink, destino) = self.parameterAsSink(
            parameters,
            self.OUTPUT,
            context,
            campos_saida,
            tipo_geometria,
            crs,
        )
        if sink is None:
            raise QgsProcessingException("Não foi possível criar a camada de saída.")

        total = len(registros)
        for posicao, ((_, atributos), valores) in enumerate(zip(registros, coordenadas)):
            if feedback.isCanceled():
                break
            feature = QgsFeature(campos_saida)
            if converter_codigo and not value_is_null(atributos[indice_codigo]):
                atributos[indice_codigo] = str(atributos[indice_codigo])
            feature.setAttributes(atributos)
            if possui_z:
                feature.setGeometry(QgsGeometry(QgsPoint(valores[0], valores[1], valores[2])))
            else:
                feature.setGeometry(QgsGeometry.fromPointXY(QgsPointXY(valores[0], valores[1])))
            if not sink.addFeature(feature, QgsFeatureSink.FastInsert):
                raise QgsProcessingException("Falha ao gravar uma feiçã na camada de saída.")
            if total:
                feedback.setProgress(int((posicao + 1) * 100 / total))

        if campo_codigo:
            if context.willLoadLayerOnCompletion(destino):
                detalhes = context.layerToLoadOnCompletionDetails(destino)
                detalhes.setPostProcessor(_RotulagemCodigo(campo_codigo))
            else:
                camada = context.temporaryLayerStore().mapLayer(destino)
                if camada is not None:
                    _rotular_codigo(camada, campo_codigo)

        return {self.OUTPUT: destino}


def value_is_null(valor):
    """Reconhece NULL do Qt/QGIS e valores Python vazios sem confundir zero."""
    if valor is None:
        return True
    try:
        return bool(valor.isNull())
    except AttributeError:
        return False
