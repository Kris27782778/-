"""顧客註冊（docs/09 第 2.4 節）。

- 一律註冊成顧客；角色不從請求讀取，所以不能註冊成管理者。
- 不收電話：`phone_hash` 本來就可以是空的，少收一項個資（憲法第三條第 5 款）。
- 帳號不分大小寫比對是否重複，避免 `Amy` 和 `amy` 兩個帳號讓人分不清。
"""

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.passwords import hash_password
from app.models.system2 import User
from app.schemas.system2.enums import Role
from app.services.system2.errors import AlreadyExists

# 帳號重複時固定回這句，不透露更多
USERNAME_TAKEN = "這個帳號已經有人使用，請換一個"


def register_customer(db: Session, username: str, name: str, password: str) -> User:
    taken = db.scalar(select(User.id).where(func.lower(User.username) == username.lower()))
    if taken is not None:
        raise AlreadyExists(USERNAME_TAKEN)
    user = User(
        username=username,
        name=name,
        password_hash=hash_password(password),
        role=Role.CUSTOMER,
    )
    db.add(user)
    try:
        db.commit()
    except IntegrityError:
        # 兩個人同時註冊同一個帳號：資料庫的 unique 擋下後一個
        db.rollback()
        raise AlreadyExists(USERNAME_TAKEN) from None
    db.refresh(user)
    return user
