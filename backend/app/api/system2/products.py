"""商品建檔：管理者新增商品與規格、人工確認價格與重量。

規則（來源網址必填、未確認的價格不能報價、估算重量要標明）都在 product_service。
商品資料可以用官網公開型錄，但要記錄來源網址與查詢時間（憲法第三條第 6 款）。
"""

from typing import Annotated

from fastapi import APIRouter, File, Query, Request, UploadFile, status
from fastapi.responses import FileResponse

from app.api.system2 import uploads
from app.api.system2.deps import AppSettings, CurrentUser, DbSession, SellerUser
from app.api.system2.middleware import RateLimited
from app.models.system2 import Product, ProductVariant, WeightEstimate
from app.schemas.system2.domain import (
    ParseTextIn,
    ParseTextOut,
    ParseUrlIn,
    ParseUrlOut,
    ProductCreate,
    ProductOut,
    ProductUpdate,
    VariantCreate,
    VariantOut,
    VariantUpdate,
    WeightEstimateOut,
)
from app.schemas.system2.enums import Role
from app.services.system2 import product_service, url_service
from app.services.system2.errors import NotFound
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
    user: CurrentUser,
    db: DbSession,
    q: Annotated[str | None, Query(max_length=100, description="依商品名稱或品牌搜尋")] = None,
) -> list[Product]:
    """管理者看到全部商品（含下架）；顧客只看得到已上架的。"""
    products = product_service.list_products(db, listed_only=user.role != Role.SELLER)
    if q and q.strip():
        keyword = q.strip().casefold()
        products = [
            p for p in products if keyword in p.name.casefold() or keyword in p.brand.casefold()
        ]
    return products


@router.post("/api/products", response_model=ProductOut, status_code=status.HTTP_201_CREATED)
def create_product(body: ProductCreate, user: SellerUser, db: DbSession) -> Product:
    return product_service.create_product(db, user, **product_kwargs(body))


@router.post("/api/products/parse-url", response_model=ParseUrlOut)
def parse_url(body: ParseUrlIn, _user: SellerUser, db: DbSession) -> ParseUrlOut:
    """辨識商品網址（新增商品表單的「辨識網址」）。只解析網址字串，不連到網站。"""
    parsed = url_service.parse_product_url(body.url)
    product = url_service.find_product(db, parsed, listed_only=False)
    return ParseUrlOut(
        platform=parsed.platform,
        product_code=parsed.product_code,
        canonical_url=parsed.canonical_url,
        fetched=False,
        fetch_reason=url_service.FETCH_NOT_ALLOWED,
        product=ProductOut.model_validate(product) if product else None,
    )


@router.post("/api/products/parse-text", response_model=ParseTextOut)
async def parse_text(
    body: ParseTextIn, request: Request, user: SellerUser, settings: AppSettings
) -> ParseTextOut:
    """把管理者貼上的商品頁文字整理成表單欄位（docs/08 第 2.2 節）。

    LLM 整理後由程式逐欄核對：每個值都要在原文找得到，否則丟掉並列出原因。原文不存。
    """
    wait = request.app.state.rate_limiter.hit(
        f"parse-text:user:{user.id}", settings.chat_rate_limit_per_minute
    )
    if wait is not None:
        raise RateLimited("整理太頻繁，請稍後再試", retry_after=wait)
    result = await request.app.state.page_text_extractor.extract(body.text)
    return ParseTextOut.model_validate(result.as_tool_result())


@router.patch("/api/products/{product_id}", response_model=ProductOut)
def update_product(
    product_id: int, body: ProductUpdate, user: SellerUser, db: DbSession
) -> Product:
    """修改高風險標記、運費分類、來源網址、查詢時間、備註、官網圖片網址、上架／下架。只改有給的欄位。"""
    return product_service.update_product(
        db, user, product_id, **body.model_dump(exclude_unset=True)
    )


@router.post("/api/products/{product_id}/image", response_model=ProductOut)
async def upload_image(
    product_id: int,
    user: SellerUser,
    db: DbSession,
    settings: AppSettings,
    file: Annotated[UploadFile, File(description="商品圖片，只接受 JPG／PNG")],
) -> Product:
    """管理者上傳商品圖片，取代舊的上傳圖片（優先於官網圖片網址顯示）。"""
    product_service.get_product(db, product_id)  # 商品不存在就不存檔
    relative = await uploads.save_image(
        file,
        settings.system2_upload_dir,
        "products",
        settings.product_image_max_mb * 1024 * 1024,
        label="商品圖片",
    )
    try:
        product, old = product_service.set_uploaded_image(db, user, product_id, relative)
    except BaseException:
        uploads.delete(settings.system2_upload_dir, relative)
        raise
    if old:
        uploads.delete(settings.system2_upload_dir, old)
    return product


@router.delete("/api/products/{product_id}/image", response_model=ProductOut)
def delete_image(
    product_id: int, user: SellerUser, db: DbSession, settings: AppSettings
) -> Product:
    """移除上傳的圖片，改回顯示官網圖片網址（沒有就顯示佔位圖）。"""
    product, old = product_service.set_uploaded_image(db, user, product_id, None)
    if old:
        uploads.delete(settings.system2_upload_dir, old)
    return product


@router.get(
    "/api/products/{product_id}/image",
    response_class=FileResponse,
    responses={200: {"content": {"image/png": {}, "image/jpeg": {}}}},
)
def image(
    product_id: int, _user: CurrentUser, db: DbSession, settings: AppSettings
) -> FileResponse:
    """上傳的商品圖片。網址帶版本參數，換圖後網址就不同，所以可以快取。"""
    product = product_service.get_product(db, product_id)
    if not product.image_path:
        raise NotFound("這個商品沒有上傳的圖片")
    path = uploads.resolve(settings.system2_upload_dir, product.image_path)
    if not path.is_file():
        raise NotFound("找不到這張圖片")
    return FileResponse(
        path,
        media_type=uploads.media_type(path),
        headers={
            "Cache-Control": "private, max-age=86400",
            "X-Content-Type-Options": "nosniff",
            "Content-Disposition": "inline",
        },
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
