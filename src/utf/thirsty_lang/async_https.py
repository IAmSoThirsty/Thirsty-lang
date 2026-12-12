"""Run-owned tasks for certificate-verified, pinned HTTPS requests."""

from collections.abc import Callable
from dataclasses import dataclass

from utf.thirsty_lang import https_tools
from utf.thirsty_lang.execution import (
    active_tasks,
    charge_network,
    checkpoint_execution,
)
from utf.thirsty_lang.task_scope import (
    TaskAuthorization,
    TaskBinder,
    TaskKind,
    TaskScope,
    bind_task_access,
)
from utf.thirsty_lang.typesys import AnyType, DictType, StringType, TaskType

MODULE = "thirst::async_https"
TASK_TAG = "AsyncHttpsTask@stdlib"
BEGIN_GET_OP = "async-https-get"
BEGIN_POST_OP = "async-https-post"
JOIN_OP = "async-https-join"
CANCEL_OP = "async-https-cancel"
BEGIN_OPS = (BEGIN_GET_OP, BEGIN_POST_OP)
OPS = (*BEGIN_OPS, JOIN_OP, CANCEL_OP)

Response = dict[str, int | bytes]
KIND = TaskKind[Response]()


@dataclass(frozen=True, slots=True, eq=False, repr=False)
class HttpsTask:
    _scope: TaskScope
    _ticket: str
    _redeem: Callable[[], Response]
    _ready: Callable[[], bool]
    _observe: Callable[[], TaskAuthorization]

    def __repr__(self) -> str:
        return "Task()"


def supports_task_type(descriptor: TaskType) -> bool:
    result = descriptor.type_args[0]
    return isinstance(result, AnyType) or (
        isinstance(result, DictType)
        and isinstance(result.key_type, StringType)
        and isinstance(result.value_type, AnyType)
    )


def start(
    scope: TaskScope,
    request: https_tools.HttpsRequest,
    *,
    subject: str | None = None,
) -> str:
    """Start an already authorized request against its exact pinned identity."""

    def dispatch(checkpoint: Callable[[], None]) -> Response:
        return https_tools.dispatch_prepared(request, checkpoint=checkpoint)

    return scope.start(KIND, request.policy_target, dispatch, subject=subject)


def _begin(
    request: https_tools.HttpsRequest,
    authorize: Callable[[str], None],
    bind: TaskBinder,
    authorize_observation: Callable[[str], TaskAuthorization] | None = None,
) -> HttpsTask:
    target = request.policy_target
    authorize(target)
    scope = active_tasks()
    charge_network(operations=1)
    ticket = start(scope, request)

    redeem, ready, observe = bind_task_access(
        scope, KIND, ticket, target, authorize, bind, checkpoint_execution,
        authorize_observation,
        charge_delivery=lambda response: charge_network(input_bytes=https_tools.response_body_size(response)),
    )
    return HttpsTask(scope, ticket, redeem, ready, observe)


def begin_get(
    url: str,
    peer: str,
    timeout_ms: int = https_tools.DEFAULT_TIMEOUT_MS,
    max_bytes: int = https_tools.MAX_BODY_BYTES,
    *,
    authorize: Callable[[str], None],
    bind: TaskBinder,
    authorize_observation: Callable[[str], TaskAuthorization] | None = None,
) -> HttpsTask:
    return _begin(
        https_tools.prepare_get(url, peer, timeout_ms, max_bytes),
        authorize, bind, authorize_observation,
    )


def begin_post(
    url: str,
    peer: str,
    body: bytes,
    media_type: str = https_tools.DEFAULT_MEDIA_TYPE,
    timeout_ms: int = https_tools.DEFAULT_TIMEOUT_MS,
    max_bytes: int = https_tools.MAX_BODY_BYTES,
    *,
    authorize: Callable[[str], None],
    bind: TaskBinder,
    authorize_observation: Callable[[str], TaskAuthorization] | None = None,
) -> HttpsTask:
    return _begin(
        https_tools.prepare_post(url, peer, body, media_type, timeout_ms, max_bytes),
        authorize,
        bind,
        authorize_observation,
    )


def _require_task(value: object) -> HttpsTask:
    if type(value) is not HttpsTask:
        raise TypeError("Expected an asynchronous HTTPS Task")
    if value._scope is not active_tasks():
        raise ValueError("Task is not active in this run")
    return value


def join(value: object) -> Response:
    return _require_task(value)._redeem()


def cancel(value: object) -> bool:
    task = _require_task(value)
    return task._scope.cancel(KIND, task._ticket)


def exports() -> dict:
    return {"begin_get": begin_get, "begin_post": begin_post, "join": join, "cancel": cancel}
