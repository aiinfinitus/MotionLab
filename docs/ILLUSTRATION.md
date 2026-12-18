# Ilustracao procedural — a gramatica visual do produto

Este e o ativo que o usuario compra: um sistema de desenho em codigo que
produz o mesmo visual em qualquer maquina, sem custo por imagem e sem banco de
imagens de terceiros.

## Camadas

```
tokens.py      temas: cores, tipografia, canvas          (o unico lugar de uma cor)
primitives.py  SVG: texto, formas, agrupamento, wrap
objects.py     14 objetos parametricos (relogio, moeda, grafico, pessoas...)
layouts.py     7 receitas de cena (title, cards_row, big_stat, process, quote, summary, comparison)
render.py      render_scene -> SVG; render_html -> preview com reveal por CSS
```

## Temas

| Tema | Paleta | Uso |
|---|---|---|
| `editorial-forest` | creme `#efe7d4`, verde `#2e4a2a`, rosa `#e89cb1`, tinta `#1a1a17` | referencia do pack editorial (Hermes) |
| `dossier` | papel `#f4f1ea`, marinho `#1b2434`, ambar `#c98a2e` | dados, relatorios, dados oficiais |
| `noir` | preto `#101114`, branco `#f5f5f3`, vermelho `#e2453f` | contraste alto, shorts, titulos |

Tipografia: serif editorial (titulos) + mono (rotulos, numeros, metadados).
As fontes OFL devem ser **embutidas** no build (F1) — fallback de sistema
quebra a identidade visual.

## Objetos

`clock, coin, chart, people, scales, document, device, shield, rocket,
building, bulb, gear, brain, map`

Cada objeto e um gerador SVG `(theme, size) -> svg`, centrado em `(x, y)`,
com `data-id` para o reveal. Nao ha imagem externa nem emoji no resultado.

Para adicionar um objeto:

1. escreva o gerador em `objects.py` (flat, 2 a 4 cores do tema);
2. registre em `GENERATORS` e em `contracts/vocabulary.py` (`OBJECT_KINDS`);
3. mapeie palavras-chave em `KEYWORD_TO_OBJECT` (para o diretor de regras);
4. renderize em um layout e confira o preview.

## Layouts

| Layout | Compoe | Formatos |
|---|---|---|
| `title` | titulo grande, sub, acento, objeto opcional | todos |
| `cards_row` | 3–4 cartoes (linha em paisagem, coluna em retrato) | todos |
| `big_stat` | numero gigante + rotulo + objeto | todos |
| `process` | passos numerados com setas | todos |
| `quote` | citacao em serif, aspas grandes | todos |
| `summary` | lista com marcadores | todos |
| `comparison` | dois paineis + objeto central | todos |

Cada layout recebe o `ScenePlan` e devolve SVG. Nenhum layout le a fonte
direto: so tokens.

## Comporicao e seguro

- Margem lateral de 5% da largura; cabecalho e rodape no estilo editorial
  (rotulo + numeracao `NN / TT`).
- Tipografia cresce para caber: quebra por palavras com limite derivado da
  largura e do tamanho da fonte.
- Safe area: o rodape e o cabecalho nunca colidem com o conteudo.
- Contraste: texto sobre fundo e sobre superficie sempre com contraste
  suficiente (validar com a lista de cores do tema).

## Como revisar visualmente

```powershell
cd D:\Projetos-Github\MotionLab
py -3.14 tools\demo_brief_to_scene.py --file examples\brief_sample.json --out out
# abra out\s01.html, out\s02.html, out\s03.html
```

O HTML de preview tem reveal por CSS nos tempos do `SyncPlan` (quando
preenchido). O SVG puro e o frame base.

## Referencia de qualidade

`reference/editorial_pack/final.mp4` — 62,6 s, 1080p30, 6 cenas, preset
"Editorial Forest": serif grande, paleta creme/verde/rosa, grid de revista,
cortes secos, legenda em pill. E o padrao de aprovacao visual do projeto.

## Limites conhecidos

- Sem imagem fotorrealista (decisao ADR-08).
- Sem texto artistico em caminho livre: o texto e do usuario, com escape SVG.
- Sem layout com imagem do usuario ainda (slot previsto, F6).
