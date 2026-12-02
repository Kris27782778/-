"""商品建檔：管理者新增商品與規格、人工確認價格與重量。

規則（來源網址必填、未確認的價格不能報價、估算重量要標明）都在 product_service。
商品資料可以用官網公開型錄，但要記錄來源網址與查詢時間（憲法第三條第 6 款）。
"""

from typing import Annotated

from fastapi import APIRouter, Query, status

from app.api.system2.deps import CurrentUser, DbSession, SellerUser
from app.models.system2 import Product, ProductVariant, WeightEstimate
from app.schemas.system2.domain import (
    ProductCreate,
    ProductOut,
    ProductUpdate,
    VariantCreate,
    VariantOut,
    VariantUpdate,
    WeightEstimateOut,
)
from app.services.system2 import product_service
from app.services.system2.product_service import VariantInput

router = APIRouter(tags=["products"])


def variant_input(body: VariantCreate) -> VariantInput:
    return VariantInput(**body.model_dump())


def product_kwargs(body: ProductCreate) -> dict:
    """ProductCreate 轉成 product_service.create_product 的參數（詢價建檔也用）。"""
    data = body.model_dump(exclude={"variants"})
    data["variants"] = [variant_input(v) for v in body.variants]
    return data


@router.get("/api/products", response_model=list[ProductOut])
def list_products(
    _user: CurrentUser,
    db: DbSession,
    q: Annotated[str | None, Query(max_length=100, description="依商品名稱或品牌搜尋")] = None,
) -> list[Product]:
    products = product_service.list_products(db)
    if q and q.strip():
        keyword = q.strip().casefold()
        products = [
            p for p in products if keyword in p.name.casefold() or keyword in p.brand.casefold()
        ]
    return products


@router.post("/api/products", response_model=ProductOut, status_code=status.HTTP_201_CREATED)
def create_product(body: ProductCreate, user: SellerUser, db: DbSession) -> Product:
    return product_service.create_product(db, user, **product_kwargs(body))


@router.patch("/api/products/{product_id}", response_model=ProductOut)
def update_product(
    product_id: int, body: ProductUpdate, user: SellerUser, db: DbSession
) -> Product:
    """修改高風險標記、運費分類、來源網址、查詢時間、備註。只改有給的欄位。"""
    return product_service.update_product(
        db, user, product_id, **body.model_dump(exclude_unset=True)
    )


@router.post(
    "/api/products/{product_id}/variants",
    response_model=VariantOut,
    status_code=status.HTTP_201_CREATED,
)
def add_variant(
    product_id: int, body: VariantCreate, user: SellerUser, db: DbSession
) -> ProductVariant:
    return product_service.add_variant(db, user, product_id, variant_input(body))


@router.patch("/api/products/variants/{variant_id}", response_model=VariantOut)
def update_variant(
    variant_id: int, body: VariantUpdate, user: SellerUser, db: DbSession
) -> ProductVariant:
    """人工確認價格或修改價格、重量。改價沒有同時確認，會變回未確認。"""
    return product_service.update_variant(
        db, user, variant_id, **body.model_dump(exclude_unset=True)
    )


@router.get("/api/weight-estimates", response_model=list[WeightEstimateOut])
def weight_estimates(_user: SellerUser, db: DbSession) -> list[WeightEstimate]:
    """備用重量表：官網沒寫重量時，選品項帶入估算重量。"""
    return product_service.list_weight_estimates(db)
