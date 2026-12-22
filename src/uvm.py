"""Assembler and interpreter for the educational virtual machine."""

from __future__ import annotations

import argparse
import csv
import json
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

OP_LOAD, OP_READ, OP_WRITE, OP_ROL = 7, 4, 6, 3
REG_COUNT, MEMORY_SIZE = 32, 1 << 15
WORD_MASK = (1 << 32) - 1


class UVMError(Exception):
    """An input or virtual-machine error suitable for the command line."""


@dataclass(frozen=True)
class Instruction:
    """Validated instruction fields in their human-readable form."""

    op: str
    fields: dict[str, int]

    def as_dict(self) -> dict[str, Any]:
        """Return fields in the documented output shape."""
        return {"command": self.op, **self.fields}


def require_int(value: Any, name: str, bits: int) -> int:
    """Validate an unsigned integer field of the requested width."""
    if isinstance(value, bool) or not isinstance(value, int):
        raise UVMError(
            f"Поле {name}: требуется целое число."
        )
    maximum = (1 << bits) - 1
    if not 0 <= value <= maximum:
        message = (
            f"Поле {name}: допустимы значения от 0 "
            f"до {maximum}."
        )
        raise UVMError(message)
    return value


def parse_program(path: Path) -> list[Instruction]:
    """Read a JSON-compatible YAML program and validate its instructions."""
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise UVMError(
            f"Файл программы не найден: {path}"
        ) from exc
    except json.JSONDecodeError as exc:
        message = (
            "Некорректный YAML (JSON-подмножество), "
            f"строка {exc.lineno}."
        )
        raise UVMError(message) from exc
    if not isinstance(raw, list):
        raise UVMError("Корень YAML должен быть " "списком команд.")
    specs = {
        "load": (("value", 29), ("dst", 5)),
        "read": (("address_reg", 5), ("dst", 5)),
        "write": (("src", 5), ("address_reg", 5)),
        "rol": (("address", 15), ("src", 5), ("dst", 5)),
    }
    return [
        parse_instruction(row, index, specs)
        for index, row in enumerate(raw, 1)
    ]


def parse_instruction(
    row: Any, index: int, specs: dict[str, tuple[tuple[str, int], ...]]
) -> Instruction:
    """Validate one YAML command and return its intermediate object."""
    if not isinstance(row, dict) or not isinstance(row.get("op"), str):
        raise UVMError(
            f"Команда {index}: ожидался объект с полем op."
        )
    op = row["op"].lower()
    if op not in specs:
        raise UVMError(
            f"Команда {index}: неизвестная операция {op!r}."
        )
    expected = {"op", *(name for name, _ in specs[op])}
    if set(row) != expected:
        raise UVMError(
            f"Команда {index}: поля должны быть {sorted(expected)}."
        )
    fields = {
        name: require_int(row[name], name, bits)
        for name, bits in specs[op]
    }
    return Instruction(op, fields)


def encode_instruction(inst: Instruction) -> bytes:
    """Encode one instruction using the bit layout from the specification."""
    f = inst.fields
    if inst.op == "load":
        value, size = OP_LOAD | (f["value"] << 3) | (f["dst"] << 32), 5
    elif inst.op == "read":
        value = OP_READ | (f["address_reg"] << 3) | (f["dst"] << 8)
        size = 2
    elif inst.op == "write":
        value = OP_WRITE | (f["src"] << 3) | (f["address_reg"] << 8)
        size = 2
    else:
        value = (OP_ROL | (f["address"] << 3) | (f["src"] << 18)
                 | (f["dst"] << 23))
        size = 4
    return value.to_bytes(size, "little")


def assemble(instructions: list[Instruction]) -> bytes:
    """Translate a program into its concatenated machine-code bytes."""
    return b"".join(encode_instruction(item) for item in instructions)


def disassemble_one(data: bytes, offset: int) -> tuple[Instruction, int]:
    """Decode one instruction and return it with the next byte offset."""
    if offset >= len(data):
        raise UVMError(
            "Ожидалась команда за концом "
            "бинарного файла."
        )
    opcode = data[offset] & 7
    sizes = {OP_LOAD: 5, OP_READ: 2, OP_WRITE: 2, OP_ROL: 4}
    if opcode not in sizes:
        message = (f"Неизвестный код операции {opcode} "
                   f"по смещению {offset}.")
        raise UVMError(message)
    size = sizes[opcode]
    if offset + size > len(data):
        message = f"Обрезанная команда по смещению {offset}."
        raise UVMError(message)
    value = int.from_bytes(data[offset:offset + size], "little")
    if opcode == OP_LOAD:
        inst = Instruction("load", {"value": (value >> 3) & 0x1FFFFFFF,
                                     "dst": (value >> 32) & 31})
    elif opcode == OP_READ:
        inst = Instruction("read", {"address_reg": (value >> 3) & 31,
                                     "dst": (value >> 8) & 31})
    elif opcode == OP_WRITE:
        inst = Instruction("write", {"src": (value >> 3) & 31,
                                      "address_reg": (value >> 8) & 31})
    else:
        inst = Instruction("rol", {"address": (value >> 3) & 0x7FFF,
                                    "src": (value >> 18) & 31,
                                    "dst": (value >> 23) & 31})
    return inst, offset + size


