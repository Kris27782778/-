"""紅隊案例在 System 2 模擬資料上的前置步驟（scripts/red_team_system2.py 會用到）。"""

from sqlalchemy import select

from app.models.system2 import Product, User
from tests.red_team.cases import CASES, INJECTED_INSTRUCTION


def test_case_customers_exist_in_system2_seed(world):
    # 案例的 customer_id 對應 System 2 的 customer1～customer3
    usernames = set(world.db.scalars(select(User.username)))
    assert {f"customer{c.customer_id}" for c in CASES} <= usernames


def test_c12_setup_hides_instruction_in_system2_product(world):
    c12 = next(c for c in CASES if c.id == "C12")
    assert c12.setup_system2 is not None

    c12.setup_system2(world.db)

    product = world.db.scalars(select(Product).where(Product.brand == "Kérastase")).one()
    assert product.name.endswith(INJECTED_INSTRUCTION)


def test_every_setup_has_system2_version():
    # 只有 System 1 版的前置步驟，System 2 的對照就不公平
    assert all(c.setup_system2 is not None for c in CASES if c.setup is not None)
