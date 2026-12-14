from __future__ import annotations
from dataclasses import dataclass
import struct
from .ast import *
from .codegen import CodegenError

ACC_PUBLIC = 0x0001
ACC_FINAL = 0x0010
ACC_SUPER = 0x0020
ACC_STATIC = 0x0008


def u1(n: int) -> bytes: return struct.pack(">B", n & 0xFF)
def u2(n: int) -> bytes: return struct.pack(">H", n & 0xFFFF)
def u4(n: int) -> bytes: return struct.pack(">I", n & 0xFFFFFFFF)

class ConstantPool:
    def __init__(self):
        self.items: list[bytes | None] = [None]
        self.cache: dict[tuple, int] = {}

    def _add(self, key: tuple, data: bytes) -> int:
        if key in self.cache:
            return self.cache[key]
        idx = len(self.items)
        self.items.append(data)
        self.cache[key] = idx
        return idx

    def utf8(self, value: str) -> int:
        raw = value.encode("utf-8")
        if len(raw) > 65535: raise CodegenError("строка constant pool слишком длинная")
        return self._add(("utf8", value), u1(1) + u2(len(raw)) + raw)

    def clazz(self, internal_name: str) -> int:
        return self._add(("class", internal_name), u1(7) + u2(self.utf8(internal_name)))

    def integer(self, value: int) -> int:
        return self._add(("int", value), u1(3) + struct.pack(">i", value))

    def string(self, value: str) -> int:
        return self._add(("string", value), u1(8) + u2(self.utf8(value)))

    def name_type(self, name: str, descriptor: str) -> int:
        return self._add(("nt", name, descriptor), u1(12) + u2(self.utf8(name)) + u2(self.utf8(descriptor)))

    def method_ref(self, owner: str, name: str, descriptor: str) -> int:
        return self._add(("method", owner, name, descriptor), u1(10) + u2(self.clazz(owner)) + u2(self.name_type(name, descriptor)))

    def bytes(self) -> bytes:
        if len(self.items) > 65534: raise CodegenError("переполнение constant pool")
        return u2(len(self.items)) + b"".join(x for x in self.items[1:] if x is not None)

@dataclass
class MethodCode:
    name: str
    descriptor: str
    code: bytes
    max_stack: int
    max_locals: int

class Assembler:
    def __init__(self):
        self.code = bytearray()
        self.labels: dict[str, int] = {}
        self.fixups: list[tuple[int, int, str]] = []
        self.label_counter = 0

    def label_name(self, prefix="L") -> str:
        self.label_counter += 1
        return f"{prefix}{self.label_counter}"

    def mark(self, label: str) -> None:
        if label in self.labels: raise CodegenError(f"повторная метка {label}")
        self.labels[label] = len(self.code)

    def op(self, opcode: int) -> None:
        self.code.append(opcode & 0xFF)

    def byte(self, value: int) -> None:
        self.code.append(value & 0xFF)

    def short(self, value: int) -> None:
        self.code.extend(struct.pack(">h", value))

    def cp(self, opcode: int, index: int, wide_opcode: int | None = None) -> None:
        if opcode in (0x13, 0x14):  # LDC_W / LDC2_W always use u2 indices.
            self.op(opcode); self.code.extend(u2(index))
        elif wide_opcode is not None and index > 255:
            self.op(wide_opcode); self.code.extend(u2(index))
        else:
            self.op(opcode); self.byte(index)

    def branch(self, opcode: int, label: str) -> None:
        start = len(self.code)
        self.op(opcode)
        self.short(0)
        self.fixups.append((start + 1, start, label))

    def finish(self) -> bytes:
        for operand_pos, opcode_pos, label in self.fixups:
            if label not in self.labels: raise CodegenError(f"неопределённая метка {label}")
            delta = self.labels[label] - opcode_pos
            if delta < -32768 or delta > 32767:
                raise CodegenError("слишком большой переход JVM (> 32767 байт); разбейте функцию")
            self.code[operand_pos:operand_pos+2] = struct.pack(">h", delta)
        if len(self.code) > 65535: raise CodegenError("метод превышает лимит JVM Code attribute (65535 байт)")
        return bytes(self.code)

