from __future__ import annotations
from dataclasses import dataclass, field
from .ast import *

@dataclass(frozen=True)
class Const:
    value: int | bool
    def __str__(self): return repr(self.value).lower() if isinstance(self.value, bool) else str(self.value)

@dataclass(frozen=True)
class Var:
    name: str
    def __str__(self): return self.name

@dataclass(frozen=True)
class Temp:
    name: str
    def __str__(self): return self.name

@dataclass
class Instr:
    op: str
    dst: Var | Temp | None = None
    args: tuple[object, ...] = ()
    target: str | None = None
    def __str__(self):
        if self.op == "label": return f"{self.target}:"
        if self.op == "goto": return f"goto {self.target}"
        if self.op == "branch_false": return f"if_false {self.args[0]} goto {self.target}"
        if self.op == "return": return "return" if not self.args else f"return {self.args[0]}"
        if self.op == "assert": return f"assert {self.args[0]}"
        if self.dst is not None: return f"{self.dst} = {self.op} " + ", ".join(map(str, self.args))
        return f"{self.op} " + ", ".join(map(str, self.args))

@dataclass
class FunctionIR:
    name: str
    params: list[str]
    locals: dict[str, str]
    returns: list[str]
    param_types: dict[str, str] = field(default_factory=dict)
    return_types: list[str] = field(default_factory=list)
    temp_types: dict[str, str] = field(default_factory=dict)
    instructions: list[Instr] = field(default_factory=list)

@dataclass
class BasicBlock:
    index: int
    instructions: list[Instr]
    successors: list[int] = field(default_factory=list)

@dataclass
class ProgramIR:
    functions: list[FunctionIR]

