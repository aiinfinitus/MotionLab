# Proveniência e Licença das Fontes Locais — MotionLab

Os arquivos de fonte nesta pasta são cópias **exatas e não modificadas** dos
arquivos WOFF2 já presentes no benchmark editorial local
(`reference/editorial_pack/assets/fonts/`), conforme aprovação do Product Owner
na T2 (decisão A2, `2026-12-26`).

## Arquivos e integridade

| Arquivo | Família | Tipo / Eixos (`fvar`) | Versão (tabela SFNT `name`) | Tamanho | SHA-256 | Licença declarada |
|---|---|---|---|---:|---|---|
| `SourceSerif4.woff2` | Source Serif 4 | Variável (`fvar`/`STAT`/`HVAR`; `wght` 200–900 padrão 400, `opsz` 8–60 padrão 20) | `Version 4.004;hotconv 1.0.116;makeotfexe 2.5.65601` | 122.360 B | `f2ea9c12d2fe9bd3a9589b02ad2c0909da88f30938c91adc838c4f4098f9f9e0` | SIL Open Font License 1.1 (`http://scripts.sil.org/OFL`) |
| `JetBrainsMono.woff2` | JetBrains Mono | Variável (`fvar`/`STAT`, sem `HVAR`; `wght` 400–800 padrão 400) | `Version 2.211` | 31.432 B | `83c005d49d8a6a50474c73a5a36ac0468076e9c4a29da7bdb14995d80560a5be` | SIL Open Font License 1.1 (`https://scripts.sil.org/OFL`) |

## Atribuições (extraídas literalmente da tabela SFNT `name`)

- **Source Serif 4:** `© 2014 - 2021 Adobe Systems Incorporated (http://www.adobe.com/), with Reserved Font Name ‘Source’.`
- **JetBrains Mono:** `Copyright 2020 The JetBrains Mono Project Authors (https://github.com/JetBrains/JetBrainsMono)`

## Notas técnicas e jurídicas obrigatórias

1. **Fontes variáveis verdadeiras (`IR-F002` reconciliado):** a inspeção binária
   via `fontTools` confirmou que ambos os arquivos `.woff2` são **fontes variáveis
   verdadeiras** (corrigindo a nota inicial da T2 que os descrevia como subconjuntos
   estáticos Regular):
   - `SourceSerif4.woff2`: tabelas `fvar`, `STAT` e `HVAR` presentes (`wght`
     200–900 padrão 400; `opsz` 8–60 padrão 20).
   - `JetBrainsMono.woff2`: tabelas `fvar` e `STAT` presentes, `HVAR` ausente
     (`wght` 400–800 padrão 400).
   Ambos cobrem integralmente acentuação e pontuação de `pt-BR`, `en-US` e
   `es-ES` (`missing_pt_es = []`), com métricas da instância padrão em
   `font_metrics.json`. A verificação de paridade tipográfica no renderer de
   produção (incluindo larguras `SourceSerif4` `wght=600` via `HVAR` em Chromium /
   Scene Engine) permanece obrigatória na **T7**.
2. **Textos de licença OFL 1.1 incorporados (`IR-F003` reconciliado):** os
   arquivos standalone `OFL.txt` **não** estavam presentes em
   `reference/editorial_pack/`; durante a T2 foram incorporados os dois textos
   padrão SIL OFL 1.1 abaixo em `src/motionlab/illustration/fonts/licenses/`:
   - `licenses/SourceSerif4_OFL.txt` (`4.492 B`, SHA-256
     `75784a295293a8992f5a8d99210566e0064a012e6dab6731305e3787f15896c7`, cabeçalho:
     `Copyright 2014 - 2023 Adobe (http://www.adobe.com/), with Reserved Font Name ‘Source’.`)
   - `licenses/JetBrainsMono_OFL.txt` (`4.399 B`, SHA-256
     `a76abf002c49097d146e86740a3105a5d00450b1592e820a1109a8c5680cd697`, cabeçalho:
     `Copyright 2020 The JetBrains Mono Project Authors (https://github.com/JetBrains/JetBrainsMono)`)
   Nenhuma informação de origem externa além dos próprios arquivos foi fabricada.
   A consolidação do bundle comercial `NOTICE` e a revisão jurídica completa
   permanecem obrigatórias antes de qualquer distribuição comercial
   (`F5 / T11 / RESIDUAL-GATE-005`).
3. **Integridade fail-closed:** `src/motionlab/illustration/fonts.py` valida
   o SHA-256 de cada arquivo `.woff2` no carregamento offline.
4. **Uso em rasterização offline:** os SVGs e HTMLs embutem os `.woff2` via
   `data:font/woff2;base64,...` (suportado nativamente por navegadores). Para
   verificação offline via ImageMagick (`msvg:` + FreeType) sem Chromium/Scene
   Engine, os glifos são reconstruídos exclusivamente em diretório externo de
   auditoria (`scratch/`) via decodificação WOFF2→TTF sem alterar os arquivos
   desta pasta nem o Nome de Fonte Reservado (`Source`).
