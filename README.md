# Geo Agrimensor 0.3.2

**Tecnologia aplicada à agrimensura**

Desenvolvido por Wermison Sousa

O Geo Agrimensor (GeoAgrimensor) reúne sete ferramentas gratuitas de
agrimensura e topografia para o QGIS. A pasta [geo_agrimensor](geo_agrimensor/)
contém o código-fonte da edição 0.3.2.

## Ferramentas

| Ferramenta | O que faz |
| --- | --- |
| Importar Pontos | Converte tabelas abertas no QGIS, incluindo TXT, CSV, XLS, XLSX e ODS, em pontos 2D ou 3D. Aceita coordenadas geográficas em graus, minutos e segundos e preserva os atributos de entrada. |
| GeoXYZ | Importa pontos por coordenadas ou WKT e exporta pontos selecionados para WKT ou TXT. |
| Definir SRC em UTM | Configura o SRC do projeto em SIRGAS 2000 / UTM de acordo com o centro do mapa ativo. O SRC das camadas é preservado. |
| Medir Camadas | Calcula comprimento de linhas e área e perímetro de polígonos pelos métodos Cartesiano / UTM, Elipsoidal (GRS80) e SGL. Apresenta as medições em campos virtuais dinâmicos. |
| Dividir Polígonos | Divide por partes iguais, área desejada ou porcentagem, com cortes paralelos a uma linha de referência. Em Área desejada, permite gerar parcelas sucessivas. Oferece cálculo Cartesiano / UTM, Elipsoidal (GRS80) e SGL. |
| Importar KML/KMZ | Separa pontos, linhas e polígonos em camadas e permite escolher o SRC de destino. |
| Extrair Feições Selecionadas | Cria uma camada temporária com as feições selecionadas, no SRC original ou em outro SRC escolhido pelo usuário. |

Para rotular os pontos na importação, selecione o campo opcional **Código**.
Carregue os códigos como texto para preservar zeros à esquerda.

