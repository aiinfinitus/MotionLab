"""Compatibilidade OpenAI Structured Outputs (Fase 10A corrective gate).

O schema canônico `planner/schema/storyboard_plan_v1.json` permanece a
autoridade interna — semântica inalterada. Este módulo deriva uma
variante compatível com `text.format.strict` da Responses API:

  1. Todo objeto com `properties` recebe `required` = TODAS as chaves
     (determinístico, ordenado).
  2. Propriedades originalmente opcionais viram
     `{"anyOf": [<schema original>, {"type": "null"}]}`.
  3. Keywords de CONSTRAINT (bounds, pattern, format...) são removidos
     do schema do provider — shape apenas; o validador interno continua
     autoridade sobre todos os limites (§12). Lista auditada em
     _STRIPPED_KEYWORDS e documentada em OPENAI_SCHEMA_KEYWORD_AUDIT.csv.

`normalize_openai_storyboard_output()` faz o caminho inverso: remove
chaves null APENAS onde o schema canônico declara o campo opcional —
null em campo obrigatório permanece e é rejeitado pela validação.

Ambas as funções são determinísticas e idempotentes.
"""

from __future__ import annotations

import copy

# Keywords removidos do schema derivado — o validador interno
# (jsonschema + semântico + segurança) permanece a autoridade para
# todos eles; no provider eles só restringiriam shape e podem ser
# rejeitados pelo strict mode.
STRIPPED_KEYWORDS = frozenset({
    "minLength", "maxLength", "pattern", "format",
    "minimum", "maximum", "exclusiveMinimum", "exclusiveMaximum",
    "multipleOf", "minItems", "maxItems", "uniqueItems",
    "propertyNames", "patternProperties", "contains",
    "minContains", "maxContains", "minProperties", "maxProperties",
    "dependentRequired", "dependentSchemas",
    "if", "then", "else", "not",
})

_NULL_SCHEMA = {"type": "null"}

_COMBINATORS = ("anyOf", "oneOf", "allOf")


def _json_type_name(value) -> str | None:
    """Nome de tipo JSON-Schema a partir de um literal."""
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "boolean"      # bool ⊂ int — checar antes
    if isinstance(value, int):
        return "integer"
    if isinstance(value, float):
        return "number"
    if isinstance(value, str):
        return "string"
    if isinstance(value, list):
        return "array"
    if isinstance(value, dict):
        return "object"
    return None


def _infer_type(out: dict) -> None:
    """Atribui `type` explícito quando ausente e inequívoco.

    OpenAI strict exige `type` em todo nó schema. Regras genéricas —
    sem special-case por nome de propriedade:
      const          → tipo do literal (string/integer/boolean/…)
      enum homogêneo → tipo único dos valores
      enum misto     → SEM inferência (fica sem type; a validação
                       interna continua autoridade sobre o enum)
      properties     → "object";  items → "array" (estrutural)
    """
    if "type" in out or "$ref" in out:
        return
    if any(c in out for c in _COMBINATORS):
        return
    if "const" in out:
        t = _json_type_name(out["const"])
        if t:
            out["type"] = t
        return
    enum = out.get("enum")
    if isinstance(enum, list) and enum:
        types = {_json_type_name(v) for v in enum}
        if len(types) == 1:
            out["type"] = types.pop()
        return
    if isinstance(out.get("properties"), dict):
        out["type"] = "object"
    elif "items" in out:
        out["type"] = "array"


def _accepts_null(subschema) -> bool:
    """True se o sub-schema já admite null (evita anyOf duplicado)."""
    if not isinstance(subschema, dict):
        return False
    t = subschema.get("type")
    if t == "null" or (isinstance(t, list) and "null" in t):
        return True
    for comb in ("anyOf", "oneOf"):
        for branch in subschema.get(comb) or []:
            if isinstance(branch, dict) and branch.get("type") == "null":
                return True
    return False


def _derive(node):
    if isinstance(node, dict):
        out = {}
        for k, v in node.items():
            if k in STRIPPED_KEYWORDS:
                continue
            if k in ("properties", "$defs", "definitions") \
                    and isinstance(v, dict):
                out[k] = {name: _derive(sub) for name, sub in v.items()}
            elif k in ("anyOf", "oneOf", "allOf", "prefixItems") \
                    and isinstance(v, list):
                out[k] = [_derive(sub) for sub in v]
            elif k in ("items", "additionalProperties",
                       "propertyNames", "contains", "not", "if", "then",
                       "else") and isinstance(v, dict):
                out[k] = _derive(v)
            else:
                out[k] = v  # literais: type/enum/const/description/…
        _infer_type(out)
        props = out.get("properties")
        if out.get("type") == "object" and isinstance(props, dict):
            required = set(out.get("required") or [])
            out["required"] = sorted(props.keys())
            for name, sub in props.items():
                if name not in required and not _accepts_null(sub):
                    props[name] = {"anyOf": [sub, dict(_NULL_SCHEMA)]}
        return out
    if isinstance(node, list):
        return [_derive(v) for v in node]
    return node


