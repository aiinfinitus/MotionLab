"""Validador JSON Schema minimo (sem dependencias externas).

Suporta apenas o subconjunto usado pelos contratos do MotionLab:
type, const, enum, required, properties, additionalProperties=false,
items, minItems, maxItems, minLength, maxLength, pattern, minimum,
maximum e $ref local (#/$defs/...).

Motivo: o app precisa validar a saida de IA em uma maquina do usuario sem
instalar nada; e o fallback do diretor precisa falhar de forma fechada.
"""

from __future__ import annotations

import re
from typing import Any

_TYPE_MAP = {
    "object": dict,
    "array": list,
    "string": str,
    "integer": int,
    "number": (int, float),
    "boolean": bool,
    "null": type(None),
}


class SchemaError(Exception):
    """Schema invalido ou $ref nao resolvivel."""


def _type_ok(instance: Any, expected: str) -> bool:
    if expected == "integer":
        return isinstance(instance, int) and not isinstance(instance, bool)
    if expected == "number":
        return isinstance(instance, (int, float)) and not isinstance(instance, bool)
    if expected == "boolean":
        return isinstance(instance, bool)
    py_type = _TYPE_MAP.get(expected)
    if py_type is None:
        raise SchemaError(f"tipo nao suportado: {expected}")
    return isinstance(instance, py_type)


def _resolve_ref(root: dict, ref: str) -> dict:
    if not ref.startswith("#/"):
        raise SchemaError(f"$ref externo nao suportado: {ref}")
    node: Any = root
    for part in ref[2:].split("/"):
        part = part.replace("~1", "/").replace("~0", "~")
        if not isinstance(node, dict) or part not in node:
            raise SchemaError(f"$ref nao resolvivel: {ref}")
        node = node[part]
    return node


def validate(instance: Any, schema: dict, root: dict | None = None,
             path: str = "$") -> list[str]:
    """Retorna lista de erros (vazia = valido)."""
    root = root if root is not None else schema
    errors: list[str] = []

    if "$ref" in schema:
        return validate(instance, _resolve_ref(root, schema["$ref"]), root, path)

    if "type" in schema:
        expected = schema["type"]
        types = expected if isinstance(expected, list) else [expected]
        if not any(_type_ok(instance, t) for t in types):
            errors.append(f"{path}: esperado {expected}, recebido {type(instance).__name__}")
            return errors

    if "const" in schema and instance != schema["const"]:
        errors.append(f"{path}: valor deve ser {schema['const']!r}")
    if "enum" in schema and instance not in schema["enum"]:
        errors.append(f"{path}: valor {instance!r} fora do vocabulario permitido")

    if isinstance(instance, dict):
        for key in schema.get("required", []):
            if key not in instance:
                errors.append(f"{path}.{key}: obrigatorio ausente")
        props = schema.get("properties", {})
        if schema.get("additionalProperties") is False:
            for key in instance:
                if key not in props:
                    errors.append(f"{path}.{key}: campo nao permitido")
        for key, sub in props.items():
            if key in instance:
                errors.extend(validate(instance[key], sub, root, f"{path}.{key}"))

    if isinstance(instance, list):
        if "minItems" in schema and len(instance) < schema["minItems"]:
            errors.append(f"{path}: minimo {schema['minItems']} itens")
        if "maxItems" in schema and len(instance) > schema["maxItems"]:
            errors.append(f"{path}: maximo {schema['maxItems']} itens")
        if "items" in schema:
            for idx, item in enumerate(instance):
                errors.extend(validate(item, schema["items"], root, f"{path}[{idx}]"))

    if isinstance(instance, str):
        if "minLength" in schema and len(instance) < schema["minLength"]:
            errors.append(f"{path}: minimo {schema['minLength']} caracteres")
        if "maxLength" in schema and len(instance) > schema["maxLength"]:
            errors.append(f"{path}: maximo {schema['maxLength']} caracteres")
        if "pattern" in schema and not re.search(schema["pattern"], instance):
            errors.append(f"{path}: nao casa com {schema['pattern']}")

    if isinstance(instance, (int, float)) and not isinstance(instance, bool):
        if "minimum" in schema and instance < schema["minimum"]:
            errors.append(f"{path}: minimo {schema['minimum']}")
        if "maximum" in schema and instance > schema["maximum"]:
            errors.append(f"{path}: maximo {schema['maximum']}")

    return errors
