import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from funny_compiler.compiler import compile_source, run_compiled, CompileFailure

JAVA_AVAILABLE = shutil.which("java") is not None and shutil.which("javac") is not None

@unittest.skipUnless(JAVA_AVAILABLE, "JDK/JRE не установлены")
class JvmIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.out = Path(self.temp.name)

    def tearDown(self):
        self.temp.cleanup()

    def compile(self, source, name="TestModule"):
        return compile_source(source, source_name=name + ".funny", output_dir=self.out, class_name=name)

    def run_fn(self, result, name, *args):
        proc = run_compiled(result, name, [str(a) for a in args])
        self.assertEqual(proc.returncode, 0, proc.stderr)
        return proc.stdout.strip()

    def test_arithmetic_and_loop(self):
        result = self.compile("""
            function sum_to(n: int) returns out: int uses i: int {
                out = 0; i = 0;
                while (i < n) { out = out + i; i = i + 1; }
            }
            function add(a: int, b: int) returns out: int { out = a + b; }
        """)
        self.assertEqual(self.run_fn(result, "sum_to", 6), "15")
        self.assertEqual(self.run_fn(result, "add", 20, 22), "42")

    def test_if_else_and_boolean(self):
        result = self.compile("""
            function abs_value(x: int) returns out: int {
                if (x < 0) { out = -x; } else { out = x; }
            }
        """)
        self.assertEqual(self.run_fn(result, "abs_value", -9), "9")
        self.assertEqual(self.run_fn(result, "abs_value", 8), "8")

    def test_recursion(self):
        result = self.compile("""
            function fact(n: int) returns out: int {
                if (n <= 1) { out = 1; } else { out = n * fact(n - 1); }
            }
        """)
        self.assertEqual(self.run_fn(result, "fact", 6), "720")

    def test_multiple_return_values(self):
        result = self.compile("""
            function pair(x: int) returns a: int, b: int { a = x + 1; b = x * 2; }
            function total(x: int) returns out: int uses a: int, b: int {
                a, b = pair(x); out = a + b;
            }
        """)
        self.assertEqual(self.run_fn(result, "total", 10), "31")
        harness = self.out / "TupleHarness.java"
        harness.write_text("public class TupleHarness { public static void main(String[] x) { int[] v = TestModule.pair(10); System.out.println(v[0] + \",\" + v[1]); } }", encoding="utf-8")
        subprocess.run(["javac", "-source", "8", "-target", "8", "-cp", str(self.out), "-d", str(self.out), str(harness)], check=True, capture_output=True, text=True)
        p = subprocess.run(["java", "-cp", str(self.out), "TupleHarness"], check=True, capture_output=True, text=True)
        self.assertEqual(p.stdout.strip(), "11,20")

    def test_array_expansion(self):
        result = self.compile("""
            function grow() returns out: int[] uses a: int[] {
                a[0] = 42; a[3] = 17; out = a;
            }
        """)
        self.assertEqual(self.run_fn(result, "grow"), "[42, 0, 0, 17]")

    def test_array_immutability_copy_and_update(self):
        source = """
            function update_copy(a: int[]) returns out: int[] {
                b = a; b[1] = 99; out = b;
            }
            function preserve_original(a: int[]) returns out: int[] {
                b = a; b[1] = 99; out = a;
            }
        """
        result = compile_source(source, source_name="ArrayModule.funny", output_dir=self.out, class_name="ArrayModule")
        harness = self.out / "ArrayHarness.java"
        harness.write_text("""
            public class ArrayHarness {
                public static void main(String[] args) {
                    ImmutableIntArray original = ImmutableIntArray.of(4, 5);
                    System.out.println(ArrayModule.update_copy(original));
                    System.out.println(original);
                    System.out.println(ArrayModule.preserve_original(original));
                    System.out.println(original);
                }
            }
        """, encoding="utf-8")
        subprocess.run(["javac", "-source", "8", "-target", "8", "-cp", str(self.out), "-d", str(self.out), str(harness)], check=True, capture_output=True, text=True)
        p = subprocess.run(["java", "-cp", str(self.out), "ArrayHarness"], check=True, capture_output=True, text=True)
        self.assertEqual(p.stdout.strip().splitlines(), ["[4, 99]", "[4, 5]", "[4, 5]", "[4, 5]"])

    def test_expression_statement_still_executes_potential_exception(self):
        result = self.compile("function check(x: int) returns out: int { x / 0; out = x; }")
        proc = run_compiled(result, "check", ["10"])
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("ArithmeticException", proc.stderr)

    def test_division_by_zero_is_jvm_exception(self):
        result = self.compile("function div(x: int) returns out: int uses zero: int { zero = 0; out = x / zero; }")
        proc = run_compiled(result, "div", ["10"])
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("ArithmeticException", proc.stderr)

    def test_assertion_is_checked_at_runtime(self):
        result = self.compile("function check(x: int) returns out: int { assert x > 0; out = x; }")
        proc = run_compiled(result, "check", ["0"])
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("AssertionError", proc.stderr)

    def test_array_read_out_of_bounds_is_runtime_exception(self):
        result = self.compile("function read(a: int[]) returns out: int { out = a[2]; }")
        proc = run_compiled(result, "read", ["1,2"])
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("ArrayIndexOutOfBoundsException", proc.stderr)

    def test_negative_array_index_is_jvm_exception(self):
        result = self.compile("function grow() returns out: int[] uses a: int[] { a[-1] = 7; out = a; }")
        proc = run_compiled(result, "grow", [])
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("ArrayIndexOutOfBoundsException", proc.stderr)


    def test_array_argument_cli_and_index_read(self):
        result = self.compile("""
            function sum_array(a: int[]) returns out: int uses i: int {
                out = 0; i = 0;
                while (i < length(a)) { out = out + a[i]; i = i + 1; }
            }
        """)
        self.assertEqual(self.run_fn(result, "sum_array", "1,2,3,4"), "10")

    def test_quantified_ghost_formula_is_not_lowered_as_runtime_code(self):
        result = self.compile("""
            has_larger(x: int) => exists(k: int | k > x);
            function identity(x: int) requires has_larger(x) returns out: int {
                out = x;
            }
        """)
        self.assertEqual(self.run_fn(result, "identity", 7), "7")
        proc = subprocess.run(["javap", "-classpath", str(self.out), "-p", "TestModule"], capture_output=True, text=True)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertNotIn("has_larger", proc.stdout)

    def test_formula_is_emitted_as_static_boolean_method(self):
        result = self.compile("""
            is_positive(n: int) => n > 0;
            function check(n: int) returns out: int { assert is_positive(n); out = n; }
        """)
        self.assertEqual(self.run_fn(result, "check", 12), "12")
        proc = subprocess.run(["javap", "-classpath", str(self.out), "-p", "-s", "TestModule"], capture_output=True, text=True)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("public static boolean is_positive(int)", proc.stdout)

    def test_explicit_return_and_boolean_result(self):
        result = self.compile("""
            function sign(x: int) returns out: int {
                if (x >= 0) { return x; } else { return -1; }
            }
            function equal(a: int, b: int) returns r: bool { r = a == b; }
            function negate(flag: bool) returns r: bool { r = not flag; }
        """)
        self.assertEqual(self.run_fn(result, "sign", 5), "5")
        self.assertEqual(self.run_fn(result, "sign", -5), "-1")
        self.assertEqual(self.run_fn(result, "equal", 4, 4), "true")
        self.assertEqual(self.run_fn(result, "negate", "true"), "false")
        bad_bool = run_compiled(result, "negate", ["yes"])
        self.assertNotEqual(bad_bool.returncode, 0)
        self.assertIn("must be true or false", bad_bool.stderr)

    def test_public_final_class_and_method_abi(self):
        result = self.compile("""
            function scalar(x: int) returns y: int { y = x; }
            function array(a: int[]) returns b: int[] { b = a; }
            function pair(x: int) returns a: int, b: int { a=x; b=x; }
        """)
        proc = subprocess.run(["javap", "-classpath", str(self.out), "-p", "-s", "TestModule"], capture_output=True, text=True)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("public final class TestModule", proc.stdout)
        self.assertIn("public static int scalar(int)", proc.stdout)
        self.assertIn("descriptor: (I)I", proc.stdout)
        self.assertIn("public static ImmutableIntArray array(ImmutableIntArray)", proc.stdout)
        self.assertIn("descriptor: (LImmutableIntArray;)LImmutableIntArray;", proc.stdout)
        self.assertIn("public static int[] pair(int)", proc.stdout)
        self.assertIn("descriptor: (I)[I", proc.stdout)
        self.assertFalse((self.out / "TestModule.java").exists(), "модуль должен генерироваться напрямую в class-файл")


    def test_logical_operators_short_circuit(self):
        result = self.compile("""
            function safe_and() returns out: bool { out = false and (1 / 0 == 0); }
            function safe_or() returns out: bool { out = true or (1 / 0 == 0); }
            function implication() returns out: bool { out = false -> (1 / 0 == 0); }
        """)
        self.assertEqual(self.run_fn(result, "safe_and"), "false")
        self.assertEqual(self.run_fn(result, "safe_or"), "true")
        self.assertEqual(self.run_fn(result, "implication"), "true")

    def test_int32_overflow_matches_jvm(self):
        result = self.compile("function wrap() returns out: int { out = 2147483647 + 1; }")
        self.assertEqual(self.run_fn(result, "wrap"), "-2147483648")

    def test_minimum_int_literal_is_supported(self):
        result = self.compile("function min_value() returns out: int { out = -2147483648; }")
        self.assertEqual(self.run_fn(result, "min_value"), "-2147483648")


    def test_ldc_w_and_wide_local_slots(self):
        declarations = "\n".join(f"v{i} = x;" for i in range(260))
        additions = "\n".join(f"acc = acc + {100000 + i};" for i in range(270))
        source = f"""
            function wide(x: int) returns out: int uses acc: int {{
                {declarations}
                acc = v259;
                {additions}
                out = acc;
            }}
        """
        result = self.compile(source)
        self.assertEqual(self.run_fn(result, "wide", 5), str(5 + sum(range(100000, 100270))))

    def test_void_function_return_in_one_branch(self):
        result = self.compile("""
            function maybe_stop(x: int) uses y: int {
                if (x > 0) { return; }
                y = 12;
            }
        """)
        proc = run_compiled(result, "maybe_stop", ["1"])
        self.assertEqual(proc.returncode, 0, proc.stderr)
        proc = run_compiled(result, "maybe_stop", ["0"])
        self.assertEqual(proc.returncode, 0, proc.stderr)

    def test_semantic_failure_stops_before_class_generation(self):
        with self.assertRaises(CompileFailure):
            self.compile("function bad(a: int) returns out: int { a = 9; out = a; }", "Bad")
        self.assertFalse((self.out / "Bad.class").exists())

if __name__ == "__main__":
    unittest.main()