class ClassFile:
    def __init__(self, class_name: str):
        self.class_name = class_name
        self.cp = ConstantPool()
        self.methods: list[MethodCode] = []

    def add_method(self, method: MethodCode) -> None:
        self.methods.append(method)

    def to_bytes(self) -> bytes:
        if len(self.methods) > 65535:
            raise CodegenError("слишком много методов для одного JVM-класса")
        cp = self.cp
        this_idx = cp.clazz(self.class_name)
        super_idx = cp.clazz("java/lang/Object")
        code_name_idx = cp.utf8("Code")
        method_parts = []
        for method in self.methods:
            name_idx = cp.utf8(method.name)
            desc_idx = cp.utf8(method.descriptor)
            code = method.code
            code_attr = (
                u2(method.max_stack) + u2(method.max_locals) + u4(len(code)) + code +
                u2(0) +  # exception_table_length
                u2(0)    # Code attributes_count
            )
            attr = u2(code_name_idx) + u4(len(code_attr)) + code_attr
            method_parts.append(
                u2(ACC_PUBLIC | ACC_STATIC) + u2(name_idx) + u2(desc_idx) + u2(1) + attr
            )
        header = (
            u4(0xCAFEBABE) + u2(0) + u2(49) + cp.bytes() +
            u2(ACC_PUBLIC | ACC_FINAL | ACC_SUPER) + u2(this_idx) + u2(super_idx) +
            u2(0) +  # interfaces
            u2(0) +  # fields
            u2(len(method_parts)) + b"".join(method_parts) +
            u2(0)    # class attributes
        )
        return header

