"""SQLite 创建操作。先获取写锁，再查键，最后把资源和响应放进同一事务。"""

import hashlib
import json
from typing import Annotated, Callable, TypeVar

from fastapi import Header
from pydantic import BaseModel
from sqlalchemy import JSON, String, text
from sqlalchemy.orm import Mapped, Session, mapped_column

from app.core.database import Base
from app.core.errors import ConflictError


IdempotencyKey = Annotated[str | None, Header(
    alias="Idempotency-Key", pattern=r"^[a-zA-Z0-9_-]{1,128}$"
)]
Response = TypeVar("Response", bound=BaseModel)


class Creation(Base):
    __tablename__ = "creation_receipts"

    scope: Mapped[str] = mapped_column(String(32), primary_key=True)
    key: Mapped[str] = mapped_column(String(128), primary_key=True)
    fingerprint: Mapped[str] = mapped_column(String(64))
    response: Mapped[dict] = mapped_column(JSON)


def create_once(db: Session, scope: str, key: str | None, payload: BaseModel,
                model: type[Response], create: Callable[[], Response]) -> Response:
    """调用方使用独立的请求会话。回放原始创建响应，当前状态用 GET 查询。"""
    if key is not None:
        body = json.dumps(payload.model_dump(mode="json"), sort_keys=True, separators=(",", ":"))
        fingerprint = hashlib.sha256(body.encode()).hexdigest()
    try:
        # 只在短暂的本地建单过程中持锁，不覆盖模型调用。
        db.execute(text("BEGIN IMMEDIATE"))
        if key is not None:
            saved = db.get(Creation, (scope, key))
            if saved:
                if saved.fingerprint != fingerprint:
                    raise ConflictError("Idempotency-Key 已绑定其他请求参数")
                result = model.model_validate(saved.response)
                db.commit()
                return result
        result = create()
        if key is not None:
            db.add(Creation(scope=scope, key=key, fingerprint=fingerprint,
                            response=result.model_dump(mode="json")))
        db.commit()
        return result
    except Exception:
        db.rollback()
        raise
