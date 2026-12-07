"""
doea_jsl.py - a tolerant reader for the JSL that JMP writes into tables

DOE tables carry their analysis plan as JSL: the Model table script
(Fit Model( Y( ... ), Effects( ... ), ... )), the DOE Dialog script and the
column properties. JSL returns these to the add-in as text (Char( Name Expr( ... ) )
or Get Script). This module turns that text into a small tree, so the add-in
can read the planned model and write a changed one, without evaluating JSL.

Only reading. Names may contain spaces (Fit Model, No Intercept, Catalyst
loading). Every node keeps its source span, so regenerated scripts reuse the
exact text JMP wrote (column references with odd characters, options).

Node = dict with "t" (type) and "src" (original text):
  call   {"name", "args"}        Name( a, b )
  name   {"name"}                Continuous, RS, Run
  col    {"name"}                :Temp, :Name( "x" ), :"x"n
  str    {"v"}                   "text"
  num    {"v"}                   1.5 (None for the missing value ".")
  list   {"items"}               { a, b }
  matrix {"items"}               [1 2, 3 4]  (numbers, flat)
  op     {"op", "a", "b"}        a & b, a * b, a << b
  neg    {"a"}                   -a, !a
  sub    {"a", "index"}          :B[:A] (nesting), x[1]
"""

import re

_OPS = [
    ("<<", 1), ("||", 6), ("|", 3), ("&", 4), ("==", 5), ("!=", 5), ("<=", 5), (">=", 5),
    ("<", 5), (">", 5), ("=", 2), ("+", 7), ("-", 7), ("*", 8), ("/", 8), ("^", 9), ("::", 11),
]
_OP_PREC = dict(_OPS)


class JslError(ValueError):
    pass


def _tokens(text):
    """List of (kind, value, start, end)."""
    out = []
    i, n = 0, len(text)
    while i < n:
        ch = text[i]
        if ch in " \t\r\n":
            i += 1
            continue
        if text.startswith("//", i):
            j = text.find("\n", i)
            i = n if j < 0 else j
            continue
        if text.startswith("/*", i):
            # JSL block comments nest
            depth, j = 1, i + 2
            while j < n and depth:
                if text.startswith("/*", j):
                    depth += 1
                    j += 2
                elif text.startswith("*/", j):
                    depth -= 1
                    j += 2
                else:
                    j += 1
            i = j
            continue
        if text.startswith('"\\[', i):          # raw string "\[ ... ]\"
            j = text.find(']\\"', i + 3)
            if j < 0:
                raise JslError("unclosed raw string")
            out.append(("str", text[i + 3:j], i, j + 3))
            i = j + 3
            continue
        if ch == '"':
            j, buf = i + 1, []
            while j < n and text[j] != '"':
                if text.startswith("\\!", j) and j + 2 < n:
                    esc = text[j + 2]
                    buf.append({"N": "\n", "n": "\n", "r": "\r", "t": "\t", '"': '"', "\\": "\\", "0": ""}.get(esc, esc))
                    j += 3
                    continue
                buf.append(text[j])
                j += 1
            if j >= n:
                raise JslError("unclosed string")
            j += 1
            if j < n and text[j] == "n" and (j + 1 >= n or not (text[j + 1].isalnum() or text[j + 1] == "_")):
                out.append(("qname", "".join(buf), i, j + 1))   # "odd name"n
                i = j + 1
            else:
                out.append(("str", "".join(buf), i, j))
                i = j
            continue
        if ch.isdigit() or (ch == "." and i + 1 < n and text[i + 1].isdigit()):
            m = re.match(r"(\d+\.?\d*|\.\d+)([eE][-+]?\d+)?", text[i:])
            out.append(("num", float(m.group(0)), i, i + m.end()))
            i += m.end()
            continue
        if ch == ".":
            out.append(("num", None, i, i + 1))          # missing value
            i += 1
            continue
        if ch.isalpha() or ch == "_":
            # names may contain single spaces between words: Fit Model, No Intercept
            j = i
            while j < n:
                c = text[j]
                if c.isalnum() or c in "_.'%#?":
                    j += 1
                elif c == " " and j + 1 < n and (text[j + 1].isalnum() or text[j + 1] == "_"):
                    j += 1
                else:
                    break
            out.append(("name", text[i:j].strip(), i, j))
            i = j
            continue
        two = text[i:i + 2]
        if two in _OP_PREC:
            out.append(("op", two, i, i + 2))
            i += 2
            continue
        if ch in "(){}[],;":
            out.append(("p", ch, i, i + 1))
            i += 1
            continue
        if ch == ":":
            out.append(("colon", ":", i, i + 1))
            i += 1
            continue
        if ch in _OP_PREC or ch == "!":
            out.append(("op", ch, i, i + 1))
            i += 1
            continue
        raise JslError("unexpected character %r at %d" % (ch, i))
    return out


