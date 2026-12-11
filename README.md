# Geo Agrimensor — GeoTools Free

**Agrimensor.net · Tecnologia aplicada à agrimensura.**

Geo Agrimensor é um plugin para QGIS que reúne ferramentas de agrimensura para
importar pontos, configurar o SRC do projeto, medir geometrias e dividir
polígonos. Esta árvore corresponde à edição **GeoTools Free 0.2.1**.

## Ferramentas

| Ferramenta | O que faz |
| --- | --- |
| Importar Pontos | Converte tabelas abertas no QGIS, incluindo TXT, CSV, XLS, XLSX e ODS, em pontos 2D ou 3D. Aceita coordenadas geográficas em graus, minutos e segundos e preserva os atributos de entrada. |
| Definir SRC em UTM | Configura o SRC do projeto em SIRGAS 2000 / UTM de acordo com o centro do mapa ativo. O SRC das camadas é preservado. |
| Medir Camadas | Calcula comprimento de linhas e área e perímetro de polígonos pelos métodos Cartesiano / UTM, Elipsoidal (GRS80) e SGL. Apresenta as medições em campos virtuais dinâmicos. |
| Dividir Polígonos | Divide por partes iguais, área desejada ou porcentagem, com cortes paralelos a uma linha de referência. Em Área desejada, permite gerar parcelas sucessivas. Oferece cálculo Cartesiano / UTM, Elipsoidal (GRS80) e SGL. |

## Instalação no QGIS

A faixa declarada é **QGIS 3.44.x**. Os testes manuais da edição Free foram
aprovados no **QGIS 3.44.8 e 3.44.16**, no mesmo computador Windows.
O plugin usa os recursos do QGIS e da biblioteca padrão do Python. As instruções
abaixo pressupõem que você tenha uma cópia do código ou um pacote ZIP do plugin.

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

As ferramentas ficam no menu **Geo Agrimensor → GeoTools** e na Caixa de
Ferramentas do Processing. As ferramentas interativas usam o mapa do QGIS.
Consulte também o [manual de complementos do QGIS](https://docs.qgis.org/3.44/en/docs/user_manual/plugins/plugins.html).

## Migração da versão pública 0.1.0

O GeoTools Free usa o mesmo identificador de instalação, `geo_agrimensor`, e
substitui a instalação anterior. Guarde projetos, modelos e demais arquivos
pessoais fora da pasta instalada do plugin. Teste a migração em um perfil
separado e confira os projetos e as medições salvas após a troca.

Os IDs dos quatro algoritmos mantidos foram preservados. Fluxos do Processing
que chamem GeoXYZ ou Memorial Descritivo precisam de uma edição que inclua essas
ferramentas. Os documentos já exportados permanecem nos locais onde foram
salvos. [Release público 0.1.0](https://github.com/AgrimensorNet/GeoAgrimensor/releases/tag/v0.1.0)

## Limitações técnicas

- **Coordenadas.** Importar Pontos cria a geometria no SRC declarado para a
  entrada, sem reprojeção. Coordenadas em graus, minutos e segundos exigem um SRC
  geográfico. Definir SRC em UTM depende da disponibilidade do SRC SIRGAS 2000
  para o fuso e o hemisfério do centro do mapa.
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

Geo Agrimensor — GeoTools Free imports survey points, sets the project CRS to
SIRGAS 2000 / UTM, measures vector layers and divides polygons. The declared
QGIS range is 3.44.x. Manual testing passed on QGIS 3.44.8 and 3.44.16 on
the same Windows computer.
The project uses GPL-3.0-or-later and preserves the MIT notice for a reused
component.
