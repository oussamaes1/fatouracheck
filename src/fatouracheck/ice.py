"""ICE (Identifiant Commun de l'Entreprise): 9 digits company, 4 establishment, 2 control key."""
import re
from typing import Optional


def ice_key(first_13_digits: str) -> str:
    """The control key that makes the full 15-digit number divisible by 97."""
    if not re.fullmatch(r"[0-9]{13}", first_13_digits):
        raise ValueError("expected 13 digits")
    return f"{97 - int(first_13_digits) * 100 % 97:02d}"


def ice_problem(ice: str) -> Optional[str]:
    """None when well formed, else 'format' or 'key'. It cannot tell if the company exists."""
    digits = re.sub(r"[\s.\-]", "", ice)
    if not re.fullmatch(r"[0-9]{15}", digits):
        return "format"
    return None if digits[13:] == ice_key(digits[:13]) else "key"
