"""Run-wide accounting for admitted network operations and delivered payloads."""

DEFAULT_MAX_NETWORK_OPERATIONS = 256
DEFAULT_MAX_NETWORK_INPUT_BYTES = 16 * 1024 * 1024
NETWORK_OPERATIONS_ENV = "THIRSTY_JS_MAX_NETWORK_OPERATIONS"
NETWORK_INPUT_ENV = "THIRSTY_JS_MAX_NETWORK_INPUT_BYTES"
NETWORK_OPERATIONS_LIMIT_ERROR = "network operation limit exceeded"
NETWORK_INPUT_LIMIT_ERROR = "network input byte limit exceeded"


class NetworkBudgetExceeded(RuntimeError):
    """A run cannot admit an operation or payload beyond its allowance."""


class NetworkBudget:
    """A serial run owner spends each allowance before dispatch or delivery."""

    def __init__(self, operations: int, input_bytes: int) -> None:
        self._max_operations = self._limit(operations)
        self._max_input_bytes = self._limit(input_bytes)
        self._operations = 0
        self._input_bytes = 0
        self._reason: str | None = None

    @staticmethod
    def _limit(value: int) -> int:
        if type(value) is not int or not 0 <= value < 2**63:
            raise ValueError("Network limits must be nonnegative signed 64-bit Ints")
        return value

    def restrict(self, operations: int, input_bytes: int) -> None:
        """Join a narrower host allowance while retaining previous charges."""
        operations = self._limit(operations)
        input_bytes = self._limit(input_bytes)
        self._max_operations = min(self._max_operations, operations)
        self._max_input_bytes = min(self._max_input_bytes, input_bytes)
        self.spend()

    def spend(self, *, operations: int = 0, input_bytes: int = 0) -> None:
        operations = self._operations + self._limit(operations)
        input_bytes = self._input_bytes + self._limit(input_bytes)
        if self._reason is None:
            if operations > self._max_operations:
                self._reason = NETWORK_OPERATIONS_LIMIT_ERROR
            elif input_bytes > self._max_input_bytes:
                self._reason = NETWORK_INPUT_LIMIT_ERROR
        if self._reason is not None:
            raise NetworkBudgetExceeded(self._reason)
        self._operations, self._input_bytes = operations, input_bytes
