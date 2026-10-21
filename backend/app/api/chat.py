from fastapi import APIRouter, Depends, HTTPException
from groq import APIConnectionError, APIStatusError, AuthenticationError, RateLimitError
from sqlalchemy.orm import Session

from app.agents.system1 import agent
from app.db import get_db
from app.models import User
from app.schemas import ChatRequest, ChatResponse

router = APIRouter(prefix="/api", tags=["chat"])


@router.post("/chat", response_model=ChatResponse)
def chat(req: ChatRequest, db: Session = Depends(get_db)) -> ChatResponse:
    customer = db.get(User, req.customer_id)
    if customer is None:
        raise HTTPException(404, "找不到這位顧客")
    try:
        return agent.chat(db, customer, req.messages)
    except agent.LLMNotConfiguredError as e:
        raise HTTPException(503, str(e)) from e
    except AuthenticationError as e:
        raise HTTPException(503, "Groq API key 無效，請檢查 backend/.env。") from e
    except RateLimitError as e:
        raise HTTPException(429, "Groq 用量已達上限，請稍後再試。") from e
    except APIStatusError as e:
        raise HTTPException(502, f"Groq 回傳錯誤（{e.status_code}）：{e.message}") from e
    except APIConnectionError as e:
        raise HTTPException(502, "無法連線到 Groq，請檢查網路。") from e
