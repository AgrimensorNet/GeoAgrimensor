"""Algoritmo Processing para dividir polígonos por área cartesiana/UTM."""

from pathlib import Path
import math

from qgis.PyQt.QtCore import QMetaType
from qgis.PyQt.QtGui import QIcon
from qgis.core import (
    Qgis,
    QgsFeature,
    QgsFeatureSink,
    QgsField,
    QgsFields,
    QgsProcessingAlgorithm,
    QgsProcessingException,
    QgsProcessingParameterBoolean,
    QgsProcessingParameterFeatureSink,
    QgsProcessingParameterFeatureSource,
    QgsProcessingParameterEnum,
    QgsProcessingParameterNumber,
    QgsWkbTypes,
)

from ..dividir_poligonos import (
    ErroDivisaoPoligonos,
    InterpoladorAltitudesPoligono,
    converter_linha_2d,
    converter_poligono_2d,
    determinar_crs_trabalho,
    dividir_geometria_area_desejada,
    dividir_geometria_partes_iguais,
    dividir_geometria_porcentagem,
    eh_campo_medicao_geo_agrimensor,
    transformar_geometria,
    validar_linha_referencia,
    validar_particionamento,
    validar_poligono_entrada,
)
from ..medir_camadas import ErroMedicaoCamadas, medir_geometria_elipsoidal
from ..medir_camadas_sgl import ErroMedicaoSgl, medir_geometria_sgl


