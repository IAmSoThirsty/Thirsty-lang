"""Declaration shape for the portable fountain iteration protocol."""

from utf.thirsty_lang.ast import FunctionDecl, IterableFountainDecl


def require_iterator_method(
    declaration: IterableFountainDecl,
) -> FunctionDecl:
    methods = [method for method in declaration.methods if method.name == "iterate"]
    if len(methods) != 1 or any(field[0] == "iterate" for field in declaration.fields):
        raise ValueError("An Iterable fountain must declare one iterate method")
    method = methods[0]
    if not isinstance(method, FunctionDecl):
        raise ValueError(
            "Iterable.iterate must use glass or glass* without contract clauses"
        )
    params = method.params
    if params and params[0][0] in ("self", "this"):
        params = params[1:]
    if params or method.defaults:
        raise ValueError("Iterable.iterate takes no arguments")
    return method
