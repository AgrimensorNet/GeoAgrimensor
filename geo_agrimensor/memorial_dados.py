"""Formulário de dados da sessão do Memorial Descritivo."""

from qgis.PyQt.QtCore import QDate
from qgis.PyQt.QtWidgets import (
    QComboBox,
    QDateEdit,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLineEdit,
    QPlainTextEdit,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)


class MemorialDados(QScrollArea):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWidgetResizable(True)
        conteudo = QWidget(self)
        layout = QVBoxLayout(conteudo)
        self.setWidget(conteudo)
        self.campos = {}

        imovel = QGroupBox("Identificação do imóvel", conteudo)
        layout.addWidget(imovel)
        layout_imovel = QVBoxLayout(imovel)
        colunas = QHBoxLayout()
        layout_imovel.addLayout(colunas)
        esquerda = QFormLayout()
        direita = QFormLayout()
        colunas.addLayout(esquerda, 1)
        colunas.addLayout(direita, 1)
        self.tipo = QComboBox(imovel)
        self.tipo.addItem("Rural", "rural")
        self.tipo.addItem("Urbano", "urbano")
        esquerda.addRow("Tipo:", self.tipo)
        for chave, rotulo in (
            ("denominacao", "Denominação do imóvel"),
            ("proprietario", "Proprietário ou possuidor"),
            ("endereco", "Endereço ou localidade"),
            ("municipio", "Município"),
        ):
            self._campo(esquerda, chave, rotulo)
        for chave, rotulo in (
            ("uf", "UF"),
            ("comarca", "Comarca"),
            ("matriculas", "Matrícula(s)"),
            ("codigo_incra", "Código do imóvel no INCRA"),
            ("inscricao_imobiliaria", "Inscrição imobiliária"),
        ):
            self._campo(direita, chave, rotulo)
        complemento = QFormLayout()
        self.descricao = QPlainTextEdit(imovel)
        self.descricao.setFixedHeight(76)
        complemento.addRow("Descrição complementar do imóvel:", self.descricao)
        complemento.setRowWrapPolicy(QFormLayout.WrapAllRows)
        layout_imovel.addLayout(complemento)

        tecnico = QGroupBox("Responsável técnico", conteudo)
        layout.addWidget(tecnico)
        colunas = QHBoxLayout(tecnico)
        esquerda = QFormLayout()
        responsabilidades = QFormLayout()
        colunas.addLayout(esquerda, 1)
        colunas.addLayout(responsabilidades, 1)
        for chave, rotulo in (
            ("nome_tecnico", "Nome completo"),
            ("titulo_profissional", "Título profissional"),
            ("conselho_profissional", "Conselho profissional"),
        ):
            self._campo(esquerda, chave, rotulo)
        for chave, rotulo in (
            ("registro_profissional", "Registro Profissional"),
            ("rt", "Registro de Responsabilidade Técnica (RT)"),
            ("credenciamento_incra", "Credenciamento INCRA (opcional)"),
        ):
            self._campo(responsabilidades, chave, rotulo)

        emissao = QGroupBox("Local e data de emissão", conteudo)
        layout.addWidget(emissao)
        formulario = QFormLayout(emissao)
        self._campo(formulario, "local_emissao", "Local de emissão")
        self.data_emissao = QDateEdit(QDate.currentDate(), emissao)
        self.data_emissao.setDisplayFormat("dd/MM/yyyy")
        self.data_emissao.setCalendarPopup(True)
        formulario.addRow("Data de emissão:", self.data_emissao)
        layout.addStretch()

        self._condicionais = (
            (direita, "codigo_incra", "rural"),
            (direita, "inscricao_imobiliaria", "urbano"),
            (responsabilidades, "credenciamento_incra", "rural"),
        )
        self.tipo.currentIndexChanged.connect(self._atualizar_tipo)
        self._atualizar_tipo()

    def _campo(self, layout, chave, rotulo):
        campo = QLineEdit()
        self.campos[chave] = campo
        layout.addRow(rotulo + ":", campo)

    def _atualizar_tipo(self):
        for layout, chave, tipo in self._condicionais:
            campo = self.campos[chave]
            visivel = self.tipo.currentData() == tipo
            campo.setVisible(visivel)
            layout.labelForField(campo).setVisible(visivel)

    def dados(self):
        """Devolve os dados aplicáveis ao tipo ativo, com os padrões documentais."""
        tipo = self.tipo.currentData()
        dados = {chave: campo.text().strip() for chave, campo in self.campos.items()}
        for _, chave, tipo_campo in self._condicionais:
            if tipo != tipo_campo:
                dados.pop(chave)
        if tipo == "rural":
            dados["codigo_incra"] = dados["codigo_incra"] or "Sem CCIR"
        dados["matriculas"] = dados["matriculas"] or "Sem Matrícula"
        dados["tipo"] = tipo
        dados["descricao_complementar"] = self.descricao.toPlainText()
        dados["data_emissao"] = self.data_emissao.date().toPyDate()
        return dados
