"""Deterministic Python AST naming adaptation and structural divergence detection.

Tier 1 of learner-style target adaptation:
- Parses partial or complete learner code (closing open indented blocks with synthetic ``pass``).
- Extracts verified identifier renames (function name, matching-arity parameters, and cleanly
  bound local variables in structurally matching prefix statements).
- Rewrites ``reference_target`` using exact AST source spans so original formatting, indentation,
  attributes (``.val``, ``.left``), comments, and string literals stay untouched.
- Detects whether the learner's sound prefix diverges structurally from the reference (e.g. a
  nested ``dfs`` helper vs. direct recursion, or a dead-end ``while`` loop) so callers know when
  to invoke the Tier 2 LLM viability gate.
"""

from __future__ import annotations

import ast
import re
from dataclasses import dataclass

from app.core.code_checks import PYTHON_BUILTIN_NAMES, PYTHON_KEYWORDS, structural_match

_BLOCK_HEADER_RE = re.compile(r":\s*(#.*)?$")
_DEF_NAME_RE = re.compile(r"^(\s*(?:async\s+)?def\s+)([A-Za-z_][A-Za-z0-9_]*)")


@dataclass(frozen=True)
class DeterministicAdaptation:
    adapted_target: str
    naming_map: dict[str, str]
    divergent: bool


def normalize_code(code: str) -> str:
    """Consistent line endings and 4-space indentation with trailing blank lines removed."""
    lines = (code or "").replace("\r\n", "\n").replace("\t", "    ").split("\n")
    return "\n".join(line.rstrip() for line in lines).strip("\n")


def _is_safe_identifier(name: str) -> bool:
    return (
        bool(name)
        and name.isidentifier()
        and name not in PYTHON_KEYWORDS
        and name not in PYTHON_BUILTIN_NAMES
    )


def _strip_comment(line: str) -> str:
    return line.split("#", 1)[0].rstrip()


def _indent_of(line: str) -> int:
    return len(line) - len(line.lstrip(" "))


def _close_open_blocks(lines: list[str]) -> tuple[str, set[int]]:
    """Insert indented ``pass`` statements after block headers that have no body lines.

    Returns ``(synthesized_source, synthetic_pass_linenos)`` so callers can ignore synthetic
    ``pass`` nodes when comparing statements against the reference.
    """
    out: list[str] = []
    synthetic_linenos: set[int] = set()
    non_empty = [line for line in lines if _strip_comment(line).strip()]
    for idx, line in enumerate(non_empty):
        out.append(line)
        stripped = _strip_comment(line)
        if _BLOCK_HEADER_RE.search(stripped):
            cur_indent = _indent_of(line)
            next_indent = _indent_of(non_empty[idx + 1]) if idx + 1 < len(non_empty) else -1
            if next_indent <= cur_indent:
                out.append(" " * (cur_indent + 4) + "pass")
                synthetic_linenos.add(len(out))
    return "\n".join(out) + "\n", synthetic_linenos


def parse_learner_prefix(code: str) -> tuple[ast.Module | None, set[int], int]:
    """Parse the longest valid Python prefix of ``code``.

    Returns ``(ast_module, synthetic_pass_linenos, used_non_empty_lines)``.
    """
    normalized = (code or "").replace("\r\n", "\n").replace("\t", "    ")
    raw_lines = [line.rstrip() for line in normalized.split("\n")]
    non_empty = [line for line in raw_lines if _strip_comment(line).strip()]
    if not non_empty:
        return None, set(), 0

    # First try the full source directly.
    try:
        return ast.parse(normalized if normalized.endswith("\n") else normalized + "\n"), set(), len(non_empty)
    except (SyntaxError, ValueError):
        pass

    # Try progressively shorter prefixes, closing any open block headers with synthetic pass.
    for count in range(len(non_empty), 0, -1):
        candidate, synthetic = _close_open_blocks(non_empty[:count])
        try:
            tree = ast.parse(candidate)
            return tree, synthetic, count
        except (SyntaxError, ValueError):
            continue
    return None, set(), 0


