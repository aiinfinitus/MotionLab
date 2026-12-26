"""Vocabulario fechado do MotionLab.

Toda decisao de IA precisa caber aqui. Se um layout, objeto ou tema novo
entrar no app, entra aqui antes — nunca apenas no prompt.
"""

from __future__ import annotations

LAYOUTS: tuple[str, ...] = (
    "title",
    "cards_row",
    "big_stat",
    "process",
    "quote",
    "summary",
    "comparison",
)

OBJECT_KINDS: tuple[str, ...] = (
    "clock",
    "coin",
    "chart",
    "people",
    "scales",
    "document",
    "device",
    "shield",
    "rocket",
    "building",
    "bulb",
    "gear",
    "brain",
    "map",
)

OBJECT_VARIANTS: tuple[str, ...] = ("default",)

THEMES: tuple[str, ...] = ("editorial-forest", "dossier", "noir")

LANGUAGES: tuple[str, ...] = ("pt-BR", "en-US", "es-ES")

FORMATS: tuple[str, ...] = ("16:9", "9:16", "1:1")

INTENTS: tuple[str, ...] = ("reveal", "emphasize", "count", "highlight")

# Palavras-chave -> objeto procedural. Usado pelo diretor de regras (offline)
# e como fallback quando o modelo devolve um objeto desconhecido.
KEYWORD_TO_OBJECT: dict[str, str] = {
    "tempo": "clock", "hora": "clock", "prazo": "clock", "time": "clock",
    "deadline": "clock", "dia": "clock", "ano": "clock", "calendar": "clock",
    "dinheiro": "coin", "custo": "coin", "preco": "coin", "preço": "coin",
    "receita": "coin", "lucro": "coin", "investimento": "coin", "money": "coin",
    "cost": "coin", "price": "coin", "revenue": "coin", "profit": "coin",
    "crescimento": "chart", "grafico": "chart", "gráfico": "chart",
    "numeros": "chart", "números": "chart", "dados": "chart", "data": "chart",
    "growth": "chart", "chart": "chart", "data": "chart", "trend": "chart",
    "pessoas": "people", "equipe": "people", "time": "people", "clientes": "people",
    "team": "people", "users": "people", "customers": "people",
    "comparar": "scales", "comparacao": "scales", "comparação": "scales",
    "versus": "scales", "vs": "scales", "balance": "scales", "equilibrio": "scales",
    "contrato": "document", "documento": "document", "proposta": "document",
    "relatorio": "document", "relatório": "document", "contract": "document",
    "celular": "device", "aplicativo": "device", "app": "device",
    "software": "device", "dashboard": "device", "device": "device",
    "seguranca": "shield", "segurança": "shield", "risco": "shield",
    "compliance": "shield", "security": "shield", "risk": "shield",
    "lancamento": "rocket", "lançamento": "rocket", "crescer": "rocket",
    "launch": "rocket", "startup": "rocket", "scale": "rocket",
    "empresa": "building", "escritorio": "building", "escritório": "building",
    "company": "building", "office": "building", "market": "building",
    "ideia": "bulb", "insight": "bulb", "descoberta": "bulb", "idea": "bulb",
    "processo": "gear", "automacao": "gear", "automação": "gear",
    "process": "gear", "automation": "gear", "engine": "gear",
    "mente": "brain", "inteligencia": "brain", "ia": "brain",
    "brain": "brain", "ai": "brain", "smart": "brain",
    "mapa": "map", "regiao": "map", "região": "map", "territorio": "map",
    "map": "map", "region": "map",
}

STOPWORDS: dict[str, frozenset[str]] = {
    "pt-BR": frozenset(
        "a o e de do da das dos que para com um uma os as no na nao sem por "
        "mais como mas seu sua ele ela isso este esta ao aos as e se ja nao "
        "quando onde qual quem voce nós eles ser ter estar fazer muito todo "
        "toda todo".split()
    ),
    "en-US": frozenset(
        "a an and are as at be by for from has have in is it its of on or "
        "that the this to was were will with you your our they we their".split()
    ),
    "es-ES": frozenset(
        "a al algo como con de del el en es esta este la las lo los mas no "
        "o os para por que se sin sobre su sus un una y ya".split()
    ),
}
