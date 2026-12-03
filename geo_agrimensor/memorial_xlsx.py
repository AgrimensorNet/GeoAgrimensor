"""Planilhas XLSX editáveis dos documentos tabulares do Memorial."""

from base64 import b64decode
from io import BytesIO
from re import sub
from struct import unpack
from textwrap import wrap
from xml.etree import ElementTree as ET
from zipfile import ZIP_DEFLATED, ZipFile

from .memorial_analitico_html import TITULO
from .memorial_ods import Numero


_OPEN_XML = "http://schemas.openxmlformats.org"
_PLANILHA = f"{_OPEN_XML}/spreadsheetml/2006/main"
_REL = f"{_OPEN_XML}/officeDocument/2006/relationships"
_MIME = "application/vnd.openxmlformats-officedocument"

_CONTEXTO, _TITULO, _TITULO_TABELA, _CABECALHO, _GRADE, _ROTULO = range(6)


def _estilos(sintetico, casas_usadas):
    estilos = ET.Element("styleSheet", xmlns=_PLANILHA)
    formatos = {casas: i for i, casas in enumerate(sorted(casas_usadas))}
    if formatos:
        numeros = ET.SubElement(estilos, "numFmts", count=str(len(formatos)))
        for casas, indice in formatos.items():
            codigo = "#,##0" + ("." + "0" * casas if casas else "")
            ET.SubElement(numeros, "numFmt", numFmtId=str(164 + indice), formatCode=codigo)

    fontes = ET.SubElement(estilos, "fonts", count="3")
    for tamanho, negrito in ((10 if sintetico else 11, False), (11, True), (12, True)):
        fonte = ET.SubElement(fontes, "font")
        if negrito:
            ET.SubElement(fonte, "b")
        ET.SubElement(fonte, "sz", val=str(tamanho))
        ET.SubElement(fonte, "name", val="Arial" if sintetico else "Times New Roman")

    preenchimentos = ET.SubElement(estilos, "fills", count="4")
    for padrao, cor in (("none", None), ("gray125", None),
                        ("solid", "FFEEEEEE"), ("solid", "FFFFFFFF")):
        preenchimento = ET.SubElement(preenchimentos, "fill")
        pattern = ET.SubElement(preenchimento, "patternFill", patternType=padrao)
        if cor:
            ET.SubElement(pattern, "fgColor", rgb=cor)

    bordas = ET.SubElement(estilos, "borders", count="2")
    for fina in (False, True):
        borda = ET.SubElement(bordas, "border")
        for lado in ("left", "right", "top", "bottom"):
            aresta = ET.SubElement(borda, lado)
            if fina:
                aresta.set("style", "thin")
                ET.SubElement(aresta, "color", rgb="FF444444")
        ET.SubElement(borda, "diagonal")

    mestre = ET.SubElement(estilos, "cellStyleXfs", count="1")
    ET.SubElement(mestre, "xf", numFmtId="0", fontId="0", fillId="0", borderId="0")
    estilos_celula = ET.SubElement(estilos, "cellXfs", count=str(6 + 2 * len(formatos)))
    perfis = [
        (0, 0, 0, 0, "left", True),      # Contexto
        (2, 0, 0, 0, "center", False),   # Título analítico
        (2, 2, 1, 0, "center", False),   # Título sintético
        (1, 2, 1, 0, "center", False),   # Cabeçalho
        (0, 3, 1, 0, "center", False),   # Grade
        (1, 0, 0, 0, "left", False),     # Rótulo dos totais
    ]
    for indice in formatos.values():
        perfis.extend(((0, 3, 1, 164 + indice, "center", False),
                       (0, 0, 0, 164 + indice, "left", False)))
    for fonte, preenchimento, borda, formato, alinhamento, quebrar in perfis:
        estilo = ET.SubElement(
            estilos_celula, "xf", fontId=str(fonte), fillId=str(preenchimento),
            borderId=str(borda), numFmtId=str(formato), xfId="0",
            applyAlignment="1", applyFont="1", applyFill="1", applyBorder="1",
        )
        if formato:
            estilo.set("applyNumberFormat", "1")
        ET.SubElement(estilo, "alignment", horizontal=alinhamento, vertical="center",
                      wrapText=str(int(quebrar)))
    padrao = ET.SubElement(estilos, "cellStyles", count="1")
    ET.SubElement(padrao, "cellStyle", name="Normal", xfId="0", builtinId="0")
    return estilos, {casas: 6 + 2 * indice for casas, indice in formatos.items()}


