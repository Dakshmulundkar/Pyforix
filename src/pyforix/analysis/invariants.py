"""Only explicit trusted Python predicates are evaluated."""

from collections.abc import Callable

from pyforix.security.redaction import sensitive


def invariant[**P](*, name: str) -> Callable[[Callable[P, bool]], Callable[P, bool]]:
    if not name.isidentifier() or len(name) > 128 or sensitive(name, ()):
        raise ValueError("invalid invariant name")

    def register(fn: Callable[P, bool]) -> Callable[P, bool]:
        fn.__dict__["__pyforix_invariant__"] = name
        return fn

    return register
