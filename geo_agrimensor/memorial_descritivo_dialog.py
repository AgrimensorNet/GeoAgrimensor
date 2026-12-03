"""Interface da etapa inicial do Memorial Descritivo."""

from qgis.PyQt.QtCore import QSignalBlocker, Qt
from qgis.PyQt.QtGui import QKeySequence
from qgis.PyQt import sip
from qgis.PyQt.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QCompleter,
    QDialog,
    QFormLayout,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMenu,
    QPushButton,
    QSizePolicy,
    QSpinBox,
    QStyledItemDelegate,
    QTabWidget,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)
from qgis.core import QgsProject, QgsWkbTypes, Qgis
from qgis.gui import QgsMapLayerComboBox

from .memorial_analitico_html import preparar_analitico
from .memorial_dados import MemorialDados
from .memorial_exportacao import MemorialExportacao
from .memorial_ods import preparar_ods
from .memorial_html import preparar_conteudo
from .memorial_vertice_map_tool import MemorialVerticeMapTool

from .memorial_descritivo import (
    ErroMemorialDescritivo,
    agrupar_confrontantes,
    calcular_medicao_cartesiana,
    calcular_convergencia_meridiana,
    calcular_medicao_elipsoidal,
    calcular_medicao_sgl,
    chave_segmento,
    extrair_vertices,
    formatar_azimute_gms,
    formatar_convergencia_gms,
    formatar_gms,
    formatar_numero_brasileiro,
    identificadores,
    ordenar_vertices,
    possui_altitudes_validas,
    selecionar_feicao,
    transformar_para_sirgas,
)

COLUNA_CONFRONTANTE = 9


class EditorConfrontante(QStyledItemDelegate):
    def createEditor(self, parent, option, index):
        editor = QLineEdit(parent)
        sugestoes = QCompleter(self.parent().nomes_confrontantes(), editor)
        sugestoes.setCaseSensitivity(Qt.CaseInsensitive)
        editor.setCompleter(sugestoes)
        return editor


class TabelaVertices(QTableWidget):
    """Tabela de vértices com cópia tabular das células selecionadas."""

    def keyPressEvent(self, event):
        if event.matches(QKeySequence.Copy):
            indices = self.selectedIndexes()
            if indices:
                linhas = {}
                for indice in indices:
                    linhas.setdefault(indice.row(), {})[indice.column()] = indice.data()
                texto = "\n".join(
                    "\t".join(
                        str(colunas[coluna])
                        for coluna in sorted(colunas)
                    )
                    for _, colunas in sorted(linhas.items())
                )
                QApplication.clipboard().setText(texto)
            return
        super().keyPressEvent(event)