def _is_synthetic_pass(stmt: ast.stmt, synthetic_linenos: set[int]) -> bool:
    return isinstance(stmt, ast.Pass) and getattr(stmt, "lineno", -1) in synthetic_linenos


def _real_stmts(stmts: list[ast.stmt], synthetic_linenos: set[int]) -> list[ast.stmt]:
    return [stmt for stmt in stmts if not _is_synthetic_pass(stmt, synthetic_linenos)]


def _first_function(tree: ast.Module) -> ast.FunctionDef | ast.AsyncFunctionDef | None:
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            return node
    return None


def _signature_arity_matches(
    ref_fn: ast.FunctionDef | ast.AsyncFunctionDef,
    learner_fn: ast.FunctionDef | ast.AsyncFunctionDef,
) -> bool:
    r, l = ref_fn.args, learner_fn.args
    return (
        len(r.posonlyargs) == len(l.posonlyargs)
        and len(r.args) == len(l.args)
        and len(r.kwonlyargs) == len(l.kwonlyargs)
        and (r.vararg is not None) == (l.vararg is not None)
        and (r.kwarg is not None) == (l.kwarg is not None)
    )


def _target_name_pairs(ref_target: ast.expr, learner_target: ast.expr) -> list[tuple[str, str]] | None:
    """Match assignment / loop targets of identical shape (single Name or Tuple/List of Names)."""
    if isinstance(ref_target, ast.Name) and isinstance(learner_target, ast.Name):
        return [(ref_target.id, learner_target.id)]
    if isinstance(ref_target, (ast.Tuple, ast.List)) and isinstance(learner_target, (ast.Tuple, ast.List)):
        if len(ref_target.elts) != len(learner_target.elts):
            return None
        pairs: list[tuple[str, str]] = []
        for r_el, l_el in zip(ref_target.elts, learner_target.elts):
            sub = _target_name_pairs(r_el, l_el)
            if sub is None:
                return None
            pairs.extend(sub)
        return pairs
    return None


class _MapRenamer(ast.NodeTransformer):
    """Apply a known identifier map inside an AST fragment for structural comparison."""

    def __init__(self, mapping: dict[str, str]) -> None:
        self._mapping = mapping

    def visit_Name(self, node: ast.Name) -> ast.Name:
        if node.id in self._mapping:
            return ast.Name(id=self._mapping[node.id], ctx=node.ctx)
        return node


def _expr_matches(ref_expr: ast.expr, learner_expr: ast.expr, mapping: dict[str, str]) -> bool:
    """Check whether ``learner_expr`` matches ``ref_expr`` under the already-verified ``mapping``."""
    import copy

    mapped_ref = _MapRenamer(mapping).visit(copy.deepcopy(ref_expr))
    return ast.dump(mapped_ref, include_attributes=False) == ast.dump(learner_expr, include_attributes=False)