O botão no fim da barra e a opção **Geo Agrimensor → Canal oficial no YouTube**
abrem o [canal oficial](https://www.youtube.com/@GeoAgrimensor) no navegador
quando o usuário clica.

## Instalação no QGIS

Os metadados declaram **QGIS 3.44 a 3.44.99**. A edição 0.3.2 foi
validada no QGIS LTR 3.44.16 no Windows. O plugin usa Python, PyQGIS
e Processing. A importação KML/KMZ requer o driver **LIBKML** do GDAL.

### Validação da versão 0.3.2

A validação manual no QGIS LTR 3.44.16 confirmou a ordem das ferramentas
e a extração da seleção pelo Processing. O Bandit e o verificador oficial
Qt6 encerraram a análise estática sem apontamentos. A execução no QGIS 4
permanece pendente de validação.

### Segurança e compatibilidade da versão 0.3.1

O leitor XML nativo do Qt rejeita DTDs e entidades declaradas antes
da leitura pelo GDAL. A correção mantém a filtragem de referências
externas e dispensa novas dependências.

Foram corrigidas 67 ocorrências de enumerações antigas de Qt e QGIS.
O Bandit registrou zero apontamentos, sem supressões. A validação manual
foi aprovada e os 281 testes de regressão passaram no QGIS LTR 3.44.16
com Qt5.

O verificador oficial Qt6 não apontou erros de enumeração na análise
estática com PyQt6. A inspeção das classes do QGIS 4 ficou indisponível.
A execução do plugin em QGIS com Qt6 ainda precisa de validação.

### Instalação manual

1. No QGIS, abra **Configurações → Perfis de usuário → Abrir pasta do perfil ativo**.
2. Copie a pasta `geo_agrimensor` para `python/plugins` dentro desse perfil.
   O arquivo `metadata.txt` deve ficar diretamente dentro de `geo_agrimensor`.
3. Reinicie o QGIS e ative **Geo Agrimensor** em **Complementos → Gerenciar e
   Instalar Complementos**.

### Instalação via ZIP

1. Use um ZIP que contenha a pasta `geo_agrimensor` no primeiro nível, com
   `metadata.txt`, `__init__.py`, `LICENSE` e `THIRD_PARTY_NOTICES.md` dentro
   dela.
2. No QGIS, abra **Complementos → Gerenciar e Instalar Complementos → Instalar
   a partir de ZIP**, selecione o arquivo e ative o plugin.

As sete ferramentas ficam na barra e no menu **Geo Agrimensor → GeoTools**.
Na Caixa de Ferramentas do Processing, as sete ferramentas aparecem
diretamente sob **Geo Agrimensor**, numeradas na ordem da barra.

1. Importar Pontos
2. Definir SRC em UTM
3. GeoXYZ
4. Medir Camadas
5. Dividir Polígonos
6. Importar KML/KMZ
7. Extrair Feições Selecionadas

Para usar **07. Extrair Feições Selecionadas**, selecione feições na camada
vetorial ativa. O algoritmo cria uma camada temporária no SRC original e
preserva os atributos, as geometrias e a seleção. Sem seleção, a operação
é interrompida sem criar camada. Para escolher outro SRC, use a seta do
botão na barra ou a opção correspondente no menu GeoTools.

Consulte também o [manual de complementos do QGIS](https://docs.qgis.org/3.44/en/docs/user_manual/plugins/plugins.html).

## Atualização de versões anteriores

A edição 0.3.2 mantém a pasta e o provedor `geo_agrimensor` e os IDs dos
quatro algoritmos da versão 0.2.1. A atualização substitui a instalação
anterior no mesmo perfil. Mantenha os arquivos pessoais fora da pasta do
plugin e confira os projetos e as medições salvas em um perfil de teste.

O GeoXYZ volta a usar `geo_agrimensor:geoxyz`. A importação KML/KMZ usa
`geo_agrimensor:importar_kml`. A extração pelo Processing usa
`geo_agrimensor:extrair_selecao`. Para fluxos antigos com Memorial Descritivo,
consulte o [histórico da versão 0.1.0](https://github.com/AgrimensorNet/GeoAgrimensor/releases/tag/v0.1.0).

## Limitações técnicas

- **Coordenadas.** Importar Pontos cria a geometria no SRC declarado para a
  entrada, sem reprojeção. Coordenadas em graus, minutos e segundos exigem um SRC
  geográfico. Definir SRC em UTM depende da disponibilidade do SRC SIRGAS 2000
  para o fuso e o hemisfério do centro do mapa.
- **KML/KMZ.** A leitura usa o documento `doc.kml` na raiz do KMZ ou o
  único KML do pacote. O limite descompactado é de 64 MiB. Links externos
  são ignorados.
- **SGL.** Exige alturas elipsoidais finitas, em metros, nos vértices. A divisão
  interpola a altura dos novos vértices ao longo dos segmentos de origem. As
  alturas interpoladas são estimativas.
- **Divisão.** A linha de referência deve ser uma única feição reta, válida e
  definida por dois pontos. Os cortes são construídos no plano UTM de trabalho.
  As saídas são 2D nos métodos Cartesiano / UTM e Elipsoidal, e PolygonZ no SGL.
  Campos reservados de saída, como `parcela_id`, podem conflitar com atributos
  existentes. Confira os nomes antes de dividir novamente uma camada resultante.

A referência à metodologia do INCRA descreve o cálculo implementado. O plugin
não tem homologação do INCRA ou certificação SIGEF.

## Licença e suporte

O código próprio é distribuído sob **GPL-3.0-or-later**. O componente
reaproveitado do Agrimensor Tools mantém o aviso MIT. Consulte a
[licença](LICENSE) e os [avisos de licenciamento e autoria](THIRD_PARTY_NOTICES.md).

- [Repositório oficial](https://github.com/AgrimensorNet/GeoAgrimensor)
- [Relatar um problema ou sugerir uma melhoria](https://github.com/AgrimensorNet/GeoAgrimensor/issues)
- [Orientações para contribuir](CONTRIBUTING.md)
- [Histórico de versões](CHANGELOG.md)

Ao relatar um problema, informe a versão do QGIS e do plugin, o sistema
operacional e os passos para reproduzir. Use apenas exemplos sintéticos e
remova informações privadas de logs e capturas de tela.

## English summary

Geo Agrimensor 0.3.1 imports survey points and KML/KMZ, sets the UTM CRS,
exchanges coordinates with GeoXYZ, measures layers, splits polygons and
extracts selected features. It supports QGIS 3.44 through 3.44.99.
KML/KMZ import requires GDAL with LIBKML. The project uses GPL-3.0-or-later
and preserves the MIT notice for the adapted column mapping component.