class IRGenerator:
    def __init__(self):
        self.temp_id = 0
        self.label_id = 0
        self.current: FunctionIR | None = None
        self.signatures: dict[str, tuple[list[str], list[str]]] = {}

    def temp(self) -> Temp:
        self.temp_id += 1
        return Temp(f"t{self.temp_id}")

    def label(self, prefix="L") -> str:
        self.label_id += 1
        return f"{prefix}{self.label_id}"

    def emit(self, op, dst=None, args=(), target=None):
        assert self.current is not None
        self.current.instructions.append(Instr(op, dst, tuple(args), target))

    def generate(self, program: Program) -> ProgramIR:
        self.signatures = {}
        for decl in program.declarations:
            if isinstance(decl, FunctionDef):
                self.signatures[decl.name] = ([p.type_name or "int" for p in decl.params], [r.type_name or "int" for r in decl.returns])
            elif isinstance(decl, FormulaDef):
                self.signatures[decl.name] = ([p.type_name or "int" for p in decl.params], ["bool"])
        functions = []
        for decl in program.declarations:
            if not isinstance(decl, FunctionDef):
                continue
            self.temp_id = 0
            self.current = FunctionIR(
                decl.name,
                [p.name for p in decl.params],
                dict(decl.locals),
                [r.name for r in decl.returns],
                {p.name: p.type_name or "int" for p in decl.params},
                [r.type_name or "int" for r in decl.returns],
            )
            self._block(decl.body)
            if decl.returns:
                self.emit("return", args=tuple(Var(r.name) for r in decl.returns))
            else:
                # Ensure every void method has a trailing RETURN even when an
                # explicit return appears only on one conditional path.
                self.emit("return")
            functions.append(self.current)
        self.current = None
        return ProgramIR(functions)

    def _type_of(self, expr) -> str:
        if isinstance(expr, Literal): return "bool" if isinstance(expr.value, bool) else "int"
        if isinstance(expr, Identifier):
            assert self.current is not None
            return self.current.param_types.get(expr.name, self.current.locals.get(expr.name, "int"))
        if isinstance(expr, ArrayAccess): return "int"
        if isinstance(expr, UnaryOp): return "bool" if expr.op == "not" else "int"
        if isinstance(expr, BinaryOp):
            return "bool" if expr.op in ("==", "!=", "<", ">", "<=", ">=", "and", "or", "->", "=>") else "int"
        if isinstance(expr, CallExpr):
            if expr.name == "length": return "int"
            if expr.name == "__array_update__": return "int[]"
            ret = self.signatures.get(expr.name, ([], ["int"]))[1]
            if len(ret) > 1: return "int[]"
            return ret[0] if ret else "void"
        return "int"

    def _new_temp(self, typ: str) -> Temp:
        value = self.temp()
        assert self.current is not None
        self.current.temp_types[value.name] = typ
        return value

    def _expr(self, expr):
        if isinstance(expr, Literal): return Const(expr.value)
        if isinstance(expr, Identifier): return Var(expr.name)
        if isinstance(expr, UnaryOp):
            if (expr.op == "-" and isinstance(expr.operand, Literal)
                    and type(expr.operand.value) is int and expr.operand.value == 2147483648):
                return Const(-2147483648)
            value = self._expr(expr.operand); dst = self._new_temp(self._type_of(expr)); self.emit("unary:" + expr.op, dst, (value,)); return dst
        if isinstance(expr, BinaryOp):
            if expr.op in ("and", "or", "->", "=>"):
                dst = self._new_temp("bool")
                end_label = self.label("logic_end")
                if expr.op == "and":
                    false_label = self.label("logic_false")
                    left = self._expr(expr.left); self.emit("branch_false", args=(left,), target=false_label)
                    right = self._expr(expr.right); self.emit("branch_false", args=(right,), target=false_label)
                    self.emit("const", dst, (Const(True),)); self.emit("goto", target=end_label)
                    self.emit("label", target=false_label); self.emit("const", dst, (Const(False),))
                elif expr.op == "or":
                    right_label, false_label = self.label("logic_right"), self.label("logic_false")
                    left = self._expr(expr.left); self.emit("branch_false", args=(left,), target=right_label)
                    self.emit("const", dst, (Const(True),)); self.emit("goto", target=end_label)
                    self.emit("label", target=right_label)
                    right = self._expr(expr.right); self.emit("branch_false", args=(right,), target=false_label)
                    self.emit("const", dst, (Const(True),)); self.emit("goto", target=end_label)
                    self.emit("label", target=false_label); self.emit("const", dst, (Const(False),))
                else:  # implication: false antecedent is immediately true
                    true_label, false_label = self.label("logic_true"), self.label("logic_false")
                    left = self._expr(expr.left); self.emit("branch_false", args=(left,), target=true_label)
                    right = self._expr(expr.right); self.emit("branch_false", args=(right,), target=false_label)
                    self.emit("const", dst, (Const(True),)); self.emit("goto", target=end_label)
                    self.emit("label", target=false_label); self.emit("const", dst, (Const(False),)); self.emit("goto", target=end_label)
                    self.emit("label", target=true_label); self.emit("const", dst, (Const(True),))
                self.emit("label", target=end_label)
                return dst
            left, right = self._expr(expr.left), self._expr(expr.right)
            dst = self._new_temp(self._type_of(expr)); self.emit("bin:" + expr.op, dst, (left, right)); return dst
        if isinstance(expr, ArrayAccess):
            arr, idx = self._expr(expr.array), self._expr(expr.index)
            dst = self._new_temp("int"); self.emit("array_get", dst, (arr, idx)); return dst
        if isinstance(expr, CallExpr):
            args = tuple(self._expr(a) for a in expr.args)
            if expr.name == "length":
                dst = self._new_temp("int"); self.emit("array_length", dst, args); return dst
            if expr.name == "__array_update__":
                dst = self._new_temp("int[]"); self.emit("array_with", dst, args); return dst
            dst = self._new_temp(self._type_of(expr)); self.emit("call:" + expr.name, dst, args); return dst
        if isinstance(expr, Quantifier):
            dst = self._new_temp("bool"); self.emit("ghost_quantifier:" + expr.kind, dst, ()); return dst
        raise ValueError(f"IR: неподдерживаемое выражение {type(expr).__name__}")

    def _block(self, block: Block):
        for stmt in block.statements: self._stmt(stmt)

    def _stmt(self, stmt):
        if isinstance(stmt, Assign):
            value = self._expr(stmt.value); self.emit("move", Var(stmt.name), (value,)); return
        if isinstance(stmt, TupleAssign):
            values = tuple(self._expr(a) for a in stmt.call.args)
            tuple_temp = self._new_temp("int[]"); self.emit("call:" + stmt.call.name, tuple_temp, values)
            for i, name in enumerate(stmt.names): self.emit("tuple_get", Var(name), (tuple_temp, Const(i)))
            return
        if isinstance(stmt, IfStmt):
            else_label, end_label = self.label("else"), self.label("ifend")
            cond = self._expr(stmt.condition); self.emit("branch_false", args=(cond,), target=else_label)
            self._block(stmt.then_block)
            if stmt.else_branch is not None: self.emit("goto", target=end_label)
            self.emit("label", target=else_label)
            if isinstance(stmt.else_branch, Block): self._block(stmt.else_branch)
            elif isinstance(stmt.else_branch, IfStmt): self._stmt(stmt.else_branch)
            if stmt.else_branch is not None: self.emit("label", target=end_label)
            return
        if isinstance(stmt, WhileStmt):
            start, end = self.label("while"), self.label("wend")
            self.emit("label", target=start)
            cond = self._expr(stmt.condition); self.emit("branch_false", args=(cond,), target=end)
            self._block(stmt.body); self.emit("goto", target=start); self.emit("label", target=end)
            return
        if isinstance(stmt, AssertStmt): self.emit("assert", args=(self._expr(stmt.condition),)); return
        if isinstance(stmt, AssumeStmt): self.emit("assume", args=(self._expr(stmt.condition),)); return
        if isinstance(stmt, ReturnStmt): self.emit("return", args=() if stmt.expression is None else (self._expr(stmt.expression),)); return
        if isinstance(stmt, CallExpr): self.emit("call_stmt:" + stmt.name, args=tuple(self._expr(a) for a in stmt.args)); return
        if isinstance(stmt, (Literal, Identifier, BinaryOp, UnaryOp, ArrayAccess, Quantifier)):
            # Expression statements are evaluated even when their value is unused:
            # calls, array reads and division may have observable effects/exceptions.
            self._expr(stmt)
            return