def _collect_local_bindings(
    ref_stmts: list[ast.stmt],
    learner_stmts: list[ast.stmt],
    synthetic_linenos: set[int],
    mapping: dict[str, str],
) -> None:
    """Walk statements in lockstep to bind cleanly renamed local variables in sound prefixes."""
    real_learner = _real_stmts(learner_stmts, synthetic_linenos)
    for r_stmt, l_stmt in zip(ref_stmts, real_learner):
        if type(r_stmt) is not type(l_stmt):
            break
        if isinstance(r_stmt, ast.Assign) and isinstance(l_stmt, ast.Assign):
            if len(r_stmt.targets) != 1 or len(l_stmt.targets) != 1:
                break
            if not _expr_matches(r_stmt.value, l_stmt.value, mapping):
                break
            pairs = _target_name_pairs(r_stmt.targets[0], l_stmt.targets[0])
            if pairs is None:
                break
            for r_name, l_name in pairs:
                if r_name not in mapping and l_name != r_name and _is_safe_identifier(l_name):
                    mapping[r_name] = l_name
        elif isinstance(r_stmt, ast.For) and isinstance(l_stmt, ast.For):
            if not _expr_matches(r_stmt.iter, l_stmt.iter, mapping):
                break
            pairs = _target_name_pairs(r_stmt.target, l_stmt.target)
            if pairs is None:
                break
            for r_name, l_name in pairs:
                if r_name not in mapping and l_name != r_name and _is_safe_identifier(l_name):
                    mapping[r_name] = l_name
            _collect_local_bindings(r_stmt.body, l_stmt.body, synthetic_linenos, mapping)
        elif isinstance(r_stmt, ast.If) and isinstance(l_stmt, ast.If):
            if not _expr_matches(r_stmt.test, l_stmt.test, mapping):
                break
            _collect_local_bindings(r_stmt.body, l_stmt.body, synthetic_linenos, mapping)
            if r_stmt.orelse and l_stmt.orelse:
                _collect_local_bindings(r_stmt.orelse, l_stmt.orelse, synthetic_linenos, mapping)
        elif isinstance(r_stmt, ast.While) and isinstance(l_stmt, ast.While):
            if not _expr_matches(r_stmt.test, l_stmt.test, mapping):
                break
            _collect_local_bindings(r_stmt.body, l_stmt.body, synthetic_linenos, mapping)
        elif isinstance(r_stmt, ast.Return) and isinstance(l_stmt, ast.Return):
            if (r_stmt.value is None) != (l_stmt.value is None):
                break
            if r_stmt.value is not None and l_stmt.value is not None and not _expr_matches(r_stmt.value, l_stmt.value, mapping):
                break
        elif isinstance(r_stmt, ast.AugAssign) and isinstance(l_stmt, ast.AugAssign):
            if type(r_stmt.op) is not type(l_stmt.op):
                break
            if not _expr_matches(r_stmt.target, l_stmt.target, mapping) or not _expr_matches(r_stmt.value, l_stmt.value, mapping):
                break
        else:
            break


def _all_function_identifiers(fn: ast.FunctionDef | ast.AsyncFunctionDef) -> set[str]:
    names = {fn.name}
    for arg in (*fn.args.posonlyargs, *fn.args.args, *fn.args.kwonlyargs):
        names.add(arg.arg)
    if fn.args.vararg:
        names.add(fn.args.vararg.arg)
    if fn.args.kwarg:
        names.add(fn.args.kwarg.arg)
    for node in ast.walk(fn):
        if isinstance(node, ast.Name):
            names.add(node.id)
    return names


def _resolve_collisions(ref_fn: ast.FunctionDef | ast.AsyncFunctionDef, candidate: dict[str, str]) -> dict[str, str]:
    """Drop any rename that would collide with another distinct identifier in ``ref_fn``."""
    all_names = _all_function_identifiers(ref_fn)
    cleaned: dict[str, str] = {}
    for orig, new in candidate.items():
        if orig == new or not _is_safe_identifier(new):
            continue
        cleaned[orig] = new

    # Check resulting image: every distinct original name must map to a distinct final name.
    while cleaned:
        seen_targets: dict[str, list[str]] = {}
        for name in all_names:
            mapped = cleaned.get(name, name)
            seen_targets.setdefault(mapped, []).append(name)
        conflicts = [sources for sources in seen_targets.values() if len(sources) > 1]
        if not conflicts:
            break
        # Drop mappings involved in any collision.
        for sources in conflicts:
            for src in sources:
                cleaned.pop(src, None)
    return cleaned


