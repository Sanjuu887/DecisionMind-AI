from contextvars import ContextVar
from uuid import uuid4

REQUEST_ID_HEADER = "X-Request-ID"
MAX_REQUEST_ID_LENGTH = 128
VALID_REQUEST_ID_CHARS = frozenset(
    "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_."
)

request_id_context: ContextVar[str | None] = ContextVar(
    "decisionmind_request_id",
    default=None,
)


def get_request_id() -> str | None:
    return request_id_context.get()


def set_request_id(request_id: str) -> None:
    request_id_context.set(request_id)


def reset_request_id() -> None:
    request_id_context.set(None)


def normalize_request_id(incoming: str | None) -> str:
    if (
        incoming
        and len(incoming) <= MAX_REQUEST_ID_LENGTH
        and not incoming.startswith((" ", "\t"))
        and not incoming.endswith((" ", "\t"))
        and all(character in VALID_REQUEST_ID_CHARS for character in incoming)
    ):
        return incoming
    return str(uuid4())