def build_cfg(instructions: list[Instr]) -> list[BasicBlock]:
    if not instructions: return []
    leaders = {0}
    for i, inst in enumerate(instructions):
        if inst.op == "label": leaders.add(i)
        if inst.op in ("goto", "branch_false", "return") and i + 1 < len(instructions): leaders.add(i + 1)
    starts = sorted(leaders)
    blocks = []
    index_for_label: dict[str, int] = {}
    for bi, start in enumerate(starts):
        end = starts[bi+1] if bi+1 < len(starts) else len(instructions)
        chunk = instructions[start:end]
        block = BasicBlock(bi, chunk)
        blocks.append(block)
        if chunk and chunk[0].op == "label": index_for_label[chunk[0].target] = bi
    for i, block in enumerate(blocks):
        last = block.instructions[-1]
        if last.op == "return":
            continue
        if last.op == "goto":
            if last.target not in index_for_label: raise ValueError(f"CFG: неизвестная метка {last.target}")
            block.successors = [index_for_label[last.target]]
        elif last.op == "branch_false":
            if last.target not in index_for_label: raise ValueError(f"CFG: неизвестная метка {last.target}")
            block.successors = [index_for_label[last.target]]
            if i + 1 < len(blocks): block.successors.append(i+1)
        elif i + 1 < len(blocks):
            block.successors = [i+1]
    return blocks


def _uses(inst: Instr) -> set[str]:
    values = set()
    for arg in inst.args:
        if isinstance(arg, (Var, Temp)): values.add(arg.name)
    return values

def _def(inst: Instr) -> str | None:
    return inst.dst.name if isinstance(inst.dst, (Var, Temp)) else None

def _substitute(value, constants: dict[str, Const]):
    if isinstance(value, (Var, Temp)) and value.name in constants:
        return constants[value.name]
    return value

def _wrap_i32(value: int) -> int:
    return ((value + 2147483648) % 4294967296) - 2147483648

def _eval_bin(op: str, a, b):
    if op == "+": return _wrap_i32(a + b)
    if op == "-": return _wrap_i32(a - b)
    if op == "*": return _wrap_i32(a * b)
    if op == "/":
        if b == 0: raise ZeroDivisionError
        if a == -2147483648 and b == -1: return -2147483648
        magnitude = abs(a) // abs(b)
        return _wrap_i32(-magnitude if (a < 0) != (b < 0) else magnitude)
    if op == "==": return a == b
    if op == "!=": return a != b
    if op == "<": return a < b
    if op == ">": return a > b
    if op == "<=": return a <= b
    if op == ">=": return a >= b
    if op == "and": return bool(a) and bool(b)
    if op == "or": return bool(a) or bool(b)
    if op in ("->", "=>"): return (not bool(a)) or bool(b)
    raise ValueError(op)

