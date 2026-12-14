import unittest
from funny_compiler.lexer import tokenize, LexError
from funny_compiler.parser import parse_source
from funny_compiler.ast import FunctionDef, Assign, CallExpr

class LexerTests(unittest.TestCase):
    def test_keywords_operators_and_positions(self):
        tokens = tokenize("function f() {\n  x = 12; // comment\n}")
        self.assertEqual(tokens[0].kind, "FUNCTION")
        x = next(t for t in tokens if t.value == "x")
        self.assertEqual((x.line, x.column), (2, 3))
        self.assertEqual(next(t for t in tokens if t.value == "12").kind, "INT")

    def test_invalid_character_has_exact_position(self):
        with self.assertRaises(LexError) as ctx:
            tokenize("x = 1;\n  @")
        self.assertIn("2:3", str(ctx.exception))

    def test_non_ascii_identifier_character_is_a_lexical_error(self):
        with self.assertRaises(LexError) as ctx:
            tokenize("x = 1;\nя")
        self.assertIn("2:1", str(ctx.exception))

class ParserTests(unittest.TestCase):
    def test_array_write_is_desugared(self):
        program = parse_source("function f(a: int[]) returns r: int[] { a[2] = 9; r = a; }")
        fn = program.declarations[0]
        self.assertIsInstance(fn, FunctionDef)
        stmt = fn.body.statements[0]
        self.assertIsInstance(stmt, Assign)
        self.assertIsInstance(stmt.value, CallExpr)
        self.assertEqual(stmt.value.name, "__array_update__")

    def test_tuple_assignment_is_parsed(self):
        program = parse_source("function f(x: int) returns a: int, b: int { a = x; b = x; }\nfunction g(x: int) returns r: int uses a: int, b: int { a, b = f(x); r = a+b; }")
        self.assertEqual(len(program.declarations), 2)
        self.assertEqual(type(program.declarations[1].body.statements[0]).__name__, "TupleAssign")

    def test_missing_semicolon_fails(self):
        with self.assertRaises(Exception):
            parse_source("function f() returns x: int { x = 1 }")

if __name__ == "__main__":
    unittest.main()
