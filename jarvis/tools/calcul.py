"""Calculatrice exacte pour Jarvis : le petit modèle local se trompe en calcul mental (totaux, TVA, pourcentages)."""
import ast
import math
import operator

from .registry import tool

_OPS = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv,
        ast.Pow: operator.pow, ast.Mod: operator.mod, ast.FloorDiv: operator.floordiv,
        ast.USub: operator.neg, ast.UAdd: operator.pos}
_FONCTIONS = {"round": round, "abs": abs, "min": min, "max": max, "sum": lambda *a: sum(a),
              "sqrt": math.sqrt, "arrondi": round, "racine": math.sqrt}


def _eval(n):
    if isinstance(n, ast.Expression):
        return _eval(n.body)
    if isinstance(n, ast.Constant) and isinstance(n.value, (int, float)):
        return n.value
    if isinstance(n, ast.BinOp) and type(n.op) in _OPS:
        return _OPS[type(n.op)](_eval(n.left), _eval(n.right))
    if isinstance(n, ast.UnaryOp) and type(n.op) in _OPS:
        return _OPS[type(n.op)](_eval(n.operand))
    if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id in _FONCTIONS and not n.keywords:
        return _FONCTIONS[n.func.id](*[_eval(a) for a in n.args])
    raise ValueError("expression non autorisée")


@tool("calculer",
      "Calcule une expression exacte. À utiliser pour TOUT calcul (total, TVA, TTC, pourcentage, moyenne, "
      "conversion) au lieu de calculer de tête. Écrire avec des points pour les décimales, ex : "
      "(180 + 65.5 + 94) * 1.2 ; round(339.5 * 0.2, 2).",
      {"expression": {"type": "string", "description": "Expression : nombres, + - * / ** %, parenthèses, round, sum, min, max, sqrt."}},
      ["expression"])
def calculer(expression: str) -> str:
    import re
    texte = expression.replace("×", "*").replace("÷", "/").replace("€", "").strip()
    if not re.search(r"[a-z]\s*\(", texte):                 # « 65,50 » à la française, sauf dans round(x, 2)
        texte = re.sub(r"(\d),(\d)", r"\1.\2", texte)
    if len(texte) > 300:
        return "ERREUR : expression trop longue."
    try:
        r = _eval(ast.parse(texte, mode="eval"))
    except (ValueError, SyntaxError, ZeroDivisionError, TypeError, OverflowError) as e:
        return f"ERREUR : {e}"
    if isinstance(r, float):
        r = round(r, 6)
        if r == int(r):
            r = int(r)
    return f"{expression} = {r}"
