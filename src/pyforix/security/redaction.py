import unicodedata

DEFAULTS = (
    "password",
    "passwd",
    "apikey",
    "token",
    "secret",
    "authorization",
    "cookie",
    "privatekey",
    "credential",
    "headers",
    "environ",
)


def normalize(name: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFKC", name).casefold() if c.isalnum())


def sensitive(name: str, extra: tuple[str, ...]) -> bool:
    if len(name) > 256:
        return True
    key = normalize(name)
    return any(p in key for p in DEFAULTS) or any(normalize(p) in key for p in extra)
