# Geo Agrimensor — GeoTools Free

Agrimensor.net · Tecnologia aplicada à agrimensura.

Versão 0.2.1. Versão corretiva. Faixa declarada: QGIS 3.44.x. Testes manuais da edição Free aprovados em QGIS 3.44.8 e 3.44.16 no mesmo computador Windows.

## Ferramentas

- Importar Pontos
- Definir SRC em UTM
- Medir Camadas
- Dividir Polígonos

## Instalação

Em um perfil de teste do QGIS, desative a outra edição do Geo Agrimensor antes de usar **Complementos → Gerenciar e Instalar Complementos → Instalar a partir de ZIP**. Mantenha projetos, QPTs e logomarcas fora da pasta instalada do plugin.

## Limitações

- A divisão reserva campos de saída como `parcela_id`. Renomeie campos de entrada conflitantes em uma cópia da camada antes de redividir.
- O cálculo SGL requer alturas elipsoidais válidas nos vértices.

## Migração da versão pública 0.1.0

Faça uma cópia dos projetos, modelos e demais arquivos do usuário, especialmente os que estiverem na pasta instalada do plugin. Teste a migração em um perfil separado antes de atualizar o perfil de trabalho.

O ZIP Free usa a mesma pasta de instalação da versão pública 0.1.0 (`geo_agrimensor`). Ao instalar o ZIP, a versão anterior é substituída. Depois da troca, confira os projetos e as medições salvas.

Os identificadores dos quatro algoritmos mantidos foram preservados. Modelos e fluxos do Processing que chamem GeoXYZ ou Memorial Descritivo precisam da edição que inclui essas ferramentas. Os documentos já exportados permanecem disponíveis nos locais onde foram salvos.

## Licença

Código-fonte distribuído com o plugin sob GPL-3.0-or-later. Consulte [LICENSE](LICENSE) e [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md), que preserva o aviso MIT aplicável.

## Projeto e versão anterior

- [Projeto e código-fonte](https://github.com/AgrimensorNet/GeoAgrimensor)
- [Rastreador de problemas](https://github.com/AgrimensorNet/GeoAgrimensor/issues)
- [Release público 0.1.0](https://github.com/AgrimensorNet/GeoAgrimensor/releases/tag/v0.1.0)
- [Histórico de versões](CHANGELOG.md)