def _celula(linha, coluna, valor, estilo, numericos):
    endereco = f"{chr(65 + coluna)}{linha.attrib['r']}"
    celula = ET.SubElement(linha, "c", r=endereco, s=str(estilo))
    if isinstance(valor, Numero):
        celula.set("s", str(numericos[valor.casas] + int(estilo != _GRADE)))
        celula.set("t", "n")
        ET.SubElement(celula, "v").text = repr(valor.valor)
    elif valor is not None:
        celula.set("t", "inlineStr")
        texto = ET.SubElement(ET.SubElement(celula, "is"), "t", {"xml:space": "preserve"})
        # Escapa a sintaxe de controle do Excel e caracteres proibidos em XML 1.0.
        valor = sub(r"_(?=x[0-9a-fA-F]{4}_)", "_x005F_", valor)
        texto.text = sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ufffe\uffff]",
                         lambda m: f"_x{ord(m[0]):04X}_", valor)


def _larguras(colunas, dados):
    larguras = [max(10, len(c) + 3) for c in colunas]
    for linha in dados:
        for i, valor in enumerate(linha):
            exibicao = valor.exibicao if isinstance(valor, Numero) else valor
            larguras[i] = max(larguras[i], len(exibicao) + 3)
    return larguras


def _planilha(conteudo, sintetico, imagem):
    colunas, dados, complementos = conteudo
    totais = () if sintetico else complementos[1]
    casas = {v.casas for linha in dados for v in linha if isinstance(v, Numero)}
    casas.update(v.casas for _, v in totais)
    estilos, numericos = _estilos(sintetico, casas)
    raiz = ET.Element("worksheet", {"xmlns": _PLANILHA, "xmlns:r": _REL})
    if not sintetico:
        propriedades = ET.SubElement(raiz, "sheetPr")
        ET.SubElement(propriedades, "pageSetUpPr", fitToPage="1")
    vistas = ET.SubElement(raiz, "sheetViews")
    ET.SubElement(vistas, "sheetView", showGridLines="0", workbookViewId="0")
    colunas_xml = ET.SubElement(raiz, "cols")
    larguras = _larguras(colunas, dados)
    for i, largura in enumerate(larguras, 1):
        ET.SubElement(colunas_xml, "col", min=str(i), max=str(i),
                      width=str(min(largura, 255)), customWidth="1")
    corpo = ET.SubElement(raiz, "sheetData")
    mesclagens = []
    ultima = len(colunas) - 1

    def nova_linha(altura=16):
        return ET.SubElement(corpo, "row", r=str(len(corpo) + 1),
                             ht=str(altura), customHeight="1")

    def mesclar(linha, inicio, fim, valor, estilo, linhas=1):
        numero = int(linha.attrib["r"])
        if inicio != fim or linhas > 1:
            mesclagens.append(f"{chr(65 + inicio)}{numero}:{chr(65 + fim)}{numero + linhas - 1}")
        for i in range(inicio, fim + 1):
            _celula(linha, i, valor if i == inicio else None, estilo, numericos)

    def contexto(valor):
        # Linhas mescladas não têm ajuste automático de altura no Excel.
        limite = max(1, int(sum(larguras) * 0.9))
        linhas = sum(max(1, len(wrap(parte, limite))) for parte in valor.split("\n"))
        mesclar(nova_linha(min(409, 16 * linhas)), 0, ultima, valor, _CONTEXTO)

    if sintetico:
        coordenadas, azimutes = complementos
        mesclar(nova_linha(22), 0, ultima, "MEMORIAL DESCRITIVO SINTÉTICO", _TITULO_TABELA)
        grupos = nova_linha(18)
        subgrupos = nova_linha(18)
        mesclar(grupos, 0, 0, colunas[0], _CABECALHO, linhas=2)
        _celula(subgrupos, 0, None, _CABECALHO, numericos)
        mesclar(grupos, 1, len(coordenadas), "Coordenadas", _CABECALHO)
        lado = len(coordenadas) + 1
        mesclar(grupos, lado, lado, "Lado", _CABECALHO, linhas=2)
        if azimutes:
            mesclar(grupos, lado + 1, ultima - 1, "Azimutes", _CABECALHO)
        mesclar(grupos, ultima, ultima, colunas[-1], _CABECALHO, linhas=2)
        for i in range(1, ultima + 1):
            valor = None if i in {lado, ultima} else colunas[i]
            _celula(subgrupos, i, valor, _CABECALHO, numericos)
    else:
        identificacao, _, observacao = complementos
        if imagem:
            nova_linha(round(imagem[1] * 0.75 + 10))
        mesclar(nova_linha(24), 0, ultima, TITULO, _TITULO)
        for rotulo, valor in identificacao:
            contexto(f"{rotulo}: {valor}")
        cabecalho = nova_linha(19)
        for i, coluna in enumerate(colunas):
            _celula(cabecalho, i, coluna, _CABECALHO, numericos)

    for valores in dados:
        linha = nova_linha()
        for i, valor in enumerate(valores):
            _celula(linha, i, valor, _GRADE, numericos)

    if not sintetico:
        # Os rótulos têm duas colunas e os valores mantêm a unidade no rótulo.
        for rotulo, valor in totais:
            linha = nova_linha()
            mesclar(linha, 0, 1, rotulo, _ROTULO)
            mesclar(linha, 2, 3, valor, _CONTEXTO)
        contexto(f"Observação: {observacao}")

    mesclas = ET.SubElement(raiz, "mergeCells", count=str(len(mesclagens)))
    for referencia in mesclagens:
        ET.SubElement(mesclas, "mergeCell", ref=referencia)
    if not sintetico:
        ET.SubElement(raiz, "pageMargins", left="0.35", right="0.35", top="0.45", bottom="0.45",
                      header="0.15", footer="0.15")
        ET.SubElement(raiz, "pageSetup", paperSize="9", orientation="landscape",
                      fitToWidth="1", fitToHeight="0")
    if imagem:
        ET.SubElement(raiz, "drawing", {"r:id": "rId1"})
    return raiz, estilos, larguras


