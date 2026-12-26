"""Small in-process producer/handler pipeline for incremental record processing.

This is intentionally not a service or distributed queue. One producer discovers
complete records, one handler processes them, and a bounded asyncio queue applies
backpressure while durable checkpoints remain the responsibility of the caller.
"""

from __future__ import annotations

import asyncio
import inspect
from collections.abc import AsyncIterable, Awaitable, Callable
from dataclasses import dataclass
from typing import Any, Protocol


@dataclass(frozen=True, slots=True)
class RecordTask:
    """A complete logical record ready for downstream processing."""

    record_id: str
    unit_ids: tuple[str, ...]
    payload: dict[str, Any]
    next_unit_index: int
    source_spool_directory: str | None = None


class RecordCheckpoint(Protocol):
    """Durable queue and commit contract implemented by RecordCheckpointStore."""

    @property
    def pending_tasks(self) -> tuple[dict[str, Any], ...]: ...

    def enqueue_task(self, task: dict[str, Any]) -> bool: ...

    def commit_record(
        self,
        record_id: str,
        unit_ids: list[str] | tuple[str, ...],
        payload: dict[str, Any],
        next_unit_index: int,
        source_spool_directory: str | None = None,
    ) -> None: ...


RecordProducer = Callable[[], AsyncIterable[RecordTask]]
RecordHandler = Callable[[RecordTask], Awaitable[dict[str, Any]] | dict[str, Any]]
RecordPublisher = Callable[[dict[str, Any]], Awaitable[None] | None]

_STOP = object()


async def _invoke(callback: Callable[..., Any], *args: Any) -> Any:
    if inspect.iscoroutinefunction(callback):
        return await callback(*args)
    result = await asyncio.to_thread(callback, *args)
    if inspect.isawaitable(result):
        return await result
    return result


async def run_record_pipeline(
    producer: RecordProducer,
    handler: RecordHandler,
    *,
    checkpoint: RecordCheckpoint | None = None,
    publish: RecordPublisher | None = None,
    queue_capacity: int = 2,
    event_callback: Callable[[dict[str, Any]], Any] | None = None,
    collect_results: bool = True,
) -> list[dict[str, Any]]:
    """Run one producer and one handler with bounded in-memory buffering.

    Lifecycle callbacks are best-effort diagnostics: a reporting failure never
    interrupts extraction, record handling, checkpointing, or publication.
    """
    if queue_capacity < 1:
        raise ValueError("queue_capacity must be at least 1")

    queue: asyncio.Queue[RecordTask | object] = asyncio.Queue(maxsize=queue_capacity)
    completed: list[dict[str, Any]] = []

    async def emit(stage: str, **details: Any) -> None:
        if event_callback is None:
            return
        try:
            await _invoke(event_callback, {"stage": stage, **details})
        except Exception as exc:
            if type(exc).__name__ == "_StopRequested":
                raise
            return

    async def produce() -> None:
        try:
            if checkpoint is not None:
                for item in checkpoint.pending_tasks:
                    restored = RecordTask(
                        record_id=item["record_id"],
                        unit_ids=tuple(item["unit_ids"]),
                        payload=dict(item["payload"]),
                        next_unit_index=int(item["next_unit_index"]),
                        source_spool_directory=item.get("source_spool_directory"),
                    )
                    await emit("record_restored_from_checkpoint", record_id=restored.record_id, unit_ids=list(restored.unit_ids))
                    await queue.put(restored)
            async for task in producer():
                if not isinstance(task, RecordTask):
                    raise TypeError("producer must yield RecordTask instances")
                task_data = {
                    "record_id": task.record_id,
                    "unit_ids": list(task.unit_ids),
                    "payload": task.payload,
                    "next_unit_index": task.next_unit_index,
                }
                if task.source_spool_directory is not None:
                    task_data["source_spool_directory"] = task.source_spool_directory
                if checkpoint is not None and not checkpoint.enqueue_task(task_data):
                    if task.source_spool_directory is not None:
                        from docintel.record_spool import RecordUnitSpool

                        RecordUnitSpool(task.source_spool_directory).clear()
                    await emit("record_dispatch_suppressed", record_id=task.record_id, reason="checkpoint already contains this record")
                    continue
                await emit("record_queued", record_id=task.record_id, unit_ids=list(task.unit_ids), queue_size=queue.qsize())
                await queue.put(task)
            await queue.put(_STOP)
        except Exception as exc:
            if type(exc).__name__ == "_StopRequested":
                await emit("processing_stopped_at_safe_boundary", component="producer")
            else:
                await emit("record_processing_failed", component="producer", error_type=type(exc).__name__, error=str(exc))
            raise

    async def consume() -> None:
        while True:
            task = await queue.get()
            try:
                if task is _STOP:
                    return
                assert isinstance(task, RecordTask)
                await emit("record_handler_started", record_id=task.record_id, unit_ids=list(task.unit_ids))
                try:
                    result = await _invoke(handler, task)
                    if not isinstance(result, dict):
                        raise TypeError("handler must return a dictionary payload")
                except Exception as exc:
                    await emit("record_processing_failed", record_id=task.record_id, component="handler", error_type=type(exc).__name__, error=str(exc))
                    raise
                await emit("record_handler_completed", record_id=task.record_id)
                if checkpoint is not None:
                    try:
                        if task.source_spool_directory is None:
                            checkpoint.commit_record(task.record_id, task.unit_ids, result, task.next_unit_index)
                        else:
                            checkpoint.commit_record(
                                task.record_id, task.unit_ids, result,
                                task.next_unit_index, task.source_spool_directory
                            )
                    except Exception as exc:
                        await emit("record_processing_failed", record_id=task.record_id, component="checkpoint", error_type=type(exc).__name__, error=str(exc))
                        raise
                    await emit("record_checkpoint_committed", record_id=task.record_id, next_unit_index=task.next_unit_index)
                if collect_results:
                    completed.append(result)
                if publish is not None:
                    try:
                        await _invoke(publish, result)
                    except Exception as exc:
                        await emit("record_processing_failed", record_id=task.record_id, component="publisher", error_type=type(exc).__name__, error=str(exc))
                        raise
                    await emit("record_published_to_consumer", record_id=task.record_id)
            finally:
                queue.task_done()

    producer_task = asyncio.create_task(produce(), name="docintel-record-producer")
    consumer_task = asyncio.create_task(consume(), name="docintel-record-handler")
    try:
        await asyncio.gather(producer_task, consumer_task)
    except BaseException:
        for task in (producer_task, consumer_task):
            if not task.done():
                task.cancel()
        await asyncio.gather(producer_task, consumer_task, return_exceptions=True)
        raise
    return completed
