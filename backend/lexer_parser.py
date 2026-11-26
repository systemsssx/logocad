"""Lexer and recursive-descent parser for the LogoCAD industrial modeling DSL."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, List, Optional, Tuple


class SyntaxParseError(Exception):
    """Raised when LogoCAD source contains invalid syntax."""

    def __init__(self, message: str, line: int = 1, col: int = 1):
        super().__init__(f"第 {line} 行第 {col} 列: {message}")
        self.message = message
        self.line = line
        self.col = col


@dataclass(frozen=True)
class Token:
    kind: str  # NUMBER, STRING, IDENT, OP, LPAREN, RPAREN, LBRACE, RBRACE, LBRACKET, RBRACKET, COMMA, EQ, NEWLINE, EOF
    value: Any
    line: int
    col: int
    end_col: int = 0


# All command keywords (case-insensitive) that begin a statement
COMMAND_KEYWORDS = {
    # 3D cursor movement & pose
    "UP", "DOWN", "GO", "FD", "FORWARD", "BACK", "BK", "LEFT", "LT", "RIGHT", "RT",
    "JUMP", "MOVE", "ROTATE", "ROT", "PITCH", "YAW", "ROLL", "TWIST",
    "SET", "RESET", "PUSH", "POP", "HOME", "SAVE",
    # 2D drawing & boolean
    "DRAW", "DONE", "FILL", "ERASE", "CLIP", "CLEAR", "SCALE", "SCALE_TO",
    "OFFSET", "SHELL2D", "FILLET2D", "CHAMFER2D", "HULL2D",
    "TURN", "LEFT_TURN", "RIGHT_TURN", "ARC", "WIDTH", "CLOSE", "AT2D", "SHIFT2D",
    # 2D industrial shapes
    "CIRCLE", "RING", "ELLIPSE", "RECT", "POLY", "HEX", "TRAPEZOID",
    "SLOT", "ARC_SLOT", "D_SHAFT", "KEY_HOLE",
    "L_SECT", "U_SECT", "T_SECT", "I_SECT", "CROSS", "GEAR2D",
    # 3D loft / solid generation & voxels
    "BODY", "LINK", "STEP", "SHARP", "EXTRUDE", "REVOLVE",
    "BOX", "CYLINDER", "SPHERE", "CONE", "TUBE", "TORUS", "PRISM",
    "WEDGE", "LOFT_BOX", "DOME", "THREAD",
    # 3D booleans & quick holes & industrial finishing
    "PUNCH", "DRILL", "CBORE", "CSINK",
    "CUT", "DIFFERENCE", "UNION", "SUBTRACT", "INTERSECT",
    "FILLET", "CHAMFER", "SHELL", "THICKEN", "MIRROR", "NEW_PART", "MERGE_PARTS",
    "COLOR", "PAINT",
    # Control flow & declarations
    "VAR", "LET", "REPEAT", "IF", "ELIF", "ELSE", "END", "FUNC", "RETURN",
}

BLOCK_END_KEYWORDS = {"DONE", "END"}

# Keywords accepted as symbolic flag arguments on specific commands
DIRECTIONAL_FLAGS = {"TOP", "BOTTOM", "FRONT", "BACK", "LEFT", "RIGHT", "NONE", "ALL"}
MODE_FLAGS = {
    "THROUGH", "THRU", "INTERNAL", "EXTERNAL", "IN", "OUT",
    "STEP", "SHARP", "RULED", "SMOOTH", "OPEN",
}


def tokenize(source: str) -> List[Token]:
    tokens: List[Token] = []
    n = len(source)
    i = 0
    line = 1
    col = 1

    while i < n:
        ch = source[i]

        # Spaces & tabs
        if ch in (" ", "\t", "\r"):
            i += 1
            col += 1
            continue

        # Newline
        if ch == "\n":
            if not tokens or tokens[-1].kind != "NEWLINE":
                tokens.append(Token("NEWLINE", "\n", line, col))
            i += 1
            line += 1
            col = 1
            continue

        # Comments: //, #, ;
        if ch == "#" or ch == ";" or (ch == "/" and i + 1 < n and source[i + 1] == "/"):
            while i < n and source[i] != "\n":
                i += 1
            continue

        # Block comments /* ... */
        if ch == "/" and i + 1 < n and source[i + 1] == "*":
            start_line, start_col = line, col
            i += 2
            col += 2
            closed = False
            while i < n:
                if source[i] == "\n":
                    line += 1
                    col = 1
                    i += 1
                elif source[i] == "*" and i + 1 < n and source[i + 1] == "/":
                    i += 2
                    col += 2
                    closed = True
                    break
                else:
                    i += 1
                    col += 1
            if not closed:
                raise SyntaxParseError("块注释 /* ... */ 未闭合", start_line, start_col)
            continue

        # String literal
        if ch in ('"', "'"):
            quote = ch
            start_col = col
            i += 1
            col += 1
            buf = []
            closed = False
            while i < n:
                c = source[i]
                if c == "\n":
                    raise SyntaxParseError("字符串字面量未闭合", line, start_col)
                if c == "\\" and i + 1 < n:
                    nxt = source[i + 1]
                    esc = {"n": "\n", "t": "\t", "\\": "\\", '"': '"', "'": "'"}.get(nxt, nxt)
                    buf.append(esc)
                    i += 2
                    col += 2
                    continue
                if c == quote:
                    i += 1
                    col += 1
                    closed = True
                    break
                buf.append(c)
                i += 1
                col += 1
            if not closed:
                raise SyntaxParseError("字符串字面量未闭合", line, start_col)
            tokens.append(Token("STRING", "".join(buf), line, start_col, col))
            continue

        # Numbers (ints, floats, sci notation)
        if ch.isdigit() or (ch == "." and i + 1 < n and source[i + 1].isdigit()):
            start = i
            start_col = col
            has_dot = ch == "."
            i += 1
            col += 1
            while i < n and (source[i].isdigit() or (source[i] == "." and not has_dot)):
                if source[i] == ".":
                    has_dot = True
                i += 1
                col += 1
            if i < n and source[i] in ("e", "E"):
                j = i + 1
                if j < n and source[j] in ("+", "-"):
                    j += 1
                if j < n and source[j].isdigit():
                    i = j
                    while i < n and source[i].isdigit():
                        i += 1
                    col = start_col + (i - start)
            num_str = source[start:i]
            val = float(num_str) if ("." in num_str or "e" in num_str.lower()) else int(num_str)
            tokens.append(Token("NUMBER", val, line, start_col, col))
            continue

        # Identifiers & keywords (support unicode variable/anchor names or ASCII)
        if ch.isalpha() or ch == "_":
            start = i
            start_col = col
            while i < n and (source[i].isalnum() or source[i] == "_"):
                i += 1
                col += 1
            word = source[start:i]
            upper = word.upper()
            if upper in ("AND", "OR", "NOT"):
                tokens.append(Token("OP", upper, line, start_col, col))
            elif upper == "TRUE":
                tokens.append(Token("NUMBER", 1, line, start_col, col))
            elif upper == "FALSE":
                tokens.append(Token("NUMBER", 0, line, start_col, col))
            else:
                tokens.append(Token("IDENT", word, line, start_col, col))
            continue

        # Two-char operators
        two = source[i:i + 2]
        if two in ("==", "!=", "<=", ">=", "&&", "||", "**"):
            op_val = "AND" if two == "&&" else ("OR" if two == "||" else two)
            tokens.append(Token("OP", op_val, line, col, col + 2))
            i += 2
            col += 2
            continue

        # Single-char punctuation & operators
        if ch == "=":
            tokens.append(Token("EQ", "=", line, col, col + 1))
            i += 1
            col += 1
            continue
        if ch in "+-*/%^<>!":
            op_val = "NOT" if ch == "!" else ch
            tokens.append(Token("OP", op_val, line, col, col + 1))
            i += 1
            col += 1
            continue
        if ch == "(":
            tokens.append(Token("LPAREN", "(", line, col, col + 1))
            i += 1
            col += 1
            continue
        if ch == ")":
            tokens.append(Token("RPAREN", ")", line, col, col + 1))
            i += 1
            col += 1
            continue
        if ch == "{":
            tokens.append(Token("LBRACE", "{", line, col, col + 1))
            i += 1
            col += 1
            continue
        if ch == "}":
            tokens.append(Token("RBRACE", "}", line, col, col + 1))
            i += 1
            col += 1
            continue
        if ch == "[":
            tokens.append(Token("LBRACKET", "[", line, col, col + 1))
            i += 1
            col += 1
            continue
        if ch == "]":
            tokens.append(Token("RBRACKET", "]", line, col, col + 1))
            i += 1
            col += 1
            continue
        if ch == ",":
            tokens.append(Token("COMMA", ",", line, col, col + 1))
            i += 1
            col += 1
            continue

        raise SyntaxParseError(f"无法识别的字符 '{ch}'", line, col)

    tokens.append(Token("EOF", None, line, col))
    return tokens


# ---------------- AST Nodes ----------------

@dataclass
class Expr:
    line: int


@dataclass
class LiteralExpr(Expr):
    value: Any


@dataclass
class VarExpr(Expr):
    name: str


@dataclass
class UnaryExpr(Expr):
    op: str
    operand: Expr


@dataclass
class BinaryExpr(Expr):
    op: str
    left: Expr
    right: Expr


@dataclass
class CallExpr(Expr):
    name: str
    args: List[Expr]
    kwargs: List[Tuple[str, Expr]] = field(default_factory=list)


@dataclass
class ListExpr(Expr):
    items: List[Expr]


@dataclass
class Stmt:
    line: int


@dataclass
class VarDeclStmt(Stmt):
    name: str
    expr: Expr
    is_declaration: bool = True


@dataclass
class RepeatStmt(Stmt):
    count: Expr
    body: List[Stmt]
    index_var: Optional[str] = None
    end_line: int = 0


@dataclass
class IfStmt(Stmt):
    branches: List[Tuple[Optional[Expr], List[Stmt]]]
    end_line: int = 0


@dataclass
class FuncDefStmt(Stmt):
    name: str
    params: List[str]
    body: List[Stmt]
    end_line: int = 0


@dataclass
class ReturnStmt(Stmt):
    expr: Optional[Expr]


@dataclass
class BlockCmdStmt(Stmt):
    name: str
    args: List[Any]
    kwargs: List[Tuple[str, Any]]
    body: List[Stmt]
    end_line: int = 0


@dataclass
class CmdStmt(Stmt):
    name: str
    args: List[Any]
    kwargs: List[Tuple[str, Any]]


@dataclass
class SymbolicArg:
    """Represents a symbolic keyword/axis/face argument like X, TOP, THROUGH."""
    symbol: str
    line: int


class Parser:
    def __init__(self, tokens: List[Token]):
        self.tokens = tokens
        self.pos = 0

    def cur(self) -> Token:
        return self.tokens[self.pos]

    def peek(self, offset: int = 1) -> Token:
        idx = self.pos + offset
        if idx < len(self.tokens):
            return self.tokens[idx]
        return self.tokens[-1]

    def advance(self) -> Token:
        tok = self.tokens[self.pos]
        if self.pos < len(self.tokens) - 1:
            self.pos += 1
        return tok

    def skip_newlines(self) -> None:
        while self.cur().kind == "NEWLINE":
            self.advance()

    def expect(self, kind: str, msg: str) -> Token:
        tok = self.cur()
        if tok.kind != kind:
            raise SyntaxParseError(f"{msg}（当前遇到 '{tok.value}'）", tok.line, tok.col)
        return self.advance()

    def parse_program(self) -> List[Stmt]:
        stmts = self._parse_block_until(stop_keywords=set(), stop_brace=False)
        self.skip_newlines()
        if self.cur().kind != "EOF":
            tok = self.cur()
            raise SyntaxParseError(f"意外的结束标记 '{tok.value}'", tok.line, tok.col)
        return stmts

    def _parse_block_until(self, stop_keywords: set[str], stop_brace: bool) -> List[Stmt]:
        stmts: List[Stmt] = []
        while True:
            self.skip_newlines()
            tok = self.cur()
            if tok.kind == "EOF":
                if stop_keywords or stop_brace:
                    expected = "}" if stop_brace else "/".join(sorted(stop_keywords))
                    raise SyntaxParseError(f"代码块缺少结束标记 '{expected}'", tok.line, tok.col)
                break
            if stop_brace and tok.kind == "RBRACE":
                break
            if tok.kind == "IDENT" and tok.value.upper() in stop_keywords:
                break
            stmts.append(self.parse_stmt())
        return stmts

    def parse_stmt(self) -> Stmt:
        self.skip_newlines()
        tok = self.cur()

        if tok.kind != "IDENT":
            raise SyntaxParseError(f"期望指令或语句，实际遇到 '{tok.value}'", tok.line, tok.col)

        upper = tok.value.upper()

        # Variable declaration: VAR x = expr / LET x = expr
        if upper in ("VAR", "LET"):
            return self._parse_var_decl()

        # Control flow
        if upper == "REPEAT":
            return self._parse_repeat()
        if upper == "IF":
            return self._parse_if()
        if upper == "FUNC":
            return self._parse_func_def()
        if upper == "RETURN":
            line = tok.line
            self.advance()
            expr = None
            if self.cur().kind not in ("NEWLINE", "EOF", "RBRACE") and not (
                self.cur().kind == "IDENT" and self.cur().value.upper() in BLOCK_END_KEYWORDS
            ):
                expr = self.parse_expr()
            return ReturnStmt(line=line, expr=expr)

        # Standalone assignment: name = expr
        if self.peek().kind == "EQ":
            name_tok = self.advance()
            self.advance()  # '='
            expr = self.parse_expr()
            return VarDeclStmt(line=name_tok.line, name=name_tok.value, expr=expr, is_declaration=False)

        # Block commands
        if upper in ("DRAW", "BODY", "CUT", "DIFFERENCE", "INTERSECT", "SAVE", "AT2D"):
            return self._parse_block_cmd()

        # Command or user function call
        return self._parse_command_or_call()

    def _parse_var_decl(self) -> VarDeclStmt:
        kw = self.advance()
        name_tok = self.expect("IDENT", "变量声明缺少变量名")
        self.expect("EQ", f"变量 '{name_tok.value}' 赋值缺少 '='")
        expr = self.parse_expr()
        return VarDeclStmt(line=kw.line, name=name_tok.value, expr=expr, is_declaration=True)

    def _parse_block_header_and_body(
        self, stop_keywords: set[str]
    ) -> Tuple[List[Stmt], int]:
        if self.cur().kind == "LBRACE":
            self.advance()
            body = self._parse_block_until(set(), stop_brace=True)
            end_tok = self.expect("RBRACE", "缺少闭合 '}'")
            return body, end_tok.line
        # Allow single-line or multi-line until stop_keywords
        if self.cur().kind == "NEWLINE":
            self.skip_newlines()
        body = self._parse_block_until(stop_keywords, stop_brace=False)
        end_tok = self.cur()
        if end_tok.kind != "IDENT" or end_tok.value.upper() not in stop_keywords:
            raise SyntaxParseError(
                f"缺少闭合关键字 {'/'.join(sorted(stop_keywords))}",
                end_tok.line,
                end_tok.col,
            )
        self.advance()
        return body, end_tok.line

    def _parse_repeat(self) -> RepeatStmt:
        kw = self.advance()
        count_expr = self.parse_expr()
        index_var: Optional[str] = None
        if self.cur().kind == "IDENT" and self.cur().value.upper() == "AS":
            self.advance()
            idx_tok = self.expect("IDENT", "REPEAT ... AS 后缺少循环变量名")
            index_var = idx_tok.value
        body, end_line = self._parse_block_header_and_body({"END", "DONE"})
        return RepeatStmt(line=kw.line, count=count_expr, body=body, index_var=index_var, end_line=end_line)

    def _parse_if(self) -> IfStmt:
        kw = self.advance()
        branches: List[Tuple[Optional[Expr], List[Stmt]]] = []
        cond = self.parse_expr()
        stop_kws = {"ELIF", "ELSE", "END", "DONE"}
        use_brace = self.cur().kind == "LBRACE"
        if use_brace:
            self.advance()
            body = self._parse_block_until(set(), stop_brace=True)
            end_tok = self.expect("RBRACE", "IF 代码块缺少 '}'")
            end_line = end_tok.line
        else:
            self.skip_newlines()
            body = self._parse_block_until(stop_kws, stop_brace=False)
            end_line = kw.line
        branches.append((cond, body))

        while True:
            self.skip_newlines()
            tok = self.cur()
            if tok.kind == "IDENT" and tok.value.upper() == "ELIF":
                self.advance()
                elif_cond = self.parse_expr()
                if self.cur().kind == "LBRACE":
                    self.advance()
                    elif_body = self._parse_block_until(set(), stop_brace=True)
                    end_tok = self.expect("RBRACE", "ELIF 代码块缺少 '}'")
                    end_line = end_tok.line
                else:
                    self.skip_newlines()
                    elif_body = self._parse_block_until(stop_kws, stop_brace=False)
                branches.append((elif_cond, elif_body))
                continue
            if tok.kind == "IDENT" and tok.value.upper() == "ELSE":
                self.advance()
                if self.cur().kind == "LBRACE":
                    self.advance()
                    else_body = self._parse_block_until(set(), stop_brace=True)
                    end_tok = self.expect("RBRACE", "ELSE 代码块缺少 '}'")
                    end_line = end_tok.line
                else:
                    self.skip_newlines()
                    else_body = self._parse_block_until({"END", "DONE"}, stop_brace=False)
                branches.append((None, else_body))
                if not use_brace:
                    end_tok = self.cur()
                    if end_tok.kind == "IDENT" and end_tok.value.upper() in ("END", "DONE"):
                        end_line = end_tok.line
                        self.advance()
                    else:
                        raise SyntaxParseError("IF 语句缺少 END", end_tok.line, end_tok.col)
                break
            if not use_brace:
                if tok.kind == "IDENT" and tok.value.upper() in ("END", "DONE"):
                    end_line = tok.line
                    self.advance()
                else:
                    raise SyntaxParseError("IF 语句缺少 END", tok.line, tok.col)
            break

        return IfStmt(line=kw.line, branches=branches, end_line=end_line)

    def _parse_func_def(self) -> FuncDefStmt:
        kw = self.advance()
        name_tok = self.expect("IDENT", "FUNC 定义缺少函数名")
        params: List[str] = []
        if self.cur().kind == "LPAREN":
            self.advance()
            while self.cur().kind != "RPAREN":
                p = self.expect("IDENT", "FUNC 参数列表必须为变量名")
                params.append(p.value)
                if self.cur().kind == "COMMA":
                    self.advance()
                else:
                    break
            self.expect("RPAREN", "FUNC 参数列表缺少 ')'")
        else:
            # Allow space-separated params before NEWLINE or {
            while self.cur().kind == "IDENT":
                params.append(self.advance().value)
        body, end_line = self._parse_block_header_and_body({"END", "DONE"})
        return FuncDefStmt(line=kw.line, name=name_tok.value, params=params, body=body, end_line=end_line)

    def _parse_block_cmd(self) -> BlockCmdStmt:
        kw = self.advance()
        upper = kw.value.upper()
        args: List[Any] = []
        kwargs: List[Tuple[str, Any]] = []

        # Parse optional header args on the same line (e.g. AT2D 15 0 or BODY RULED)
        if upper in ("AT2D", "BODY"):
            args, kwargs = self._parse_cmd_args(upper, max_line=kw.line, cmd_end_col=kw.end_col)

        if upper in ("DRAW", "BODY"):
            stop_kws = {"DONE", "END"}
        else:
            stop_kws = {"END", "DONE"}

        body, end_line = self._parse_block_header_and_body(stop_kws)
        return BlockCmdStmt(line=kw.line, name=upper, args=args, kwargs=kwargs, body=body, end_line=end_line)

    def _parse_command_or_call(self) -> CmdStmt:
        cmd_tok = self.advance()
        upper = cmd_tok.value.upper()
        cmd_name = upper if upper in COMMAND_KEYWORDS else cmd_tok.value
        args, kwargs = self._parse_cmd_args(upper, max_line=cmd_tok.line, cmd_end_col=cmd_tok.end_col)
        return CmdStmt(line=cmd_tok.line, name=cmd_name, args=args, kwargs=kwargs)

    def _can_consume_flag(self, cmd_upper: str, tok: Token) -> Optional[str]:
        if tok.kind != "IDENT":
            return None
        u = tok.value.upper()
        if cmd_upper in ("ROTATE", "ROT", "MIRROR") and u in ("X", "Y", "Z"):
            return u
        if cmd_upper == "SHELL" and u in DIRECTIONAL_FLAGS:
            return u
        if cmd_upper in ("FILLET", "CHAMFER") and u in ("ALL", "TOP", "BOTTOM", "Z", "X", "Y", "EDGES", "VERT"):
            return u
        if cmd_upper in ("PUNCH", "DRILL", "CBORE", "CSINK") and u in ("THROUGH", "THRU"):
            return "THROUGH"
        if cmd_upper == "THREAD" and u in ("INTERNAL", "EXTERNAL", "IN", "OUT"):
            return u
        if cmd_upper == "BODY" and u in ("RULED", "SMOOTH", "OPEN"):
            return u
        return None

    def _parse_cmd_args(
        self, cmd_upper: str, max_line: int, cmd_end_col: int = -1
    ) -> Tuple[List[Any], List[Tuple[str, Any]]]:
        args: List[Any] = []
        kwargs: List[Tuple[str, Any]] = []

        # Parenthesized call style ONLY when '(' is directly attached to command: CMD(a, b)
        # Space-separated `CMD (a + b) c` keeps '(' as part of the first positional expression!
        if self.cur().kind == "LPAREN" and self.cur().col == cmd_end_col:
            self.advance()
            while self.cur().kind != "RPAREN":
                if self.cur().kind == "EOF":
                    raise SyntaxParseError(f"'{cmd_upper}(...)' 缺少右括号 ')'", self.cur().line, self.cur().col)
                if self.cur().kind == "IDENT" and self.peek().kind == "EQ":
                    k = self.advance().value.lower()
                    self.advance()
                    val = self._parse_arg_value(cmd_upper)
                    kwargs.append((k, val))
                else:
                    args.append(self._parse_arg_value(cmd_upper))
                if self.cur().kind == "COMMA":
                    self.advance()
                else:
                    break
            self.expect("RPAREN", f"'{cmd_upper}' 调用缺少 ')'")
            return args, kwargs

        # Space-separated command style up to end of line, '{', '}', or next command
        while True:
            tok = self.cur()
            if tok.kind in ("NEWLINE", "EOF", "LBRACE", "RBRACE"):
                break
            if tok.line != max_line:
                break

            # Stop before another command keyword unless this command explicitly accepts that word as a symbolic flag
            if tok.kind == "IDENT":
                u = tok.value.upper()
                if u in BLOCK_END_KEYWORDS:
                    break
                # Check kwarg: key=val
                if self.peek().kind == "EQ":
                    k = self.advance().value.lower()
                    self.advance()
                    kwargs.append((k, self._parse_arg_value(cmd_upper)))
                    if self.cur().kind == "COMMA":
                        self.advance()
                    continue

                # Check AT(x, y) / AT(x, y, z)
                if u == "AT" and self.peek().kind == "LPAREN":
                    call_node = self.parse_expr()
                    kwargs.append(("at", call_node))
                    if self.cur().kind == "COMMA":
                        self.advance()
                    continue

                sym = self._can_consume_flag(cmd_upper, tok)
                if sym is not None:
                    # Special care for SHELL 2 LEFT vs LEFT 10 on same line:
                    # Only consume directional word as flag if it's NOT immediately followed by a number/expr
                    # or if SHELL already has thickness and this is at end of statement.
                    self.advance()
                    args.append(SymbolicArg(sym, tok.line))
                    if self.cur().kind == "COMMA":
                        self.advance()
                    continue

                if u in COMMAND_KEYWORDS:
                    break

            args.append(self._parse_arg_value(cmd_upper, space_sep=True))
            if self.cur().kind == "COMMA":
                self.advance()

        return args, kwargs

    def _parse_arg_value(self, cmd_upper: str, space_sep: bool = False) -> Any:
        tok = self.cur()
        sym = self._can_consume_flag(cmd_upper, tok)
        if sym is not None:
            # Handle ROTATE X 90 vs ROTATE x y z:
            # Only treat X/Y/Z as symbolic axis if NOT followed by binary operator (+-*/)
            nxt = self.peek()
            if not (nxt.kind == "OP" and nxt.value in ("+", "-", "*", "/", "%")):
                self.advance()
                return SymbolicArg(sym, tok.line)
        return self.parse_expr(space_sep=space_sep)

    # ---------------- Expressions ----------------

    def parse_expr(self, space_sep: bool = False) -> Expr:
        return self._parse_or(space_sep=space_sep)

    def _parse_or(self, space_sep: bool = False) -> Expr:
        expr = self._parse_and(space_sep=space_sep)
        while self.cur().kind == "OP" and self.cur().value == "OR":
            op = self.advance()
            right = self._parse_and(space_sep=space_sep)
            expr = BinaryExpr(op.line, "OR", expr, right)
        return expr

    def _parse_and(self, space_sep: bool = False) -> Expr:
        expr = self._parse_equality(space_sep=space_sep)
        while self.cur().kind == "OP" and self.cur().value == "AND":
            op = self.advance()
            right = self._parse_equality(space_sep=space_sep)
            expr = BinaryExpr(op.line, "AND", expr, right)
        return expr

    def _parse_equality(self, space_sep: bool = False) -> Expr:
        expr = self._parse_comparison(space_sep=space_sep)
        while self.cur().kind == "OP" and self.cur().value in ("==", "!="):
            op = self.advance()
            right = self._parse_comparison(space_sep=space_sep)
            expr = BinaryExpr(op.line, op.value, expr, right)
        return expr

    def _parse_comparison(self, space_sep: bool = False) -> Expr:
        expr = self._parse_term(space_sep=space_sep)
        while self.cur().kind == "OP" and self.cur().value in ("<", ">", "<=", ">="):
            op = self.advance()
            right = self._parse_term(space_sep=space_sep)
            expr = BinaryExpr(op.line, op.value, expr, right)
        return expr

    def _parse_term(self, space_sep: bool = False) -> Expr:
        expr = self._parse_factor()
        while self.cur().kind == "OP" and self.cur().value in ("+", "-"):
            op = self.cur()
            if space_sep and op.value == "-":
                # In space-separated command args like `AT2D -42 -30`, a '-' preceded by whitespace
                # and directly glued to the next token (`-30`) starts a new negative argument!
                prev_tok = self.tokens[self.pos - 1] if self.pos > 0 else None
                nxt_tok = self.peek()
                spaced_before = prev_tok is not None and (prev_tok.line != op.line or prev_tok.end_col < op.col)
                glued_after = nxt_tok.line == op.line and nxt_tok.col == op.end_col
                if spaced_before and glued_after:
                    break
            self.advance()
            right = self._parse_factor()
            expr = BinaryExpr(op.line, op.value, expr, right)
        return expr

    def _parse_factor(self) -> Expr:
        expr = self._parse_power()
        while self.cur().kind == "OP" and self.cur().value in ("*", "/", "%"):
            op = self.advance()
            right = self._parse_power()
            expr = BinaryExpr(op.line, op.value, expr, right)
        return expr

    def _parse_power(self) -> Expr:
        expr = self._parse_unary()
        while self.cur().kind == "OP" and self.cur().value in ("^", "**"):
            op = self.advance()
            right = self._parse_unary()
            expr = BinaryExpr(op.line, "**", expr, right)
        return expr

    def _parse_unary(self) -> Expr:
        tok = self.cur()
        if tok.kind == "OP" and tok.value in ("-", "+", "NOT"):
            self.advance()
            operand = self._parse_unary()
            return UnaryExpr(tok.line, tok.value, operand)
        return self._parse_primary()

    def _parse_primary(self) -> Expr:
        tok = self.cur()
        if tok.kind == "NUMBER":
            self.advance()
            return LiteralExpr(tok.line, tok.value)
        if tok.kind == "STRING":
            self.advance()
            return LiteralExpr(tok.line, tok.value)
        if tok.kind == "LPAREN":
            self.advance()
            expr = self.parse_expr()
            self.expect("RPAREN", "表达式缺少右括号 ')'")
            return expr
        if tok.kind == "LBRACKET":
            self.advance()
            items: List[Expr] = []
            while self.cur().kind != "RBRACKET":
                items.append(self.parse_expr())
                if self.cur().kind == "COMMA":
                    self.advance()
                else:
                    break
            self.expect("RBRACKET", "列表缺少 ']'")
            return ListExpr(tok.line, items)
        if tok.kind == "IDENT":
            self.advance()
            if self.cur().kind == "LPAREN":
                self.advance()
                args: List[Expr] = []
                kwargs: List[Tuple[str, Expr]] = []
                while self.cur().kind != "RPAREN":
                    if self.cur().kind == "IDENT" and self.peek().kind == "EQ":
                        k = self.advance().value.lower()
                        self.advance()
                        kwargs.append((k, self.parse_expr()))
                    else:
                        args.append(self.parse_expr())
                    if self.cur().kind == "COMMA":
                        self.advance()
                    else:
                        break
                self.expect("RPAREN", f"函数 '{tok.value}(...)' 缺少 ')'")
                return CallExpr(tok.line, tok.value, args, kwargs)
            return VarExpr(tok.line, tok.value)

        raise SyntaxParseError(f"表达式语法错误，意外遇到 '{tok.value}'", tok.line, tok.col)


def parse_source(source: str) -> List[Stmt]:
    tokens = tokenize(source)
    parser = Parser(tokens)
    return parser.parse_program()
