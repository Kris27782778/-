from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_db
from app.models import User
from app.schemas import CustomerOut, OrderOut, ProductOut
from app.services import order_service

router = APIRouter(prefix="/api", tags=["catalog"])


@router.get("/products", response_model=list[ProductOut])
def products(keyword: str | None = None, db: Session = Depends(get_db)):
    return order_service.list_products(db, keyword)


@router.get("/customers", response_model=list[CustomerOut])
def customers(db: Session = Depends(get_db)):
    # System 1 沒有登入，前端用這份清單模擬「切換顧客身分」
    return list(db.scalars(select(User).where(User.role == "customer").order_by(User.id)))


@router.get("/orders", response_model=list[OrderOut])
def orders(db: Session = Depends(get_db)):
    # System 1 沒有權限控管：開團者後台直接讀取全部訂單
    return order_service.list_orders(db)
