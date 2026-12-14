import unittest
from funny_compiler.parser import parse_source
from funny_compiler.semantic import analyze
from funny_compiler.ir import IRGenerator, optimize, build_cfg, format_ir, Const

class IRTests(unittest.TestCase):
    def make_ir(self, source):
        program = parse_source(source)
        analyzer = analyze(program)
        self.assertEqual(analyzer.errors, [])
        return IRGenerator().generate(program)

    def test_constant_propagation_kills_old_value_on_reassignment(self):
        ir = self.make_ir("""
            function f(n: int) returns out: int uses x: int, y: int {
                x = 1; x = n; y = x + 1; out = y;
            }
        """)
        optimize(ir)
        text = format_ir(ir)
        self.assertIn("x = move n", text)
        self.assertIn("bin:+ x, 1", text)
        self.assertNotIn("y = const 2", text)

    def test_constant_folding_and_dce(self):
        ir = self.make_ir("""
            function f() returns out: int uses unused: int {
                unused = 100; temp = 2 + 3; out = temp * 2;
            }
        """)
        optimize(ir)
        text = format_ir(ir)
        self.assertIn("return 10", text)
        self.assertNotIn("unused", text)

    def test_cfg_splits_before_labels(self):
        ir = self.make_ir("""
            function f(n: int) returns out: int uses i: int {
                out = 0; i = 0;
                while (i < n) { out = out + i; i = i + 1; }
            }
        """)
        fn = ir.functions[0]
        cfg = build_cfg(fn.instructions)
        self.assertGreaterEqual(len(cfg), 3)
        self.assertTrue(any(block.instructions[0].op == "label" for block in cfg[1:]))
        for block in cfg:
            for successor in block.successors:
                self.assertTrue(0 <= successor < len(cfg))

if __name__ == "__main__":
    unittest.main()
