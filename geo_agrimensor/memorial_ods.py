"""Planilhas ODS nativas dos documentos tabulares do Memorial."""

from base64 import b64decode
from dataclasses import dataclass
from io import BytesIO
from struct import unpack
from xml.etree import ElementTree as ET
from zipfile import ZIP_DEFLATED, ZIP_STORED, ZipFile

from .memorial_analitico_html import TITULO
from .memorial_odt import _elemento, _estilo, _q


_MIME = "application/vnd.oasis.opendocument.spreadsheet"
_NUM = "urn:oasis:names:tc:opendocument:xmlns:datastyle:1.0"
ET.register_namespace("number", _NUM)


@dataclass(frozen=True)
class Numero:
    valor: float
    casas: int
    exibicao: str


def preparar_ods(modelo, vertices, medicao, metodo, precisao, sintetico=False):
    """Combina os textos aprovados com os valores numéricos não arredondados."""
    if sintetico:
        coordenadas, azimutes, linhas = modelo
        colunas = ("Vértice", *coordenadas, "Lado", *azimutes, "Distância (m)")
    else:
        colunas, linhas = modelo.colunas, modelo.linhas
    dados = []
    for i, (linha, vertice) in enumerate(zip(linhas, vertices, strict=True)):
        distancia = medicao.distancias_m[i] if metodo == "sgl" else medicao.segmentos[i][1]
        numericos = {
            "Leste (m)": (vertice.este, "utm"), "Norte (m)": (vertice.norte, "utm"),
            "Altura (h) [m]": (vertice.z, "z"), "Distância (m)": (distancia, "distancia"),
        }
        dados.append(tuple(
            Numero(numericos[c][0], precisao[numericos[c][1]], texto)
            if c in numericos else texto
            for c, texto in zip(colunas, linha, strict=True)
        ))
    if sintetico:
        return colunas, dados, (coordenadas, azimutes)
    totais = tuple(
        (rotulo, Numero(valor, precisao[chave], texto))
        for (rotulo, texto), (valor, chave) in zip(modelo.totais, (
            (medicao.perimetro_m, "distancia"), (medicao.area_m2, "m2"), (medicao.area_ha, "ha"),
        ), strict=True)
    )
    return colunas, dados, (modelo.identificacao, totais, modelo.observacao)


def _numero_xml(pai, nome, atributos):
    return ET.SubElement(pai, f"{{{_NUM}}}{nome}", {
        f"{{{_NUM}}}{k}": v for k, v in atributos.items()
    })


def _celula(linha, valor, estilo, colunas=1, linhas=1):
    atributos = {"table:style-name": estilo, "office:value-type": "string"}
    if isinstance(valor, Numero):
        atributos.update({
            "office:value-type": "float", "office:value": repr(valor.valor),
            "table:style-name": f"N{valor.casas}",
        })
        valor = valor.exibicao
    if colunas > 1:
        atributos["table:number-columns-spanned"] = str(colunas)
    if linhas > 1:
        atributos["table:number-rows-spanned"] = str(linhas)
    celula = _elemento(linha, "table:table-cell", atributos)
    _elemento(celula, "text:p", texto=valor)
    for _ in range(colunas - 1):
        _elemento(linha, "table:covered-table-cell")


def _linha(pai, valores=(), estilo="Grade"):
    linha = _elemento(pai, "table:table-row")
    for valor in valores:
        _celula(linha, valor, estilo)
    return linha


def _estilos(estilos, colunas, dados, totais, sintetico):
    fonte = "Arial" if sintetico else "Times New Roman"
    padrao = {"fo:font-family": fonte, "fo:font-size": "10pt" if sintetico else "11pt"}
    grade = {"fo:border": "0.5pt solid #444444", "fo:padding": "0.05cm",
             "fo:wrap-option": "wrap", "style:vertical-align": "middle"}
    for nome, props, alinhar, texto in (
        ("Grade", grade, "center", {}),
        ("Cabecalho", {**grade, "fo:background-color": "#eeeeee"}, "center",
         {"fo:font-weight": "bold"}),
        ("Titulo", {**grade, "fo:background-color": "#eeeeee"} if sintetico else {},
         "center", {"fo:font-weight": "bold", "fo:font-size": "12pt"}),
        ("Contexto", {"fo:wrap-option": "wrap"}, "start", {}),
    ):
        _estilo(estilos, nome, "table-cell", {
            "table-cell": props, "paragraph": {"fo:text-align": alinhar},
            "text": {**padrao, **texto},
        })
    casas_usadas = {v.casas for linha in dados for v in linha if isinstance(v, Numero)}
    casas_usadas.update(v.casas for _, v in totais)
    for casas in sorted(casas_usadas):
        numero = _numero_xml(estilos, "number-style", {
            "language": "pt", "country": "BR",
        })
        numero.set(_q("style:name"), f"Decimal{casas}")
        _numero_xml(numero, "number", {
            "decimal-places": str(casas), "min-integer-digits": "1", "grouping": "true",
        })
        celula = _estilo(estilos, f"N{casas}", "table-cell", {
            "table-cell": grade, "paragraph": {"fo:text-align": "center"}, "text": padrao,
        })
        celula.set(_q("style:data-style-name"), f"Decimal{casas}")
    larguras = []
    for i, titulo in enumerate(colunas):
        tamanho = max(
            len(titulo),
            max((len(v.exibicao if isinstance(v, Numero) else v)
                 for v in (linha[i] for linha in dados)), default=0),
        )
        larguras.append(max(1.6, tamanho * .205 + .30))
    escala = min(1, 27.5 / sum(larguras)) if not sintetico else 1
    for i, largura in enumerate(larguras):
        _estilo(estilos, f"Col{i}", "table-column", {"table-column": {
            "style:column-width": f"{largura * escala:.3f}cm",
        }})
    folha = _estilo(estilos, "Folha", "table", {"table": {"table:display": "true"}})
    folha.set(_q("style:master-page-name"), "Standard")
    _estilo(estilos, "LinhaLogo", "table-row", {"table-row": {"style:row-height": "2cm"}})


