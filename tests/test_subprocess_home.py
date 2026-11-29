# ABOUTME: Guards the HOME setting of subprocess environments constructed by tests.
# ABOUTME: Checks test source so product-owned subprocess environments are out of scope.

import ast
from collections import defaultdict
from pathlib import Path

TESTS = Path(__file__).parent
LAUNCHERS = {
    "subprocess.Popen", "subprocess.run", "subprocess.call", "subprocess.check_call",
    "subprocess.check_output", "asyncio.create_subprocess_exec",
    "asyncio.create_subprocess_shell", "sigint101.childproc.spawn",
    "sigint101.childproc.GroupPopen", "sigint101.survey._popen",
}
FUNCTIONS = (ast.FunctionDef, ast.AsyncFunctionDef)
SCOPES = (*FUNCTIONS, ast.ClassDef, ast.Module)


def _missing_homes(source):
    """Trace literal env mappings through test-local names, builders and unpacking."""
    tree = ast.parse(source)
    nodes = list(ast.walk(tree))
    parent = {child: node for node in nodes for child in ast.iter_child_nodes(node)}
    imports = {}
    bindings = defaultdict(list)
    returns = defaultdict(list)

    def scopes(node):
        while node in parent:
            node = parent[node]
            if isinstance(node, SCOPES):
                yield node

    def definitions(expr):
        name = ast.unparse(expr)
        for scope in scopes(expr):
            key = name.removeprefix("self.") if isinstance(scope, ast.ClassDef) else name
            if values := bindings.get((scope, name)) or bindings.get((scope, key)):
                return values
        return ()

    for node in nodes:
        if isinstance(node, ast.Import):
            imports.update((alias.asname, alias.name) for alias in node.names if alias.asname)
        elif isinstance(node, ast.ImportFrom) and node.module:
            imports.update(
                (alias.asname or alias.name, f"{node.module}.{alias.name}") for alias in node.names
            )
        elif isinstance(node, FUNCTIONS):
            bindings[next(scopes(node)), node.name].append(node)
        elif isinstance(node, ast.Return) and node.value is not None:
            returns[next(scopes(node))].append(node.value)
        elif isinstance(node, (ast.Assign, ast.AnnAssign)) and node.value is not None:
            for target in node.targets if isinstance(node, ast.Assign) else [node.target]:
                if isinstance(target, ast.Name):
                    bindings[next(scopes(node)), target.id].append(node.value)
                elif isinstance(target, ast.Attribute) and ast.unparse(target.value) == "self":
                    owner = next((s for s in scopes(node) if isinstance(s, ast.ClassDef)), None)
                    bindings[owner, ast.unparse(target)].append(node.value)

    def missing(expr, seen=frozenset()):
        if expr in seen:
            return False
        seen = seen | {expr}
        if isinstance(expr, ast.Dict):
            return (
                not any(isinstance(key, ast.Constant) and key.value == "HOME" for key in expr.keys)
                and all(missing(value, seen) for key, value in zip(expr.keys, expr.values)
                        if key is None)
            )
        if isinstance(expr, ast.Call) and ast.unparse(expr.func) == "dict":
            return (
                not any(keyword.arg == "HOME" for keyword in expr.keywords)
                and all(missing(arg, seen) for arg in expr.args)
                and all(missing(keyword.value, seen) for keyword in expr.keywords
                        if keyword.arg is None)
            )
        if isinstance(expr, ast.BoolOp) and isinstance(expr.op, ast.Or):
            # Optional overrides may be absent. Check the fallback mapping in that case.
            return missing(expr.values[-1], seen)
        if isinstance(expr, ast.IfExp):
            return missing(expr.body, seen) or missing(expr.orelse, seen)
        if isinstance(expr, ast.Call):
            if any(keyword.arg == "HOME" for keyword in expr.keywords):
                return False
            return any(missing(value, seen) for func in definitions(expr.func)
                       for value in returns[func])
        if isinstance(expr, (ast.Name, ast.Attribute)):
            values = definitions(expr)
            if values:
                return any(missing(value, seen) for value in values)
            # A builder's **kwargs can be empty, just like its optional overrides.
            scope = next(scopes(expr))
            return (
                isinstance(expr, ast.Name)
                and isinstance(scope, FUNCTIONS)
                and scope.args.kwarg is not None
                and expr.id == scope.args.kwarg.arg
            )
        return False

    for call in nodes:
        if not isinstance(call, ast.Call):
            continue
        root, dot, member = ast.unparse(call.func).partition(".")
        launcher = imports.get(root, root) + dot + member
        if launcher not in LAUNCHERS and not launcher.endswith(
            (".subprocess_exec", ".subprocess_shell")
        ):
            continue
        for keyword in call.keywords:
            if keyword.arg == "env" and missing(keyword.value):
                yield keyword.lineno, next(scopes(call))


def test_replacement_subprocess_environments_include_home():
    offenders = []
    for path in sorted(TESTS.rglob("*.py")):
        for line, scope in _missing_homes(path.read_text(encoding="utf-8")):
            # This fixture's env is missing HOME and is reserved for the concurrent
            # legacy-provisioning change. Keep the exception local to that builder.
            if (path.name == "test_legacy_provisioning.py"
                    and getattr(scope, "name", None) == "run_installed_power_launcher"):
                continue
            offenders.append(f"{path.relative_to(TESTS)}:{line}")
    assert not offenders, "Set HOME to a test-local directory for these subprocesses:\n" + (
        "\n".join(sorted(offenders))
    )