class MemorialDescritivoDialog(QDialog):
    """Extrai, ordena e apresenta os vértices de um único polígono."""

    def __init__(self, iface, parent=None):
        super().__init__(parent or iface.mainWindow())
        self.iface = iface
        self.projeto = QgsProject.instance()
        self._camada_conectada = None
        self._camada_id = None
        self._ultima_camada_id = None
        self._feature_id = None
        self._vertices = ()
        self._medicoes = None
        self._vertice_inicial = None
        self._selecao_mapa = None
        self._ferramenta_anterior = None
        self._referencias = None
        self._convergencia = None
        self._origem_confrontantes = None
        self._confrontantes = {}
        self._sugestoes_confrontantes = {}
        self._perdas_confrontantes = 0
        self._sinais_projeto_conectados = False
        self.setWindowTitle("Memorial Descritivo")
        self.setMinimumSize(700, 520)
        self._montar_interface()
        altura_abas = self.abas.tabBar().sizeHint().height() + 4
        self.resize(1000, 730 + altura_abas)
        self._conectar_controles()
        self._conectar_projeto()
        self._selecionar_camada_ativa()
        self._camada_alterada(self.camada.currentLayer())

    def _montar_interface(self):
        exterior = QVBoxLayout(self)
        exterior.setContentsMargins(0, 0, 0, 0)
        self.abas = QTabWidget(self)
        exterior.addWidget(self.abas)
        geometria = QWidget(self.abas)
        self.abas.addTab(geometria, "Geometria e confrontações")
        self.aba_dados = MemorialDados(self.abas)
        self.abas.addTab(self.aba_dados, "Dados do imóvel e responsável técnico")
        self.aba_exportacao = MemorialExportacao(
            self._preparar_documento, self._preparar_analitico, self._preparar_sintetico,
            self._preparar_ods, self.abas,
        )
        self.abas.addTab(self.aba_exportacao, "Gerar documentos")
        self._montar_geometria(geometria)

    def _dados_documento(self):
        if self._medicoes is None or not self.tabela.rowCount():
            raise ErroMemorialDescritivo(
                "Selecione uma feição e obtenha medições válidas na aba Geometria e confrontações."
            )
        _, vertices, medicoes = self._medicoes
        metodo = self.metodo_calculo.currentData()
        nomes = identificadores(
            len(vertices), self.prefixo.text(), self.numero_inicial.value(), self.digitos.value()
        )
        return vertices, nomes, medicoes, metodo

    def _mostrar_z_documento(self):
        return self.incluir_altitudes.isEnabled() and self.incluir_altitudes.isChecked()

    def _precisao_documento(self):
        return {
            "utm": self.casas_utm.value(), "gms": self.casas_gms.value(),
            "z": self.casas_z.value(), "azimute": self.casas_azimute.value(),
            "distancia": self.casas_distancia.value(),
            "m2": self.casas_area_m2.value(), "ha": self.casas_area_ha.value(),
        }

    def _preparar_analitico(self):
        vertices, nomes, medicoes, metodo = self._dados_documento()
        exibicao = self.azimutes_exibidos.currentData()
        return preparar_analitico(
            self.aba_dados.dados(), vertices, nomes, medicoes,
            metodo=metodo, referencias=self._referencias,
            mostrar_z=self._mostrar_z_documento(),
            azimutes=("utm", "elip") if exibicao == "ambos" else (exibicao,),
            precisao=self._precisao_documento(),
        )

    def _preparar_sintetico(self):
        if not self.tabela.rowCount():
            raise ErroMemorialDescritivo(
                "Selecione uma feição e obtenha medições válidas na aba Geometria e confrontações."
            )
        tabela = self.tabela
        geograficas = self.representacao.currentData() == "geograficas"
        coordenadas = ["Longitude", "Latitude"] if geograficas else ["Leste (m)", "Norte (m)"]
        colunas = [0, 1, 2]
        if not tabela.isColumnHidden(3):
            coordenadas.append("Altura (h) [m]")
            colunas.append(3)
        colunas.append(5)  # Lado, com o fechamento já preparado.
        azimutes = []
        for coluna, rotulo in ((6, "Plano"), (7, "Verdadeiro")):
            if not tabela.isColumnHidden(coluna):
                colunas.append(coluna)
                azimutes.append(rotulo)
        colunas.append(8)
        linhas = tuple(
            tuple(tabela.item(i, coluna).text() for coluna in colunas)
            for i in range(tabela.rowCount())
        )
        return tuple(coordenadas), tuple(azimutes), linhas

    def _preparar_ods(self, sintetico):
        vertices, _, medicoes, metodo = self._dados_documento()
        modelo = self._preparar_sintetico() if sintetico else self._preparar_analitico()
        return preparar_ods(
            modelo, vertices, medicoes[metodo], metodo, self._precisao_documento(), sintetico
        )

    def _preparar_documento(self):
        vertices, nomes, medicoes, metodo = self._dados_documento()
        confrontantes = [
            self._confrontantes.get(chave_segmento(v, vertices[(i + 1) % len(vertices)]), "")
            for i, v in enumerate(vertices)
        ]
        return preparar_conteudo(
            self.aba_dados.dados(), vertices, nomes, confrontantes, medicoes[metodo],
            medicoes["utm" if metodo == "utm" else "elip"],
            metodo=metodo, referencias=self._referencias,
            geograficas=self.representacao.currentData() == "geograficas",
            mostrar_z=self._mostrar_z_documento(),
            precisao=self._precisao_documento(),
        )

    def _montar_geometria(self, pagina):
        layout = QVBoxLayout(pagina)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(5)
        titulo = QLabel("1. Geometria e confrontações", self)
        fonte = titulo.font()
        fonte.setBold(True)
        titulo.setFont(fonte)
        linha_titulo = QHBoxLayout()
        linha_titulo.addWidget(titulo)
        linha_titulo.addStretch()
        layout.addLayout(linha_titulo)

        grupo_entrada = QGroupBox("Geometria", self)
        formulario_entrada = QHBoxLayout(grupo_entrada)
        formulario_entrada.setContentsMargins(8, 5, 8, 5)
        formulario_entrada.setSpacing(6)
        self.camada = QgsMapLayerComboBox(grupo_entrada)
        self.camada.setFilters(Qgis.LayerFilter.PolygonLayer)
        formulario_entrada.addWidget(QLabel("Camada de polígonos:", grupo_entrada))
        formulario_entrada.addWidget(self.camada, 1)
        self.botao_extrair = QPushButton("Extrair vértices", grupo_entrada)
        formulario_entrada.addWidget(self.botao_extrair)
        grupo_entrada.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Maximum)
        layout.addWidget(grupo_entrada)

        configuracoes = QGroupBox("Ordenação e apresentação", self)
        painel_configuracoes = QHBoxLayout(configuracoes)
        painel_configuracoes.setContentsMargins(8, 5, 8, 5)
        painel_configuracoes.setSpacing(14)
        formulario_identificacao = QFormLayout()
        formulario_identificacao.setContentsMargins(0, 0, 0, 0)
        formulario_identificacao.setHorizontalSpacing(6)
        formulario_identificacao.setVerticalSpacing(3)
        formulario_apresentacao = QFormLayout()
        formulario_apresentacao.setContentsMargins(0, 0, 0, 0)
        formulario_apresentacao.setHorizontalSpacing(6)
        formulario_apresentacao.setVerticalSpacing(3)
        painel_configuracoes.addLayout(formulario_identificacao, 1)
        painel_configuracoes.addLayout(formulario_apresentacao, 1)
        self.prefixo = QLineEdit("P-", configuracoes)
        self.numero_inicial = QSpinBox(configuracoes)
        self.numero_inicial.setRange(0, 999999999)
        self.numero_inicial.setValue(1)
        self.digitos = QSpinBox(configuracoes)
        self.digitos.setRange(1, 12)
        self.digitos.setValue(3)
        formulario_identificacao.addRow("Prefixo dos vértices:", self.prefixo)
        formulario_identificacao.addRow("Numeração inicial:", self.numero_inicial)
        formulario_identificacao.addRow(
            "Quantidade mínima de dígitos:", self.digitos
        )

        self.modo_inicio = QComboBox(configuracoes)
        self.modo_inicio.addItem("Mais ao norte", "norte")
        self.modo_inicio.addItem("Ordem original da geometria", "original")
        self.modo_inicio.addItem("Selecionar no mapa", "escolher")
        formulario_identificacao.addRow("Vértice inicial:", self.modo_inicio)
        self.botao_selecionar_vertice = QPushButton("Selecionar vértice", configuracoes)
        self.botao_selecionar_vertice.setToolTip("Clique em um vértice no mapa ou pressione Esc.")
        formulario_identificacao.addRow(self.botao_selecionar_vertice)
        self.metodo_calculo = QComboBox(self)
        self.metodo_calculo.addItem("Cartesiano / UTM", "utm")
        self.metodo_calculo.addItem("Elipsoidal", "elip")
        self.metodo_calculo.addItem("SGL — Padrão INCRA", "sgl")
        self.metodo_calculo.setItemData(
            2, "Exige altitudes elipsoidais em metros em todos os vértices.",
            Qt.ToolTipRole,
        )
        self.azimutes_exibidos = QComboBox(self)
        self.azimutes_exibidos.addItem("Azimute Plano (Quadrícula UTM)", "utm")
        self.azimutes_exibidos.addItem("Azimute Verdadeiro (Geodésico)", "elip")
        self.azimutes_exibidos.addItem("Ambos", "ambos")
        self.azimutes_exibidos.setCurrentIndex(2)
        for texto, seletor in (
            ("Método de cálculo:", self.metodo_calculo),
            ("Azimutes exibidos:", self.azimutes_exibidos),
        ):
            rotulo = QLabel(texto, self)
            rotulo.setBuddy(seletor)
            linha_titulo.addWidget(rotulo)
            linha_titulo.addWidget(seletor)

        self.sentido = QComboBox(configuracoes)
        self.sentido.addItem("Horário", "horario")
        self.sentido.addItem("Anti-horário", "anti_horario")
        formulario_apresentacao.addRow("Sentido da descrição:", self.sentido)
        self.representacao = QComboBox(configuracoes)
        self.representacao.addItem("UTM", "utm")
        self.representacao.addItem("Geográficas", "geograficas")
        formulario_apresentacao.addRow("Coordenadas:", self.representacao)

        self.casas_utm = QSpinBox(configuracoes)
        self.casas_utm.setRange(0, 12)
        self.casas_utm.setValue(2)
        self.rotulo_casas_utm = QLabel("Casas decimais UTM:", configuracoes)
        formulario_apresentacao.addRow(self.rotulo_casas_utm, self.casas_utm)
        self.casas_gms = QSpinBox(configuracoes)
        self.casas_gms.setRange(0, 12)
        self.casas_gms.setValue(4)
        self.rotulo_casas_gms = QLabel("Casas decimais dos segundos GMS:", configuracoes)
        formulario_apresentacao.addRow(self.rotulo_casas_gms, self.casas_gms)
        self.incluir_altitudes = QCheckBox(
            "Incluir altitudes dos vértices", configuracoes
        )
        self.casas_z = QSpinBox(configuracoes)
        self.casas_z.setRange(0, 12)
        self.casas_z.setValue(2)
        self.rotulo_casas_z = QLabel("Casas decimais das altitudes:", configuracoes)
        formulario_apresentacao.addRow("", self.incluir_altitudes)
        formulario_apresentacao.addRow(self.rotulo_casas_z, self.casas_z)
        self.aviso_altitudes = QLabel("", configuracoes)
        self.aviso_altitudes.setWordWrap(True)
        formulario_apresentacao.addRow(self.aviso_altitudes)
        configuracoes.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Maximum)
        layout.addWidget(configuracoes)

        precisao = QHBoxLayout()
        precisao.addWidget(QLabel("Casas decimais:", self))
        self.casas_azimute = QSpinBox(self)
        self.casas_distancia = QSpinBox(self)
        self.casas_area_m2 = QSpinBox(self)
        self.casas_area_ha = QSpinBox(self)
        for rotulo, controle, padrao in (
            ("Segundos do azimute", self.casas_azimute, 2),
            ("Distância e perímetro", self.casas_distancia, 2),
            ("Área (m²)", self.casas_area_m2, 2),
            ("Área (ha)", self.casas_area_ha, 4),
        ):
            controle.setRange(0, 12)
            controle.setValue(padrao)
            etiqueta = QLabel(rotulo, self)
            etiqueta.setBuddy(controle)
            precisao.addWidget(etiqueta)
            precisao.addWidget(controle)
            controle.valueChanged.connect(self.atualizar_tabela)

        self.tabela = TabelaVertices(0, 10, self)
        self.tabela.setEditTriggers(
            QTableWidget.DoubleClicked | QTableWidget.EditKeyPressed
            | QTableWidget.AnyKeyPressed
        )
        self.tabela.setItemDelegateForColumn(COLUNA_CONFRONTANTE, EditorConfrontante(self))
        self.tabela.setSelectionBehavior(QTableWidget.SelectRows)
        self.tabela.setSelectionMode(QTableWidget.ExtendedSelection)
        self.tabela.verticalHeader().setVisible(False)
        self.tabela.verticalHeader().setDefaultSectionSize(20)
        self.tabela.setMinimumHeight(190)
        self.tabela.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        cabecalho = self.tabela.horizontalHeader()
        cabecalho.setStretchLastSection(False)
        cabecalho.setSectionResizeMode(0, QHeaderView.ResizeToContents)
        cabecalho.setSectionResizeMode(1, QHeaderView.Stretch)
        cabecalho.setSectionResizeMode(2, QHeaderView.Stretch)
        cabecalho.setSectionResizeMode(3, QHeaderView.ResizeToContents)
        cabecalho.setSectionResizeMode(4, QHeaderView.ResizeToContents)
        cabecalho.setSectionResizeMode(5, QHeaderView.Interactive)
        cabecalho.resizeSection(5, 135)
        cabecalho.setSectionResizeMode(6, QHeaderView.ResizeToContents)
        cabecalho.setSectionResizeMode(7, QHeaderView.ResizeToContents)
        cabecalho.setSectionResizeMode(8, QHeaderView.ResizeToContents)
        cabecalho.setSectionResizeMode(COLUNA_CONFRONTANTE, QHeaderView.Interactive)
        cabecalho.resizeSection(COLUNA_CONFRONTANTE, 145)
        painel_tabela = QVBoxLayout()
        painel_tabela.setSpacing(2)
        faixa_tabela = QHBoxLayout()
        faixa_tabela.addWidget(QLabel("Vértices e confrontantes", self))
        faixa_tabela.addStretch()
        self.botao_confrontantes = QPushButton("Confrontantes", self)
        self.botao_confrontantes.setEnabled(False)
        menu = QMenu(self.botao_confrontantes)
        menu.addAction("Atribuir aos segmentos selecionados…", self._atribuir_confrontantes)
        menu.addAction("Limpar segmentos selecionados", self._limpar_confrontantes)
        self.botao_confrontantes.setMenu(menu)
        faixa_tabela.addWidget(self.botao_confrontantes)
        painel_tabela.addLayout(faixa_tabela)
        painel_tabela.addWidget(self.tabela, 1)
        layout.addLayout(painel_tabela, 1)

        resumo = QGroupBox("Resumo da geometria", self)
        resumo_layout = QGridLayout(resumo)
        resumo_layout.setContentsMargins(8, 5, 8, 5)
        resumo_layout.setHorizontalSpacing(6)
        resumo_layout.setVerticalSpacing(2)
        self.resumo_camada = QLabel("—", resumo)
        self.resumo_feicao = QLabel("—", resumo)
        self.resumo_vertices = QLabel("—", resumo)
        self.resumo_segmentos = QLabel("—", resumo)
        self.resumo_src_original = QLabel("—", resumo)
        self.resumo_src_utm = QLabel("—", resumo)
        self.resumo_sgr = QLabel("—", resumo)
        self.resumo_altitudes = QLabel("—", resumo)
        self.resumo_medicao = QLabel("—", resumo)
        itens_resumo = (
            (0, 0, "Camada selecionada:", self.resumo_camada, 1),
            (0, 2, "Identificador da feição:", self.resumo_feicao, 1),
            (1, 0, "Quantidade de vértices:", self.resumo_vertices, 1),
            (1, 2, "Quantidade de segmentos:", self.resumo_segmentos, 1),
            (2, 0, "SRC original:", self.resumo_src_original, 3),
            (4, 0, "SGR utilizado:", self.resumo_sgr, 1),
            (4, 2, "Disponibilidade de altitudes:", self.resumo_altitudes, 1),
            (5, 0, "Medições:", self.resumo_medicao, 3),
        )
        for linha, coluna, rotulo, widget, alcance in itens_resumo:
            widget.setTextInteractionFlags(Qt.TextSelectableByMouse)
            widget.setWordWrap(True)
            resumo_layout.addWidget(QLabel(rotulo, resumo), linha, coluna)
            resumo_layout.addWidget(widget, linha, coluna + 1, 1, alcance)
        self.resumo_src_utm.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.resumo_src_utm.setWordWrap(True)
        linha_utm = QHBoxLayout()
        linha_utm.addWidget(self.resumo_src_utm, 1)
        self.link_cartografia = QLabel(resumo)
        self.link_cartografia.setTextFormat(Qt.RichText)
        self.link_cartografia.setTextInteractionFlags(Qt.TextBrowserInteraction)
        self.link_cartografia.setFocusPolicy(Qt.StrongFocus)
        linha_utm.addWidget(self.link_cartografia)
        resumo_layout.addWidget(QLabel("SRC UTM de referência:", resumo), 3, 0)
        resumo_layout.addLayout(linha_utm, 3, 1, 1, 3)
        self.resumo_cartografia = QLabel("—", resumo)
        self.resumo_cartografia.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.resumo_cartografia.setWordWrap(True)
        resumo_layout.addWidget(self.resumo_cartografia, 6, 0, 1, 4)
        self.link_cartografia.linkActivated.connect(self._alternar_cartografia)
        self._alternar_cartografia("recolher")
        resumo_layout.setColumnStretch(1, 1)
        resumo_layout.setColumnStretch(3, 1)
        resumo.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Maximum)
        layout.addWidget(resumo)

        self.mensagem = QLabel(self)
        self.mensagem.setWordWrap(True)
        layout.addWidget(self.mensagem)
        botoes = QHBoxLayout()
        botoes.addLayout(precisao)
        botoes.addStretch(1)
        self.botao_fechar = QPushButton("Fechar", self)
        botoes.addWidget(self.botao_fechar)
        layout.addLayout(botoes)
        self._atualizar_visibilidade_controles()

    def _conectar_controles(self):
        self.tabela.itemChanged.connect(self._confrontante_editado)
        self.tabela.itemSelectionChanged.connect(self._atualizar_acoes_confrontantes)
        self.camada.layerChanged.connect(self._camada_alterada)
        self.botao_extrair.clicked.connect(self.extrair)
        self.botao_fechar.clicked.connect(self.close)
        self.prefixo.textChanged.connect(self.atualizar_tabela)
        self.numero_inicial.valueChanged.connect(self.atualizar_tabela)
        self.digitos.valueChanged.connect(self.atualizar_tabela)
        self.modo_inicio.currentIndexChanged.connect(
            self._configuracao_alterada
        )
        self.botao_selecionar_vertice.clicked.connect(self._iniciar_selecao_mapa)
        self.sentido.currentIndexChanged.connect(self.atualizar_tabela)
        self.metodo_calculo.currentIndexChanged.connect(self.atualizar_tabela)
        self.azimutes_exibidos.currentIndexChanged.connect(self.atualizar_tabela)
        self.representacao.currentIndexChanged.connect(
            self._configuracao_alterada
        )
        self.casas_utm.valueChanged.connect(self.atualizar_tabela)
        self.casas_gms.valueChanged.connect(self.atualizar_tabela)
        self.incluir_altitudes.toggled.connect(self._configuracao_alterada)
        self.casas_z.valueChanged.connect(self.atualizar_tabela)

    def _conectar_projeto(self):
        if self._sinais_projeto_conectados:
            return
        self.projeto.layersWillBeRemoved.connect(self._camadas_removidas)
        self._sinais_projeto_conectados = True

    def _desconectar_projeto(self):
        if not self._sinais_projeto_conectados:
            return
        try:
            self.projeto.layersWillBeRemoved.disconnect(self._camadas_removidas)
        except (TypeError, RuntimeError):
            pass
        self._sinais_projeto_conectados = False

    def _selecionar_camada_ativa(self):
        ativa = self.iface.activeLayer() if hasattr(self.iface, "activeLayer") else None
        if (
            ativa is not None
            and QgsWkbTypes.geometryType(ativa.wkbType())
            == QgsWkbTypes.PolygonGeometry
        ):
            self.camada.setLayer(ativa)

    def _desconectar_camada(self):
        camada = self._camada_conectada
        if camada is None:
            return
        for sinal, metodo in (
            (camada.selectionChanged, self._selecao_alterada),
            (camada.geometryChanged, self._geometria_alterada),
            (camada.crsChanged, self.extrair),
            (camada.afterRollBack, self.extrair),
            (camada.afterCommitChanges, self.extrair),
            (camada.featureDeleted, self._feicao_removida),
            (camada.willBeDeleted, self._camada_excluida),
        ):
            try:
                sinal.disconnect(metodo)
            except (TypeError, RuntimeError):
                pass
        self._camada_conectada = None

    def _camada_alterada(self, camada):
        self._cancelar_selecao_mapa()
        self._desconectar_camada()
        if camada is None or camada.id() != self._camada_id:
            self._limpar_resultado()
        self._camada_conectada = camada
        self._camada_id = camada.id() if camada is not None else None
        if self._camada_id is not None:
            self._ultima_camada_id = self._camada_id
        if camada is not None:
            camada.selectionChanged.connect(self._selecao_alterada)
            camada.geometryChanged.connect(self._geometria_alterada)
            camada.crsChanged.connect(self.extrair)
            camada.afterRollBack.connect(self.extrair)
            camada.afterCommitChanges.connect(self.extrair)
            camada.featureDeleted.connect(self._feicao_removida)
            camada.willBeDeleted.connect(self._camada_excluida)
        self.extrair()

    def _selecao_alterada(self, *args):
        self.extrair()

    def _geometria_alterada(self, feature_id, geometria):
        if feature_id == self._feature_id:
            self.extrair()

    def _feicao_removida(self, feature_id):
        if feature_id == self._feature_id:
            self._cancelar_selecao_mapa()
            self._limpar_resultado()
            self._mostrar_erro("A feição utilizada foi removida. Selecione outro polígono.")

    def _camadas_removidas(self, ids):
        if self._ultima_camada_id is not None and self._ultima_camada_id in ids:
            self._cancelar_selecao_mapa()
            self._desconectar_camada()
            self._camada_id = None
            self._ultima_camada_id = None
            self._limpar_resultado()
            self._mostrar_erro("A camada utilizada foi removida do projeto.")

    def _camada_excluida(self):
        self._cancelar_selecao_mapa()
        self._camada_conectada = None
        self._camada_id = None
        self._ultima_camada_id = None
        self._limpar_resultado()
        self._mostrar_erro("A camada utilizada foi removida do projeto.")

    def _limpar_resultado(self):
        self._reconciliar_confrontantes(None, ())
        self._feature_id = None
        self._vertices = ()
        self._medicoes = None
        self._referencias = None
        self._convergencia = None
        self.resumo_cartografia.setText("—")
        self.tabela.setRowCount(0)
        self._vertice_inicial = None
        self.resumo_camada.setText("—")
        self.resumo_feicao.setText("—")
        self.resumo_vertices.setText("—")
        self.resumo_segmentos.setText("—")
        self.resumo_src_original.setText("—")
        self.resumo_src_utm.setText("—")
        self.resumo_sgr.setText("—")
        self.resumo_altitudes.setText("—")
        self.resumo_medicao.setText("—")
        self.incluir_altitudes.setChecked(False)
        self.incluir_altitudes.setEnabled(False)
        self.aviso_altitudes.setText("")
        self._atualizar_visibilidade_controles()

    def extrair(self):
        self._cancelar_selecao_mapa()
        camada = self.camada.currentLayer()
        if camada is None:
            self._limpar_resultado()
            self._mostrar_erro("Selecione uma camada de polígonos.")
            return
        try:
            feicao = selecionar_feicao(camada)
            vertices = extrair_vertices(feicao.geometry())
            vertices, referencias = transformar_para_sirgas(
                vertices, camada.crs(), self.projeto.transformContext()
            )
        except ErroMemorialDescritivo as erro:
            self._limpar_resultado()
            self.resumo_camada.setText(camada.name())
            self._mostrar_erro(str(erro))
            return

        origem = (camada.id(), feicao.id(), camada.crs())
        if origem != self._origem_confrontantes or not any(
            chave_segmento(v, v) == self._vertice_inicial for v in vertices
        ):
            self._vertice_inicial = None
        self._reconciliar_confrontantes(origem, vertices)
        self._feature_id = feicao.id()
        self._vertices = vertices
        self._medicoes = None
        self._referencias = referencias
        self._atualizar_cartografia(vertices, referencias)
        possui_altitudes = possui_altitudes_validas(vertices)
        possui_dimensao_z = vertices[0].z is not None
        self.incluir_altitudes.setEnabled(possui_altitudes)
        self.incluir_altitudes.setChecked(possui_altitudes)
        self.aviso_altitudes.setText(
            "" if possui_altitudes else (
                "Há valores Z inválidos na geometria." if possui_dimensao_z
                else "A geometria é 2D; não existem altitudes disponíveis."
            )
        )
        self.resumo_camada.setText(camada.name())
        self.resumo_feicao.setText(str(feicao.id()))
        self.resumo_vertices.setText(str(len(vertices)))
        self.resumo_segmentos.setText(str(len(vertices)))
        origem = camada.crs()
        self.resumo_src_original.setText(
            f"{origem.authid() or 'SRC personalizado'} — {origem.description()}"
        )
        utm = referencias.utm
        self.resumo_src_utm.setText(
            f"{utm.authid()} — SIRGAS 2000 / UTM {referencias.fuso}{referencias.hemisferio}"
        )
        self.resumo_sgr.setText(referencias.sistema_geodesico)
        self.resumo_altitudes.setText(
            "Disponíveis nos vértices (sem transformação vertical)"
            if possui_altitudes
            else ("Valores Z inválidos" if possui_dimensao_z
                  else "Não disponíveis — geometria planimétrica")
        )
        self.mensagem.setText("Vértices extraídos da geometria atual.")
        self.mensagem.setStyleSheet("color: #176b45;")
        self._atualizar_visibilidade_controles()
        self.atualizar_tabela()

    def _alternar_cartografia(self, acao):
        expandido = acao == "expandir"
        self.resumo_cartografia.setVisible(expandido)
        destino = "recolher" if expandido else "expandir"
        seta = "▾" if expandido else "▸"
        self.link_cartografia.setText(f'<a href="{destino}">{seta} Detalhes cartográficos</a>')

    def _atualizar_cartografia(self, vertices, referencias):
        self._convergencia = None
        try:
            self._convergencia = calcular_convergencia_meridiana(
                vertices, referencias, self.projeto.transformContext()
            )
            convergencia = formatar_convergencia_gms(self._convergencia.graus)
        except ErroMemorialDescritivo as erro:
            convergencia = str(erro)
        meridiano = formatar_gms(referencias.meridiano_central_graus, "longitude", 0)
        escala = formatar_numero_brasileiro(referencias.fator_escala_meridiano_central, 4)
        hemisferio = "Norte" if referencias.hemisferio == "N" else "Sul"
        self.resumo_cartografia.setText(
            f"{referencias.sistema_geodesico} / {referencias.elipsoide} · "
            f"{referencias.projecao} · Fuso {referencias.fuso} · Hemisfério {hemisferio}\n"
            f"Meridiano central: {meridiano} · Fator de escala no meridiano central: {escala}\n"
            f"Convergência no centroide UTM (informativa): {convergencia}"
        )

    def _configuracao_alterada(self, *args):
        if (
            self.modo_inicio.currentData() == "escolher"
            and self._vertice_inicial is None and self._medicoes is not None
        ):
            anterior = self._medicoes[1][0]
            self._vertice_inicial = chave_segmento(anterior, anterior)
        self._atualizar_visibilidade_controles()
        self.atualizar_tabela()

    def _atualizar_visibilidade_controles(self):
        escolher = self.modo_inicio.currentData() == "escolher"
        self.botao_selecionar_vertice.setVisible(escolher)
        self.botao_selecionar_vertice.setEnabled(bool(self._vertices))
        utm = self.representacao.currentData() == "utm"
        self.rotulo_casas_utm.setVisible(utm)
        self.casas_utm.setVisible(utm)
        self.rotulo_casas_gms.setVisible(not utm)
        self.casas_gms.setVisible(not utm)
        mostrar_z = self.incluir_altitudes.isEnabled() and self.incluir_altitudes.isChecked()
        self.rotulo_casas_z.setVisible(mostrar_z)
        self.casas_z.setVisible(mostrar_z)

    def _iniciar_selecao_mapa(self):
        if not self._vertices or self._selecao_mapa is not None:
            return
        canvas = self.iface.mapCanvas()
        try:
            ferramenta = MemorialVerticeMapTool(
                canvas, self._vertices, self._camada_conectada.crs(),
                canvas.mapSettings().transformContext(), self._concluir_selecao_mapa,
            )
        except ErroMemorialDescritivo as erro:
            self._mostrar_erro(str(erro))
            return
        self._ferramenta_anterior = canvas.mapTool()
        self._selecao_mapa = ferramenta
        self.hide()
        canvas.setMapTool(ferramenta)
        canvas.mapToolSet.connect(self._ferramenta_mapa_trocada)
        canvas.destinationCrsChanged.connect(self._cancelar_selecao_mapa)
        canvas.setFocus()

    def _ferramenta_mapa_trocada(self, nova, anterior):
        if anterior is self._selecao_mapa:
            self._cancelar_selecao_mapa()

    def _concluir_selecao_mapa(self, indice):
        if indice is not None:
            vertice = next(v for v in self._vertices if v.indice_original == indice)
            self._vertice_inicial = chave_segmento(vertice, vertice)
            self.atualizar_tabela()
        self._cancelar_selecao_mapa()

    def _cancelar_selecao_mapa(self, reabrir=True):
        ferramenta = self._selecao_mapa
        if ferramenta is None:
            return
        canvas = ferramenta.canvas()
        anterior = self._ferramenta_anterior
        self._selecao_mapa = self._ferramenta_anterior = None
        canvas.mapToolSet.disconnect(self._ferramenta_mapa_trocada)
        canvas.destinationCrsChanged.disconnect(self._cancelar_selecao_mapa)
        ferramenta.retirar_destaques()
        if canvas.mapTool() is ferramenta:
            if anterior is not None and not sip.isdeleted(anterior):
                canvas.setMapTool(anterior)
            else:
                canvas.unsetMapTool(ferramenta)
        ferramenta.deleteLater()
        if reabrir:
            self.show()
            self.raise_()
            self.activateWindow()

    def _reconciliar_confrontantes(self, origem, vertices):
        anteriores = len(self._confrontantes)
        if origem != self._origem_confrontantes:
            self._confrontantes.clear()
            self._sugestoes_confrontantes.clear()
            self._origem_confrontantes = origem
        elif self._confrontantes:
            segmentos = {
                chave_segmento(vertice, vertices[(i + 1) % len(vertices)])
                for i, vertice in enumerate(vertices)
            }
            self._confrontantes = {
                chave: nome for chave, nome in self._confrontantes.items()
                if chave in segmentos
            }
        self._perdas_confrontantes += anteriores - len(self._confrontantes)

    def nomes_confrontantes(self):
        return list(self._sugestoes_confrontantes.values())

    def _confrontante_editado(self, item):
        if item.column() != COLUNA_CONFRONTANTE:
            return
        chave = item.data(Qt.UserRole)
        nome = item.text()
        normalizado = " ".join(nome.split()).casefold()
        if normalizado:
            self._confrontantes[chave] = nome
            self._sugestoes_confrontantes.setdefault(normalizado, nome)
        else:
            self._confrontantes.pop(chave, None)
            if nome:
                with QSignalBlocker(self.tabela):
                    item.setText("")

    def _itens_confrontantes_selecionados(self):
        return [
            self.tabela.item(indice.row(), COLUNA_CONFRONTANTE)
            for indice in self.tabela.selectionModel().selectedRows()
        ]

    def _atualizar_acoes_confrontantes(self):
        self.botao_confrontantes.setEnabled(bool(self._itens_confrontantes_selecionados()))

    def _atribuir_confrontantes(self):
        selecionados = self._itens_confrontantes_selecionados()
        if not selecionados:
            return
        origem = self._origem_confrontantes
        chaves = {item.data(Qt.UserRole) for item in selecionados}
        nome, aceito = QInputDialog.getItem(
            self, "Atribuir confrontante", "Confrontante:",
            ["", *self.nomes_confrontantes()], 0, True,
        )
        if aceito and nome.strip() and origem == self._origem_confrontantes:
            for linha in range(self.tabela.rowCount()):
                item = self.tabela.item(linha, COLUNA_CONFRONTANTE)
                if item.data(Qt.UserRole) in chaves:
                    item.setText(nome)

    def _limpar_confrontantes(self):
        for item in self._itens_confrontantes_selecionados():
            item.setText("")

    def grupos_confrontantes(self):
        if self._medicoes is None:
            return ()
        _, vertices, _ = self._medicoes
        lados = ((v, vertices[(i + 1) % len(vertices)]) for i, v in enumerate(vertices))
        return agrupar_confrontantes(
            ((inicio, fim), self._confrontantes.get(chave_segmento(inicio, fim), ""))
            for inicio, fim in lados
        )

    def _mensagem_com_perdas(self, mensagem):
        if self._perdas_confrontantes:
            mensagem += (
                f" Associações de confrontantes perdidas nesta sessão: "
                f"{self._perdas_confrontantes}."
            )
        return mensagem

    def atualizar_tabela(self, *args):
        if not self._vertices:
            return
        inicio = self.modo_inicio.currentData()
        indice_escolhido = None
        if inicio == "escolher":
            indice_escolhido = next(
                (
                    indice
                    for indice, vertice in enumerate(self._vertices)
                    if chave_segmento(vertice, vertice) == self._vertice_inicial
                ),
                None,
            )
            if indice_escolhido is None:
                inicio = "norte"
        metodo = self.metodo_calculo.currentData()
        azimutes = self.azimutes_exibidos.currentData()
        mostrar_quadricula = azimutes in ("utm", "ambos")
        mostrar_geodesico = azimutes in ("elip", "ambos")
        try:
            sentido = self.sentido.currentData()
            chave = (inicio, sentido, indice_escolhido)
            if self._medicoes is None or self._medicoes[0] != chave:
                vertices = ordenar_vertices(
                    self._vertices, inicio, sentido, indice_escolhido
                )
                self._medicoes = (chave, vertices, {})
            _, vertices, medicoes = self._medicoes
            if (metodo == "utm" or mostrar_quadricula) and "utm" not in medicoes:
                medicoes["utm"] = calcular_medicao_cartesiana(vertices)
            if (metodo in ("elip", "sgl") or mostrar_geodesico) and "elip" not in medicoes:
                medicoes["elip"] = calcular_medicao_elipsoidal(
                    vertices, self.projeto.transformContext()
                )
            if metodo == "sgl" and "sgl" not in medicoes:
                medicoes["sgl"] = calcular_medicao_sgl(
                    vertices, self.projeto.transformContext()
                )
            medicao = medicoes[metodo]
            nomes = identificadores(
                len(vertices),
                self.prefixo.text(),
                self.numero_inicial.value(),
                self.digitos.value(),
            )
        except ErroMemorialDescritivo as erro:
            self.tabela.setRowCount(0)
            self.resumo_medicao.setText("—")
            self._mostrar_erro(str(erro))
            return

        geograficas = self.representacao.currentData() == "geograficas"
        mostrar_z = self.incluir_altitudes.isEnabled() and self.incluir_altitudes.isChecked()
        cabecalhos = [
            "Vértice",
            "Longitude" if geograficas else "E (m)",
            "Latitude" if geograficas else "N (m)",
            "Z",
            "Vante",
            "Lado",
            "Azimute Plano",
            "Azimute Verdadeiro",
            "Distância (m)",
            "Confrontante",
        ]
        area_m2 = formatar_numero_brasileiro(medicao.area_m2, self.casas_area_m2.value())
        area_ha = formatar_numero_brasileiro(medicao.area_ha, self.casas_area_ha.value())
        perimetro = formatar_numero_brasileiro(
            medicao.perimetro_m, self.casas_distancia.value()
        )
        referencia = {
            "utm": "Cartesiano / UTM",
            "elip": "Elipsoidal (GRS80)",
            "sgl": "SGL — Padrão INCRA",
        }[metodo]
        self.resumo_medicao.setText(
            f"{referencia}  |  Área: {area_m2} m² ({area_ha} ha)  |  Perímetro: {perimetro} m"
        )
        self.mensagem.setText(self._mensagem_com_perdas(
            "SGL utiliza os valores Z como altitudes elipsoidais em metros."
            if metodo == "sgl" else "Vértices extraídos da geometria atual."
        ))
        self.mensagem.setStyleSheet("color: #176b45;")
        self.tabela.setHorizontalHeaderLabels(cabecalhos)
        self.tabela.horizontalHeaderItem(6).setToolTip("Azimute Plano (Quadrícula UTM)")
        self.tabela.horizontalHeaderItem(7).setToolTip("Azimute Verdadeiro (Geodésico)")
        self.tabela.setColumnHidden(3, not mostrar_z)
        self.tabela.setColumnHidden(6, not mostrar_quadricula)
        self.tabela.setColumnHidden(7, not mostrar_geodesico)
        self.tabela.clearSelection()
        self.tabela.setCurrentItem(None)
        self.tabela.setRowCount(len(vertices))
        for linha, vertice in enumerate(vertices):
            if geograficas:
                x = formatar_gms(
                    vertice.longitude, "longitude", self.casas_gms.value()
                )
                y = formatar_gms(
                    vertice.latitude, "latitude", self.casas_gms.value()
                )
            else:
                x = formatar_numero_brasileiro(
                    vertice.este, self.casas_utm.value()
                )
                y = formatar_numero_brasileiro(
                    vertice.norte, self.casas_utm.value()
                )
            vante = nomes[(linha + 1) % len(nomes)]
            distancia = (
                medicao.distancias_m[linha] if metodo == "sgl"
                else medicao.segmentos[linha][1]
            )
            casas_azimute = self.casas_azimute.value()
            valores = [
                nomes[linha],
                x,
                y,
                formatar_numero_brasileiro(
                    vertice.z, self.casas_z.value(), milhares=True
                )
                if mostrar_z
                else "",
                vante,
                f"{nomes[linha]}/{vante}",
                formatar_azimute_gms(medicoes["utm"].segmentos[linha][0], casas_azimute)
                if mostrar_quadricula else "",
                formatar_azimute_gms(medicoes["elip"].segmentos[linha][0], casas_azimute)
                if mostrar_geodesico else "",
                formatar_numero_brasileiro(distancia, self.casas_distancia.value()),
            ]
            for coluna, valor in enumerate(valores):
                item = QTableWidgetItem(valor)
                item.setFlags(item.flags() & ~Qt.ItemIsEditable)
                if coluna in (1, 2, 3, 6, 7, 8):
                    item.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
                item.setData(Qt.UserRole, vertice.indice_original)
                self.tabela.setItem(linha, coluna, item)
            chave = chave_segmento(vertice, vertices[(linha + 1) % len(vertices)])
            confrontante = QTableWidgetItem(self._confrontantes.get(chave, ""))
            confrontante.setData(Qt.UserRole, chave)
            with QSignalBlocker(self.tabela):
                self.tabela.setItem(linha, COLUNA_CONFRONTANTE, confrontante)
        self.tabela.resizeRowsToContents()

    def _mostrar_erro(self, mensagem):
        self.mensagem.setText(self._mensagem_com_perdas(mensagem))
        self.mensagem.setStyleSheet("color: #b3261e;")

    def showEvent(self, event):
        self._cancelar_selecao_mapa(reabrir=False)
        self._conectar_projeto()
        if self._camada_conectada is None:
            self._camada_alterada(self.camada.currentLayer())
        super().showEvent(event)

    def closeEvent(self, event):
        self._cancelar_selecao_mapa(reabrir=False)
        self._desconectar_camada()
        self._desconectar_projeto()
        super().closeEvent(event)
