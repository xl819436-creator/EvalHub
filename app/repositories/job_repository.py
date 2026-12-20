"""评测任务数据库 Repository：只做 CRUD，不含业务规则。"""
from __future__ import annotations

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.models.evaluation import EvaluationJob, EvaluationRun


class JobRepository:
    def __init__(self, db: Session) -> None:
        self._db = db

    def create_job(self, job: EvaluationJob) -> EvaluationJob:
        self._db.add(job)
        self._db.flush()
        return job

    def get_job(self, job_id: str) -> EvaluationJob | None:
        return self._db.get(EvaluationJob, job_id)

    def transition(self, job: EvaluationJob, allowed: set[str], status: str) -> bool:
        """原子认领或收尾。竞争失败时丢弃本会话尚未提交的 runs。"""
        with self._db.no_autoflush:
            changed = self._db.execute(
                update(EvaluationJob)
                .where(EvaluationJob.id == job.id, EvaluationJob.status.in_(allowed))
                .values(status=status)
                .execution_options(synchronize_session=False)
            ).rowcount
        if changed:
            self._db.commit()
        else:
            self._db.rollback()
        self._db.refresh(job)
        return bool(changed)

    def list_runs(self, job_id: str, offset: int = 0, limit: int = 10) -> list[EvaluationRun]:
        stmt = (
            select(EvaluationRun)
            .where(EvaluationRun.job_id == job_id)
            .order_by(EvaluationRun.sample_index)
            .offset(offset)
            .limit(limit)
        )
        return list(self._db.scalars(stmt))