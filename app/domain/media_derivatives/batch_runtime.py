"""Bounded, durable media conversion using the existing Cloud queue worker."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any, cast
from uuid import uuid4

from sqlalchemy import and_, func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.adapters.repositories.media_derivative_batch_slots import (
    count_active_batch_items,
    count_queued_batch_items,
    lock_media_admission,
    try_lock_media_execution,
)
from app.adapters.repositories.runtime_repository import RuntimeRepository
from app.core.db import get_session
from app.core.models import MediaArtifact, MediaDerivativeBatchItem, RunRecord, Site
from app.domain.commercial.credits import run_meter_ai_credits
from app.domain.media_artifacts import ArtifactStoreError, read_artifact_bytes
from app.domain.media_derivatives.artifacts import (
    build_artifact_result_json,
    create_artifact,
    is_artifact_expired,
)
from app.domain.media_derivatives.batch_contract import (
    BATCH_CONTRACT,
    BATCH_KIND,
    BATCH_PROFILE,
    MediaDerivativeBatchRequest,
)
from app.domain.media_derivatives.contracts import (
    ARTIFACT_DEFAULT_TTL_MINUTES,
    MAX_IMAGE_DIMENSION,
    MAX_UPLOAD_BYTES_IMAGE,
)
from app.domain.media_derivatives.errors import (
    MediaDerivativeErrorBase,
    MediaJobArtifactExpiredError,
    MediaJobArtifactNotFoundError,
    MediaJobArtifactUnavailableError,
    MediaJobQueueFullError,
)
from app.domain.media_derivatives.processor import MediaDerivativeResult, process_media_derivative
from app.domain.runtime.errors import RuntimeErrorBase, RuntimeRunNotFoundError
from app.domain.runtime.run_lifecycle import RuntimeRunCreationCommand

if TYPE_CHECKING:
    from app.domain.runtime.service import RuntimeService

LEASE = timedelta(seconds=300)
MAX_ATTEMPTS = 2
ACTIVE = ("queued", "running")


@dataclass(frozen=True, slots=True)
class Claim:
    run_id: str
    site_id: str
    position: int
    attempt: int
    source_artifact_id: str
    source_checksum: str
    quality: int


class MediaDerivativeBatchRuntime:
    def __init__(self, runtime: RuntimeService) -> None:
        self.runtime = runtime
        self.database_url = runtime.database_url
        self.lifecycle = runtime.run_lifecycle_service
        self.store = runtime.artifact_store

    @staticmethod
    def _source(
        session: Session,
        *,
        site_id: str,
        artifact_id: str,
        checksum: str,
        now: datetime,
        minimum_remaining: timedelta = timedelta(),
    ) -> MediaArtifact:
        artifact = session.get(MediaArtifact, artifact_id)
        if (
            artifact is None
            or artifact.site_id != site_id
            or artifact.media_kind != "image"
            or artifact.operation != "image.upload.v1"
        ):
            raise MediaJobArtifactNotFoundError("source")
        if is_artifact_expired(artifact, now=now) or artifact.expires_at <= now + minimum_remaining:
            raise MediaJobArtifactExpiredError("source")
        if (
            artifact.content_type not in {"image/jpeg", "image/png"}
            or artifact.checksum != checksum
            or not 0 < artifact.byte_size <= MAX_UPLOAD_BYTES_IMAGE
        ):
            raise MediaJobArtifactUnavailableError("source")
        return artifact

    def submit(
        self,
        *,
        site_id: str,
        request: MediaDerivativeBatchRequest,
        idempotency_key: str,
        trace_id: str,
    ) -> dict[str, Any]:
        if not self.runtime.media_batch_pilot_enabled:
            raise RuntimeErrorBase(409, "runtime.feature_paused", "media batch pilot is disabled")
        if not idempotency_key:
            raise RuntimeErrorBase(422, "media_batch.key_required", "a submission key is required")
        fingerprint = hashlib.sha256(request.model_dump_json().encode()).hexdigest()
        with get_session(self.database_url) as session:
            repository = RuntimeRepository(session)
            lock_media_admission(session, site_id)
            self.runtime._require_active_site(repository, site_id)
            replay = self.lifecycle.get_idempotent_replay(
                repository=repository,
                site_id=site_id,
                idempotency_key=idempotency_key,
                request_fingerprint=fingerprint,
            )
            if replay is not None:
                return self._view(session, replay, idempotent_replay=True)
            queued = repository.count_media_derivative_runs(site_id, status="queued")
            queued += count_queued_batch_items(session, site_id)
            queue_limit = self.runtime.settings.media_derivative_site_queued_limit
            if queued + len(request.sources) > queue_limit:
                raise MediaJobQueueFullError()
            run_id = f"run_{uuid4().hex}"
            # The deterministic encoder does not invoke a provider. Budget for
            # the same run-meter charge that admission records, per image.
            quantity = float(len(request.sources))
            commercial = self.runtime.commercial_service.authorize_runtime_request(
                session=session,
                site_id=site_id,
                ability_family="vision",
                channel="openapi",
                execution_kind="media_derivative",
                execution_tier="cloud",
                execution_pattern="whole_run_offload",
                data_classification="internal",
                trace_id=trace_id,
                idempotency_key=idempotency_key,
                request_kind="execute",
                run_id=run_id,
                estimated_ai_credits=run_meter_ai_credits(quantity),
            )
            # Both site and shared account admission can wait. Check the entire
            # source lifetime window after those waits, before any run or debit.
            now = datetime.now(UTC)
            for source in request.sources:
                self._source(
                    session,
                    site_id=site_id,
                    artifact_id=source.artifact_id,
                    checksum=source.sha256,
                    now=now,
                    minimum_remaining=LEASE * MAX_ATTEMPTS + timedelta(seconds=30),
                )
            try:
                run = self.lifecycle.create_durable_run(
                    repository=repository,
                    command=RuntimeRunCreationCommand(
                        run_id=run_id,
                        site_id=site_id,
                        account_id=cast(str | None, commercial.get("account_id")),
                        subscription_id=cast(str | None, commercial.get("subscription_id")),
                        plan_version_id=cast(str | None, commercial.get("plan_version_id")),
                        ability_name="media_preview_batch",
                        ability_family="vision",
                        skill_id="",
                        workflow_id="",
                        contract_version=BATCH_CONTRACT,
                        channel="openapi",
                        execution_kind=BATCH_KIND,
                        execution_tier="cloud",
                        execution_pattern="whole_run_offload",
                        data_classification="internal",
                        profile_id=BATCH_PROFILE,
                        canonical_run_id=None,
                        status="queued",
                        idempotency_key=idempotency_key,
                        request_fingerprint=fingerprint,
                        trace_id=trace_id,
                        input_json={"quality": request.quality},
                        execution_input_ciphertext=None,
                        policy_json={
                            "storage_mode": "result_only",
                            "execution_contract": {
                                "storage_mode": "result_only",
                                "retention_ttl": ARTIFACT_DEFAULT_TTL_MINUTES * 60,
                                "task_backend": {"enabled": True},
                                "public_cancel": False,
                            },
                        },
                        selected_provider_id="media_processor",
                        selected_model_id="pillow",
                        selected_instance_id="cloud-worker",
                    ),
                )
            except IntegrityError:
                # A different runtime route may have raced this site's submission key.
                session.rollback()
                replay = self.lifecycle.get_idempotent_replay(
                    repository=repository,
                    site_id=site_id,
                    idempotency_key=idempotency_key,
                    request_fingerprint=fingerprint,
                )
                if replay is None:
                    raise
                return self._view(session, replay, idempotent_replay=True)
            session.add_all(
                [
                    MediaDerivativeBatchItem(
                        run_id=run_id,
                        position=position,
                        source_artifact_id=source.artifact_id,
                        source_checksum=source.sha256,
                    )
                    for position, source in enumerate(request.sources, start=1)
                ]
            )
            self.runtime.commercial_service.record_run_acceptance(
                session=session,
                run=run,
                quantity=quantity,
            )
            session.flush()
            receipt = self._view(session, run)
            session.commit()
        # Polling the existing worker discovers durable items even without a Redis signal.
        self.lifecycle.publish_queue_signal(run_id)
        return receipt

    def read(self, *, site_id: str, run_id: str) -> dict[str, Any]:
        with get_session(self.database_url) as session:
            run = session.get(RunRecord, run_id)
            if run is None or run.site_id != site_id or run.execution_kind != BATCH_KIND:
                raise RuntimeRunNotFoundError(run_id)
            return self._view(session, run)

    @staticmethod
    def _view(
        session: Session, run: RunRecord, *, idempotent_replay: bool = False
    ) -> dict[str, Any]:
        if run.execution_kind != BATCH_KIND:
            raise RuntimeRunNotFoundError(run.run_id)
        now = datetime.now(UTC)
        items = []
        counts = dict.fromkeys(("queued", "running", "succeeded", "failed"), 0)
        # A worker can commit between lookup and projection under READ COMMITTED.
        rows = session.execute(
            select(RunRecord.status, MediaDerivativeBatchItem)
            .join(MediaDerivativeBatchItem, MediaDerivativeBatchItem.run_id == RunRecord.run_id)
            .where(RunRecord.run_id == run.run_id, RunRecord.site_id == run.site_id)
            .execution_options(populate_existing=True)
            .order_by(MediaDerivativeBatchItem.position)
        ).all()
        if not rows:
            raise RuntimeRunNotFoundError(run.run_id)
        records = [row[1] for row in rows]
        artifact_ids = [
            item.result_json["artifact_id"]
            for item in records
            if item.status == "succeeded" and item.result_json
        ]
        artifacts = (
            {
                artifact.artifact_id: artifact
                for artifact in session.scalars(
                    select(MediaArtifact).where(
                        MediaArtifact.artifact_id.in_(artifact_ids),
                        MediaArtifact.site_id == run.site_id,
                        MediaArtifact.run_id == run.run_id,
                    )
                )
            }
            if artifact_ids
            else {}
        )
        for item in records:
            status = item.status
            if status == "running" and item.lease_until and item.lease_until <= now:
                status = "queued"
            counts[status] += 1
            summary: dict[str, Any] = {"position": item.position, "status": status}
            if item.error_code:
                summary["error_code"] = item.error_code
            if status == "succeeded" and item.result_json:
                artifact = artifacts.get(item.result_json["artifact_id"])
                available = artifact is not None and not is_artifact_expired(artifact, now=now)
                summary["artifact_available"] = available
                if available and artifact is not None:
                    summary["result"] = build_artifact_result_json(
                        artifact, canonical_utc_expiry=True
                    )
            items.append(summary)
        if counts["queued"] or counts["running"]:
            outcome = "pending"
        elif not counts["succeeded"]:
            outcome = "failed"
        elif counts["failed"]:
            outcome = "partial_success"
        else:
            outcome = "complete"
        return {
            "contract_version": "media_preview_batch_result.v1",
            "run_id": run.run_id,
            "status": rows[0][0],
            "outcome": outcome,
            "trace_id": run.trace_id,
            "idempotent_replay": idempotent_replay,
            "counts": counts,
            "items": items,
        }

    def claim(self) -> Claim | None:
        if not self.runtime.media_batch_pilot_enabled:
            return None
        with get_session(self.database_url) as session:
            now = datetime.now(UTC)
            runnable = or_(
                MediaDerivativeBatchItem.status == "queued",
                and_(
                    MediaDerivativeBatchItem.status == "running",
                    MediaDerivativeBatchItem.lease_until <= now,
                ),
            )
            # PostgreSQL DISTINCT ON: one contender per site, not a global
            # item prefix. An occupied site cannot hide another site's work.
            first_per_site = (
                select(
                    RunRecord.site_id,
                    MediaDerivativeBatchItem.run_id,
                    MediaDerivativeBatchItem.position,
                    RunRecord.started_at,
                )
                .join(RunRecord, RunRecord.run_id == MediaDerivativeBatchItem.run_id)
                .where(
                    RunRecord.execution_kind == BATCH_KIND, RunRecord.status.in_(ACTIVE), runnable
                )
                .distinct(RunRecord.site_id)
                .order_by(
                    RunRecord.site_id, RunRecord.started_at, RunRecord.run_id,
                    MediaDerivativeBatchItem.position,
                )
                .subquery()
            )
            first = first_per_site.c
            candidates = session.execute(
                select(first.site_id, first.run_id, first.position)
                .order_by(first.started_at, first.run_id)
            ).all()
            for site_id, run_id, position in candidates:
                if not try_lock_media_execution(session, site_id):
                    continue
                if (
                    RuntimeRepository(session).count_media_derivative_runs(
                        site_id, status="running"
                    )
                    + count_active_batch_items(session, site_id, now)
                    >= self.runtime.settings.media_derivative_site_running_limit
                ):
                    session.rollback()
                    continue
                run = session.scalar(
                    select(RunRecord)
                    .where(RunRecord.run_id == run_id, RunRecord.status.in_(ACTIVE))
                    .with_for_update()
                )
                item = session.scalar(
                    select(MediaDerivativeBatchItem)
                    .where(
                        MediaDerivativeBatchItem.run_id == run_id,
                        MediaDerivativeBatchItem.position == position,
                        runnable,
                    )
                    .with_for_update()
                )
                if run is None or item is None:
                    session.rollback()
                    continue
                item.status = "running"
                item.attempt += 1
                now = datetime.now(UTC)
                item.lease_until = now + LEASE
                run.status = "running"
                run.processing_started_at = run.processing_started_at or now
                quality = int((run.input_json or {}).get("quality", 82))
                claim = Claim(
                    run_id,
                    site_id,
                    position,
                    item.attempt,
                    item.source_artifact_id,
                    item.source_checksum,
                    quality,
                )
                session.commit()
                return claim
        return None

    def _convert(self, claim: Claim) -> MediaDerivativeResult:
        with get_session(self.database_url) as session:
            site = session.get(Site, claim.site_id)
            if site is None or site.status != "active":
                raise RuntimeErrorBase(403, "media_batch.site_inactive", "site is inactive")
            source = self._source(
                session,
                site_id=claim.site_id,
                artifact_id=claim.source_artifact_id,
                checksum=claim.source_checksum,
                now=datetime.now(UTC),
            )
            key, size, checksum = source.storage_key, source.byte_size, source.checksum
        try:
            source_bytes = read_artifact_bytes(
                self.store,
                key,
                max_bytes=MAX_UPLOAD_BYTES_IMAGE,
                expected_bytes=size,
                expected_checksum=checksum,
            )
        except ArtifactStoreError as exc:
            raise MediaJobArtifactUnavailableError("source") from exc
        return process_media_derivative(
            source_bytes=source_bytes,
            source_media_type="image",
            target_format="webp",
            max_width=MAX_IMAGE_DIMENSION,
            resize_mode="preserve",
            quality=claim.quality,
        )

    def finish(
        self,
        claim: Claim,
        *,
        result: MediaDerivativeResult | None,
        error_code: str = "",
    ) -> dict[str, object] | None:
        with get_session(self.database_url) as session:
            run = session.scalar(
                select(RunRecord).where(RunRecord.run_id == claim.run_id).with_for_update()
            )
            item = session.get(MediaDerivativeBatchItem, (claim.run_id, claim.position))
            if (
                run is None
                or run.execution_kind != BATCH_KIND
                or run.status != "running"
                or item is None
                or item.status != "running"
                or item.attempt != claim.attempt
                or item.lease_until is None
                or item.lease_until <= datetime.now(UTC)
            ):
                return None
            if result is None:
                item.status, item.error_code = "failed", error_code
            else:
                artifact = create_artifact(
                    session=session,
                    artifact_store=self.store,
                    run_id=run.run_id,
                    site_id=run.site_id,
                    result=result,
                    source_media_type="image",
                )
                item.status = "succeeded"
                item.result_json = {"artifact_id": artifact.artifact_id}
            item.lease_until = None
            session.flush()
            # Finalization needs status counts, not a receipt or any sibling artifact.
            # An expired lease is still nonterminal and will be reclaimed by a worker.
            counts = dict.fromkeys(("queued", "running", "succeeded", "failed"), 0)
            for status, quantity in session.execute(
                select(MediaDerivativeBatchItem.status, func.count())
                .where(MediaDerivativeBatchItem.run_id == run.run_id)
                .group_by(MediaDerivativeBatchItem.status)
            ):
                counts[status] = quantity
            if not (counts["queued"] or counts["running"]):
                repository = RuntimeRepository(session)
                if counts["succeeded"]:
                    self.lifecycle.succeed_run(
                        repository,
                        run,
                        result_json={"counts": counts},
                        provider_id="media_derivative",
                        model_id="pillow",
                        instance_id="cloud-worker",
                        fallback_used=False,
                    )
                else:
                    self.lifecycle.fail_run(
                        repository,
                        run,
                        error_code="media_batch.no_successful_items",
                        error_message="no batch items produced a derivative",
                    )
            session.commit()
            return {"run_id": run.run_id, "status": run.status, "trace_id": run.trace_id}

    def process_one(self) -> dict[str, object] | None:
        claim = self.claim()
        if claim is None:
            return None
        if claim.attempt > MAX_ATTEMPTS:
            return self.finish(claim, result=None, error_code="media_batch.worker_lease_exhausted")
        try:
            result = self._convert(claim)
        except (MediaDerivativeErrorBase, RuntimeErrorBase) as error:
            return self.finish(claim, result=None, error_code=error.error_code)
        try:
            return self.finish(claim, result=result)
        except ArtifactStoreError:
            # The publication transaction has closed (including cleanup or
            # quarantine). Recheck ownership and lease in a new transaction.
            return self.finish(claim, result=None, error_code="media_batch.output_unavailable")