def _pagina():
    raiz = _elemento(None, "office:document-styles", {"office:version": "1.2"})
    auto = _elemento(raiz, "office:automatic-styles")
    layout = _elemento(auto, "style:page-layout", {"style:name": "A4Paisagem"})
    _elemento(layout, "style:page-layout-properties", {
        "fo:page-width": "29.7cm", "fo:page-height": "21cm", "fo:margin": "1cm",
        "style:print-orientation": "landscape",
    })
    _elemento(_elemento(raiz, "office:master-styles"), "style:master-page", {
        "style:name": "Standard", "style:page-layout-name": "A4Paisagem",
    })
    return raiz


def renderizar_ods(conteudo, logo=None, *, sintetico=False):
    colunas, dados, complementos = conteudo
    identificacao, totais, observacao = ((), (), "") if sintetico else complementos
    raiz = _elemento(None, "office:document-content", {"office:version": "1.2"})
    _estilos(_elemento(raiz, "office:automatic-styles"), colunas, dados, totais, sintetico)
    corpo = _elemento(_elemento(raiz, "office:body"), "office:spreadsheet")
    folha = _elemento(corpo, "table:table", {
        "table:name": "Memorial Sintético" if sintetico else "Cálculo Analítico",
        "table:style-name": "Folha",
    })
    imagem = b64decode(logo) if logo and not sintetico else None
    if imagem:
        w, h = unpack(">II", imagem[16:24])
        escala = min(5 / w, 1.8 / h)
        quadro = _elemento(_elemento(folha, "table:shapes"), "draw:frame", {
            "svg:x": "0.2cm", "svg:y": "0.1cm", "svg:width": f"{w * escala:.4f}cm",
            "svg:height": f"{h * escala:.4f}cm",
        })
        _elemento(quadro, "draw:image", {
            "xlink:href": "Pictures/logo.png", "xlink:type": "simple",
            "xlink:show": "embed", "xlink:actuate": "onLoad",
        })
    for i in range(len(colunas)):
        _elemento(folha, "table:table-column", {"table:style-name": f"Col{i}"})
    if sintetico:
        coordenadas, azimutes = complementos
        cabecalho = _elemento(folha, "table:table-header-rows")
        _celula(_linha(cabecalho), "MEMORIAL DESCRITIVO SINTÉTICO", "Titulo", len(colunas))
        grupos = _linha(cabecalho)
        _celula(grupos, "Vértice", "Cabecalho", linhas=2)
        _celula(grupos, "Coordenadas", "Cabecalho", len(coordenadas))
        _celula(grupos, "Lado", "Cabecalho", linhas=2)
        _celula(grupos, "Azimutes", "Cabecalho", len(azimutes))
        _celula(grupos, "Distância (m)", "Cabecalho", linhas=2)
        subs = _linha(cabecalho)
        for grupo in (coordenadas, azimutes, ()):
            _elemento(subs, "table:covered-table-cell")
            for titulo in grupo:
                _celula(subs, titulo, "Cabecalho")
    else:
        if imagem:
            _elemento(_elemento(folha, "table:table-row", {"table:style-name": "LinhaLogo"}),
                      "table:table-cell")
        _celula(_linha(folha), TITULO, "Titulo", len(colunas))
        for rotulo, valor in identificacao:
            _celula(_linha(folha), f"{rotulo}: {valor}", "Contexto", len(colunas))
        _linha(_elemento(folha, "table:table-header-rows"), colunas, "Cabecalho")
    for linha in dados:
        _linha(folha, linha)
    if not sintetico:
        for rotulo, numero in totais:
            total = _linha(folha)
            _celula(total, rotulo, "Contexto", 2)
            _celula(total, numero, "Grade")
        _celula(_linha(folha), f"Observação: {observacao}", "Contexto", len(colunas))

    manifesto = _elemento(None, "manifest:manifest", {"manifest:version": "1.2"})
    arquivos = {"/": _MIME, "content.xml": "text/xml", "styles.xml": "text/xml"}
    if imagem:
        arquivos["Pictures/logo.png"] = "image/png"
    for caminho, mime in arquivos.items():
        _elemento(manifesto, "manifest:file-entry", {
            "manifest:full-path": caminho, "manifest:media-type": mime,
        })
    buffer = BytesIO()
    with ZipFile(buffer, "w", ZIP_DEFLATED) as pacote:
        pacote.writestr("mimetype", _MIME, compress_type=ZIP_STORED)
        for nome, xml in (("content.xml", raiz), ("styles.xml", _pagina()),
                          ("META-INF/manifest.xml", manifesto)):
            pacote.writestr(nome, ET.tostring(xml, encoding="utf-8", xml_declaration=True))
        if imagem:
            pacote.writestr("Pictures/logo.png", imagem)
    return buffer.getvalue()
