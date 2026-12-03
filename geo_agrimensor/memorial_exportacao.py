"""Aba de geração de documentos do Memorial."""

from base64 import b64encode
from functools import partial
from pathlib import Path

from qgis.PyQt.QtCore import QBuffer, QIODevice, QSaveFile, Qt, QUrl
from qgis.PyQt.QtGui import QDesktopServices, QImageReader
from qgis.PyQt.QtWidgets import (
    QCheckBox,
    QFileDialog,
    QFormLayout,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from .memorial_descritivo import ErroMemorialDescritivo
from .memorial_analitico_html import renderizar_analitico_html
from .memorial_html import renderizar_html
from .memorial_odt import renderizar_odt
from .memorial_ods import renderizar_ods
from .memorial_sintetico_html import renderizar_sintetico_html
from .memorial_txt import renderizar_txt
from .memorial_xlsx import renderizar_xlsx


def _incorporar_logo(caminho):
    if not caminho:
        return None
    formato = QImageReader.imageFormat(caminho)
    if bytes(formato) not in {b"png", b"jpeg"}:
        raise ValueError("A logomarca deve ser uma imagem PNG ou JPEG válida.")
    leitor = QImageReader(caminho, formato)
    imagem = leitor.read()
    buffer = QBuffer()
    buffer.open(QIODevice.WriteOnly)
    if imagem.isNull() or not imagem.save(buffer, "PNG"):
        raise ValueError("Não foi possível incorporar a logomarca.")
    return b64encode(bytes(buffer.data())).decode("ascii")


def _salvar_documento(destino, conteudo):
    arquivo = QSaveFile(str(destino))
    dados = conteudo.encode("utf-8") if isinstance(conteudo, str) else conteudo
    if not arquivo.open(QIODevice.WriteOnly):
        raise OSError(arquivo.errorString())
    if arquivo.write(dados) != len(dados):
        arquivo.cancelWriting()
        raise OSError(arquivo.errorString())
    if not arquivo.commit():
        raise OSError(arquivo.errorString())


class MemorialExportacao(QWidget):
    def __init__(self, preparar, preparar_analitico, preparar_sintetico, preparar_ods, parent=None):
        super().__init__(parent)
        layout = QVBoxLayout(self)
        formulario = QFormLayout()
        layout.addLayout(formulario)
        self.gerar_memorial = QCheckBox("HTML", self)
        self.gerar_memorial.setChecked(True)
        self.gerar_txt = QCheckBox("TXT", self)
        self.gerar_analitico = QCheckBox("HTML", self)
        self.gerar_sintetico = QCheckBox("HTML", self)
        self.odt_memorial = QCheckBox("ODT", self)
        self.odt_analitico = QCheckBox("ODT", self)
        self.odt_sintetico = QCheckBox("ODT", self)
        self.ods_analitico = QCheckBox("ODS", self)
        self.ods_sintetico = QCheckBox("ODS", self)
        self.xlsx_analitico = QCheckBox("XLSX", self)
        self.xlsx_sintetico = QCheckBox("XLSX", self)
        documentos = QGroupBox("Documentos", self)
        opcoes = QGridLayout(documentos)
        opcoes.setVerticalSpacing(4)
        opcoes.setColumnStretch(6, 1)
        for linha, (nome, opcao, odt) in enumerate((
            ("Memorial Descritivo", self.gerar_memorial, self.odt_memorial),
            ("Cálculo Analítico", self.gerar_analitico, self.odt_analitico),
            ("Memorial Sintético", self.gerar_sintetico, self.odt_sintetico),
        )):
            opcoes.addWidget(QLabel(nome, documentos), linha, 0)
            opcoes.addWidget(opcao, linha, 1)
            opcao.setAccessibleName(f"{nome} em HTML")
            opcoes.addWidget(odt, linha, 3)
            odt.setAccessibleName(f"{nome} em ODT")
        opcoes.addWidget(self.gerar_txt, 0, 2)
        opcoes.addWidget(self.ods_analitico, 1, 4)
        opcoes.addWidget(self.ods_sintetico, 2, 4)
        self.ods_analitico.setAccessibleName("Cálculo Analítico em ODS")
        self.ods_sintetico.setAccessibleName("Memorial Sintético em ODS")
        opcoes.addWidget(self.xlsx_analitico, 1, 5)
        opcoes.addWidget(self.xlsx_sintetico, 2, 5)
        self.xlsx_analitico.setAccessibleName("Cálculo Analítico em XLSX")
        self.xlsx_sintetico.setAccessibleName("Memorial Sintético em XLSX")
        self.gerar_txt.setAccessibleName("Memorial Descritivo em TXT")
        formulario.addRow(documentos)
        self.pasta = self._caminho(formulario, "Pasta de destino:", self._escolher_pasta)
        self.nome = QLineEdit("memorial_descritivo.html", self)
        formulario.addRow("Arquivo do Memorial:", self.nome)
        self.nome_txt = QLineEdit("memorial_descritivo.txt", self)
        self.nome_txt.setEnabled(False)
        formulario.addRow("Arquivo do Memorial em TXT:", self.nome_txt)
        self.gerar_txt.toggled.connect(self.nome_txt.setEnabled)
        self.nome_analitico = QLineEdit("calculo_analitico.html", self)
        self.nome_analitico.setEnabled(False)
        formulario.addRow("Arquivo do Cálculo Analítico:", self.nome_analitico)
        self.nome_sintetico = QLineEdit("memorial_sintetico.html", self)
        self.nome_sintetico.setEnabled(False)
        formulario.addRow("Arquivo do Memorial Sintético:", self.nome_sintetico)
        self._documentos = [(self.gerar_txt, self.nome_txt, preparar, renderizar_txt, ".txt", False)]
        for tipo, html, odt, campo, fonte, modelo in (
            ("memorial", self.gerar_memorial, self.odt_memorial, self.nome, preparar, renderizar_html),
            ("analitico", self.gerar_analitico, self.odt_analitico, self.nome_analitico,
             preparar_analitico, renderizar_analitico_html),
            ("sintetico", self.gerar_sintetico, self.odt_sintetico, self.nome_sintetico,
             preparar_sintetico, renderizar_sintetico_html),
        ):
            planilhas = {
                "analitico": (self.ods_analitico, self.xlsx_analitico),
                "sintetico": (self.ods_sintetico, self.xlsx_sintetico),
            }.get(tipo, ())
            formatos = (html, odt, *planilhas)
            def atualizar_nome(_, formatos=formatos, campo=campo):
                campo.setEnabled(any(opcao.isChecked() for opcao in formatos))

            for opcao in formatos:
                opcao.toggled.connect(atualizar_nome)
            logo = tipo != "sintetico"
            self._documentos.extend((
                (html, campo, fonte, modelo, ".html", logo),
                (odt, campo, fonte, partial(renderizar_odt, renderizar_html=modelo, tipo=tipo),
                 ".odt", logo),
            ))
            if planilhas:
                sintetico = tipo == "sintetico"
                fonte_planilha = partial(preparar_ods, sintetico)
                for opcao, renderizar, extensao in zip(
                    planilhas, (renderizar_ods, renderizar_xlsx), (".ods", ".xlsx"), strict=True
                ):
                    self._documentos.append((
                        opcao, campo, fonte_planilha, partial(renderizar, sintetico=sintetico),
                        extensao, logo,
                    ))
        self.logo = self._caminho(formulario, "Logomarca personalizada (opcional):",
                                  self._escolher_logo)
        self.abrir_pasta = QCheckBox("Abrir pasta após a geração", self)
        formulario.addRow(self.abrir_pasta)
        self.gerar = QPushButton("Gerar documentos", self)
        self.gerar.clicked.connect(self.gerar_documento)
        formulario.addRow(self.gerar)
        self.mensagem = QLabel(self)
        self.mensagem.setTextFormat(Qt.PlainText)
        self.mensagem.setWordWrap(True)
        self.mensagem.setTextInteractionFlags(Qt.TextSelectableByMouse)
        layout.addWidget(self.mensagem)
        layout.addStretch()

    def _caminho(self, formulario, rotulo, escolher):
        linha = QHBoxLayout()
        campo = QLineEdit(self)
        botao = QPushButton("Selecionar…", self)
        botao.clicked.connect(escolher)
        linha.addWidget(campo, 1)
        linha.addWidget(botao)
        formulario.addRow(rotulo, linha)
        return campo

    def _escolher_pasta(self):
        caminho = QFileDialog.getExistingDirectory(self, "Pasta de destino", self.pasta.text())
        if caminho:
            self.pasta.setText(caminho)

    def _escolher_logo(self):
        caminho, _ = QFileDialog.getOpenFileName(
            self, "Selecionar logomarca", "", "Imagens (*.png *.jpg *.jpeg)"
        )
        if caminho:
            self.logo.setText(caminho)

    def gerar_documento(self):
        self.mensagem.clear()
        gravados = []
        try:
            selecionados = [(campo, preparar, renderizar, extensao, usa_logo)
                            for opcao, campo, preparar, renderizar, extensao, usa_logo in self._documentos
                            if opcao.isChecked()]
            if not selecionados:
                raise ValueError("Selecione ao menos um documento.")
            preparados = {}
            conteudos = []
            for campo, preparar, renderizar, extensao, usa_logo in selecionados:
                if preparar not in preparados:
                    preparados[preparar] = preparar()
                conteudos.append((campo, preparados[preparar], renderizar, extensao, usa_logo))
            pasta = self.pasta.text().strip()
            if not pasta or not Path(pasta).is_dir():
                raise ValueError("Selecione uma pasta de destino existente.")
            pasta = Path(pasta).absolute()
            trabalhos = []
            for campo, conteudo, renderizar, extensao, usa_logo in conteudos:
                nome = campo.text().strip()
                if not nome or nome in {".", ".."} or any(c in nome for c in '/\\:*?"<>|'):
                    raise ValueError("Informe apenas o nome do arquivo, sem caminho.")
                sufixo = Path(nome).suffix.lower()
                formatos_compartilhados = {".html", ".odt", ".ods", ".xlsx"}
                if extensao in formatos_compartilhados and sufixo in formatos_compartilhados - {extensao}:
                    nome = nome[:-len(sufixo)]
                if not nome.lower().endswith(extensao):
                    nome += extensao
                trabalhos.append((pasta / nome, conteudo, renderizar, usa_logo))
            if len({destino.name.casefold() for destino, _, _, _ in trabalhos}) != len(trabalhos):
                raise ValueError("Informe nomes de arquivos distintos para os documentos.")
            logo = None
            if any(usa_logo for _, _, _, usa_logo in trabalhos):
                logo = _incorporar_logo(self.logo.text().strip())
            for destino, _, _, _ in trabalhos:
                if destino.is_dir():
                    raise ValueError(f"Já existe uma pasta com o nome {destino.name}.")
                if destino.exists() and QMessageBox.question(
                    self, "Sobrescrever arquivo",
                    f"O arquivo {destino.name} já existe. Deseja substituí-lo?",
                    QMessageBox.Yes | QMessageBox.No, QMessageBox.No,
                ) != QMessageBox.Yes:
                    return
            for destino, conteudo, renderizar, usa_logo in trabalhos:
                _salvar_documento(destino, renderizar(conteudo, logo if usa_logo else None))
                gravados.append(str(destino))
        except (ErroMemorialDescritivo, OSError, ValueError) as erro:
            saida = "\nArquivos já gerados:\n" + "\n".join(gravados) if gravados else ""
            self.mensagem.setText(f"Geração interrompida. {erro}{saida}")
            return
        mensagem = "Documentos gerados:\n" + "\n".join(gravados)
        if self.abrir_pasta.isChecked() and not QDesktopServices.openUrl(
            QUrl.fromLocalFile(str(pasta))
        ):
            mensagem += "\nA pasta não pôde ser aberta."
        self.mensagem.setText(mensagem)