def derive_openai_strict_schema(schema: dict) -> dict:
    """Deriva o schema strict do provider. Deep-copy — nunca muta
    a fonte canônica. Idempotente e determinístico."""
    return _derive(copy.deepcopy(schema))


# ── normalização do output do provider ─────────────────────────

def _resolve(schema: dict, ref: str) -> dict:
    """Resolve $ref local '#/$defs/x' contra o schema canônico."""
    if not ref.startswith("#/"):
        return {}
    node = schema
    for part in ref[2:].split("/"):
        node = node.get(part) if isinstance(node, dict) else None
        if node is None:
            return {}
    return node


def _normalize(node, sub, root):
    """Remove nulls em campos opcionais do schema canônico `sub`.
    `root` é o schema raiz (resolução de $ref)."""
    if not isinstance(sub, dict):
        return node
    if "$ref" in sub:
        sub = _resolve(root, sub["$ref"])
    if isinstance(node, dict):
        props = sub.get("properties") or {}
        required = set(sub.get("required") or [])
        out = {}
        for k, v in node.items():
            pspec = props.get(k)
            if v is None and k not in required and pspec is not None:
                continue  # opcional emitido como null → omite
            out[k] = _normalize(v, pspec, root) if pspec else v
        return out
    if isinstance(node, list):
        items = sub.get("items")
        return [_normalize(v, items, root) for v in node]
    return node


def normalize_openai_storyboard_output(data, canonical_schema: dict):
    """Normaliza o plano bruto do provider para a forma canônica.

    Apenas removes compatibilidade (null → ausente em opcionais).
    NUNCA coage tipos: "" não vira ausente, [] permanece, 0 permanece.
    Campos desconhecidos passam intactos — a validação interna decide.
    """
    return _normalize(data, canonical_schema, canonical_schema)


def audit_object_required(schema) -> list[str]:
    """Auditoria local (§30): retorna paths de objetos com properties
    cujo required NÃO cobre todas as chaves — lista vazia = ok."""
    bad = []

    def walk(node, path):
        if isinstance(node, dict):
            props = node.get("properties")
            if node.get("type") == "object" and isinstance(props, dict):
                if set(node.get("required") or []) != set(props.keys()):
                    bad.append(path)
            for k, v in node.items():
                if isinstance(v, dict):
                    walk(v, f"{path}.{k}")
                elif isinstance(v, list):
                    for i, item in enumerate(v):
                        walk(item, f"{path}.{k}[{i}]")
        elif isinstance(node, list):
            for i, item in enumerate(node):
                walk(item, f"{path}[{i}]")

    walk(schema, "$")
    return bad


def audit_missing_type(schema) -> list[str]:
    """Auditoria (§13): paths de nós schema sem `type` explícito nem
    combinador suportado (`anyOf`/`oneOf`/`allOf`/`$ref`).
    Lista vazia = ok. Nós estruturais percorridos recursivamente."""
    bad = []

    def walk(node, path):
        if not isinstance(node, dict):
            return
        if "type" not in node and "$ref" not in node \
                and not any(c in node for c in _COMBINATORS):
            bad.append(path)
        for k, v in node.items():
            if k in ("properties", "$defs", "definitions",
                     "patternProperties") and isinstance(v, dict):
                for name, sub in v.items():
                    walk(sub, f"{path}.{k}.{name}")
            elif k in ("anyOf", "oneOf", "allOf", "prefixItems") \
                    and isinstance(v, list):
                for i, sub in enumerate(v):
                    walk(sub, f"{path}.{k}[{i}]")
            elif isinstance(v, dict):
                walk(v, f"{path}.{k}")

    walk(schema, "$")
    return bad


def audit_stripped_keywords(schema) -> dict[str, int]:
    """Conta keywords removidos no schema derivado — esperado 0.

    Chaves dentro de `properties`/`$defs` são NOMES (não keywords) —
    o plano tem literalmente uma propriedade chamada "format"."""
    counts: dict[str, int] = {}
    map_keys = ("properties", "$defs", "definitions",
                "patternProperties")

    def walk(node):
        if isinstance(node, dict):
            for k, v in node.items():
                if k in STRIPPED_KEYWORDS:
                    counts[k] = counts.get(k, 0) + 1
                    continue
                if k in map_keys and isinstance(v, dict):
                    for sub in v.values():
                        walk(sub)          # nomes não são keywords
                else:
                    walk(v)
        elif isinstance(node, list):
            for item in node:
                walk(item)

    walk(schema)
    return counts