def extract_naming_map(reference_target: str, learner_code: str) -> dict[str, str]:
    """Extract verified identifier renames from ``learner_code`` relative to ``reference_target``."""
    ref_norm = normalize_code(reference_target)
    if not ref_norm or not (learner_code or "").strip():
        return {}
    try:
        ref_tree = ast.parse(ref_norm + "\n")
    except (SyntaxError, ValueError):
        return {}

    learner_tree, synthetic_linenos, _ = parse_learner_prefix(learner_code)
    if learner_tree is None:
        return {}

    ref_fn = _first_function(ref_tree)
    learner_fn = _first_function(learner_tree)
    if ref_fn is None or learner_fn is None:
        return {}

    # Strict arity guardrail: only adapt signature when parameter arity matches.
    if not _signature_arity_matches(ref_fn, learner_fn):
        return {}

    mapping: dict[str, str] = {}
    if learner_fn.name != ref_fn.name and _is_safe_identifier(learner_fn.name):
        mapping[ref_fn.name] = learner_fn.name

    ref_args = [*ref_fn.args.posonlyargs, *ref_fn.args.args, *ref_fn.args.kwonlyargs]
    learner_args = [*learner_fn.args.posonlyargs, *learner_fn.args.args, *learner_fn.args.kwonlyargs]
    if ref_fn.args.vararg and learner_fn.args.vararg:
        ref_args.append(ref_fn.args.vararg)
        learner_args.append(learner_fn.args.vararg)
    if ref_fn.args.kwarg and learner_fn.args.kwarg:
        ref_args.append(ref_fn.args.kwarg)
        learner_args.append(learner_fn.args.kwarg)

    for r_arg, l_arg in zip(ref_args, learner_args):
        if l_arg.arg != r_arg.arg and _is_safe_identifier(l_arg.arg):
            mapping[r_arg.arg] = l_arg.arg

    _collect_local_bindings(ref_fn.body, learner_fn.body, synthetic_linenos, mapping)
    return _resolve_collisions(ref_fn, mapping)


def _bound_names_in_target(target: ast.AST) -> set[str]:
    names: set[str] = set()
    for node in ast.walk(target):
        if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store):
            names.add(node.id)
    return names


