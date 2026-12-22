"""Tests for the UVM assembler and interpreter."""

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
import uvm


class EncodingTests(unittest.TestCase):
    """Check specification encodings and decode round trips."""

    def test_specification_bytes(self):
        """Match every byte sequence printed in variant 25."""
        cases = [
            ("load", {"value": 45, "dst": 0}, bytes.fromhex("6f01000000")),
            ("read", {"address_reg": 9, "dst": 1}, bytes.fromhex("4c01")),
            ("write", {"src": 31, "address_reg": 23}, bytes.fromhex("fe17")),
            ("rol", {"address": 762, "src": 12, "dst": 13},
             bytes.fromhex("d317b006")),
        ]
        for op, fields, expected in cases:
            with self.subTest(op=op):
                inst = uvm.Instruction(op, fields)
                self.assertEqual(uvm.encode_instruction(inst), expected)
                self.assertEqual(uvm.decode(expected), [inst])

    def test_rejects_bad_fields_and_truncated_code(self):
        """Reject values that cannot fit the specified fields."""
        with self.assertRaises(uvm.UVMError):
            uvm.require_int(32, "dst", 5)
        with self.assertRaises(uvm.UVMError):
            uvm.decode(bytes.fromhex("6f01"))


class ExecutionTests(unittest.TestCase):
    """Check memory operations, rotation, and CSV output."""

    def test_copy_array_program(self):
        """Copy ten initialized cells into a distinct destination range."""
        rows = []
        for index, value in enumerate(range(11, 21)):
            rows.extend([
                uvm.Instruction("load", {"value": value, "dst": 1}),
                uvm.Instruction("load", {"value": 100 + index, "dst": 2}),
                uvm.Instruction("write", {"src": 1, "address_reg": 2}),
                uvm.Instruction("load", {"value": 100 + index, "dst": 2}),
                uvm.Instruction("read", {"address_reg": 2, "dst": 3}),
                uvm.Instruction("load", {"value": 200 + index, "dst": 2}),
                uvm.Instruction("write", {"src": 3, "address_reg": 2}),
            ])
        memory = uvm.execute(uvm.assemble(rows))
        self.assertEqual(memory[200:210], list(range(11, 21)))

    def test_rotate_left_and_csv_dump(self):
        """Rotate with count in memory and write the requested CSV range."""
        program = [
            uvm.Instruction("load", {"value": 0x10000001, "dst": 1}),
            uvm.Instruction("load", {"value": 1, "dst": 2}),
            uvm.Instruction("write", {"src": 2, "address_reg": 2}),
            uvm.Instruction("rol", {"address": 1, "src": 1, "dst": 3}),
            uvm.Instruction("load", {"value": 9, "dst": 2}),
            uvm.Instruction("write", {"src": 3, "address_reg": 2}),
        ]
        memory = uvm.execute(uvm.assemble(program))
        self.assertEqual(memory[9], 0x20000002)
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "dump.csv"
            uvm.write_dump(memory, path, 9, 9)
            self.assertEqual(path.read_text(), "address,value\n9,536870914\n")


if __name__ == "__main__":
    unittest.main()
