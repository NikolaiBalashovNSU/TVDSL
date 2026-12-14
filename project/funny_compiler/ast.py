from __future__ import annotations
from dataclasses import dataclass, field
from typing import Any

@dataclass
class Node:
    line: int = 1
    column: int = 1

@dataclass
class Program(Node):
    declarations: list[Any] = field(default_factory=list)

@dataclass
class VarDecl(Node):
    name: str = ""
    type_name: str | None = None

@dataclass
class FunctionDef(Node):
    name: str = ""
    params: list[VarDecl] = field(default_factory=list)
    returns: list[VarDecl] = field(default_factory=list)
    uses: list[VarDecl] = field(default_factory=list)
    requires: Any = None
    ensures: Any = None
    body: Any = None
    locals: dict[str, str] = field(default_factory=dict)
    param_names: set[str] = field(default_factory=set)

@dataclass
class FormulaDef(Node):
    name: str = ""
    params: list[VarDecl] = field(default_factory=list)
    predicate: Any = None

@dataclass
class Block(Node):
    statements: list[Any] = field(default_factory=list)

@dataclass
class Literal(Node):
    value: int | bool = 0

@dataclass
class Identifier(Node):
    name: str = ""

@dataclass
class UnaryOp(Node):
    op: str = ""
    operand: Any = None

@dataclass
class BinaryOp(Node):
    op: str = ""
    left: Any = None
    right: Any = None

@dataclass
class CallExpr(Node):
    name: str = ""
    args: list[Any] = field(default_factory=list)

@dataclass
class ArrayAccess(Node):
    array: Any = None
    index: Any = None

@dataclass
class Quantifier(Node):
    kind: str = "forall"
    variable: VarDecl | None = None
    predicate: Any = None

@dataclass
class Assign(Node):
    name: str = ""
    value: Any = None

@dataclass
class TupleAssign(Node):
    names: list[str] = field(default_factory=list)
    call: CallExpr | None = None

@dataclass
class IfStmt(Node):
    condition: Any = None
    then_block: Block | None = None
    else_branch: Any = None

@dataclass
class WhileStmt(Node):
    condition: Any = None
    invariant: Any = None
    body: Block | None = None

@dataclass
class AssertStmt(Node):
    condition: Any = None

@dataclass
class AssumeStmt(Node):
    condition: Any = None

@dataclass
class ReturnStmt(Node):
    expression: Any = None