def _collect_rename_spans(
    tree: ast.Module,
    lines: list[str],
    naming_map: dict[str, str],
) -> list[tuple[int, int, int, str]]:
    """Collect exact ``(line_idx, start_col, end_col, replacement)`` spans for scope-safe renaming."""
    spans: list[tuple[int, int, int, str]] = []
    ref_fn = _first_function(tree)
    if ref_fn is None or not naming_map:
        return spans

    # Top-level function name span.
    if ref_fn.name in naming_map:
        line_idx = ref_fn.lineno - 1
        match = _DEF_NAME_RE.match(lines[line_idx])
        if match and match.group(2) == ref_fn.name:
            spans.append((line_idx, match.start(2), match.end(2), naming_map[ref_fn.name]))

    # Top-level parameter arg spans.
    all_args = [*ref_fn.args.posonlyargs, *ref_fn.args.args, *ref_fn.args.kwonlyargs]
    if ref_fn.args.vararg:
        all_args.append(ref_fn.args.vararg)
    if ref_fn.args.kwarg:
        all_args.append(ref_fn.args.kwarg)
    for arg in all_args:
        if arg.arg in naming_map:
            line_idx = arg.lineno - 1
            start_col = arg.col_offset
            # For *args / **kwargs, col_offset points at arg name in Python 3.8+; double-check slice.
            line_text = lines[line_idx]
            if line_text[start_col : start_col + len(arg.arg)] == arg.arg:
                spans.append((line_idx, start_col, start_col + len(arg.arg), naming_map[arg.arg]))

    # Walk the function body respecting inner scopes (nested defs, lambdas, comprehensions).
    def walk_node(node: ast.AST, shadowed: frozenset[str]) -> None:
        if isinstance(node, ast.Name):
            if node.id in naming_map and node.id not in shadowed and node.end_col_offset is not None:
                spans.append((node.lineno - 1, node.col_offset, node.end_col_offset, naming_map[node.id]))
            return

        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            inner_shadow = set(shadowed)
            inner_shadow.add(node.name)
            for a in (*node.args.posonlyargs, *node.args.args, *node.args.kwonlyargs):
                inner_shadow.add(a.arg)
            if node.args.vararg:
                inner_shadow.add(node.args.vararg.arg)
            if node.args.kwarg:
                inner_shadow.add(node.args.kwarg.arg)
            # Defaults and decorators are evaluated in the outer scope.
            for dec in node.decorator_list:
                walk_node(dec, shadowed)
            for default in (*node.args.defaults, *(d for d in node.args.kw_defaults if d is not None)):
                walk_node(default, shadowed)
            next_shadow = frozenset(inner_shadow)
            for stmt in node.body:
                walk_node(stmt, next_shadow)
            return

        if isinstance(node, ast.Lambda):
            inner_shadow = set(shadowed)
            for a in (*node.args.posonlyargs, *node.args.args, *node.args.kwonlyargs):
                inner_shadow.add(a.arg)
            if node.args.vararg:
                inner_shadow.add(node.args.vararg.arg)
            if node.args.kwarg:
                inner_shadow.add(node.args.kwarg.arg)
            for default in (*node.args.defaults, *(d for d in node.args.kw_defaults if d is not None)):
                walk_node(default, shadowed)
            walk_node(node.body, frozenset(inner_shadow))
            return

        if isinstance(node, (ast.ListComp, ast.SetComp, ast.GeneratorExp, ast.DictComp)):
            cur_shadow = set(shadowed)
            for gen in node.generators:
                walk_node(gen.iter, frozenset(cur_shadow))
                cur_shadow |= _bound_names_in_target(gen.target)
                for cond in gen.ifs:
                    walk_node(cond, frozenset(cur_shadow))
            if isinstance(node, ast.DictComp):
                walk_node(node.key, frozenset(cur_shadow))
                walk_node(node.value, frozenset(cur_shadow))
            else:
                walk_node(node.elt, frozenset(cur_shadow))
            return

        for child in ast.iter_child_nodes(node):
            walk_node(child, shadowed)

    # Defaults on top-level ref_fn (unlikely, but handle cleanly).
    for default in (*ref_fn.args.defaults, *(d for d in ref_fn.args.kw_defaults if d is not None)):
        walk_node(default, frozenset())
    for stmt in ref_fn.body:
        walk_node(stmt, frozenset())

    # Module-level references to ref_fn.name outside ref_fn (e.g. helper calls).
    if ref_fn.name in naming_map:
        fn_only_map = {ref_fn.name: naming_map[ref_fn.name]}
        for top_stmt in tree.body:
            if top_stmt is ref_fn:
                continue
            for sub in ast.walk(top_stmt):
                if isinstance(sub, ast.Name) and sub.id in fn_only_map and sub.end_col_offset is not None:
                    spans.append((sub.lineno - 1, sub.col_offset, sub.end_col_offset, fn_only_map[sub.id]))

    return spans


def apply_naming_map(reference_target: str, naming_map: dict[str, str]) -> str:
    """Scope-aware rename of ``reference_target`` preserving exact formatting and attributes."""
    ref_norm = normalize_code(reference_target)
    if not ref_norm or not naming_map:
        return ref_norm
    try:
        tree = ast.parse(ref_norm + "\n")
    except (SyntaxError, ValueError):
        return ref_norm

    lines = ref_norm.split("\n")
    spans = _collect_rename_spans(tree, lines, naming_map)
    if not spans:
        return ref_norm

    by_line: dict[int, list[tuple[int, int, str]]] = {}
    for line_idx, start_col, end_col, replacement in spans:
        by_line.setdefault(line_idx, []).append((start_col, end_col, replacement))

    for line_idx, edits in by_line.items():
        # Deduplicate and apply right-to-left so earlier column indices stay valid.
        unique_edits = sorted(set(edits), key=lambda item: item[0], reverse=True)
        text = lines[line_idx]
        for start_col, end_col, replacement in unique_edits:
            text = text[:start_col] + replacement + text[end_col:]
        lines[line_idx] = text

    result = "\n".join(lines)
    # Guardrail: renamed code must remain structurally identical to the original reference.
    if not structural_match(ref_norm, result):
        return ref_norm
    return result


