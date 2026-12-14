import unittest
from funny_compiler.parser import parse_source
from funny_compiler.semantic import analyze

class SemanticTests(unittest.TestCase):
    def errors(self, source):
        return analyze(parse_source(source)).errors

    def test_local_type_inference(self):
        src = "function f(n: int) returns out: int { tmp = n * 2; out = tmp + 1; }"
        p = parse_source(src); a = analyze(p)
        self.assertEqual(a.errors, [])
        self.assertEqual(p.declarations[0].locals["tmp"], "int")

    def test_undefined_variable_is_diagnostic_not_crash(self):
        errors = self.errors("function f() returns out: int { out = missing + 1; }")
        self.assertTrue(any("необъявленной переменной 'missing'" in str(e) for e in errors))

    def test_parameter_cannot_be_reassigned(self):
        errors = self.errors("function f(a: int) returns out: int { a = 10; out = a; }")
        self.assertTrue(any("нельзя изменять параметр функции 'a'" in str(e) for e in errors))

    def test_array_parameter_cannot_be_updated(self):
        errors = self.errors("function f(a: int[]) returns out: int[] { a[0] = 10; out = a; }")
        self.assertTrue(any("нельзя изменять параметр функции 'a'" in str(e) for e in errors))

    def test_type_mismatch_is_reported(self):
        errors = self.errors("function f() returns out: int { out = true; }")
        self.assertTrue(any("несовместимый тип присваивания" in str(e) for e in errors))

    def test_tuple_arity_is_checked(self):
        src = "function pair(x: int) returns a: int, b: int { a=x; b=x; }\nfunction g(x: int) returns r: int uses a: int { a = pair(x); r = a; }"
        errors = self.errors(src)
        self.assertTrue(any("возвращает кортеж" in str(e) for e in errors))


    def test_integer_literal_outside_jvm_int_range(self):
        errors = self.errors("function f() returns out: int { out = 2147483648; }")
        self.assertTrue(any("выходит за диапазон JVM int" in str(e) for e in errors))

    def test_parameters_and_returns_require_explicit_types(self):
        errors = self.errors("function f(a) returns out { out = a; }")
        messages = "\n".join(str(e) for e in errors)
        self.assertIn("параметр 'a' должен иметь явный тип", messages)
        self.assertIn("возвращаемая переменная 'out' должна иметь явный тип", messages)

    def test_uses_variables_require_explicit_types(self):
        errors = self.errors("function f() returns out: int uses temp { temp = 2; out = temp; }")
        self.assertTrue(any("переменная uses 'temp' должна иметь явный тип" in str(e) for e in errors))

    def test_duplicate_formula_parameters_are_reported(self):
        errors = self.errors("same(x: int, x: int) => x > 0;")
        self.assertTrue(any("повторный параметр формулы 'x'" in str(e) for e in errors))

    def test_valid_tuple_call(self):
        src = "function pair(x: int) returns a: int, b: int { a=x; b=x; }\nfunction g(x: int) returns r: int uses a: int, b: int { a, b = pair(x); r = a+b; }"
        self.assertEqual(self.errors(src), [])

if __name__ == "__main__":
    unittest.main()
