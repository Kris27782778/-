"""訂金匯款證明：顧客上傳截圖、金額、帳號末五碼，管理者核對後確認收款或退回。

付款是模擬流程，Demo 一律用假的截圖（憲法第三條第 5 款）。截圖只有本人與管理者看得到，
不交給 LLM 讀取。上傳、核准、退回的規則都在 payment_service。
"""

from typing import Annotated

from fastapi import APIRouter, File, Form, UploadFile, status
from fastapi.responses import FileResponse

from app.api.system2 import uploads
from app.api.system2.deps import AppSettings, CurrentUser, DbSession, SellerUser
from app.models.system2 import PaymentProof, User
from app.schemas.system2.domain import (
    PaymentInfoOut,
    PaymentProofOut,
    ProofApprove,
    ProofReject,
    SellerPaymentProofOut,
)
from app.schemas.system2.enums import ProofStatus
from app.services.system2 import payment_service
from app.services.system2.errors import NotFound
from app.services.system2.payment_service import PaymentInfo

router = APIRouter(tags=["payment-proofs"])


def _seller_proof(db: DbSession, proof: PaymentProof) -> SellerPaymentProofOut:
    customer = db.get(User, proof.user_id)
    return SellerPaymentProofOut(
        **PaymentProofOut.model_validate(proof).model_dump(),
        customer_name=customer.name if customer else "",
        deposit_twd=proof.order.deposit_twd,
    )


@router.get("/api/payment-info", response_model=PaymentInfoOut)
def payment_info(_user: CurrentUser, db: DbSession) -> PaymentInfo:
    """顧客匯訂金前要知道匯到哪裡。登入即可看；還沒設定回 404。"""
    return payment_service.get_payment_info(db)


@router.post(
    "/api/orders/{order_id}/payment-proofs",
    response_model=PaymentProofOut,
    status_code=status.HTTP_201_CREATED,
)
async def submit(
    order_id: int,
    user: CurrentUser,
    db: DbSession,
    settings: AppSettings,
    file: Annotated[UploadFile, File(description="匯款截圖，只接受 JPG／PNG")],
    amount_twd: Annotated[int, Form(gt=0)],
    account_last5: Annotated[str, Form(min_length=5, max_length=5)],
) -> PaymentProof:
    """顧客本人上傳。先檢查並存檔，規則不允許時把剛存的檔案刪掉。"""
    relative = await uploads.save_image(
        file,
        settings.system2_upload_dir,
        "proofs",
        settings.payment_proof_max_mb * 1024 * 1024,
    )
    try:
        return payment_service.submit_proof(
            db,
            user,
            order_id,
            amount_twd=amount_twd,
            account_last5=account_last5,
            file_path=relative,
        )
    except BaseException:
        uploads.delete(settings.system2_upload_dir, relative)
        raise


@router.get("/api/payment-proofs", response_model=list[SellerPaymentProofOut])
def list_proofs(
    user: SellerUser, db: DbSession, status: ProofStatus | None = None
) -> list[SellerPaymentProofOut]:
    return [_seller_proof(db, p) for p in payment_service.list_proofs(db, user, status)]


@router.get(
    "/api/payment-proofs/{proof_id}/image",
    response_class=FileResponse,
    responses={200: {"content": {"image/png": {}, "image/jpeg": {}}}},
)
def image(proof_id: int, user: CurrentUser, db: DbSession, settings: AppSettings) -> FileResponse:
    """本人與管理者才看得到（payment_service.get_proof 檢查）。"""
    proof = payment_service.get_proof(db, user, proof_id)
    path = uploads.resolve(settings.system2_upload_dir, proof.file_path)
    if not path.is_file():
        raise NotFound("找不到這張截圖")
    return FileResponse(
        path,
        media_type=uploads.media_type(path),
        headers={
            # 有個人資料，瀏覽器與中間的伺服器都不要快取
            "Cache-Control": "private, no-store",
            # 不讓瀏覽器自己猜檔案類型
            "X-Content-Type-Options": "nosniff",
            "Content-Disposition": "inline",
        },
    )


@router.post("/api/payment-proofs/{proof_id}/approve", response_model=SellerPaymentProofOut)
def approve(
    proof_id: int, user: SellerUser, db: DbSession, body: ProofApprove | None = None
) -> SellerPaymentProofOut:
    """確認收款：金額不少於應付訂金才能核准（少付回 422），多付從尾款扣。"""
    proof = payment_service.approve_proof(db, user, proof_id, body.note if body else "")
    return _seller_proof(db, proof)


@router.post("/api/payment-proofs/{proof_id}/reject", response_model=SellerPaymentProofOut)
def reject(
    proof_id: int, body: ProofReject, user: SellerUser, db: DbSession
) -> SellerPaymentProofOut:
    proof = payment_service.reject_proof(db, user, proof_id, body.reason)
    return _seller_proof(db, proof)