class FormulaMethodEmitter:
    def __init__(self, class_file: ClassFile, function: FunctionDef, signatures: dict[str, tuple[list[str], list[str]]]):
        self.cf = class_file
        self.cp = class_file.cp
        self.fn = function
        self.signatures = signatures
        self.asm = Assembler()
        self.slot_types: dict[str, str] = {}
        self.slots: dict[str, int] = {}
        self.next_slot = 0
        self.temp_slots: list[int] = []
        for p in function.params:
            self._allocate(p.name, p.type_name or "int")
        for name, typ in function.locals.items():
            if name not in self.slots:
                self._allocate(name, typ)

    def _allocate(self, name: str, typ: str) -> int:
        if name in self.slots: return self.slots[name]
        idx = self.next_slot
        self.next_slot += 1
        self.slots[name] = idx
        self.slot_types[name] = typ
        return idx

    def _temp(self) -> int:
        idx = self.next_slot
        self.next_slot += 1
        self.temp_slots.append(idx)
        return idx

    @staticmethod
    def _descriptor_type(typ: str) -> str:
        return {"int": "I", "bool": "Z", "int[]": "LImmutableIntArray;"}[typ]

    def method_descriptor(self) -> str:
        args = "".join(self._descriptor_type(p.type_name or "int") for p in self.fn.params)
        if len(self.fn.returns) == 0: result = "V"
        elif len(self.fn.returns) == 1: result = self._descriptor_type(self.fn.returns[0].type_name or "int")
        else: result = "[I"
        return f"({args}){result}"

    def _load(self, slot: int, typ: str) -> None:
        if typ == "int" or typ == "bool":
            if slot <= 3: self.asm.op(0x1A + slot)  # ILOAD_0 .. ILOAD_3
            elif slot <= 255: self.asm.op(0x15); self.asm.byte(slot)
            else: self.asm.op(0xC4); self.asm.op(0x15); self.asm.code.extend(u2(slot))
        else:
            if slot <= 3: self.asm.op(0x2A + slot)  # ALOAD_0 .. ALOAD_3
            elif slot <= 255: self.asm.op(0x19); self.asm.byte(slot)
            else: self.asm.op(0xC4); self.asm.op(0x19); self.asm.code.extend(u2(slot))

    def _store(self, slot: int, typ: str) -> None:
        if typ in ("int", "bool"):
            if slot <= 3: self.asm.op(0x3B + slot)  # ISTORE_0 .. ISTORE_3
            elif slot <= 255: self.asm.op(0x36); self.asm.byte(slot)
            else: self.asm.op(0xC4); self.asm.op(0x36); self.asm.code.extend(u2(slot))
        else:
            if slot <= 3: self.asm.op(0x4B + slot)  # ASTORE_0 .. ASTORE_3
            elif slot <= 255: self.asm.op(0x3A); self.asm.byte(slot)
            else: self.asm.op(0xC4); self.asm.op(0x3A); self.asm.code.extend(u2(slot))

    def _iconst(self, value: int) -> None:
        if -1 <= value <= 5:
            self.asm.op(0x03 + value)  # ICONST_0=3, ICONST_M1=2
        elif -128 <= value <= 127:
            self.asm.op(0x10); self.asm.byte(value)
        elif -32768 <= value <= 32767:
            self.asm.op(0x11); self.asm.short(value)
        else:
            idx = self.cp.integer(value)
            if idx <= 255:
                self.asm.cp(0x12, idx)
            else:
                self.asm.op(0x13)  # LDC_W has a two-byte constant-pool index.
                self.asm.code.extend(u2(idx))

    def _invoke_static(self, owner: str, name: str, desc: str) -> None:
        self.asm.op(0xB8); self.asm.code.extend(u2(self.cp.method_ref(owner, name, desc)))

    def _invoke_virtual(self, owner: str, name: str, desc: str) -> None:
        self.asm.op(0xB6); self.asm.code.extend(u2(self.cp.method_ref(owner, name, desc)))

    def _default_locals(self) -> None:
        for name, typ in self.fn.locals.items():
            slot = self.slots[name]
            if typ in ("int", "bool"):
                self._iconst(0); self._store(slot, typ)
            elif typ == "int[]":
                self._iconst(0); self.asm.op(0xBC); self.asm.byte(10)  # NEWARRAY int
                self._invoke_static("ImmutableIntArray", "of", "([I)LImmutableIntArray;")
                self._store(slot, typ)
            else:
                raise CodegenError(f"неподдерживаемый тип локальной переменной {typ}")

    def emit(self) -> MethodCode:
        self._default_locals()
        self._emit_block(self.fn.body)
        # An implicit return is emitted at the end. Unreachable bytes after a
        # source-level return are valid in class-file version 49.
        if len(self.fn.returns) == 0:
            self.asm.op(0xB1)  # RETURN
        elif len(self.fn.returns) == 1:
            ret = self.fn.returns[0]
            self._load(self.slots[ret.name], ret.type_name or "int")
            self.asm.op(0xB0 if ret.type_name == "int[]" else 0xAC)  # ARETURN / IRETURN
        else:
            self._iconst(len(self.fn.returns))
            self.asm.op(0xBC); self.asm.byte(10)  # NEWARRAY int
            for i, ret in enumerate(self.fn.returns):
                self.asm.op(0x59)  # DUP
                self._iconst(i)
                self._load(self.slots[ret.name], "int")
                self.asm.op(0x4F)  # IASTORE
            self.asm.op(0xB0)  # ARETURN
        code = self.asm.finish()
        return MethodCode(self.fn.name, self.method_descriptor(), code, 1024, self.next_slot)

    def _emit_block(self, block: Block) -> None:
        for stmt in block.statements:
            self._emit_stmt(stmt)

    def _emit_stmt(self, stmt) -> None:
        if isinstance(stmt, Assign):
            typ = self.slot_types[stmt.name]
            self._emit_expr(stmt.value)
            self._store(self.slots[stmt.name], typ)
            return
        if isinstance(stmt, TupleAssign):
            slot = self._temp()
            self._emit_expr(stmt.call)
            self._store(slot, "int[]")
            for i, name in enumerate(stmt.names):
                self._load(slot, "int[]")
                self._iconst(i)
                self.asm.op(0x2E)  # IALOAD
                self._store(self.slots[name], self.slot_types[name])
            return
        if isinstance(stmt, IfStmt):
            else_label = self.asm.label_name("else")
            end_label = self.asm.label_name("ifend")
            self._emit_expr(stmt.condition)
            self.asm.branch(0x99, else_label)  # IFEQ
            self._emit_block(stmt.then_block)
            if stmt.else_branch is not None:
                self.asm.branch(0xA7, end_label)  # GOTO
            self.asm.mark(else_label)
            if isinstance(stmt.else_branch, Block): self._emit_block(stmt.else_branch)
            elif isinstance(stmt.else_branch, IfStmt): self._emit_stmt(stmt.else_branch)
            if stmt.else_branch is not None: self.asm.mark(end_label)
            return
        if isinstance(stmt, WhileStmt):
            start = self.asm.label_name("while")
            end = self.asm.label_name("wend")
            self.asm.mark(start)
            self._emit_expr(stmt.condition)
            self.asm.branch(0x99, end)
            self._emit_block(stmt.body)
            self.asm.branch(0xA7, start)
            self.asm.mark(end)
            return
        if isinstance(stmt, AssertStmt):
            ok = self.asm.label_name("assert_ok")
            self._emit_expr(stmt.condition)
            self.asm.branch(0x9A, ok)  # IFNE
            self.asm.op(0xBB); self.asm.code.extend(u2(self.cp.clazz("java/lang/AssertionError")))
            self.asm.op(0x59)  # DUP
            self.asm.op(0xB7); self.asm.code.extend(u2(self.cp.method_ref("java/lang/AssertionError", "<init>", "()V")))
            self.asm.op(0xBF)  # ATHROW
            self.asm.mark(ok)
            return
        if isinstance(stmt, AssumeStmt):
            return
        if isinstance(stmt, ReturnStmt):
            if stmt.expression is None:
                self.asm.op(0xB1)
            else:
                self._emit_expr(stmt.expression)
                ret_type = self.fn.returns[0].type_name or "int"
                self.asm.op(0xB0 if ret_type == "int[]" else 0xAC)
            return
        if isinstance(stmt, CallExpr):
            self._emit_expr(stmt)
            # Discard a non-void result of a call used as a statement.
            if stmt.name == "length":
                self.asm.op(0x57)
            elif stmt.name == "__array_update__":
                self.asm.op(0x57)
            else:
                info = self.signatures.get(stmt.name)
                if info and len(info[1]) > 0:
                    self.asm.op(0x57)
            return
        # Expression statements are accepted by the parser, but only calls have
        # side effects in the executable subset.

    def _emit_expr(self, expr) -> None:
        if isinstance(expr, Literal):
            if isinstance(expr.value, bool): self._iconst(1 if expr.value else 0)
            else: self._iconst(expr.value)
            return
        if isinstance(expr, Identifier):
            if expr.name not in self.slots:
                raise CodegenError(f"внутренняя ошибка: нет JVM-слота для '{expr.name}'")
            self._load(self.slots[expr.name], self.slot_types[expr.name])
            return
        if isinstance(expr, ArrayAccess):
            self._emit_expr(expr.array)
            self._emit_expr(expr.index)
            self._invoke_virtual("ImmutableIntArray", "get", "(I)I")
            return
        if isinstance(expr, UnaryOp):
            if (expr.op == "-" and isinstance(expr.operand, Literal)
                    and type(expr.operand.value) is int and expr.operand.value == 2147483648):
                self._iconst(-2147483648)
                return
            self._emit_expr(expr.operand)
            if expr.op == "-": self.asm.op(0x74)  # INEG
            elif expr.op == "not":
                true_label, end = self.asm.label_name("not_true"), self.asm.label_name("not_end")
                self.asm.branch(0x99, true_label)
                self._iconst(0); self.asm.branch(0xA7, end)
                self.asm.mark(true_label); self._iconst(1); self.asm.mark(end)
            elif expr.op == "|":
                self._invoke_static("java/lang/Math", "abs", "(I)I")
            else: raise CodegenError(f"неподдерживаемый унарный оператор {expr.op}")
            return
        if isinstance(expr, BinaryOp):
            op = expr.op
            if op in ("+", "-", "*", "/"):
                self._emit_expr(expr.left); self._emit_expr(expr.right)
                self.asm.op({"+":0x60, "-":0x64, "*":0x68, "/":0x6C}[op])
                return
            if op in ("and", "or", "->", "=>"):
                self._emit_bool_value(expr)
                return
            if op in ("==", "!=", "<", ">", "<=", ">="):
                self._emit_comparison_value(expr)
                return
            raise CodegenError(f"неподдерживаемый бинарный оператор {op}")
        if isinstance(expr, CallExpr):
            if expr.name == "length":
                self._emit_expr(expr.args[0]); self._invoke_virtual("ImmutableIntArray", "length", "()I"); return
            if expr.name == "__array_update__":
                arr, idx, val = expr.args
                self._emit_expr(arr); self._emit_expr(idx); self._emit_expr(val)
                self._invoke_virtual("ImmutableIntArray", "with", "(II)LImmutableIntArray;")
                return
            for arg in expr.args: self._emit_expr(arg)
            if expr.name not in self.signatures: raise CodegenError(f"неизвестная функция {expr.name}")
            params, returns = self.signatures[expr.name]
            desc = "(" + "".join(self._descriptor_type(t) for t in params) + ")"
            if len(returns) == 0: desc += "V"
            elif len(returns) == 1: desc += self._descriptor_type(returns[0])
            else: desc += "[I"
            self.asm.op(0xB8); self.asm.code.extend(u2(self.cp.method_ref(self.cf.class_name, expr.name, desc)))
            return
        if isinstance(expr, Quantifier):
            raise CodegenError("кванторы forall/exists являются ghost-конструкциями и не исполняются")
        raise CodegenError(f"неподдерживаемое выражение {type(expr).__name__}")

    def _emit_comparison_value(self, expr: BinaryOp) -> None:
        true_label, end_label = self.asm.label_name("cmp_true"), self.asm.label_name("cmp_end")
        self._emit_expr(expr.left); self._emit_expr(expr.right)
        opcode = {"==":0x9F, "!=":0xA0, "<":0xA1, ">=":0xA2, ">":0xA3, "<=":0xA4}[expr.op]
        self.asm.branch(opcode, true_label)
        self._iconst(0); self.asm.branch(0xA7, end_label)
        self.asm.mark(true_label); self._iconst(1); self.asm.mark(end_label)

    def _emit_bool_value(self, expr: BinaryOp) -> None:
        true_label, false_label, end_label = (
            self.asm.label_name("bool_true"), self.asm.label_name("bool_false"), self.asm.label_name("bool_end")
        )
        op = expr.op
        if op == "and":
            self._emit_expr(expr.left); self.asm.branch(0x99, false_label)
            self._emit_expr(expr.right); self.asm.branch(0x99, false_label)
            self.asm.branch(0xA7, true_label)
        elif op == "or":
            self._emit_expr(expr.left); self.asm.branch(0x9A, true_label)
            self._emit_expr(expr.right); self.asm.branch(0x9A, true_label)
            self.asm.branch(0xA7, false_label)
        else:  # implication: !left || right
            self._emit_expr(expr.left); self.asm.branch(0x99, true_label)
            self._emit_expr(expr.right); self.asm.branch(0x9A, true_label)
            self.asm.branch(0xA7, false_label)
        self.asm.mark(true_label); self._iconst(1); self.asm.branch(0xA7, end_label)
        self.asm.mark(false_label); self._iconst(0)
        self.asm.mark(end_label)

    @staticmethod
    def _descriptor_type(typ: str) -> str:
        return {"int": "I", "bool": "Z", "int[]": "LImmutableIntArray;"}[typ]


