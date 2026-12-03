"""Conversão dos modelos do Memorial para OpenDocument Text editável."""

from base64 import b64decode
from io import BytesIO
from struct import unpack
from xml.etree import ElementTree as ET
from zipfile import ZIP_DEFLATED, ZIP_STORED, ZipFile


_MIME = "application/vnd.oasis.opendocument.text"
_NS = {
    **{p: f"urn:oasis:names:tc:opendocument:xmlns:{uri}:1.0" for p, uri in (
        ("office", "office"), ("style", "style"), ("text", "text"),
        ("table", "table"), ("draw", "drawing"), ("manifest", "manifest"),
        ("fo", "xsl-fo-compatible"), ("svg", "svg-compatible"),
    )},
    "xlink": "http://www.w3.org/1999/xlink",
}
for _prefixo, _uri in _NS.items():
    ET.register_namespace(_prefixo, _uri)


def _q(nome):
    prefixo, local = nome.split(":")
    return f"{{{_NS[prefixo]}}}{local}"


def _elemento(pai, nome, atributos=None, texto=None):
    e = ET.Element(_q(nome), {_q(k): v for k, v in (atributos or {}).items()})
    e.text = texto
    if pai is not None:
        pai.append(e)
    return e


def _estilo(pai, nome, familia, propriedades):
    e = _elemento(pai, "style:style", {"style:name": nome, "style:family": familia})
    for tipo, atributos in propriedades.items():
        _elemento(e, f"style:{tipo}-properties", atributos)
    return e


def _estilos(tipo):
    sintetico = tipo == "sintetico"
    retrato = tipo == "memorial"
    fonte = "Arial" if sintetico else "Times New Roman"
    tamanho = "10pt" if sintetico else "12pt"
    raiz = _elemento(None, "office:document-styles", {"office:version": "1.2"})
    estilos = _elemento(raiz, "office:styles")
    padrao = _elemento(estilos, "style:default-style", {"style:family": "paragraph"})
    _elemento(padrao, "style:text-properties", {"fo:font-family": fonte, "fo:font-size": tamanho})
    for nome, props in (
        ("Centro", {"fo:text-align": "center"}),
        ("Corpo", {"fo:text-align": "justify", "fo:text-indent": "0.85cm", "fo:margin-bottom": "0.2cm"}),
        ("Emissao", {"fo:text-align": "end", "fo:margin-top": "0.4cm"}),
        ("Assinatura", {"fo:text-align": "center", "fo:keep-with-next": "always"}),
        ("Linha", {"fo:margin-top": "1.6cm", "fo:margin-left": "4.5cm",
                   "fo:margin-right": "4.5cm", "fo:border-bottom": "0.5pt solid #222222",
                   "fo:keep-with-next": "always"}),
    ):
        _estilo(estilos, nome, "paragraph", {"paragraph": props})
    _estilo(estilos, "Titulo", "paragraph", {
        "paragraph": {"fo:text-align": "center", "fo:margin-bottom": "0.3cm",
                      "fo:keep-with-next": "always"},
        "text": {"fo:font-weight": "bold", "fo:font-size": "14pt", **(
            {"style:text-underline-style": "solid"} if retrato else {}
        )},
    })
    _estilo(estilos, "Negrito", "text", {"text": {"fo:font-weight": "bold"}})
    _estilo(estilos, "RT", "paragraph", {
        "paragraph": {"fo:text-align": "center"}, "text": {"fo:font-size": "10pt"},
    })
    _estilo(estilos, "Grade", "paragraph", {
        "paragraph": {"fo:text-align": "center"},
        "text": {"fo:font-size": "10pt" if sintetico else "11pt"},
    })
    _estilo(estilos, "Cabecalho", "paragraph", {
        "paragraph": {"fo:text-align": "center"},
        "text": {"fo:font-weight": "bold", "fo:font-size": "10pt" if sintetico else "11pt"},
    })
    largura, altura = ("21cm", "29.7cm") if retrato else ("29.7cm", "21cm")
    margem = "2cm" if retrato else ("0.5cm" if sintetico else "1cm")
    automaticos = _elemento(raiz, "office:automatic-styles")
    pagina = _elemento(automaticos, "style:page-layout", {"style:name": "Pagina"})
    _elemento(pagina, "style:page-layout-properties", {
        "fo:page-width": largura, "fo:page-height": altura, "fo:margin": margem,
        "style:print-orientation": "portrait" if retrato else "landscape",
    })
    mestres = _elemento(raiz, "office:master-styles")
    _elemento(mestres, "style:master-page", {
        "style:name": "Standard", "style:page-layout-name": "Pagina",
    })
    return raiz


def _texto_xml(destino, texto, multilinha):
    if not texto:
        return
    for i, linha in enumerate(texto.split("\n") if multilinha else [texto.replace("\n", " ")]):
        if i:
            _elemento(destino, "text:line-break")
        if len(destino):
            ultimo = destino[-1]
            ultimo.tail = (ultimo.tail or "") + linha
        else:
            destino.text = (destino.text or "") + linha


def _inline(destino, origem, multilinha=False):
    _texto_xml(destino, origem.text, multilinha)
    for filho in origem:
        alvo = destino
        if filho.tag in ("b", "strong"):
            alvo = _elemento(destino, "text:span", {"text:style-name": "Negrito"})
        _inline(alvo, filho, multilinha)
        _texto_xml(destino, filho.tail, multilinha)


