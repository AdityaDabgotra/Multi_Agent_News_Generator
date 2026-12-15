"""Safe AST arithmetic evaluator for A08 (no eval/exec, no imports, no network, bounded)."""

from __future__ import annotations

import ast
import math
from collections.abc import Mapping

from meridian.core.errors import MeridianError

MAX_NODES = 64
MAX_DEPTH = 12
MAX_ABS_EXPONENT = 100.0
MAX_EXPR_CHARS = 300


class SandboxError(MeridianError):
    """Raised when an expression is unsafe, invalid, or cannot be evaluated safely."""

    def __init__(self, code: str, detail: str) -> None:
        super().__init__(f"{code}: {detail}")
        self.code = code
        self.detail = detail


def _count_ast(node: ast.AST, depth: int = 0) -> int:
    if depth > MAX_DEPTH:
        raise SandboxError("unsafe_expression", f"expression exceeds max AST depth {MAX_DEPTH}")
    total = 1
    for child in ast.iter_child_nodes(node):
        total += _count_ast(child, depth + 1)
        if total > MAX_NODES:
            raise SandboxError("unsafe_expression", f"expression exceeds max AST nodes {MAX_NODES}")
    return total


def _number(value: object) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise SandboxError("unsafe_expression", f"non-numeric value: {type(value).__name__}")
    out = float(value)
    if not math.isfinite(out):
        raise SandboxError("arithmetic_error", "non-finite numeric result")
    return out


def _eval_node(node: ast.AST, env: Mapping[str, float]) -> float:
    if isinstance(node, ast.Expression):
        return _eval_node(node.body, env)
    if isinstance(node, ast.Constant):
        return _number(node.value)
    if isinstance(node, ast.Name):
        if node.id not in env:
            raise SandboxError("missing_variable", f"variable {node.id!r} not in values")
        return _number(env[node.id])
    if isinstance(node, ast.UnaryOp):
        operand = _eval_node(node.operand, env)
        if isinstance(node.op, ast.UAdd):
            return operand
        if isinstance(node.op, ast.USub):
            return -operand
        raise SandboxError("unsafe_expression", f"disallowed unary op: {type(node.op).__name__}")
    if isinstance(node, ast.BinOp):
        left = _eval_node(node.left, env)
        right = _eval_node(node.right, env)
        if isinstance(node.op, ast.Add):
            res = left + right
        elif isinstance(node.op, ast.Sub):
            res = left - right
        elif isinstance(node.op, ast.Mult):
            res = left * right
        elif isinstance(node.op, ast.Div):
            if right == 0.0:
                raise SandboxError("division_by_zero", "division by zero")
            res = left / right
        elif isinstance(node.op, ast.FloorDiv):
            if right == 0.0:
                raise SandboxError("division_by_zero", "floor division by zero")
            res = left // right
        elif isinstance(node.op, ast.Mod):
            if right == 0.0:
                raise SandboxError("division_by_zero", "modulo by zero")
            res = left % right
        elif isinstance(node.op, ast.Pow):
            if abs(right) > MAX_ABS_EXPONENT:
                raise SandboxError("unsafe_expression", f"exponent exceeds {MAX_ABS_EXPONENT}")
            try:
                res = left**right
            except (OverflowError, ZeroDivisionError, ValueError) as exc:
                raise SandboxError("arithmetic_error", str(exc)) from exc
            if isinstance(res, complex):
                raise SandboxError("arithmetic_error", "complex result not allowed")
        else:
            raise SandboxError(
                "unsafe_expression", f"disallowed binary op: {type(node.op).__name__}"
            )
        return _number(res)
    if isinstance(node, ast.Call):
        if not isinstance(node.func, ast.Name) or node.keywords:
            raise SandboxError("unsafe_expression", "only direct positional calls allowed")
        fn = node.func.id
        if fn == "abs" and len(node.args) == 1:
            return abs(_eval_node(node.args[0], env))
        if fn == "round" and len(node.args) in (1, 2):
            val = _eval_node(node.args[0], env)
            if len(node.args) == 1:
                return float(round(val))
            digits = _eval_node(node.args[1], env)
            if not digits.is_integer() or abs(digits) > 12:
                raise SandboxError("unsafe_expression", "round precision must be small integer")
            return float(round(val, int(digits)))
        if fn in ("min", "max", "sum"):
            if len(node.args) == 1 and isinstance(node.args[0], (ast.List, ast.Tuple)):
                seq = [_eval_node(elt, env) for elt in node.args[0].elts]
            else:
                seq = [_eval_node(arg, env) for arg in node.args]
            if not seq:
                raise SandboxError("arithmetic_error", f"{fn}() requires at least one item")
            if fn == "min":
                return min(seq)
            if fn == "max":
                return max(seq)
            return _number(sum(seq))
        raise SandboxError("unsafe_expression", f"disallowed function call: {fn!r}")
    raise SandboxError("unsafe_expression", f"disallowed syntax: {type(node).__name__}")


def evaluate_formula(formula: str, values: Mapping[str, float]) -> float:
    """Safely evaluate an arithmetic formula over named numeric values."""
    cleaned = formula.strip()
    if not cleaned:
        raise SandboxError("unsafe_expression", "empty formula")
    if len(cleaned) > MAX_EXPR_CHARS:
        raise SandboxError("unsafe_expression", f"formula exceeds {MAX_EXPR_CHARS} chars")
    try:
        tree = ast.parse(cleaned, mode="eval")
    except SyntaxError as exc:
        raise SandboxError("syntax_error", exc.msg) from exc
    _count_ast(tree)
    return _eval_node(tree, values)