def optimize_function(function: FunctionIR, *, constant_propagation=True, algebraic=True, dce=True) -> None:
    blocks = build_cfg(function.instructions)
    for block in blocks:
        constants: dict[str, Const] = {}
        optimized = []
        for original in block.instructions:
            inst = Instr(original.op, original.dst, tuple(_substitute(a, constants) for a in original.args), original.target)
            dst = _def(inst)
            if dst is not None: constants.pop(dst, None)
            if inst.op.startswith("bin:"):
                op = inst.op[4:]
                left, right = inst.args
                if constant_propagation and isinstance(left, Const) and isinstance(right, Const):
                    try:
                        value = _eval_bin(op, left.value, right.value)
                        inst = Instr("const", inst.dst, (Const(value),))
                        constants[dst] = Const(value)
                    except (ZeroDivisionError, ValueError):
                        pass
                elif algebraic and op == "+" and isinstance(right, Const) and right.value == 0:
                    inst = Instr("move", inst.dst, (left,))
                    if isinstance(left, Const): constants[dst] = left
                elif algebraic and op == "*" and isinstance(right, Const) and right.value == 1:
                    inst = Instr("move", inst.dst, (left,))
                    if isinstance(left, Const): constants[dst] = left
                elif algebraic and op == "*" and isinstance(right, Const) and right.value == 0:
                    inst = Instr("const", inst.dst, (Const(0),)); constants[dst] = Const(0)
            elif inst.op == "move" and constant_propagation and inst.args and isinstance(inst.args[0], Const):
                constants[dst] = inst.args[0]
            elif inst.op == "const" and inst.args and isinstance(inst.args[0], Const):
                constants[dst] = inst.args[0]
            optimized.append(inst)
        block.instructions = optimized

    if dce:
        block_use, block_def = [], []
        for block in blocks:
            used, defined = set(), set()
            for inst in block.instructions:
                used |= (_uses(inst) - defined)
                dst = _def(inst)
                if dst: defined.add(dst)
            block_use.append(used); block_def.append(defined)
        live_in = [set() for _ in blocks]
        live_out = [set() for _ in blocks]
        changed = True
        while changed:
            changed = False
            for i in range(len(blocks)-1, -1, -1):
                out = set().union(*(live_in[s] for s in blocks[i].successors)) if blocks[i].successors else set()
                inn = block_use[i] | (out - block_def[i])
                if out != live_out[i] or inn != live_in[i]:
                    live_out[i], live_in[i] = out, inn; changed = True
        side_effect_prefixes = ("call:", "call_stmt:", "array_get", "array_with", "array_length", "assert", "return", "goto", "branch_false", "label", "assume", "ghost_quantifier")
        for i, block in enumerate(blocks):
            live = set(live_out[i])
            kept = []
            for inst in reversed(block.instructions):
                dst = _def(inst)
                is_side_effect = inst.op.startswith(side_effect_prefixes) or inst.op == "bin:/"
                if dst is not None and dst not in live and not is_side_effect:
                    continue
                if dst is not None: live.discard(dst)
                live |= _uses(inst)
                kept.append(inst)
            block.instructions = list(reversed(kept))

    function.instructions = [inst for block in blocks for inst in block.instructions]

def optimize(program: ProgramIR) -> ProgramIR:
    for fn in program.functions: optimize_function(fn)
    return program

def format_ir(program: ProgramIR) -> str:
    lines = []
    for fn in program.functions:
        lines.append(f"function {fn.name}({', '.join(fn.params)}) returns ({', '.join(fn.returns)}):")
        for inst in fn.instructions: lines.append(f"  {inst}")
        lines.append("")
    return "\n".join(lines)

def cfg_to_dot(function: FunctionIR) -> str:
    blocks = build_cfg(function.instructions)
    lines = [f"digraph CFG_{function.name} {{", "  node [shape=box];"]
    for block in blocks:
        label = "\\n".join(str(i).replace('"', "'") for i in block.instructions)
        lines.append(f'  B{block.index} [label="B{block.index}\\n{label}"];')
    for block in blocks:
        for successor in block.successors: lines.append(f"  B{block.index} -> B{successor};")
    lines.append("}")
    return "\n".join(lines)