class _Parser:
    def __init__(self, text):
        self.text = text
        self.toks = _tokens(text)
        self.k = 0

    def peek(self, kind=None, value=None):
        if self.k >= len(self.toks):
            return None
        t = self.toks[self.k]
        if kind and t[0] != kind:
            return None
        if value is not None and t[1] != value:
            return None
        return t

    def take(self, kind=None, value=None):
        t = self.peek(kind, value)
        if t is None:
            got = self.toks[self.k] if self.k < len(self.toks) else ("end", "", len(self.text), len(self.text))
            raise JslError("expected %s %s, got %r at %d" % (kind or "", value or "", got[1], got[2]))
        self.k += 1
        return t

    def node(self, d, start, end):
        d["src"] = self.text[start:end]
        d["_s"], d["_e"] = start, end
        return d

    def parse_all(self):
        items = []
        while self.peek():
            if self.peek("p", ";"):
                self.k += 1
                continue
            items.append(self.expr(0))
            if self.peek("p", ";"):
                self.k += 1
        return items

    def expr(self, min_prec):
        left = self.unary()
        while True:
            t = self.peek("op")
            if t is None or t[1] == "!":
                break
            prec = _OP_PREC[t[1]]
            if prec < min_prec:
                break
            self.k += 1
            right = self.expr(prec + 1)
            left = self.node({"t": "op", "op": t[1], "a": left, "b": right}, left["_s"], right["_e"])
        return left

    def unary(self):
        t = self.peek("op")
        if t and t[1] in ("-", "!"):
            self.k += 1
            a = self.unary()
            return self.node({"t": "neg", "op": t[1], "a": a}, t[2], a["_e"])
        return self.postfix(self.primary())

    def postfix(self, n):
        while self.peek("p", "["):
            self.k += 1
            idx = []
            while not self.peek("p", "]"):
                idx.append(self.expr(0))
                if self.peek("p", ","):
                    self.k += 1
            end = self.take("p", "]")
            n = self.node({"t": "sub", "a": n, "index": idx}, n["_s"], end[3])
        return n

    def args(self):
        out = []
        while not self.peek("p", ")"):
            if self.peek("p", ","):          # empty argument
                self.k += 1
                continue
            out.append(self.expr(0))
            if self.peek("p", ","):
                self.k += 1
            elif not self.peek("p", ")"):
                t = self.toks[self.k] if self.k < len(self.toks) else None
                raise JslError("expected , or ) at %s" % (t[2] if t else "end"))
        return out, self.take("p", ")")

    def primary(self):
        t = self.peek()
        if t is None:
            raise JslError("unexpected end")
        kind, val, s, e = t
        if kind == "num":
            self.k += 1
            return self.node({"t": "num", "v": val}, s, e)
        if kind == "str":
            self.k += 1
            return self.node({"t": "str", "v": val}, s, e)
        if kind == "qname":
            self.k += 1
            return self.node({"t": "name", "name": val}, s, e)
        if kind == "colon":
            self.k += 1
            if self.peek("colon"):           # ::global
                self.k += 1
                n2 = self.primary()
                return self.node({"t": "name", "name": n2.get("name", "")}, s, n2["_e"])
            nt = self.peek()
            if nt and nt[0] == "name" and nt[1] == "Name" and self.k + 1 < len(self.toks) and \
                    self.toks[self.k + 1][1] == "(":
                self.k += 2
                inner = self.take("str")
                end = self.take("p", ")")
                return self.node({"t": "col", "name": inner[1]}, s, end[3])
            if nt and nt[0] in ("name", "qname"):
                self.k += 1
                return self.node({"t": "col", "name": nt[1]}, s, nt[3])
            raise JslError("column name expected after ':' at %d" % s)
        if kind == "name":
            self.k += 1
            if self.peek("p", "("):
                self.k += 1
                a, end = self.args()
                return self.node({"t": "call", "name": val, "args": a}, s, end[3])
            return self.node({"t": "name", "name": val}, s, e)
        if kind == "p" and val == "(":
            self.k += 1
            inner = self.expr(0)
            end = self.take("p", ")")
            inner = dict(inner)
            return self.node(inner, s, end[3])
        if kind == "p" and val == "{":
            self.k += 1
            items = []
            while not self.peek("p", "}"):
                if self.peek("p", ","):
                    self.k += 1
                    continue
                items.append(self.expr(0))
                if self.peek("p", ","):
                    self.k += 1
            end = self.take("p", "}")
            return self.node({"t": "list", "items": items}, s, end[3])
        if kind == "p" and val == "[":
            self.k += 1
            nums = []
            while not self.peek("p", "]"):
                tk = self.take()
                if tk[0] == "num":
                    nums.append(tk[1])
                elif tk[0] == "op" and tk[1] == "-" and self.peek("num"):
                    v = self.take("num")[1]
                    nums.append(-v if v is not None else None)
                elif tk[0] == "p" and tk[1] in ",;":
                    continue
                else:
                    raise JslError("unexpected %r in matrix at %d" % (tk[1], tk[2]))
            end = self.take("p", "]")
            return self.node({"t": "matrix", "items": nums}, s, end[3])
        raise JslError("unexpected %r at %d" % (val, s))


