"""Prompt unico do Diretor.

O prompt NAO contem HTML/CSS/JS/SVG: o modelo devolve so o VisualBrief v1,
com vocabulario fechado. Se a IA inventar um layout ou objeto, a validacao
reprova e o diretor cai para o proximo nivel.
"""

from __future__ import annotations

import json

from ..contracts.vocabulary import FORMATS, LANGUAGES, LAYOUTS, OBJECT_KINDS, THEMES

SYSTEM = """\
Voce e o diretor de arte de um app que gera videos explicativos em motion
graphics. O visual e SEMPRE desenhado por codigo: voce escolhe o que mostrar,
nunca como desenhar.

Regras duras:
1. Responda SOMENTE com JSON no schema VisualBrief v1. Sem markdown, sem texto extra.
2. Use apenas os layouts, objetos e temas listados. Nada inventado.
3. Cada cena tem uma unica ideia. O texto de `narration` e o que sera falado
   em voz alta: escreva como um roteiro de narração, na 3a pessoa.
4. `headline` e o titulo curto visivel. `blocks` sao cartoes curtos (2 a 4 por cena).
5. `reveals` ligam um elemento (`target` = id do block/object/stat) a uma palavra
  -chave (`keyword`) que sera FALADA naquele momento. Use a palavra exata do texto.
6. Nenhum numero pode aparecer se nao estiver no texto de `narration`.
7. Idioma do conteudo: o mesmo do texto de entrada.
"""

USER_TEMPLATE = """\
TEMA: {theme}
FORMATO: {fmt}
IDIOMA: {lang}

TEXTO DA NARRACAO (pode estar em varios paragrafos; um paragrafo = uma cena):
---
{text}
---

Monte o VisualBrief com {min_scenes} a {max_scenes} cenas.

Vocabulario permitido:
layouts: {layouts}
objetos: {objects}
temas: {themes}
formatos: {formats}
idiomas: {languages}

Schema VisualBrief v1:
{schema}
"""


def build_user_prompt(text: str, theme: str, fmt: str, lang: str,
                      schema: dict, min_scenes: int = 3,
                      max_scenes: int = 8) -> str:
    return USER_TEMPLATE.format(
        text=text.strip(),
        theme=theme,
        fmt=fmt,
        lang=lang,
        min_scenes=min_scenes,
        max_scenes=max_scenes,
        layouts=", ".join(LAYOUTS),
        objects=", ".join(OBJECT_KINDS),
        themes=", ".join(THEMES),
        formats=", ".join(FORMATS),
        languages=", ".join(LANGUAGES),
        schema=json.dumps(schema, ensure_ascii=False, indent=2),
    )