class DividirPoligonosAlgorithm(QgsProcessingAlgorithm):
    """Divide cada feição por áreas cartesianas ou elipsoidais."""

    POLIGONOS = "POLIGONOS"
    LINHA_REFERENCIA = "LINHA_REFERENCIA"
    METODO_DIVISAO = "METODO_DIVISAO"
    NUMERO_PARTES = "NUMERO_PARTES"
    AREA_DESEJADA = "AREA_DESEJADA"
    UNIDADE_AREA = "UNIDADE_AREA"
    PARCELAS_SUCESSIVAS = "PARCELAS_SUCESSIVAS"
    PORCENTAGEM = "PORCENTAGEM"
    METODO_CALCULO = "METODO_CALCULO"
    INVERTER_LADO = "INVERTER_LADO"
    OUTPUT = "OUTPUT"

    CAMPOS_COMUNS = (
        "parcela_id",
        "origem_fid",
        "percentual",
    )
    CAMPOS_AREA = {
        "utm": ("area_utm_m2_div", "area_utm_ha_div"),
        "elip": ("area_elip_m2_div", "area_elip_ha_div"),
        "sgl": ("area_sgl_m2_div", "area_sgl_ha_div"),
    }

    def name(self):
        return "dividir_poligonos"

    def displayName(self):
        return "Dividir Polígonos"

    def group(self):
        return "GeoTools"

    def groupId(self):
        return "geotools"

    def shortHelpString(self):
        return (
            "Divide individualmente cada polígono por partes iguais, área desejada "
            "ou porcentagem, com cortes paralelos à linha de referência. "
            "Os cortes são construídos no SRC UTM de trabalho. A função "
            "objetivo pode medir as áreas no plano Cartesiano / UTM ou sobre o "
            "elipsoide GRS80; portanto, no modo elipsoidal, a posição do corte é "
            "determinada pelas áreas elipsoidais e não por uma medição posterior.\n\n"
            "Em Área desejada, a opção Gerar parcelas sucessivas produz o máximo "
            "de parcelas completas com a área informada e mantém a eventual sobra "
            "como última parcela remanescente.\n\n"
            "Os métodos Cartesiano / UTM e Elipsoidal geram polígonos 2D e usam "
            "somente X e Y. O método SGL — Padrão INCRA gera PolygonZ e preserva "
            "as altitudes elipsoidais Z dos vértices originais. "
            "As altitudes dos novos vértices são estimadas por "
            "interpolação linear sobre os segmentos originais e não representam "
            "altitudes levantadas em campo. É responsabilidade do usuário confirmar "
            "que os valores Z de entrada são alturas elipsoidais adequadas.\n\n"
            "Os campos de área terminados em _div são físicos e registram o valor "
            "calculado no momento da divisão. Eles não mudam após edições. Use "
            "Medir Camadas para criar campos virtuais sem _div e conferir as áreas "
            "atuais posteriormente.\n\n"
            "A linha deve possuir uma única feição reta, válida e definida por "
            "dois pontos. No modo normal, a primeira parcela começa no lado de "
            "menor projeção sobre a normal esquerda da linha orientada do primeiro "
            "para o segundo ponto — isto é, no lado direito da linha. Em Partes "
            "iguais, Inverter lado mantém os cortes e inverte a ordem das parcelas. "
            "Em Área desejada e Porcentagem, altera o lado em que a parcela "
            "desejada será destacada.\n\n"
            "Geometrias Polygon, PolygonZ, LineString e LineStringZ são aceitas "
            "automaticamente. As geometrias originais são preservadas. "
            "A precisão de convergência, área e topologia é gerenciada "
            "automaticamente pelo algoritmo."
        )

    def icon(self):
        caminho = Path(__file__).parents[1] / "icons" / "dividir_poligonos.svg"
        return QIcon(str(caminho))

    def createInstance(self):
        return DividirPoligonosAlgorithm()

    def createCustomParametersWidget(self, parent=None):
        # O Processing carrega seu pacote Python antes de solicitar o diálogo.
        # A importação tardia preserva o uso do algoritmo pela API e em lote.
        from ..dividir_poligonos_dialog import criar_dialogo_dividir_poligonos

        return criar_dialogo_dividir_poligonos(self, parent)

    def initAlgorithm(self, config=None):
        self.addParameter(
            QgsProcessingParameterFeatureSource(
                self.POLIGONOS,
                "Camada de polígonos",
                [Qgis.ProcessingSourceType.VectorPolygon],
            )
        )
        self.addParameter(
            QgsProcessingParameterFeatureSource(
                self.LINHA_REFERENCIA,
                "Linha de referência",
                [Qgis.ProcessingSourceType.VectorLine],
            )
        )
        self.addParameter(
            QgsProcessingParameterEnum(
                self.METODO_DIVISAO,
                "Método de divisão",
                options=["Partes iguais", "Área desejada", "Porcentagem"],
                defaultValue=0,
            )
        )
        self.addParameter(
            QgsProcessingParameterNumber(
                self.NUMERO_PARTES,
                "Número de partes iguais",
                Qgis.ProcessingNumberParameterType.Integer,
                defaultValue=2,
                minValue=2,
            )
        )
        self.addParameter(
            QgsProcessingParameterNumber(
                self.AREA_DESEJADA,
                "Área desejada",
                Qgis.ProcessingNumberParameterType.Double,
                defaultValue=1.0,
            )
        )
        self.addParameter(
            QgsProcessingParameterEnum(
                self.UNIDADE_AREA,
                "Unidade da área desejada",
                options=["Metros quadrados (m²)", "Hectares (ha)"],
                defaultValue=0,
            )
        )
        self.addParameter(
            QgsProcessingParameterBoolean(
                self.PARCELAS_SUCESSIVAS,
                "Gerar parcelas sucessivas",
                defaultValue=False,
            )
        )
        self.addParameter(
            QgsProcessingParameterNumber(
                self.PORCENTAGEM,
                "Porcentagem da área total",
                Qgis.ProcessingNumberParameterType.Double,
                defaultValue=50.0,
            )
        )
        self.addParameter(
            QgsProcessingParameterEnum(
                self.METODO_CALCULO,
                "Método de cálculo da área",
                options=["Cartesiano / UTM", "Elipsoidal", "SGL — Padrão INCRA"],
                defaultValue=0,
            )
        )
        self.addParameter(
            QgsProcessingParameterBoolean(
                self.INVERTER_LADO,
                "Inverter lado da divisão",
                defaultValue=False,
            )
        )
        self.addParameter(
            QgsProcessingParameterFeatureSink(
                self.OUTPUT,
                "Polígonos resultantes",
                Qgis.ProcessingSourceType.VectorPolygon,
            )
        )

    @classmethod
    def _preparar_campos(
        cls, campos_origem, metodo_calculo="utm", parcelas_sucessivas=False
    ):
        campos_area = cls.CAMPOS_AREA[metodo_calculo]
        campos_resultado = (
            "parcela_id",
            "origem_fid",
            *campos_area,
            "percentual",
            *(("remanescente",) if parcelas_sucessivas else ()),
        )
        nomes_resultado = {nome.casefold() for nome in campos_resultado}
        campos_saida = QgsFields()
        indices_preservados = []
        omitidos = []
        for indice, campo in enumerate(campos_origem):
            nome = campo.name()
            reconhecido = eh_campo_medicao_geo_agrimensor(nome)
            if nome.casefold() in nomes_resultado and not reconhecido:
                raise ErroDivisaoPoligonos(
                    f'O campo "{nome}" conflita com um campo de resultado e não '
                    "é uma medição reconhecida do Geo Agrimensor."
                )
            if reconhecido:
                omitidos.append(nome)
                continue
            campos_saida.append(QgsField(campo))
            indices_preservados.append(indice)

        campos_saida.append(QgsField("parcela_id", QMetaType.Type.Int))
        campos_saida.append(QgsField("origem_fid", QMetaType.Type.LongLong))
        campos_saida.append(QgsField(campos_area[0], QMetaType.Type.Double))
        campos_saida.append(QgsField(campos_area[1], QMetaType.Type.Double))
        campos_saida.append(QgsField("percentual", QMetaType.Type.Double))
        if parcelas_sucessivas:
            campos_saida.append(QgsField("remanescente", QMetaType.Type.Bool))
        return (
            campos_saida,
            tuple(indices_preservados),
            tuple(omitidos),
            campos_resultado,
        )

    def processAlgorithm(self, parameters, context, feedback):
        fonte = self.parameterAsSource(parameters, self.POLIGONOS, context)
        fonte_linha = self.parameterAsSource(
            parameters, self.LINHA_REFERENCIA, context
        )
        if fonte is None:
            raise QgsProcessingException("Não foi possível abrir a camada de polígonos.")
        if fonte_linha is None:
            raise QgsProcessingException("Não foi possível abrir a linha de referência.")

        metodo_indice = self.parameterAsEnum(
            parameters, self.METODO_DIVISAO, context
        )
        if metodo_indice not in (0, 1, 2):
            raise QgsProcessingException("Método de divisão inválido.")
        metodo = ("partes_iguais", "area_desejada", "porcentagem")[metodo_indice]
        numero_partes = self.parameterAsInt(parameters, self.NUMERO_PARTES, context)
        area_informada = self.parameterAsDouble(
            parameters, self.AREA_DESEJADA, context
        )
        unidade_area = self.parameterAsEnum(parameters, self.UNIDADE_AREA, context)
        parcelas_sucessivas = (
            metodo == "area_desejada"
            and self.parameterAsBool(parameters, self.PARCELAS_SUCESSIVAS, context)
        )
        porcentagem = self.parameterAsDouble(
            parameters, self.PORCENTAGEM, context
        )
        metodo_calculo_indice = self.parameterAsEnum(
            parameters, self.METODO_CALCULO, context
        )
        if metodo_calculo_indice not in (0, 1, 2):
            raise QgsProcessingException("Método de cálculo da área inválido.")
        metodo_calculo = ("utm", "elip", "sgl")[metodo_calculo_indice]
        inverter = self.parameterAsBool(parameters, self.INVERTER_LADO, context)
        destino_solicitado = parameters.get(self.OUTPUT, "")
        if hasattr(destino_solicitado, "sink"):
            destino_solicitado = destino_solicitado.sink
        if not isinstance(destino_solicitado, str) and hasattr(
            destino_solicitado, "staticValue"
        ):
            destino_solicitado = destino_solicitado.staticValue()
        caminho_destino = str(destino_solicitado or "").split("|", 1)[0]
        if Path(caminho_destino).suffix.casefold() == ".shp":
            raise QgsProcessingException(
                "O formato Shapefile limita nomes de campos a 10 caracteres e "
                "não preserva os campos de área terminados em _div. Utilize "
                "GeoPackage ou uma saída temporária."
            )
        if metodo == "partes_iguais" and numero_partes < 2:
            raise QgsProcessingException(
                "O número de partes iguais deve ser inteiro e maior que 1."
            )
        if metodo == "area_desejada":
            if unidade_area not in (0, 1):
                raise QgsProcessingException("Unidade de área inválida.")
            area_desejada_m2 = area_informada * (10000.0 if unidade_area == 1 else 1.0)
            if not math.isfinite(area_desejada_m2) or area_desejada_m2 <= 0:
                raise QgsProcessingException(
                    "A área desejada deve ser positiva e finita."
                )
        else:
            area_desejada_m2 = None
        if metodo == "porcentagem" and (
            not math.isfinite(porcentagem) or not 0 < porcentagem < 100
        ):
            raise QgsProcessingException(
                "A porcentagem deve ser finita, maior que zero e menor que 100."
            )
        feicoes = list(fonte.getFeatures())
        if not feicoes:
            raise QgsProcessingException("A camada de polígonos não possui feições elegíveis.")
        feicoes_linha = list(fonte_linha.getFeatures())
        if len(feicoes_linha) != 1:
            raise QgsProcessingException(
                "A linha de referência deve conter exatamente uma feição elegível. "
                "Selecione apenas uma linha."
            )

        try:
            geometrias_originais = [
                validar_poligono_entrada(feicao.geometry(), feicao.id())
                for feicao in feicoes
            ]
            validar_linha_referencia(
                feicoes_linha[0].geometry(), feicoes_linha[0].id()
            )

            possui_z = QgsWkbTypes.hasZ(fonte.wkbType()) or any(
                QgsWkbTypes.hasZ(geometria.wkbType())
                for geometria in geometrias_originais
            )
            possui_z = possui_z or QgsWkbTypes.hasZ(
                fonte_linha.wkbType()
            ) or QgsWkbTypes.hasZ(feicoes_linha[0].geometry().wkbType())
            if possui_z and metodo_calculo != "sgl":
                feedback.pushInfo(
                    "Divisão horizontal realizada.\n"
                    "As parcelas resultantes são 2D.\n"
                    "A geometria original foi preservada."
                )

            crs_origem = fonte.sourceCrs()
            crs_linha = fonte_linha.sourceCrs()
            if not crs_linha.isValid():
                raise ErroDivisaoPoligonos("A linha de referência possui SRC inválido.")
            crs_trabalho = determinar_crs_trabalho(
                crs_origem, geometrias_originais, context.transformContext()
            )

            linha_trabalho = converter_linha_2d(
                transformar_geometria(
                    feicoes_linha[0].geometry(),
                    crs_linha,
                    crs_trabalho,
                    context.transformContext(),
                    "Linha de referência",
                ),
                "Linha de referência",
            )
            pontos_linha = validar_linha_referencia(
                linha_trabalho, feicoes_linha[0].id()
            )
            (
                campos_saida,
                indices_preservados,
                omitidos,
                campos_resultado,
            ) = self._preparar_campos(
                fonte.fields(), metodo_calculo, parcelas_sucessivas
            )

            def medir_area_trabalho(geometria):
                try:
                    return medir_geometria_elipsoidal(
                        geometria,
                        crs_trabalho,
                        "area",
                        context.transformContext(),
                    )
                except ErroMedicaoCamadas as erro:
                    raise ErroDivisaoPoligonos(str(erro)) from erro

            def medir_area_saida(geometria):
                try:
                    return medir_geometria_elipsoidal(
                        geometria,
                        crs_origem,
                        "area",
                        context.transformContext(),
                    )
                except ErroMedicaoCamadas as erro:
                    raise ErroDivisaoPoligonos(str(erro)) from erro

            def medir_area_sgl_saida(geometria):
                try:
                    return medir_geometria_sgl(
                        geometria,
                        crs_origem,
                        "area",
                        "z",
                        None,
                        context.transformContext(),
                    ).area_m2
                except ErroMedicaoSgl as erro:
                    raise ErroDivisaoPoligonos(str(erro)) from erro

            preparados = []
            relatorios = []
            for feicao, original in zip(feicoes, geometrias_originais):
                if feedback.isCanceled():
                    raise ErroDivisaoPoligonos("Operação cancelada pelo usuário.")
                trabalho_original = transformar_geometria(
                    original,
                    crs_origem,
                    crs_trabalho,
                    context.transformContext(),
                    f"Feição {feicao.id()}",
                )
                interpolador_z = None
                if metodo_calculo == "sgl":
                    interpolador_z = InterpoladorAltitudesPoligono(
                        trabalho_original, f"Feição {feicao.id()}"
                    )

                    def medir_area_sgl_trabalho(geometria_2d):
                        reconstruida = interpolador_z.reconstruir(geometria_2d)
                        try:
                            return medir_geometria_sgl(
                                reconstruida.geometria,
                                crs_trabalho,
                                "area",
                                "z",
                                None,
                                context.transformContext(),
                            ).area_m2
                        except ErroMedicaoSgl as erro:
                            raise ErroDivisaoPoligonos(str(erro)) from erro

                    funcao_area_trabalho = medir_area_sgl_trabalho
                elif metodo_calculo == "elip":
                    funcao_area_trabalho = medir_area_trabalho
                else:
                    funcao_area_trabalho = None
                trabalho = converter_poligono_2d(
                    trabalho_original, f"Feição {feicao.id()}"
                )
                trabalho = validar_poligono_entrada(trabalho, feicao.id())
                argumentos = (
                    trabalho,
                    pontos_linha,
                )
                opcoes = dict(
                    inverter=inverter,
                    cancelar=feedback.isCanceled,
                    descricao=(
                        f"Feição {feicao.id()}; SRC de trabalho "
                        f"{crs_trabalho.authid()}"
                    ),
                    medir_area=funcao_area_trabalho,
                    medir_faixas_individuais=metodo_calculo == "sgl",
                )
                if metodo == "partes_iguais":
                    resultado = dividir_geometria_partes_iguais(
                        *argumentos, numero_partes, **opcoes
                    )
                elif metodo == "area_desejada":
                    resultado = dividir_geometria_area_desejada(
                        *argumentos,
                        area_desejada_m2,
                        parcelas_sucessivas=parcelas_sucessivas,
                        **opcoes,
                    )
                else:
                    resultado = dividir_geometria_porcentagem(
                        *argumentos, porcentagem, **opcoes
                    )

                geometrias_saida = []
                reconvertidas = []
                novos_vertices = set()
                for indice, parcela in enumerate(resultado.parcelas, start=1):
                    parcela_trabalho = parcela
                    if metodo_calculo == "sgl":
                        interpolada = interpolador_z.reconstruir(parcela)
                        parcela_trabalho = interpolada.geometria
                        novos_vertices.update(interpolada.novos_vertices)
                    saida_transformada = transformar_geometria(
                        parcela_trabalho,
                        crs_trabalho,
                        crs_origem,
                        context.transformContext(),
                        f"Feição {feicao.id()}, parcela {indice}",
                    )
                    saida = (
                        saida_transformada
                        if metodo_calculo == "sgl"
                        else converter_poligono_2d(
                            saida_transformada,
                            f"Feição {feicao.id()}, parcela {indice}",
                        )
                    )
                    saida = validar_poligono_entrada(
                        saida, f"{feicao.id()}, parcela {indice}"
                    )
                    conferida = converter_poligono_2d(
                        transformar_geometria(
                            saida,
                            crs_origem,
                            crs_trabalho,
                            context.transformContext(),
                            f"Feição {feicao.id()}, parcela {indice}",
                        ),
                        f"Feição {feicao.id()}, parcela {indice}",
                    )
                    conferida = validar_poligono_entrada(
                        conferida, f"{feicao.id()}, parcela {indice}"
                    )
                    geometrias_saida.append(saida)
                    reconvertidas.append(conferida)

                argumentos_validacao = dict(
                    descricao=(
                        f"Feição {feicao.id()}; SRC de trabalho "
                        f"{crs_trabalho.authid()}"
                    ),
                    etapa="validação após transformação para o SRC de saída",
                )
                if metodo_calculo == "elip":
                    argumentos_validacao.update(
                        medir_area=medir_area_saida,
                        original_medicao=converter_poligono_2d(
                            original, f"Feição {feicao.id()}"
                        ),
                        parcelas_medicao=tuple(geometrias_saida),
                    )
                elif metodo_calculo == "sgl":
                    argumentos_validacao.update(
                        medir_area=medir_area_sgl_saida,
                        original_medicao=original,
                        parcelas_medicao=tuple(geometrias_saida),
                    )
                validacao_saida = validar_particionamento(
                    trabalho,
                    reconvertidas,
                    resultado.areas_desejadas,
                    **argumentos_validacao,
                )
                atributos_originais = feicao.attributes()
                preservados = [
                    atributos_originais[indice] for indice in indices_preservados
                ]
                for parcela_id, (geometria_saida, area) in enumerate(
                    zip(geometrias_saida, validacao_saida.areas), start=1
                ):
                    atributos_resultado = [
                        parcela_id,
                        int(feicao.id()),
                        area,
                        area / 10000.0,
                        area / validacao_saida.area_original * 100.0,
                    ]
                    if parcelas_sucessivas:
                        atributos_resultado.append(
                            resultado.possui_remanescente
                            and parcela_id == len(resultado.parcelas)
                        )
                    preparados.append(
                        (
                            geometria_saida,
                            preservados + atributos_resultado,
                        )
                    )
                relatorios.append(
                    (
                        feicao.id(),
                        resultado,
                        validacao_saida,
                        len(novos_vertices),
                    )
                )
        except ErroDivisaoPoligonos as erro:
            raise QgsProcessingException(str(erro)) from erro

        sink, destino = self.parameterAsSink(
            parameters,
            self.OUTPUT,
            context,
            campos_saida,
            Qgis.WkbType.PolygonZ if metodo_calculo == "sgl" else Qgis.WkbType.Polygon,
            fonte.sourceCrs(),
        )
        if sink is None:
            raise QgsProcessingException("Não foi possível criar a camada de saída.")

        total = len(preparados)
        for posicao, (geometria, atributos) in enumerate(preparados):
            if feedback.isCanceled():
                raise QgsProcessingException("Operação cancelada pelo usuário.")
            nova = QgsFeature(campos_saida)
            nova.setGeometry(geometria)
            nova.setAttributes(atributos)
            if not sink.addFeature(nova, QgsFeatureSink.Flag.FastInsert):
                raise QgsProcessingException("Falha ao gravar uma parcela na saída.")
            feedback.setProgress(int((posicao + 1) * 100 / total))

        nomes_metodo = {
            "partes_iguais": "Partes iguais",
            "area_desejada": "Área desejada",
            "porcentagem": "Porcentagem",
        }
        feedback.pushInfo(f"Método de divisão: {nomes_metodo[metodo]}")
        nome_calculo = {
            "utm": "Cartesiano / UTM",
            "elip": "Elipsoidal",
            "sgl": "SGL — Padrão INCRA",
        }[metodo_calculo]
        feedback.pushInfo(f"Método de cálculo da área: {nome_calculo}")
        if metodo == "area_desejada":
            feedback.pushInfo(
                "Parcelas sucessivas: " + ("sim" if parcelas_sucessivas else "não")
            )
        if metodo_calculo == "elip":
            feedback.pushInfo("Elipsoide: GRS80")
        elif metodo_calculo == "sgl":
            feedback.pushInfo("Referencial SGL: SIRGAS 2000 / GRS80")
            feedback.pushInfo(
                "Origem SGL da função objetivo: média geocêntrica dos vértices "
                "de cada faixa avaliada, igual à regra de medição final"
            )
            feedback.pushInfo(
                "Novas altitudes: estimadas por interpolação linear; não são "
                "altitudes levantadas em campo nem certificadas pelo SIGEF"
            )
        feedback.pushInfo(
            f"SRC de trabalho: {crs_trabalho.authid()} — {crs_trabalho.description()}"
        )
        feedback.pushInfo(f"Feições processadas: {len(feicoes)}")
        preservados_nomes = [fonte.fields()[i].name() for i in indices_preservados]
        feedback.pushInfo(
            "Atributos preservados: "
            + (", ".join(preservados_nomes) if preservados_nomes else "nenhum")
        )
        campos_area_atuais = {
            nome.casefold() for nome in self.CAMPOS_AREA[metodo_calculo]
        }
        substituidos = [
            nome for nome in omitidos if nome.casefold() in campos_area_atuais
        ]
        apenas_omitidos = [nome for nome in omitidos if nome not in substituidos]
        if substituidos:
            feedback.pushInfo(
                "Campos de medição substituídos por valores atuais: "
                + ", ".join(substituidos)
            )
        if apenas_omitidos:
            feedback.pushInfo(
                "Campos de medição anteriores omitidos: " + ", ".join(apenas_omitidos)
            )
        feedback.pushInfo("Campos calculados adicionados: " + ", ".join(campos_resultado))
        for feature_id, resultado, validacao, quantidade_novos_vertices in relatorios:
            feedback.pushInfo(
                f"Feição {feature_id}: área original="
                f"{validacao.area_original:.12g} m²"
            )
            feedback.pushInfo(
                f"Feição {feature_id}: parcelas={len(resultado.parcelas)}; "
                f"área desejada={resultado.area_desejada:.12g} m²"
            )
            if metodo == "porcentagem":
                feedback.pushInfo(
                    f"Feição {feature_id}: porcentagem solicitada="
                    f"{porcentagem:.12g}%"
                )
            for indice, area in enumerate(validacao.areas, start=1):
                feedback.pushInfo(
                    f"Feição {feature_id}, parcela {indice}: área={area:.12g} m²"
                )
            if metodo == "area_desejada" and parcelas_sucessivas:
                quantidade_completas = len(resultado.parcelas) - int(
                    resultado.possui_remanescente
                )
                area_remanescente = (
                    validacao.areas[-1] if resultado.possui_remanescente else 0.0
                )
                feedback.pushInfo(
                    f"Feição {feature_id}: área desejada por parcela="
                    f"{resultado.area_desejada:.12g} m²; parcelas completas="
                    f"{quantidade_completas}; remanescente="
                    f"{'sim' if resultado.possui_remanescente else 'não'}; "
                    f"área do remanescente={area_remanescente:.12g} m²"
                )
            elif metodo != "partes_iguais":
                feedback.pushInfo(
                    f"Feição {feature_id}: área efetiva da parcela="
                    f"{validacao.areas[0]:.12g} m²; área remanescente="
                    f"{validacao.areas[1]:.12g} m²"
                )
            feedback.pushInfo(
                f"Feição {feature_id}: maior erro absoluto="
                f"{validacao.maior_erro_absoluto:.12g} m²; soma das áreas="
                f"{sum(validacao.areas):.12g} m²; diferença total="
                f"{validacao.diferenca_area_total:.12g} m²"
            )
            feedback.pushInfo(
                f"Feição {feature_id}: sobreposição="
                f"{validacao.area_sobreposta:.12g} m²; diferença simétrica="
                f"{validacao.area_diferenca_simetrica:.12g} m²; tolerância "
                f"topológica={validacao.tolerancia_topologica:.12g} m²; "
                "validação geométrica=aprovada"
            )
            if metodo_calculo == "sgl":
                feedback.pushInfo(
                    f"Feição {feature_id}: novos vértices="
                    f"{quantidade_novos_vertices}; altitudes interpoladas="
                    f"{quantidade_novos_vertices}; validação XYZ=aprovada"
                )
        return {self.OUTPUT: destino}