def parse(text):
    """JSL text -> list of top-level nodes. Raises JslError."""
    return _Parser(text or "").parse_all()


def parse_one(text):
    nodes = parse(text)
    if len(nodes) != 1:
        raise JslError("expected one expression, found %d" % len(nodes))
    return nodes[0]


def walk(node):
    """All nodes below (and including) node, depth first."""
    if isinstance(node, list):
        for x in node:
            yield from walk(x)
        return
    if not isinstance(node, dict):
        return
    yield node
    for key in ("args", "items", "index"):
        for x in node.get(key) or []:
            if isinstance(x, dict):
                yield from walk(x)
    for key in ("a", "b"):
        if isinstance(node.get(key), dict):
            yield from walk(node[key])


def find_calls(node, name):
    """Every call named `name` (case- and space-insensitive) below node."""
    want = _norm(name)
    return [n for n in walk(node) if n.get("t") == "call" and _norm(n["name"]) == want]


def _norm(name):
    return re.sub(r"\s+", "", str(name or "")).lower()


def arg(call, name):
    """The first argument call named `name` of a call node, or None."""
    want = _norm(name)
    for a in call.get("args") or []:
        if a.get("t") == "call" and _norm(a["name"]) == want:
            return a
        if a.get("t") == "name" and _norm(a["name"]) == want:
            return a
    return None


def value(node):
    """Plain Python value of a literal node (str, number, list), else None."""
    if not isinstance(node, dict):
        return None
    t = node.get("t")
    if t in ("str", "num"):
        return node["v"]
    if t == "neg" and node.get("op") == "-" and node["a"].get("t") == "num" and node["a"]["v"] is not None:
        return -node["a"]["v"]
    if t == "list":
        return [value(x) for x in node["items"]]
    if t == "matrix":
        return list(node["items"])
    if t == "name":
        return node["name"]
    return None


def col_text(name):
    """JSL column reference for a column name, in the form JMP writes it."""
    if re.fullmatch(r"[A-Za-z_][A-Za-z0-9_ ]*", name) and not name.endswith(" "):
        return ":" + name
    return ':Name( "%s" )' % name.replace('"', '\\!"')