def _tabela(destino, modelo, tipo, estilos):
    grade = tipo != "memorial"
    tabela = _elemento(destino, "table:table", {
        "table:name": "Tabela1", "table:style-name": "Tabela",
    })
    thead = modelo.find("thead")
    linhas = [*modelo.findall("tr"), *modelo.findall("tbody/tr")]
    cabecalho = thead.findall("tr") if thead is not None else []
    todas = cabecalho + linhas
    quantidade = max(sum(int(c.get("colspan", 1)) for c in linha) for linha in todas)
    largura = 17 if not grade else (27.7 if tipo == "analitico" else 25)
    pesos = [1] * quantidade
    if grade:
        ultima = todas[-1]
        pesos = [
            max(7, len("".join(c.itertext())) + 2) for c in ultima
        ]
    _estilo(estilos, "Tabela", "table", {"table": {
        "style:width": f"{largura:g}cm", "table:align": "left",
        "table:border-model": "collapsing",
    }})
    for i, peso in enumerate(pesos):
        nome = f"Coluna{i}"
        _estilo(estilos, nome, "table-column", {"table-column": {
            "style:column-width": f"{largura * peso / sum(pesos):.4f}cm",
        }})
        _elemento(tabela, "table:table-column", {"table:style-name": nome})
    for nome in ("Celula", "CelulaCabecalho"):
        props = {"fo:padding": "0.06cm", "style:vertical-align": "middle"}
        if grade:
            props["fo:border"] = "0.5pt solid #444444"
        if tipo == "sintetico" and nome == "CelulaCabecalho":
            props["fo:background-color"] = "#eeeeee"
        _estilo(estilos, nome, "table-cell", {"table-cell": props})
    _estilo(estilos, "LinhaTabela", "table-row", {
        "table-row": {"fo:keep-together": "always"},
    })
    destino_cabecalho = _elemento(tabela, "table:table-header-rows") if cabecalho else tabela
    cobertas = set()
    for i, origem in enumerate(todas):
        linha = _elemento(destino_cabecalho if i < len(cabecalho) else tabela,
                          "table:table-row", {"table:style-name": "LinhaTabela"})
        celulas = iter(origem)
        for j in range(quantidade):
            if (i, j) in cobertas:
                cobertas.remove((i, j))
                _elemento(linha, "table:covered-table-cell")
                continue
            celula = next(celulas, None)
            titulo = celula is not None and celula.tag == "th"
            attrs = {"table:style-name": "CelulaCabecalho" if titulo else "Celula"}
            if celula is not None:
                colunas, linhas_span = int(celula.get("colspan", 1)), int(celula.get("rowspan", 1))
                for chave, span in (("columns", colunas), ("rows", linhas_span)):
                    if span > 1:
                        attrs[f"table:number-{chave}-spanned"] = str(span)
                cobertas.update((r, c) for r in range(i, i + linhas_span)
                                for c in range(j, j + colunas) if (r, c) != (i, j))
            td = _elemento(linha, "table:table-cell", attrs)
            estilo = "Cabecalho" if titulo else ("Grade" if grade else None)
            p = _elemento(td, "text:p", {"text:style-name": estilo} if estilo else None)
            if celula is not None:
                _inline(p, celula)


def renderizar_odt(conteudo, logo, renderizar_html, tipo):
    """Escreve o conteúdo aprovado nos elementos nativos do formato ODF 1.2."""
    html = renderizar_html(conteudo)
    corpo_html = html.split("<body>", 1)[1].split("</body>", 1)[0]
    # O XML 1.0 não representa caracteres de controle colados no formulário.
    corpo_html = "".join(c for c in corpo_html if c in "\t\n\r" or 32 <= ord(c) <= 0xD7FF
                         or 0xE000 <= ord(c) <= 0xFFFD or ord(c) >= 0x10000)
    try:
        modelo = ET.fromstring("<body>" + corpo_html + "</body>")
    except ET.ParseError as erro:
        raise ValueError("Não foi possível interpretar o conteúdo do documento ODT.") from erro
    raiz = _elemento(None, "office:document-content", {"office:version": "1.2"})
    estilos = _elemento(raiz, "office:automatic-styles")
    corpo = _elemento(_elemento(raiz, "office:body"), "office:text")
    imagem = b64decode(logo) if logo and tipo != "sintetico" else None
    if imagem:
        w, h = unpack(">II", imagem[16:24])
        escala = min(5 / w, 1.8 / h)
        p = _elemento(corpo, "text:p", {"text:style-name": "Centro"})
        quadro = _elemento(p, "draw:frame", {
            "text:anchor-type": "as-char", "svg:width": f"{w * escala:.4f}cm",
            "svg:height": f"{h * escala:.4f}cm",
        })
        _elemento(quadro, "draw:image", {
            "xlink:href": "Pictures/logo.png", "xlink:type": "simple",
            "xlink:show": "embed", "xlink:actuate": "onLoad",
        })

    for e in modelo:
        if e.tag == "table":
            _tabela(corpo, e, tipo, estilos)
            continue
        for bloco in e if e.tag in ("header", "div") else (e,):
            classe = bloco.get("class")
            estilo = {
                "linha": "Linha", "rt": "RT", "emissao": "Emissao",
            }.get(classe)
            if bloco.tag == "h1":
                estilo = "Titulo"
            elif e.get("class") == "assinatura" and not estilo:
                estilo = "Assinatura"
            elif tipo == "memorial" and not estilo:
                estilo = "Corpo"
            p = _elemento(corpo, "text:p", {"text:style-name": estilo} if estilo else None)
            _inline(p, bloco, classe == "descricao")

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
        for nome, xml in (("content.xml", raiz), ("styles.xml", _estilos(tipo)),
                          ("META-INF/manifest.xml", manifesto)):
            pacote.writestr(nome, ET.tostring(xml, encoding="utf-8", xml_declaration=True))
        if imagem:
            pacote.writestr("Pictures/logo.png", imagem)
    return buffer.getvalue()
