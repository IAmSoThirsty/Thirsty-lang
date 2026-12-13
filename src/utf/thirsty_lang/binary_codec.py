"""Bounded conversion between exact integers and fixed-width byte fields."""

from typing import Literal

from utf.thirsty_lang.execution import charge_sequence_result, checkpoint_execution

MODULE = "thirst::binary"
MAX_WIDTH = 4096
BYTES_PER_STEP = 256


def _format(order: str, signed: bool) -> Literal["big", "little"]:
    if type(order) is not str or type(signed) is not bool:
        raise TypeError(
            "Binary conversion requires a String byte order and Bool signedness"
        )
    if order == "big":
        return "big"
    if order == "little":
        return "little"
    raise ValueError("Binary byte order must be 'big' or 'little'")


def _charge(width: int) -> None:
    if not 1 <= width <= MAX_WIDTH:
        raise ValueError(f"Binary width must be between 1 and {MAX_WIDTH} bytes")
    for _ in range(0, width, BYTES_PER_STEP):
        checkpoint_execution(step=True)


def encode_int(value: int, width: int, order: str, signed: bool) -> bytes:
    """Encode exactly width bytes with the specified byte order and signedness."""
    if type(value) is not int or type(width) is not int:
        raise TypeError("Binary encoding requires an Int value and width")
    byte_order = _format(order, signed)
    _charge(width)
    upper = 1 << (8 * width - int(signed))
    if not (-upper if signed else 0) <= value < upper:
        raise ValueError("Integer does not fit the requested binary field")
    charge_sequence_result(width)
    encoded = value.to_bytes(width, byte_order, signed=signed)
    checkpoint_execution()
    return encoded


def decode_int(data: bytes, order: str, signed: bool) -> int:
    """Decode all the bytes as one integer using the specified field format."""
    if type(data) is not bytes:
        raise TypeError("Binary decoding requires Bytes")
    byte_order = _format(order, signed)
    _charge(len(data))
    decoded = int.from_bytes(data, byte_order, signed=signed)
    checkpoint_execution()
    return decoded
