from pathlib import Path

import tree_sitter_java as tsjava
from tree_sitter import Language, Node, Parser

JAVA_LANGUAGE = Language(tsjava.language())
_parser = Parser(JAVA_LANGUAGE)

RESILIENCE_ANNOTATIONS = {"CircuitBreaker", "Retry", "RateLimiter", "Bulkhead", "TimeLimiter"}
RESILIENCE_FACTORY_TYPES = {
    "ReactiveCircuitBreakerFactory",
    "CircuitBreakerFactory",
    "Resilience4JCircuitBreakerFactory",
}


def _walk(node: Node):
    yield node
    for child in node.children:
        yield from _walk(child)


def _text(node: Node, source: bytes) -> str:
    return source[node.start_byte:node.end_byte].decode("utf-8")


def _field_types(root: Node, source: bytes) -> dict[str, str]:
    fields = {}
    for node in _walk(root):
        if node.type != "field_declaration":
            continue
        type_node = node.child_by_field_name("type")
        if type_node is None:
            continue
        type_name = _text(type_node, source).split("<")[0].strip()
        for declarator in node.children:
            if declarator.type == "variable_declarator":
                name_node = declarator.child_by_field_name("name")
                if name_node:
                    fields[_text(name_node, source)] = type_name
    return fields


def _method_annotations(method_node: Node, source: bytes) -> set[str]:
    annotations = set()
    for child in method_node.children:
        if child.type != "modifiers":
            continue
        for mod_child in child.children:
            if mod_child.type in ("marker_annotation", "annotation"):
                name_node = mod_child.child_by_field_name("name")
                if name_node:
                    annotations.add(_text(name_node, source))
    return annotations


def _is_client_call(inv_node: Node, client_fields: set[str], source: bytes) -> bool:
    obj = inv_node.child_by_field_name("object")
    return obj is not None and obj.type == "identifier" and _text(obj, source) in client_fields


def _cb_instance_vars(root: Node, source: bytes, factory_fields: set[str]) -> set[str]:
    vars_ = set()
    if not factory_fields:
        return vars_
    for node in _walk(root):
        if node.type != "local_variable_declaration":
            continue
        for declarator in node.children:
            if declarator.type != "variable_declarator":
                continue
            name_node = declarator.child_by_field_name("name")
            value_node = declarator.child_by_field_name("value")
            if not (name_node and value_node and value_node.type == "method_invocation"):
                continue
            obj = value_node.child_by_field_name("object")
            call_name = value_node.child_by_field_name("name")
            if (
                obj and obj.type == "identifier" and _text(obj, source) in factory_fields
                and call_name and _text(call_name, source) == "create"
            ):
                vars_.add(_text(name_node, source))
    return vars_


def _walk_no_nested_lambda(node: Node, is_root: bool = True):
    if not is_root and node.type == "lambda_expression":
        return
    yield node
    for child in node.children:
        yield from _walk_no_nested_lambda(child, is_root=False)


def _lambda_has_cb_run(lambda_node: Node, cb_vars: set[str], source: bytes) -> bool:
    for node in _walk_no_nested_lambda(lambda_node):
        if node.type != "method_invocation":
            continue
        obj = node.child_by_field_name("object")
        name = node.child_by_field_name("name")
        if obj and obj.type == "identifier" and _text(obj, source) in cb_vars \
           and name and _text(name, source) == "run":
            return True
    return False


def _protected_ranges(root: Node, source: bytes, cb_vars: set[str]) -> list[tuple[int, int]]:
    ranges = []
    if not cb_vars:
        return ranges
    for node in _walk(root):
        if node.type != "lambda_expression" or not _lambda_has_cb_run(node, cb_vars, source):
            continue
        ranges.append((node.start_byte, node.end_byte))
        parent = node.parent
        if parent and parent.type == "argument_list":
            call = parent.parent
            if call and call.type == "method_invocation":
                receiver = call.child_by_field_name("object")
                if receiver:
                    ranges.append((receiver.start_byte, receiver.end_byte))
    return ranges


def analyze_file(path: Path) -> list[dict]:
    """Find outbound calls to *Client fields and report whether each is resilience-protected."""
    source = path.read_bytes()
    tree = _parser.parse(source)
    root = tree.root_node

    fields = _field_types(root, source)
    client_fields = {name for name, t in fields.items() if t.endswith("Client")}
    factory_fields = {name for name, t in fields.items() if t in RESILIENCE_FACTORY_TYPES}
    cb_vars = _cb_instance_vars(root, source, factory_fields)
    protected_ranges = _protected_ranges(root, source, cb_vars)

    findings = []
    for method_node in _walk(root):
        if method_node.type != "method_declaration":
            continue
        name_node = method_node.child_by_field_name("name")
        method_name = _text(name_node, source) if name_node else "?"
        method_protected = bool(_method_annotations(method_node, source) & RESILIENCE_ANNOTATIONS)

        for node in _walk(method_node):
            if node.type != "method_invocation" or not _is_client_call(node, client_fields, source):
                continue
            call_name_node = node.child_by_field_name("name")
            obj_node = node.child_by_field_name("object")
            is_protected = method_protected or any(
                start <= node.start_byte and node.end_byte <= end
                for start, end in protected_ranges
            )
            findings.append({
                "method": method_name,
                "call": f"{_text(obj_node, source)}.{_text(call_name_node, source)}",
                "line": node.start_point[0] + 1,
                "protected": is_protected,
            })
    return findings