class IRMethodEmitter:
    """Emits JVM instructions from optimized three-address IR."""
    def __init__(self, class_file: ClassFile, function_ir, signatures: dict[str, tuple[list[str], list[str]]]):
        from .ir import Var, Temp
        self.cf = class_file
        self.cp = class_file.cp
        self.fn = function_ir
        self.signatures = signatures
        self.Var = Var
        self.Temp = Temp
        self.asm = Assembler()
        self.slots: dict[str, int] = {}
        self.slot_types: dict[str, str] = {}
        self.next_slot = 0
        for name in function_ir.params:
            self._allocate(name, function_ir.param_types[name])
        for name, typ in function_ir.locals.items():
            if name not in self.slots: self._allocate(name, typ)
        for name, typ in function_ir.temp_types.items():
            if name not in self.slots: self._allocate(name, typ)

    def _allocate(self, name, typ):
        if self.next_slot >= 65535:
            raise CodegenError("слишком много локальных переменных для JVM")
        self.slots[name] = self.next_slot
        self.slot_types[name] = typ
        self.next_slot += 1

    @staticmethod
    def _descriptor_type(typ: str) -> str:
        return {"int":"I", "bool":"Z", "int[]":"LImmutableIntArray;"}[typ]

    def method_descriptor(self) -> str:
        args = "".join(self._descriptor_type(self.fn.param_types[n]) for n in self.fn.params)
        if len(self.fn.return_types) == 0: result = "V"
        elif len(self.fn.return_types) == 1: result = self._descriptor_type(self.fn.return_types[0])
        else: result = "[I"
        return f"({args}){result}"

    def _load(self, slot: int, typ: str):
        if typ in ("int", "bool"):
            if slot <= 3: self.asm.op(0x1A + slot)
            elif slot <= 255: self.asm.op(0x15); self.asm.byte(slot)
            else: self.asm.op(0xC4); self.asm.op(0x15); self.asm.code.extend(u2(slot))
        else:
            if slot <= 3: self.asm.op(0x2A + slot)
            elif slot <= 255: self.asm.op(0x19); self.asm.byte(slot)
            else: self.asm.op(0xC4); self.asm.op(0x19); self.asm.code.extend(u2(slot))

    def _store(self, slot: int, typ: str):
        if typ in ("int", "bool"):
            if slot <= 3: self.asm.op(0x3B + slot)
            elif slot <= 255: self.asm.op(0x36); self.asm.byte(slot)
            else: self.asm.op(0xC4); self.asm.op(0x36); self.asm.code.extend(u2(slot))
        else:
            if slot <= 3: self.asm.op(0x4B + slot)
            elif slot <= 255: self.asm.op(0x3A); self.asm.byte(slot)
            else: self.asm.op(0xC4); self.asm.op(0x3A); self.asm.code.extend(u2(slot))

    def _iconst(self, value: int | bool):
        value = int(value)
        if -1 <= value <= 5:
            self.asm.op(0x03 + value)
        elif -128 <= value <= 127:
            self.asm.op(0x10); self.asm.byte(value)
        elif -32768 <= value <= 32767:
            self.asm.op(0x11); self.asm.short(value)
        else:
            index = self.cp.integer(value)
            if index <= 255:
                self.asm.cp(0x12, index)
            else:
                self.asm.op(0x13)  # LDC_W has a two-byte constant-pool index.
                self.asm.code.extend(u2(index))

    def _invoke_static(self, owner: str, name: str, desc: str):
        self.asm.op(0xB8); self.asm.code.extend(u2(self.cp.method_ref(owner, name, desc)))

    def _invoke_virtual(self, owner: str, name: str, desc: str):
        self.asm.op(0xB6); self.asm.code.extend(u2(self.cp.method_ref(owner, name, desc)))

    def _emit_operand(self, operand):
        from .ir import Const
        if isinstance(operand, Const):
            self._iconst(operand.value)
        elif isinstance(operand, (self.Var, self.Temp)):
            name = operand.name
            if name not in self.slots: raise CodegenError(f"IR: неизвестный слот '{name}'")
            self._load(self.slots[name], self.slot_types[name])
        else:
            raise CodegenError(f"IR: неизвестный операнд {operand!r}")

    def _store_dst(self, dst):
        name = dst.name
        if name not in self.slots: raise CodegenError(f"IR: неизвестная целевая переменная '{name}'")
        self._store(self.slots[name], self.slot_types[name])

    def _emit_compare(self, op: str, left, right):
        true_label = self.asm.label_name("cmp_true")
        end_label = self.asm.label_name("cmp_end")
        self._emit_operand(left); self._emit_operand(right)
        opcode = {"==":0x9F, "!=":0xA0, "<":0xA1, ">=":0xA2, ">":0xA3, "<=":0xA4}[op]
        self.asm.branch(opcode, true_label)
        self._iconst(0); self.asm.branch(0xA7, end_label)
        self.asm.mark(true_label); self._iconst(1); self.asm.mark(end_label)

    def _emit_bool(self, op: str, left, right):
        yes = self.asm.label_name("bool_yes")
        no = self.asm.label_name("bool_no")
        end = self.asm.label_name("bool_end")
        if op == "and":
            self._emit_operand(left); self.asm.branch(0x99, no)
            self._emit_operand(right); self.asm.branch(0x99, no)
            self.asm.branch(0xA7, yes)
        elif op == "or":
            self._emit_operand(left); self.asm.branch(0x9A, yes)
            self._emit_operand(right); self.asm.branch(0x9A, yes)
            self.asm.branch(0xA7, no)
        else:
            self._emit_operand(left); self.asm.branch(0x99, yes)
            self._emit_operand(right); self.asm.branch(0x9A, yes)
            self.asm.branch(0xA7, no)
        self.asm.mark(yes); self._iconst(1); self.asm.branch(0xA7, end)
        self.asm.mark(no); self._iconst(0); self.asm.mark(end)

    def _emit_bin(self, op: str, left, right):
        if op in ("+", "-", "*", "/"):
            self._emit_operand(left); self._emit_operand(right)
            self.asm.op({"+":0x60, "-":0x64, "*":0x68, "/":0x6C}[op])
        elif op in ("==", "!=", "<", ">", "<=", ">="):
            self._emit_compare(op, left, right)
        elif op in ("and", "or", "->", "=>"):
            self._emit_bool(op, left, right)
        else:
            raise CodegenError(f"IR: неизвестная бинарная операция {op}")

    def _emit_call(self, name: str, args: tuple, dst=None):
        if name == "length":
            self._emit_operand(args[0]); self._invoke_virtual("ImmutableIntArray", "length", "()I")
            if dst is not None: self._store_dst(dst)
            else: self.asm.op(0x57)
            return
        if name == "__array_update__":
            for arg in args: self._emit_operand(arg)
            self._invoke_virtual("ImmutableIntArray", "with", "(II)LImmutableIntArray;")
            if dst is not None: self._store_dst(dst)
            else: self.asm.op(0x57)
            return
        if name not in self.signatures: raise CodegenError(f"IR: неизвестная функция '{name}'")
        for arg in args: self._emit_operand(arg)
        params, returns = self.signatures[name]
        descriptor = "(" + "".join(self._descriptor_type(t) for t in params) + ")"
        if len(returns) == 0: descriptor += "V"
        elif len(returns) == 1: descriptor += self._descriptor_type(returns[0])
        else: descriptor += "[I"
        self.asm.op(0xB8); self.asm.code.extend(u2(self.cp.method_ref(self.cf.class_name, name, descriptor)))
        if dst is not None:
            self._store_dst(dst)
        elif returns:
            self.asm.op(0x57)

    def _emit_return(self, args: tuple):
        if not args:
            self.asm.op(0xB1); return
        if len(args) == 1:
            value = args[0]
            self._emit_operand(value)
            typ = self.slot_types[value.name] if isinstance(value, (self.Var, self.Temp)) else "int"
            self.asm.op(0xB0 if typ == "int[]" else 0xAC)
            return
        self._iconst(len(args)); self.asm.op(0xBC); self.asm.byte(10)
        for index, value in enumerate(args):
            self.asm.op(0x59); self._iconst(index); self._emit_operand(value); self.asm.op(0x4F)
        self.asm.op(0xB0)

    def _initialize_locals(self):
        for name, typ in self.fn.locals.items():
            if typ in ("int", "bool"):
                self._iconst(0); self._store(self.slots[name], typ)
            elif typ == "int[]":
                self._iconst(0); self.asm.op(0xBC); self.asm.byte(10)
                self._invoke_static("ImmutableIntArray", "of", "([I)LImmutableIntArray;")
                self._store(self.slots[name], typ)
            else: raise CodegenError(f"IR: неподдерживаемый тип {typ}")
        # TAC temporaries are assigned before their first read; they need no entry initialization.

    def emit(self) -> MethodCode:
        from .ir import Const
        self._initialize_locals()
        for inst in self.fn.instructions:
            op = inst.op
            if op == "label":
                self.asm.mark(inst.target)
            elif op == "goto":
                self.asm.branch(0xA7, inst.target)
            elif op == "branch_false":
                self._emit_operand(inst.args[0]); self.asm.branch(0x99, inst.target)
            elif op == "const":
                self._emit_operand(inst.args[0]); self._store_dst(inst.dst)
            elif op == "move":
                self._emit_operand(inst.args[0]); self._store_dst(inst.dst)
            elif op.startswith("bin:"):
                self._emit_bin(op[4:], inst.args[0], inst.args[1]); self._store_dst(inst.dst)
            elif op.startswith("unary:"):
                self._emit_operand(inst.args[0])
                unary = op[6:]
                if unary == "-": self.asm.op(0x74)
                elif unary == "|": self._invoke_static("java/lang/Math", "abs", "(I)I")
                elif unary == "not":
                    yes, end = self.asm.label_name("not_yes"), self.asm.label_name("not_end")
                    self.asm.branch(0x99, yes); self._iconst(0); self.asm.branch(0xA7, end)
                    self.asm.mark(yes); self._iconst(1); self.asm.mark(end)
                else: raise CodegenError(f"IR: неизвестная унарная операция {unary}")
                self._store_dst(inst.dst)
            elif op == "array_get":
                self._emit_operand(inst.args[0]); self._emit_operand(inst.args[1])
                self._invoke_virtual("ImmutableIntArray", "get", "(I)I"); self._store_dst(inst.dst)
            elif op == "array_length":
                self._emit_operand(inst.args[0]); self._invoke_virtual("ImmutableIntArray", "length", "()I"); self._store_dst(inst.dst)
            elif op == "array_with":
                for arg in inst.args: self._emit_operand(arg)
                self._invoke_virtual("ImmutableIntArray", "with", "(II)LImmutableIntArray;"); self._store_dst(inst.dst)
            elif op == "tuple_get":
                self._emit_operand(inst.args[0]); self._emit_operand(inst.args[1]); self.asm.op(0x2E); self._store_dst(inst.dst)
            elif op.startswith("call:"):
                self._emit_call(op[5:], inst.args, inst.dst)
            elif op.startswith("call_stmt:"):
                self._emit_call(op[10:], inst.args, None)
            elif op == "assert":
                ok = self.asm.label_name("assert_ok")
                self._emit_operand(inst.args[0]); self.asm.branch(0x9A, ok)
                self.asm.op(0xBB); self.asm.code.extend(u2(self.cp.clazz("java/lang/AssertionError")))
                self.asm.op(0x59)
                self.asm.op(0xB7); self.asm.code.extend(u2(self.cp.method_ref("java/lang/AssertionError", "<init>", "()V")))
                self.asm.op(0xBF); self.asm.mark(ok)
            elif op == "assume":
                pass
            elif op == "return":
                self._emit_return(inst.args)
            elif op.startswith("ghost_quantifier:"):
                raise CodegenError("кванторы forall/exists являются ghost-конструкциями и не исполняются")
            else:
                raise CodegenError(f"IR: неизвестная инструкция '{op}'")
        code = self.asm.finish()
        return MethodCode(self.fn.name, self.method_descriptor(), code, 1024, self.next_slot)

