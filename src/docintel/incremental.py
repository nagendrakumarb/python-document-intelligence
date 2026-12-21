"""Small end-to-end orchestration for progressive local document processing."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

from docintel.docling_backend import DoclingBackend
from docintel.record_assembler import (\n    BoundaryDetector,\n    BoundaryFinalizer,\n    IncrementalRecordAssembler,\n)
from docintel.record_checkpoint import RecordCheckpointStore
from docintel.record_pipeline import RecordHandler, RecordPublisher, run_record_pipeline
from docintel.source_units import iter_pdf_record_tasks


async def run_pdf_record_pipeline(
    source_path: str | Path,
    checkpoint_path: str | Path,
    boundary_detector: BoundaryDetector,
    handler: RecordHandler,
    *,
    backend: DoclingBackend | None = None,
    publish: RecordPublisher | None = None,
    progress_callback: Callable[[dict[str, Any]], Any] | None = None,
    queue_capacity: int = 2,
    finalizer: BoundaryFinalizer | None = None,
) -> list[dict[str, Any]]:
    """Progressively extract PDF pages and process complete records.

    This composes the existing bounded page reader, cross-page assembler,
    in-process queue, and durable checkpoint. The caller supplies document-
    specific boundary detection and record handling; no queue server or HTTP
    service is involved.
    """
    checkpoint = RecordCheckpointStore(checkpoint_path, source_path)
    assembler = IncrementalRecordAssembler.from_pending_state(
        boundary_detector, checkpoint.pending_record, finalizer=finalizer
    )

    async def producer():
        async for task in iter_pdf_record_tasks(
            source_path,
            assembler,
            backend=backend,
            start_page=checkpoint.next_unit_index + 1,
            completed_unit_ids=checkpoint.completed_units,
            progress_callback=progress_callback,
            checkpoint=checkpoint,
        ):
            yield task
        for task in assembler.flush():
            yield task
        checkpoint.save_pending_record(assembler.pending_state())

    return await run_record_pipeline(
        producer,
        handler,
        checkpoint=checkpoint,
        publish=publish,
        queue_capacity=queue_capacity,
    )


async def run_pdf_question_pipeline(
    source_path: str | Path,
    checkpoint_path: str | Path,
    handler: RecordHandler,
    *,
    backend: DoclingBackend | None = None,
    publish: RecordPublisher | None = None,
    progress_callback: Callable[[dict[str, Any]], Any] | None = None,
    queue_capacity: int = 2,
) -> list[dict[str, Any]]:
    """Run the built-in question detector through progressive PDF processing."""
    from docintel.question_detection import (
        detect_question_boundaries,
        finalize_question_record,
    )

    return await run_pdf_record_pipeline(
        source_path,
        checkpoint_path,
        detect_question_boundaries,
        handler,
        backend=backend,
        publish=publish,
        progress_callback=progress_callback,
        queue_capacity=queue_capacity,
        finalizer=finalize_question_record,
    )