def _stmts_structurally_compatible(
    ref_stmts: list[ast.stmt],
    learner_stmts: list[ast.stmt],
    synthetic_linenos: set[int],
) -> bool:
    """True when ``learner_stmts`` is a structurally compatible prefix of ``ref_stmts``."""
    real_learner = _real_stmts(learner_stmts, synthetic_linenos)
    if len(real_learner) > len(ref_stmts):
        return False
    for r_stmt, l_stmt in zip(ref_stmts, real_learner):
        if type(r_stmt) is not type(l_stmt):
            return False
        if isinstance(r_stmt, ast.If) and isinstance(l_stmt, ast.If):
            if ast.dump(r_stmt.test, include_attributes=False) != ast.dump(l_stmt.test, include_attributes=False):
                return False
            if not _stmts_structurally_compatible(r_stmt.body, l_stmt.body, synthetic_linenos):
                return False
            if l_stmt.orelse and not _stmts_structurally_compatible(r_stmt.orelse, l_stmt.orelse, synthetic_linenos):
                return False
        elif isinstance(r_stmt, ast.While) and isinstance(l_stmt, ast.While):
            if ast.dump(r_stmt.test, include_attributes=False) != ast.dump(l_stmt.test, include_attributes=False):
                return False
            if not _stmts_structurally_compatible(r_stmt.body, l_stmt.body, synthetic_linenos):
                return False
        elif isinstance(r_stmt, ast.For) and isinstance(l_stmt, ast.For):
            if (
                ast.dump(r_stmt.target, include_attributes=False) != ast.dump(l_stmt.target, include_attributes=False)
                or ast.dump(r_stmt.iter, include_attributes=False) != ast.dump(l_stmt.iter, include_attributes=False)
            ):
                return False
            if not _stmts_structurally_compatible(r_stmt.body, l_stmt.body, synthetic_linenos):
                return False
        else:
            if ast.dump(r_stmt, include_attributes=False) != ast.dump(l_stmt, include_attributes=False):
                return False
    return True


def is_structurally_divergent(named_target: str, learner_code: str) -> bool:
    """Return True when ``learner_code`` has real body statements that diverge from ``named_target``.

    Purely incomplete prefixes (e.g. lines 1-4 of a 6-line reference) and empty/signature-only
    attempts are NOT divergent.
    """
    ref_norm = normalize_code(named_target)
    learner_norm = normalize_code(learner_code)
    if not ref_norm or not learner_norm:
        return False
    if structural_match(ref_norm, learner_norm):
        return False

    try:
        ref_tree = ast.parse(ref_norm + "\n")
    except (SyntaxError, ValueError):
        return False
    learner_tree, synthetic_linenos, used_lines = parse_learner_prefix(learner_norm)
    if learner_tree is None:
        return False

    ref_fn = _first_function(ref_tree)
    learner_fn = _first_function(learner_tree)
    if ref_fn is None or learner_fn is None:
        # Learner wrote non-function structure when reference is a function (or vice versa).
        return used_lines > 1

    real_body = _real_stmts(learner_fn.body, synthetic_linenos)
    if not real_body:
        # Only typed the function signature so far.
        return False

    return not _stmts_structurally_compatible(ref_fn.body, learner_fn.body, synthetic_linenos)


def adapt_target_deterministic(reference_target: str, learner_code: str) -> DeterministicAdaptation:
    """Run Tier 1 deterministic naming adaptation and check whether Tier 2 structural adaptation applies."""
    ref_norm = normalize_code(reference_target)
    naming_map = extract_naming_map(ref_norm, learner_code)
    adapted = apply_naming_map(ref_norm, naming_map) if naming_map else ref_norm
    divergent = is_structurally_divergent(adapted, learner_code)
    return DeterministicAdaptation(
        adapted_target=adapted,
        naming_map=naming_map,
        divergent=divergent,
    )