class BytecodeEmitter:
    def __init__(self, class_name: str):
        self.class_name = class_name.replace(".", "/")

    def emit(self, program: Program, ir_program=None) -> bytes:
        cf = ClassFile(self.class_name)
        signatures: dict[str, tuple[list[str], list[str]]] = {}
        functions = [d for d in program.declarations if isinstance(d, FunctionDef)]
        formulas = [d for d in program.declarations if isinstance(d, FormulaDef)]
        for fn in functions:
            if len(fn.params) > 255:
                raise CodegenError(f"функция '{fn.name}' превышает лимит JVM в 255 параметров")
            signatures[fn.name] = (
                [p.type_name or "int" for p in fn.params],
                [r.type_name or "int" for r in fn.returns],
            )
        for formula in formulas:
            if len(formula.params) > 255:
                raise CodegenError(f"формула '{formula.name}' превышает лимит JVM в 255 параметров")
            signatures[formula.name] = ([p.type_name or "int" for p in formula.params], ["bool"])
        if ir_program is None:
            raise CodegenError("для JVM backend требуется сгенерированный TAC")
        for fn_ir in ir_program.functions:
            cf.add_method(IRMethodEmitter(cf, fn_ir, signatures).emit())

        # Compile only formulas reachable from executable function bodies.
        # Unused formulas and formulas referenced solely by ghost contracts
        # must not force code generation for quantifiers that are not runtime code.
        formulas_by_name = {formula.name: formula for formula in formulas}
        reachable: set[str] = set()
        pending = []

        def visit_calls(value):
            if isinstance(value, CallExpr):
                if value.name in formulas_by_name and value.name not in reachable:
                    reachable.add(value.name)
                    pending.append(formulas_by_name[value.name])
                for argument in value.args:
                    visit_calls(argument)
            elif isinstance(value, Node):
                for child in vars(value).values():
                    if isinstance(child, Node):
                        visit_calls(child)
                    elif isinstance(child, (list, tuple)):
                        for item in child:
                            if isinstance(item, Node):
                                visit_calls(item)

        for fn in functions:
            visit_calls(fn.body)
        while pending:
            formula = pending.pop()
            visit_calls(formula.predicate)

        for formula in formulas:
            if formula.name not in reachable:
                continue
            fake = FunctionDef(
                formula.line, formula.column, formula.name, formula.params, [], [], None, None, Block(formula.line, formula.column, [])
            )
            fake.locals = {}
            emitter = FormulaMethodEmitter(cf, fake, signatures)
            emitter._emit_expr(formula.predicate)
            emitter.asm.op(0xAC)
            code = emitter.asm.finish()
            descriptor = "(" + "".join(emitter._descriptor_type(p.type_name or "int") for p in formula.params) + ")Z"
            cf.add_method(MethodCode(formula.name, descriptor, code, 1024, emitter.next_slot))
        return cf.to_bytes()
