from __future__ import annotations
from dataclasses import dataclass
from .ast import *

@dataclass(frozen=True)
class FunctionInfo:
    name: str
    params: tuple[str, ...]
    returns: tuple[str, ...]
    is_formula: bool = False

class SemanticError(Exception):
    def __init__(self, message: str, line: int, column: int):
        super().__init__(f"Семантическая ошибка ({line}:{column}): {message}")
        self.message, self.line, self.column = message, line, column

class SemanticAnalyzer:
    def __init__(self):
        self.errors: list[SemanticError] = []
        self.functions: dict[str, FunctionInfo] = {}
        self.types: dict[str, dict[str, str]] = {}
        self.current: FunctionDef | None = None
        self.mutable: set[str] = set()
        self.parameters: set[str] = set()
        self.ghost_functions: set[str] = set()

    def error(self, node: Node, message: str) -> None:
        self.errors.append(SemanticError(message, getattr(node, "line", 1), getattr(node, "column", 1)))

    def analyze(self, program: Program) -> list[SemanticError]:
        for decl in program.declarations:
            if isinstance(decl, FunctionDef):
                if decl.name in self.functions:
                    self.error(decl, f"повторное объявление функции '{decl.name}'")
                    continue
                if any(p.type_name is None for p in decl.params):
                    for p in decl.params:
                        if p.type_name is None:
                            self.error(p, f"параметр '{p.name}' должен иметь явный тип")
                if any(r.type_name is None for r in decl.returns):
                    for r in decl.returns:
                        if r.type_name is None:
                            self.error(r, f"возвращаемая переменная '{r.name}' должна иметь явный тип")
                for local in decl.uses:
                    if local.type_name is None:
                        self.error(local, f"переменная uses '{local.name}' должна иметь явный тип")
                self.functions[decl.name] = FunctionInfo(
                    decl.name,
                    tuple(p.type_name or "int" for p in decl.params),
                    tuple(r.type_name or "int" for r in decl.returns),
                )
            elif isinstance(decl, FormulaDef):
                self.ghost_functions.add(decl.name)
                if decl.name in self.functions:
                    self.error(decl, f"повторное объявление функции или формулы '{decl.name}'")
                    continue
                formula_params = []
                seen_params = set()
                for p in decl.params:
                    if p.type_name is None:
                        self.error(p, f"параметр формулы '{p.name}' должен иметь явный тип")
                    if p.name in seen_params:
                        self.error(p, f"повторный параметр формулы '{p.name}'")
                    seen_params.add(p.name)
                    formula_params.append(p.type_name or "int")
                self.functions[decl.name] = FunctionInfo(
                    decl.name, tuple(formula_params), ("bool",), True
                )

        for decl in program.declarations:
            if isinstance(decl, FunctionDef):
                self._analyze_function(decl)
            elif isinstance(decl, FormulaDef):
                scope = {}
                for p in decl.params:
                    scope.setdefault(p.name, p.type_name or "int")
                actual = self._expr_type(decl.predicate, scope)
                self._expect(decl.predicate, actual, "bool", "предикат формулы должен иметь тип bool")
        return self.errors

    def _declare(self, node: Node, name: str, type_name: str, mutable: bool, *, allow_same=False) -> None:
        assert self.current is not None
        scope = self.types[self.current.name]
        if name in scope and not allow_same:
            self.error(node, f"повторное объявление переменной '{name}'")
            return
        scope[name] = type_name
        self.current.locals[name] = type_name
        if mutable:
            self.mutable.add(name)

    def _analyze_function(self, fn: FunctionDef) -> None:
        self.current = fn
        self.types[fn.name] = {}
        self.mutable = set()
        self.parameters = {p.name for p in fn.params}
        fn.param_names = set(self.parameters)
        fn.locals = {}

        for p in fn.params:
            typ = p.type_name or "int"
            if p.name in self.types[fn.name]:
                self.error(p, f"повторный параметр '{p.name}'")
            else:
                self.types[fn.name][p.name] = typ

        for group, label in ((fn.uses, "uses"), (fn.returns, "returns")):
            for decl in group:
                typ = decl.type_name or "int"
                if decl.name in self.types[fn.name]:
                    self.error(decl, f"переменная '{decl.name}' повторно объявлена (секция {label})")
                else:
                    self._declare(decl, decl.name, typ, True)

        if fn.requires is not None:
            self._expect(fn.requires, self._expr_type(fn.requires, self.types[fn.name]), "bool", "requires должен иметь тип bool")
        if fn.ensures is not None:
            self._expect(fn.ensures, self._expr_type(fn.ensures, self.types[fn.name]), "bool", "ensures должен иметь тип bool")

        self._block(fn.body, self.types[fn.name])

        if len(fn.returns) > 1:
            for ret in fn.returns:
                if ret.type_name != "int":
                    self.error(ret, "множественный возврат по обязательному ABI поддерживает только int-компоненты")

        self.current = None

    def _block(self, block: Block, scope: dict[str, str]) -> None:
        for stmt in block.statements:
            self._statement(stmt, scope)

    def _statement(self, stmt, scope: dict[str, str]) -> None:
        if isinstance(stmt, Assign):
            if stmt.name in self.parameters:
                self.error(stmt, f"нельзя изменять параметр функции '{stmt.name}'")
            value_type = self._expr_type(stmt.value, scope)
            if isinstance(value_type, list):
                self.error(stmt, "результат с несколькими значениями можно присваивать только через список целей")
                return
            if stmt.name in scope:
                self._expect(stmt, value_type, scope[stmt.name], f"несовместимый тип присваивания переменной '{stmt.name}'")
            else:
                self._declare(stmt, stmt.name, value_type, True)
        elif isinstance(stmt, TupleAssign):
            if stmt.call is None:
                self.error(stmt, "отсутствует вызов для множественного присваивания")
                return
            result_types = self._call_type(stmt.call, scope, allow_tuple=True)
            if not isinstance(result_types, list):
                self.error(stmt, "функция должна возвращать несколько значений для множественного присваивания")
                return
            if len(stmt.names) != len(result_types):
                self.error(stmt, f"число целей ({len(stmt.names)}) не совпадает с числом возвращаемых значений ({len(result_types)})")
            for i, name in enumerate(stmt.names):
                if name in self.parameters:
                    self.error(stmt, f"нельзя изменять параметр функции '{name}'")
                    continue
                typ = result_types[i] if i < len(result_types) else "int"
                if name in scope:
                    self._expect(stmt, typ, scope[name], f"несовместимый тип присваивания переменной '{name}'")
                else:
                    self._declare(stmt, name, typ, True)
        elif isinstance(stmt, IfStmt):
            self._expect(stmt.condition, self._expr_type(stmt.condition, scope), "bool", "условие if должно иметь тип bool")
            self._block(stmt.then_block, scope)
            if isinstance(stmt.else_branch, Block): self._block(stmt.else_branch, scope)
            elif isinstance(stmt.else_branch, IfStmt): self._statement(stmt.else_branch, scope)
        elif isinstance(stmt, WhileStmt):
            self._expect(stmt.condition, self._expr_type(stmt.condition, scope), "bool", "условие while должно иметь тип bool")
            if stmt.invariant is not None:
                self._expect(stmt.invariant, self._expr_type(stmt.invariant, scope), "bool", "инвариант while должен иметь тип bool")
            self._block(stmt.body, scope)
        elif isinstance(stmt, AssertStmt):
            self._expect(stmt.condition, self._expr_type(stmt.condition, scope), "bool", "assert должен иметь тип bool")
        elif isinstance(stmt, AssumeStmt):
            self._expect(stmt.condition, self._expr_type(stmt.condition, scope), "bool", "assume должен иметь тип bool")
        elif isinstance(stmt, ReturnStmt):
            expected = [r.type_name or "int" for r in self.current.returns]
            if stmt.expression is None:
                if expected:
                    self.error(stmt, "return без значения недопустим для функции с returns")
            else:
                got = self._expr_type(stmt.expression, scope)
                if len(expected) != 1:
                    self.error(stmt, "явный return expr поддерживается только функцией с одним возвращаемым значением")
                elif isinstance(got, list):
                    self.error(stmt, "нельзя вернуть кортеж как скалярное выражение")
                else:
                    self._expect(stmt, got, expected[0], "тип возвращаемого выражения не совпадает с returns")
        elif isinstance(stmt, (Literal, Identifier, BinaryOp, UnaryOp, CallExpr, ArrayAccess, Quantifier)):
            self._expr_type(stmt, scope)
        else:
            self.error(stmt, f"неподдерживаемая инструкция {type(stmt).__name__}")

    def _expect(self, node: Node, actual: str | list[str], expected: str, message: str) -> None:
        if isinstance(actual, list) or actual != expected:
            self.error(node, f"{message}: ожидался {expected}, получен {self._type_name(actual)}")

    @staticmethod
    def _type_name(typ: str | list[str]) -> str:
        return "(" + ", ".join(typ) + ")" if isinstance(typ, list) else typ

    def _expr_type(self, expr, scope: dict[str, str]) -> str | list[str]:
        if isinstance(expr, Literal):
            if isinstance(expr.value, bool):
                return "bool"
            if expr.value < -2147483648 or expr.value > 2147483647:
                self.error(expr, "целочисленный литерал выходит за диапазон JVM int")
            return "int"
        if isinstance(expr, Identifier):
            typ = scope.get(expr.name)
            if typ is None:
                self.error(expr, f"использование необъявленной переменной '{expr.name}'")
                return "int"
            return typ
        if isinstance(expr, ArrayAccess):
            arr = self._expr_type(expr.array, scope)
            idx = self._expr_type(expr.index, scope)
            self._expect(expr.index, idx, "int", "индекс массива должен иметь тип int")
            if arr != "int[]":
                self.error(expr, f"индексировать можно только int[], получен {self._type_name(arr)}")
            return "int"
        if isinstance(expr, UnaryOp):
            if (expr.op == "-" and isinstance(expr.operand, Literal)
                    and type(expr.operand.value) is int and expr.operand.value == 2147483648):
                return "int"
            operand = self._expr_type(expr.operand, scope)
            expected = "bool" if expr.op == "not" else "int"
            self._expect(expr, operand, expected, f"оператор '{expr.op}' применим к {expected}")
            return expected
        if isinstance(expr, BinaryOp):
            left = self._expr_type(expr.left, scope)
            right = self._expr_type(expr.right, scope)
            op = expr.op
            if op in ("+", "-", "*", "/"):
                self._expect(expr.left, left, "int", f"левый операнд '{op}' должен быть int")
                self._expect(expr.right, right, "int", f"правый операнд '{op}' должен быть int")
                return "int"
            if op in ("<", ">", "<=", ">="):
                self._expect(expr.left, left, "int", f"левый операнд '{op}' должен быть int")
                self._expect(expr.right, right, "int", f"правый операнд '{op}' должен быть int")
                return "bool"
            if op in ("==", "!="):
                if isinstance(left, list) or isinstance(right, list) or left != right or left == "int[]":
                    self.error(expr, f"операнды '{op}' должны иметь одинаковый скалярный тип")
                return "bool"
            if op in ("and", "or", "->", "=>"):
                self._expect(expr.left, left, "bool", f"левый операнд '{op}' должен быть bool")
                self._expect(expr.right, right, "bool", f"правый операнд '{op}' должен быть bool")
                return "bool"
            self.error(expr, f"неизвестный бинарный оператор '{op}'")
            return "int"
        if isinstance(expr, Quantifier):
            q_scope = dict(scope)
            q_scope[expr.variable.name] = expr.variable.type_name or "int"
            self._expect(expr.predicate, self._expr_type(expr.predicate, q_scope), "bool", "предикат квантора должен быть bool")
            return "bool"
        if isinstance(expr, CallExpr):
            return self._call_type(expr, scope, allow_tuple=False)
        self.error(expr, f"неподдерживаемое выражение {type(expr).__name__}")
        return "int"

    def _call_type(self, call: CallExpr, scope: dict[str, str], allow_tuple: bool) -> str | list[str]:
        if call.name == "__array_update__":
            if len(call.args) != 3:
                self.error(call, "внутренняя операция обновления массива требует 3 аргумента")
                return "int[]"
            arr, idx, value = (self._expr_type(a, scope) for a in call.args)
            if arr != "int[]": self.error(call, "обновлять можно только массив int[]")
            self._expect(call.args[1], idx, "int", "индекс обновления должен быть int")
            self._expect(call.args[2], value, "int", "значение элемента массива должно быть int")
            return "int[]"
        if call.name == "length":
            if len(call.args) != 1:
                self.error(call, "length ожидает ровно один аргумент")
            else:
                typ = self._expr_type(call.args[0], scope)
                if typ != "int[]": self.error(call.args[0], "length применим только к int[]")
            return "int"
        info = self.functions.get(call.name)
        arg_types = [self._expr_type(a, scope) for a in call.args]
        if info is None:
            self.error(call, f"вызов неизвестной функции '{call.name}'")
            return "int"
        if len(arg_types) != len(info.params):
            self.error(call, f"функция '{call.name}' ожидает {len(info.params)} аргументов, получено {len(arg_types)}")
        for i, (actual, expected) in enumerate(zip(arg_types, info.params), 1):
            if isinstance(actual, list) or actual != expected:
                self.error(call.args[i-1], f"аргумент #{i} функции '{call.name}': ожидался {expected}, получен {self._type_name(actual)}")
        if info.is_formula:
            return "bool"
        if not info.returns:
            if not allow_tuple:
                self.error(call, f"функция '{call.name}' не возвращает значение")
            return "void"
        if len(info.returns) > 1:
            if not allow_tuple:
                self.error(call, f"функция '{call.name}' возвращает кортеж; используйте множественное присваивание")
            return list(info.returns)
        return info.returns[0]

def analyze(program: Program) -> SemanticAnalyzer:
    analyzer = SemanticAnalyzer()
    analyzer.analyze(program)
    return analyzer
