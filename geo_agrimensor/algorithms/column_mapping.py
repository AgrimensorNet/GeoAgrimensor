"""Sugestão conservadora de X, Y e Z.

Lógica adaptada do módulo autoral ``column_mapping.py`` do projeto anterior
Agrimensor Tools. Somente os papéis necessários a esta ferramenta foram
mantidos.
"""

import unicodedata


ALIASES = {
    "X": frozenset(
        {"x", "e", "este", "east", "easting", "coordx", "coordenadax", "longitude", "lon"}
    ),
    "Y": frozenset(
        {"y", "n", "norte", "north", "northing", "coordy", "coordenaday", "latitude", "lat"}
    ),
    "Z": frozenset(
        {"z", "h", "altura", "altitude", "elevation", "elevacao", "cota"}
    ),
}


def normalizar_nome(nome):
    """Remove diferenças gráficas sem alterar o nome real do campo."""
    sem_acentos = "".join(
        caractere
        for caractere in unicodedata.normalize("NFKD", nome.strip().casefold())
        if not unicodedata.combining(caractere)
    )
    return "".join(c for c in sem_acentos if c.isalnum())


def sugerir_campo(nomes, papel):
    """Retorna um campo somente quando a identificação é inequívoca."""
    candidatos = [nome for nome in nomes if normalizar_nome(nome) in ALIASES[papel]]
    return candidatos[0] if len(candidatos) == 1 else None