def _relacoes(*relacoes):
    raiz = ET.Element("Relationships", xmlns=f"{_OPEN_XML}/package/2006/relationships")
    for i, (tipo, destino) in enumerate(relacoes, 1):
        ET.SubElement(raiz, "Relationship", Id=f"rId{i}", Type=f"{_REL}/{tipo}", Target=destino)
    return raiz


def _desenho(imagem, larguras):
    largura, altura = imagem
    larguras_px = [min(v, 255) * 7 + 5 for v in larguras]
    deslocamento = max(0, (sum(larguras_px) - largura) // 2)
    coluna = 0
    while deslocamento >= larguras_px[coluna]:
        deslocamento -= larguras_px[coluna]
        coluna += 1
    largura_emu, altura_emu = largura * 9525, altura * 9525
    # A primeira linha é reservada para a logomarca.
    return f"""<xdr:wsDr xmlns:xdr="{_OPEN_XML}/drawingml/2006/spreadsheetDrawing"
      xmlns:a="{_OPEN_XML}/drawingml/2006/main" xmlns:r="{_REL}">
      <xdr:oneCellAnchor>
        <xdr:from><xdr:col>{coluna}</xdr:col><xdr:colOff>{deslocamento * 9525}</xdr:colOff>
          <xdr:row>0</xdr:row><xdr:rowOff>47625</xdr:rowOff></xdr:from>
        <xdr:ext cx="{largura_emu}" cy="{altura_emu}"/>
        <xdr:pic>
          <xdr:nvPicPr><xdr:cNvPr id="1" name="Logomarca"/><xdr:cNvPicPr/></xdr:nvPicPr>
          <xdr:blipFill><a:blip r:embed="rId1"/><a:stretch><a:fillRect/></a:stretch></xdr:blipFill>
          <xdr:spPr><a:prstGeom prst="rect"><a:avLst/></a:prstGeom></xdr:spPr>
        </xdr:pic>
        <xdr:clientData/>
      </xdr:oneCellAnchor>
    </xdr:wsDr>"""


def renderizar_xlsx(conteudo, logo=None, *, sintetico=False):
    """Empacota uma planilha Office Open XML com os valores já calculados."""
    imagem = None
    png = None
    if logo and not sintetico:
        png = b64decode(logo)
        largura, altura = unpack(">II", png[16:24])
        escala = min(1, 180 / largura, 62 / altura)
        imagem = max(1, round(largura * escala)), max(1, round(altura * escala))

    planilha, estilos, larguras = _planilha(conteudo, sintetico, imagem)
    workbook = ET.Element("workbook", {"xmlns": _PLANILHA, "xmlns:r": _REL})
    vistas = ET.SubElement(workbook, "bookViews")
    ET.SubElement(vistas, "workbookView")
    abas = ET.SubElement(workbook, "sheets")
    nome = "Memorial Sintético" if sintetico else "Cálculo Analítico"
    ET.SubElement(abas, "sheet", {"name": nome, "sheetId": "1", "r:id": "rId1"})

    tipos = ET.Element("Types", xmlns=f"{_OPEN_XML}/package/2006/content-types")
    ET.SubElement(tipos, "Default", Extension="rels",
                  ContentType="application/vnd.openxmlformats-package.relationships+xml")
    ET.SubElement(tipos, "Default", Extension="xml", ContentType="application/xml")
    partes = {
        "xl/workbook.xml": (workbook, "spreadsheetml.sheet.main"),
        "xl/styles.xml": (estilos, "spreadsheetml.styles"),
        "xl/worksheets/sheet1.xml": (planilha, "spreadsheetml.worksheet"),
    }
    relacoes = {
        "_rels/.rels": _relacoes(("officeDocument", "xl/workbook.xml")),
        "xl/_rels/workbook.xml.rels": _relacoes(
            ("worksheet", "worksheets/sheet1.xml"), ("styles", "styles.xml")
        ),
    }
    if imagem:
        ET.SubElement(tipos, "Default", Extension="png", ContentType="image/png")
        partes["xl/drawings/drawing1.xml"] = (_desenho(imagem, larguras), "drawing")
        relacoes["xl/worksheets/_rels/sheet1.xml.rels"] = _relacoes(
            ("drawing", "../drawings/drawing1.xml")
        )
        relacoes["xl/drawings/_rels/drawing1.xml.rels"] = _relacoes(
            ("image", "../media/logo.png")
        )

    buffer = BytesIO()
    with ZipFile(buffer, "w", ZIP_DEFLATED) as arquivo:
        for caminho, (parte, tipo) in partes.items():
            ET.SubElement(tipos, "Override", PartName=f"/{caminho}", ContentType=f"{_MIME}.{tipo}+xml")
            dados = ET.tostring(parte, encoding="utf-8", xml_declaration=True) if isinstance(
                parte, ET.Element
            ) else parte.encode("utf-8")
            arquivo.writestr(caminho, dados)
        for caminho, xml in (*relacoes.items(), ("[Content_Types].xml", tipos)):
            arquivo.writestr(caminho, ET.tostring(xml, encoding="utf-8", xml_declaration=True))
        if png:
            arquivo.writestr("xl/media/logo.png", png)
    return buffer.getvalue()
