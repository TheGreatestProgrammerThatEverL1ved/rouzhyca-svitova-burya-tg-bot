from __future__ import annotations

import ast
import math
import re
from typing import Any, Mapping


class ConditionError(ValueError):
    pass


def evaluate_numeric(expression: str, variables: Mapping[str, float], allowed: set[str]) -> float:
    try:
        parsed = ast.parse(expression, mode="eval")
    except SyntaxError as exc:
        raise ValueError("Invalid expression syntax.") from exc

    def visit(node: ast.AST) -> float:
        if isinstance(node, ast.Expression):
            return visit(node.body)
        if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)) and not isinstance(node.value, bool):
            return float(node.value)
        if isinstance(node, ast.Name):
            if node.id not in allowed:
                raise ValueError(f"Unknown identifier: {node.id}")
            return float(variables.get(node.id, 0.0))
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.UAdd, ast.USub)):
            value = visit(node.operand)
            return value if isinstance(node.op, ast.UAdd) else -value
        if isinstance(node, ast.BinOp) and isinstance(node.op, (ast.Add, ast.Sub, ast.Mult, ast.Div)):
            left, right = visit(node.left), visit(node.right)
            if isinstance(node.op, ast.Add): return left + right
            if isinstance(node.op, ast.Sub): return left - right
            if isinstance(node.op, ast.Mult): return left * right
            if right == 0: raise ValueError("Division by zero.")
            return left / right
        raise ValueError("Unsupported expression element.")
    return visit(parsed)


def integer_result(value: float) -> int:
    if not math.isfinite(value):
        raise ValueError("Expression result is not finite.")
    rounded = round(value)
    if not math.isclose(value, rounded, abs_tol=1e-9):
        raise ValueError("Expression must evaluate to an integer.")
    return int(rounded)


def tokenize_condition(expression: str) -> list[tuple[str, str]]:
    pattern = re.compile(r"\s*(?:(?P<number>\d+(?:\.\d+)?)|(?P<ident>[A-Za-z_][A-Za-z0-9_]*)|(?P<op><=|>=|==|!=|<|>)|(?P<lparen>\()|(?P<rparen>\)))")
    tokens, index = [], 0
    while index < len(expression):
        match = pattern.match(expression, index)
        if not match:
            raise ConditionError("Invalid token.")
        index = match.end()
        if match.group("number"): tokens.append(("NUMBER", match.group("number")))
        elif match.group("ident"):
            value = match.group("ident")
            tokens.append((value.upper(), value.lower()) if value.lower() in {"and", "or"} else ("IDENT", value))
        elif match.group("op"): tokens.append(("OP", match.group("op")))
        elif match.group("lparen"): tokens.append(("LPAREN", "("))
        else: tokens.append(("RPAREN", ")"))
    return tokens


def evaluate_condition(node: tuple[str, Any], variables: Mapping[str, float]) -> bool:
    kind = node[0]
    if kind == "and": return evaluate_condition(node[1], variables) and evaluate_condition(node[2], variables)
    if kind == "or": return evaluate_condition(node[1], variables) or evaluate_condition(node[2], variables)
    if kind != "cmp": raise ConditionError("Unsupported condition.")
    _, name, operation, right = node
    left = float(variables.get(name, 0.0))
    return {"<": left < right, "<=": left <= right, ">": left > right, ">=": left >= right, "==": left == right, "!=": left != right}[operation]
