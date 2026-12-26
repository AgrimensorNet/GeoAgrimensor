# Geo Agrimensor

Geo Agrimensor · Tecnologia aplicada à agrimensura.
Desenvolvido por Wermison Sousa

Versão 0.3.2. QGIS 3.44 ou posterior compatível, validado no QGIS LTR 3.44.16.

## Ferramentas

- Importar Pontos
- Definir SRC em UTM
- GeoXYZ — importação, seleção e exportação de pontos.
- Medir Camadas
- Dividir Polígonos
- Importar KML/KMZ
- Extrair Feições Selecionadas

## Instalação

Em um perfil de teste do QGIS, desative a outra edição do Geo Agrimensor que usa o provedor `geo_agrimensor` antes de instalar este pacote.
Use **Complementos → Gerenciar e Instalar Complementos → Instalar a partir de ZIP**. Mantenha projetos, QPTs e logomarcas fora da pasta instalada do plugin.

## Limitações

- A divisão reserva campos de saída como `parcela_id`. Renomeie campos de entrada conflitantes em uma cópia da camada antes de redividir.
- O cálculo SGL requer alturas elipsoidais válidas nos vértices.
- KML/KMZ requer GDAL com LIBKML. O KMZ deve conter doc.kml na raiz ou um único KML. O limite descompactado é de 64 MiB. Links externos são ignorados. O leitor XML do Qt rejeita DTDs e entidades declaradas.

## Caixa de Ferramentas do Processing

As sete ferramentas aparecem diretamente sob Geo Agrimensor. Extrair Feições Selecionadas usa a camada ativa e o SRC original com o ID `geo_agrimensor:extrair_selecao`.

## Compatibilidade com projetos existentes

O Geo Agrimensor usa a pasta e o provedor `geo_agrimensor`. A instalação substitui a edição anterior no mesmo perfil. Use um perfil de teste para preservar a instalação de trabalho.

Os quatro algoritmos existentes mantêm seus IDs. O GeoXYZ usa `geo_agrimensor:geoxyz`. Importar KML/KMZ usa `geo_agrimensor:importar_kml`. A extração usa os algoritmos nativos de seleção e reprojeção do QGIS. O botão do YouTube abre o canal oficial no navegador somente ao clicar. O GeoLayouts e o GeoMemorial podem funcionar no mesmo perfil com seus provedores próprios.

## Licença

Código-fonte distribuído com o plugin sob GPL-3.0-or-later. Consulte [LICENSE](LICENSE) e [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md), que preserva o aviso MIT aplicável.
