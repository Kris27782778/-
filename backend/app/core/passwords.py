"""密碼與電話的雜湊（System 2）。只用標準函式庫，不另外加套件。

- 密碼：PBKDF2-SHA256，格式 `pbkdf2_sha256$迭代次數$salt$hash`。登入 API 用 verify_password 比對。
- 電話：只存雜湊值（憲法第三條第 5 款），只留數字後再雜湊，`0912-345-678` 與 `0912345678` 相同。
"""

import hashlib
import hmac
import re
import secrets

_ALGORITHM = "pbkdf2_sha256"
_ITERATIONS = 200_000


def hash_password(password: str, *, iterations: int = _ITERATIONS) -> str:
    salt = secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt.encode(), iterations).hex()
    return f"{_ALGORITHM}${iterations}${salt}${digest}"


def verify_password(password: str, stored: str) -> bool:
    try:
        algorithm, iterations, salt, digest = stored.split("$")
    except ValueError:
        return False
    if algorithm != _ALGORITHM:
        return False
    candidate = hashlib.pbkdf2_hmac(
        "sha256", password.encode(), salt.encode(), int(iterations)
    ).hex()
    return hmac.compare_digest(candidate, digest)


def hash_phone(phone: str) -> str:
    digits = re.sub(r"\D", "", phone)
    return hashlib.sha256(digits.encode()).hexdigest()
