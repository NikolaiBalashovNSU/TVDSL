from __future__ import annotations
from .ast import *
from .lexer import Token, tokenize, LexError

class ParseError(Exception):
    def __init__(self, message: str, token: Token):
        super().__init__(f"Синтаксическая ошибка ({token.line}:{token.column}): {message}")
        self.message, self.line, self.column = message, token.line, token.column

class Parser:
    def __init__(self, tokens: list[Token]):
        self.tokens = tokens
        self.pos = 0

    @property
    def current(self) -> Token:
        return self.tokens[min(self.pos, len(self.tokens)-1)]

    def accept(self, kind: str) -> Token | None:
        if self.current.kind == kind:
            t = self.current; self.pos += 1; return t
        return None

    def expect(self, kind: str, description: str | None = None) -> Token:
        if self.current.kind != kind:
            raise ParseError(f"ожидалось {description or kind}, получено {self.current.value!r}", self.current)
        t = self.current; self.pos += 1; return t

    def parse(self) -> Program:
        declarations = []
        start = self.current
        while self.current.kind != "EOF":
            if self.current.kind == "FUNCTION":
                declarations.append(self.parse_function())
            elif self.current.kind == "IDENT":
                declarations.append(self.parse_formula())
            else:
                raise ParseError("на верхнем уровне ожидалось объявление функции или формулы", self.current)
        if not declarations:
            raise ParseError("пустая программа", start)
        return Program(start.line, start.column, declarations)

    def parse_var_decl(self) -> VarDecl:
        name = self.expect("IDENT", "имя переменной")
        typ = None
        if self.accept("COLON"):
            t = self.current
            if self.accept("TYPE_INT"):
                typ = "int"
            elif self.accept("TYPE_BOOL"):
                typ = "bool"
            else:
                raise ParseError("ожидался тип int или bool", t)
            if self.accept("LBRACKET"):
                self.expect("RBRACKET", "']'")
                if typ != "int":
                    raise ParseError("поддерживаются только массивы int[]", t)
                typ += "[]"
        return VarDecl(name.line, name.column, name.value, typ)

    def parse_var_list(self) -> list[VarDecl]:
        values = [self.parse_var_decl()]
        while self.accept("COMMA"):
            values.append(self.parse_var_decl())
        return values

    def parse_parens_list(self) -> list[VarDecl]:
        self.expect("LPAREN")
        params = [] if self.current.kind == "RPAREN" else self.parse_var_list()
        self.expect("RPAREN", "')'")
        return params

    def parse_function(self) -> FunctionDef:
        start = self.expect("FUNCTION")
        name = self.expect("IDENT", "имя функции")
        params = self.parse_parens_list()
        requires = None
        returns: list[VarDecl] = []
        ensures = None
        uses: list[VarDecl] = []
        if self.accept("REQUIRES"):
            requires = self.parse_condition()
        if self.accept("RETURNS"):
            returns = self.parse_var_list()
        if self.accept("ENSURES"):
            ensures = self.parse_condition()
        if self.accept("USES"):
            uses = self.parse_var_list()
        body = self.parse_block()
        return FunctionDef(start.line, start.column, name.value, params, returns, uses, requires, ensures, body)

    def parse_formula(self) -> FormulaDef:
        name = self.expect("IDENT")
        params = self.parse_parens_list()
        self.expect("IMPLIES", "'=>'")
        predicate = self.parse_condition()
        self.expect("SEMICOLON", "';'")
        return FormulaDef(name.line, name.column, name.value, params, predicate)

    def parse_block(self) -> Block:
        start = self.expect("LBRACE", "'{'")
        stmts = []
        while self.current.kind not in ("RBRACE", "EOF"):
            stmts.append(self.parse_statement())
        self.expect("RBRACE", "'}'")
        return Block(start.line, start.column, stmts)

    def parse_statement(self):
        k = self.current.kind
        if k == "IF": return self.parse_if()
        if k == "WHILE": return self.parse_while()
        if k == "ASSERT":
            t = self.expect("ASSERT"); e = self.parse_condition(); self.expect("SEMICOLON", "';'")
            return AssertStmt(t.line, t.column, e)
        if k == "ASSUME":
            t = self.expect("ASSUME"); e = self.parse_condition(); self.expect("SEMICOLON", "';'")
            return AssumeStmt(t.line, t.column, e)
        if k == "RETURN":
            t = self.expect("RETURN")
            expr = None if self.current.kind == "SEMICOLON" else self.parse_expression()
            self.expect("SEMICOLON", "';'")
            return ReturnStmt(t.line, t.column, expr)
        return self.parse_assignment_or_expression()

    def parse_if(self) -> IfStmt:
        t = self.expect("IF"); self.expect("LPAREN")
        cond = self.parse_condition(); self.expect("RPAREN", "')'")
        then = self.parse_block()
        other = None
        if self.accept("ELSE"):
            other = self.parse_if() if self.current.kind == "IF" else self.parse_block()
        return IfStmt(t.line, t.column, cond, then, other)

    def parse_while(self) -> WhileStmt:
        t = self.expect("WHILE"); self.expect("LPAREN")
        cond = self.parse_condition(); self.expect("RPAREN", "')'")
        invariant = self.parse_condition() if self.accept("INVARIANT") else None
        body = self.parse_block()
        return WhileStmt(t.line, t.column, cond, invariant, body)

    def parse_assignment_or_expression(self):
        expr = self.parse_expression()
        if self.current.kind == "COMMA" and isinstance(expr, Identifier):
            names = [expr.name]
            while self.accept("COMMA"):
                names.append(self.expect("IDENT", "имя целевой переменной").value)
            self.expect("ASSIGN", "'='")
            call = self.parse_expression()
            if not isinstance(call, CallExpr):
                raise ParseError("множественное присваивание должно получать результат вызова функции", self.current)
            self.expect("SEMICOLON", "';'")
            return TupleAssign(expr.line, expr.column, names, call)
        if self.accept("ASSIGN"):
            value = self.parse_expression()
            self.expect("SEMICOLON", "';'")
            if isinstance(expr, Identifier):
                return Assign(expr.line, expr.column, expr.name, value)
            if isinstance(expr, ArrayAccess) and isinstance(expr.array, Identifier):
                update = CallExpr(expr.line, expr.column, "__array_update__", [expr.array, expr.index, value])
                return Assign(expr.line, expr.column, expr.array.name, update)
            raise ParseError("левая часть присваивания должна быть переменной или элементом массива", self.current)
        self.expect("SEMICOLON", "';'")
        return expr

    
    def parse_condition(self):
        return self.parse_implication()

    def parse_quantifier(self):
        t = self.current
        self.pos += 1
        self.expect("LPAREN")
        var = self.parse_var_decl()
        self.expect("PIPE", "'|'")
        predicate = self.parse_condition()
        self.expect("RPAREN", "')'")
        return Quantifier(t.line, t.column, t.value, var, predicate)

    def parse_not(self):
        if self.current.kind in ("FORALL", "EXISTS"):
            return self.parse_quantifier()

        if self.current.kind == "IDENT" and self.current.value == "not":
            op = self.current
            self.pos += 1
            return UnaryOp(op.line, op.column, "not", self.parse_not())

        return self.parse_equality()


    def parse_implication(self):
        left = self.parse_or()
        if self.accept("IMPLIES"):
            op = self.tokens[self.pos-1]
            right = self.parse_implication()
            return BinaryOp(op.line, op.column, op.value, left, right)
        return left

    def parse_or(self):
        node = self.parse_and()
        while self.current.kind == "IDENT" and self.current.value == "or":
            op = self.current; self.pos += 1
            node = BinaryOp(op.line, op.column, op.value, node, self.parse_and())
        return node

    def parse_and(self):
        node = self.parse_not()
        while self.current.kind == "IDENT" and self.current.value == "and":
            op = self.current; self.pos += 1
            node = BinaryOp(op.line, op.column, op.value, node, self.parse_not())
        return node


    def parse_expression(self):
        return self.parse_condition()

    def parse_equality(self):
        node = self.parse_additive()
        while self.current.kind in ("EQ", "NE", "LT", "GT", "LE", "GE"):
            op = self.current; self.pos += 1
            node = BinaryOp(op.line, op.column, op.value, node, self.parse_additive())
        return node

    def parse_additive(self):
        node = self.parse_multiplicative()
        while self.current.kind in ("PLUS", "MINUS"):
            op = self.current; self.pos += 1
            node = BinaryOp(op.line, op.column, op.value, node, self.parse_multiplicative())
        return node

    def parse_multiplicative(self):
        node = self.parse_unary()
        while self.current.kind in ("STAR", "SLASH"):
            op = self.current; self.pos += 1
            node = BinaryOp(op.line, op.column, op.value, node, self.parse_unary())
        return node

    def parse_unary(self):
        if self.current.kind in ("MINUS", "PIPE"):
            op = self.current; self.pos += 1
            return UnaryOp(op.line, op.column, op.value, self.parse_unary())
        if self.current.kind == "IDENT" and self.current.value == "not":
            op = self.current; self.pos += 1
            return UnaryOp(op.line, op.column, op.value, self.parse_unary())
        return self.parse_postfix()

    def parse_postfix(self):
        node = self.parse_primary()
        while True:
            if self.accept("LPAREN"):
                args = []
                if self.current.kind != "RPAREN":
                    args.append(self.parse_expression())
                    while self.accept("COMMA"):
                        args.append(self.parse_expression())
                self.expect("RPAREN", "')'")
                if not isinstance(node, Identifier):
                    raise ParseError("вызывать можно только функцию по имени", self.current)
                node = CallExpr(node.line, node.column, node.name, args)
            elif self.accept("LBRACKET"):
                index = self.parse_expression()
                self.expect("RBRACKET", "']'")
                node = ArrayAccess(node.line, node.column, node, index)
            else:
                return node

    def parse_primary(self):
        t = self.current
        if self.accept("INT"):
            return Literal(t.line, t.column, int(t.value))
        if self.accept("TRUE"):
            return Literal(t.line, t.column, True)
        if self.accept("FALSE"):
            return Literal(t.line, t.column, False)
        if self.accept("IDENT") or self.accept("LENGTH"):
            return Identifier(t.line, t.column, t.value)
        if self.accept("LPAREN"):
            expr = self.parse_expression()
            self.expect("RPAREN", "')'")
            return expr
        raise ParseError("ожидалось выражение", t)

def parse_source(source: str) -> Program:
    return Parser(tokenize(source)).parse()
