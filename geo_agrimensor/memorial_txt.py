"""Versão em texto simples do Memorial Descritivo."""

from html.parser import HTMLParser

from .memorial_html import renderizar_html


class _TextoMemorial(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.partes = []
        self.no_corpo = False
        self.na_descricao = False

    def handle_starttag(self, tag, attrs):
        if tag == "body":
            self.no_corpo = True
        elif tag == "p" and dict(attrs).get("class") == "descricao":
            self.na_descricao = True

    def handle_data(self, dados):
        if self.no_corpo:
            self.partes.append(dados if self.na_descricao else dados.replace("\n", " "))

    def handle_endtag(self, tag):
        if tag == "body":
            self.no_corpo = False
        elif self.no_corpo and tag in {"td", "div"}:
            self.partes.append("\n")
        elif self.no_corpo and tag in {"h1", "table", "p"}:
            self.partes.append("\n\n")
            self.na_descricao = False


def renderizar_txt(conteudo, _logo=None):
    """Extrai a redação do modelo aprovado, sem incorporar a logomarca."""
    parser = _TextoMemorial()
    parser.feed(renderizar_html(conteudo))
    parser.close()
    linhas = []
    for linha in "".join(parser.partes).splitlines():
        linha = linha.strip()
        if linha or (linhas and linhas[-1]):
            linhas.append(linha)
    return "\n".join(linhas).rstrip() + "\n"