def decode(data: bytes) -> list[Instruction]:
    """Decode the complete binary program into instruction objects."""
    program, offset = [], 0
    while offset < len(data):
        inst, offset = disassemble_one(data, offset)
        program.append(inst)
    return program


def check_address(address: int, pc: int) -> None:
    """Reject addresses outside the 15-bit data memory."""
    if not 0 <= address < MEMORY_SIZE:
        message = (f"Недопустимый адрес {address} при "
                   f"выполнении команды {pc}.")
        raise UVMError(message)


def execute(data: bytes) -> list[int]:
    """Run machine code and return the final data memory image."""
    program = decode(data)
    registers, memory = [0] * REG_COUNT, [0] * MEMORY_SIZE
    for pc, inst in enumerate(program):
        f = inst.fields
        if inst.op == "load":
            registers[f["dst"]] = f["value"] & WORD_MASK
        elif inst.op == "read":
            address = registers[f["address_reg"]]
            check_address(address, pc)
            registers[f["dst"]] = memory[address]
        elif inst.op == "write":
            address = registers[f["address_reg"]]
            check_address(address, pc)
            memory[address] = registers[f["src"]] & WORD_MASK
        else:
            address = f["address"]
            check_address(address, pc)
            shift = memory[address] & 31
            value = registers[f["src"]] & WORD_MASK
            if shift:
                value = ((value << shift) | (value >> (32 - shift))) & WORD_MASK
            registers[f["dst"]] = value
    return memory


def write_dump(memory: list[int], path: Path, start: int, end: int) -> None:
    """Write an inclusive address range as a two-column CSV memory dump."""
    if not 0 <= start <= end < len(memory):
        maximum = len(memory) - 1
        raise UVMError(
            f"Диапазон дампа должен быть "
            f"внутри 0..{maximum}."
        )
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(["address", "value"])
        writer.writerows((address, memory[address])
                         for address in range(start, end + 1))


def print_ir(instructions: list[Instruction]) -> None:
    """Print operation fields in the specification's A/B/C/D notation."""
    for index, item in enumerate(instructions):
        fields = item.fields
        if item.op == "load":
            values = (7, fields["value"], fields["dst"])
        elif item.op == "read":
            values = (4, fields["address_reg"], fields["dst"])
        elif item.op == "write":
            values = (6, fields["src"], fields["address_reg"])
        else:
            values = (3, fields["address"], fields["src"], fields["dst"])
        labels = ("A", "B", "C", "D")
        fields_text = ", ".join(
            f"{labels[pos]}={value}" for pos, value in enumerate(values)
        )
        print(f"{index}: {item.op} ({fields_text})")


def print_bytes(data: bytes) -> None:
    """Print machine code in the byte format used in the specification."""
    print(", ".join(f"0x{byte:02X}" for byte in data))


def command_assemble(args: argparse.Namespace) -> int:
    """Assemble a YAML source file into a binary file."""
    instructions = parse_program(Path(args.source))
    data = assemble(instructions)
    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_bytes(data)
    if args.test:
        print_ir(instructions)
        print_bytes(data)
    print(f"Размер двоичного файла: {len(data)} байт")
    return 0


def command_run(args: argparse.Namespace) -> int:
    """Execute a binary program and write its requested CSV memory range."""
    try:
        data = Path(args.binary).read_bytes()
    except FileNotFoundError as exc:
        raise UVMError(
            f"Бинарный файл не найден: {args.binary}"
        ) from exc
    memory = execute(data)
    write_dump(memory, Path(args.dump), args.start, args.end)
    print(f"Дамп памяти записан: {args.dump}")
    return 0


def make_parser() -> argparse.ArgumentParser:
    """Build the assembler and interpreter command-line interface."""
    description = "Ассемблер и интерпретатор УВМ"
    parser = argparse.ArgumentParser(description=description)
    commands = parser.add_subparsers(dest="command", required=True)
    assembler = commands.add_parser(
        "assemble", help="ассемблировать YAML"
    )
    assembler.add_argument("source", help="исходный YAML-файл")
    assembler.add_argument(
        "output", help="путь к бинарному файлу"
    )
    assembler.add_argument(
        "--test", action="store_true", help="показать IR и байты"
    )
    assembler.set_defaults(handler=command_assemble)
    runner = commands.add_parser(
        "run", help="исполнить бинарную программу"
    )
    runner.add_argument(
        "binary", help="бинарный файл программы"
    )
    runner.add_argument("dump", help="путь CSV-дампа")
    runner.add_argument("--range", nargs=2, type=int, required=True,
                        metavar=("START", "END"),
                        help="диапазон адресов")
    runner.set_defaults(handler=command_run)
    return parser


def main(argv: list[str] | None = None) -> int:
    """Run the selected CLI command and report predictable input errors."""
    parser = make_parser()
    args = parser.parse_args(argv)
    if args.command == "run":
        args.start, args.end = args.range
    try:
        return args.handler(args)
    except (UVMError, OSError) as exc:
        print(f"Ошибка: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
