"""Small end-to-end orchestration for progressive local document processing."""

from __future__ import annotations

import asyncio
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

from docintel.docling_backend import DoclingBackend, DoclingOptions
from docintel.record_assembler import (
    BoundaryDetector,
    BoundaryFinalizer,
    IncrementalRecordAssembler,
)
from docintel.record_checkpoint import RecordCheckpointStore
from docintel.record_pipeline import (
    RecordHandler,
    RecordPublisher,
    run_record_pipeline,
)
from docintel.record_spool import RecordUnitSpool
from docintel.source_units import (
    SourceUnit,
    iter_document_source_units,
    iter_pdf_record_tasks,
)


def _next_source_unit(iterator: Iterator[SourceUnit]) -> SourceUnit | None:
    try:
        return next(iterator)
    except StopIteration:
        return None


async def run_document_record_pipeline(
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
    collect_results: bool = True,
) -> list[dict[str, Any]]:
    """Progressively process complete records from any registered source format.

    Source units are checkpointed only after all records discovered from that
    unit have been durably queued by the record pipeline. On resume, completed
    units are skipped and unfinished assembly is restored. The reader may
    revisit earlier non-PDF units to establish format context, but completed
    units are never dispatched again.
    """
    if Path(source_path).suffix.lower() == ".pdf":
        return await run_pdf_record_pipeline(
            source_path,
            checkpoint_path,
            boundary_detector,
            handler,
            backend=backend,
            publish=publish,
            progress_callback=progress_callback,
            queue_capacity=queue_capacity,
            finalizer=finalizer,
            collect_results=collect_results,
        )
    checkpoint = RecordCheckpointStore(checkpoint_path, source_path)
    pending_state = checkpoint.pending_record
    spool_directory = (
        pending_state.get("spool_directory")
        if pending_state and pending_state.get("spool_directory")
        else str(Path(checkpoint_path).expanduser().resolve()) + ".spool/active"
    )
    spool = RecordUnitSpool(spool_directory)
    assembler = IncrementalRecordAssembler.from_pending_state(
        boundary_detector, pending_state, finalizer=finalizer,
        event_callback=progress_callback, spool=spool,
    )
    iterator = iter_document_source_units(
        source_path,
        backend=backend,
        progress_callback=progress_callback,
    )

    async def producer():
        while True:
            unit = await asyncio.to_thread(_next_source_unit, iterator)
            if unit is None:
                break
            if unit.unit_id in checkpoint.completed_units:
                continue
            tasks = assembler.add(unit)
            for task in tasks:
                yield task
            checkpoint.save_pending_record(
                assembler.pending_state(),
                completed_unit_id=unit.unit_id,
                next_unit_index=unit.index + 1,
            )
            assembler.checkpoint_saved()
        final_tasks = assembler.flush()
        for task in final_tasks:
            yield task
        checkpoint.save_pending_record(assembler.pending_state())
        assembler.checkpoint_saved()

    return await run_record_pipeline(
        producer,
        handler,
        checkpoint=checkpoint,
        publish=publish,
        queue_capacity=queue_capacity,
        event_callback=progress_callback,
        collect_results=collect_results,
    )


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
    collect_results: bool = True,
) -> list[dict[str, Any]]:
    """Progressively extract PDF pages and process complete records."""
    checkpoint = RecordCheckpointStore(checkpoint_path, source_path)
    pending_state = checkpoint.pending_record
    spool_directory = (
        pending_state.get("spool_directory")
        if pending_state and pending_state.get("spool_directory")
        else str(Path(checkpoint_path).expanduser().resolve()) + ".spool/active"
    )
    spool = RecordUnitSpool(spool_directory)
    assembler = IncrementalRecordAssembler.from_pending_state(
        boundary_detector, pending_state, finalizer=finalizer,
        event_callback=progress_callback, spool=spool,
    )

    async def producer():
        completed_unit_ids = checkpoint.completed_units
        # Resume from the first contiguous incomplete page. The durable page
        # manifest is authoritative when a prior interrupted run advanced
        # completed_units farther than the legacy next_unit_index field.
        from docintel.source_units import pdf_page_count

        total_pages = pdf_page_count(source_path)
        start_page = 1
        while start_page <= total_pages and f"pdf:{start_page}" in completed_unit_ids:
            start_page += 1
        async for task in iter_pdf_record_tasks(
            source_path,
            assembler,
            backend=backend,
            start_page=start_page,
            completed_unit_ids=completed_unit_ids,
            progress_callback=progress_callback,
            checkpoint=checkpoint,
        ):
            yield task
        final_tasks = assembler.flush()
        for task in final_tasks:
            yield task
        checkpoint.save_pending_record(assembler.pending_state())
        assembler.checkpoint_saved()

    return await run_record_pipeline(
        producer,
        handler,
        checkpoint=checkpoint,
        publish=publish,
        queue_capacity=queue_capacity,
        event_callback=progress_callback,
        collect_results=collect_results,
    )





def _question_policy_for_checkpoint(
    source_path: str | Path,
    checkpoint_path: str | Path,
):
    """Seed display ordinals from durable records before restoring pending state."""
    from docintel.question_detection import QuestionBoundaryPolicy

    checkpoint = RecordCheckpointStore(checkpoint_path, source_path)
    next_ordinal = checkpoint.completed_record_count + len(checkpoint.pending_tasks) + 1
    return QuestionBoundaryPolicy(next_ordinal=next_ordinal)


async def run_document_question_pipeline(
    source_path: str | Path,
    checkpoint_path: str | Path,
    handler: RecordHandler,
    *,
    backend: DoclingBackend | None = None,
    publish: RecordPublisher | None = None,
    progress_callback: Callable[[dict[str, Any]], Any] | None = None,
    queue_capacity: int = 2,
    collect_results: bool = True,
) -> list[dict[str, Any]]:
    """Apply question interpretation to any registered source format.

    Question interpretation is an application-level policy over the generic
    document pipeline; the source dispatcher itself remains domain-neutral.
    EasyOCR is selected by default for PDFs, while other formats use their
    native progressive adapters.
    """
    if Path(source_path).suffix.lower() == ".pdf":
        return await run_pdf_question_pipeline(
            source_path,
            checkpoint_path,
            handler,
            backend=backend,
            publish=publish,
            progress_callback=progress_callback,
            queue_capacity=queue_capacity,
            collect_results=collect_results,
        )
    policy = _question_policy_for_checkpoint(source_path, checkpoint_path)
    return await run_document_record_pipeline(
        source_path,
        checkpoint_path,
        policy,
        handler,
        backend=backend,
        publish=publish,
        progress_callback=progress_callback,
        queue_capacity=queue_capacity,
        collect_results=collect_results,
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
    collect_results: bool = True,
) -> list[dict[str, Any]]:
    """Run the built-in question detector through progressive PDF processing."""
    policy = _question_policy_for_checkpoint(source_path, checkpoint_path)
    progressive_backend = backend or DoclingBackend(
        options=DoclingOptions(ocr_engine="easyocr", languages=("en",))
    )
    return await run_pdf_record_pipeline(
        source_path,
        checkpoint_path,
        policy,
        handler,
        backend=progressive_backend,
        publish=publish,
        progress_callback=progress_callback,
        queue_capacity=queue_capacity,
        collect_results=collect_results,
    )
