import asyncio
import threading

from docintel.record_pipeline import RecordTask, run_record_pipeline


class MemoryCheckpoint:
    def __init__(self) -> None:
        self.commits: list[tuple[str, tuple[str, ...], dict, int]] = []
        self.tasks: list[dict] = []

    @property
    def pending_tasks(self):
        return tuple(self.tasks)

    def enqueue_task(self, task):
        if any(item["record_id"] == task["record_id"] for item in self.tasks):
            return False
        self.tasks.append(task)
        return True

    def commit_record(self, record_id, unit_ids, payload, next_unit_index):
        self.commits.append((record_id, tuple(unit_ids), payload, next_unit_index))
        self.tasks = [item for item in self.tasks if item["record_id"] != record_id]


def test_producer_continues_while_handler_is_working_and_publishes_each_result():
    handler_started = asyncio.Event()
    release_handler = asyncio.Event()
    producer_advanced = asyncio.Event()
    published: list[dict] = []

    async def producer():
        yield RecordTask("r1", ("u1",), {"raw": "one"}, 1)
        await producer_advanced.wait()
        yield RecordTask("r2", ("u2",), {"raw": "two"}, 2)

    async def handler(task):
        if task.record_id == "r1":
            handler_started.set()
            await release_handler.wait()
        return {"id": task.record_id, "value": task.payload["raw"]}

    async def publish(result):
        published.append(result)

    async def scenario():
        pipeline = asyncio.create_task(
            run_record_pipeline(producer, handler, publish=publish, queue_capacity=2)
        )
        await handler_started.wait()
        producer_advanced.set()
        # Give the producer a scheduling turn while the first handler remains blocked.
        await asyncio.sleep(0)
        assert not pipeline.done()
        release_handler.set()
        return await pipeline

    results = asyncio.run(scenario())
    assert [item["id"] for item in results] == ["r1", "r2"]
    assert published == results


def test_each_record_is_checkpointed_before_it_is_published():
    checkpoint = MemoryCheckpoint()
    observed: list[tuple[int, dict]] = []

    async def producer():
        yield RecordTask("r1", ("u1", "u2"), {"raw": "question"}, 2)

    def handler(task):
        return {"id": task.record_id, "text": task.payload["raw"]}

    def publish(result):
        observed.append((len(checkpoint.commits), result))

    asyncio.run(run_record_pipeline(
        producer, handler, checkpoint=checkpoint, publish=publish
    ))

    assert checkpoint.commits == [
        ("r1", ("u1", "u2"), {"id": "r1", "text": "question"}, 2)
    ]
    assert observed == [(1, {"id": "r1", "text": "question"})]


def test_pipeline_rejects_invalid_queue_capacity():
    async def producer():
        if False:
            yield RecordTask("unused", (), {}, 0)

    try:
        asyncio.run(run_record_pipeline(producer, lambda task: {}, queue_capacity=0))
    except ValueError as exc:
        assert "queue_capacity" in str(exc)
    else:
        raise AssertionError("Expected invalid queue capacity to fail")



def test_synchronous_handler_does_not_block_producer():
    handler_started = threading.Event()
    release_handler = threading.Event()
    producer_advanced = asyncio.Event()

    async def producer():
        yield RecordTask("r1", ("u1",), {"raw": "one"}, 1)
        await producer_advanced.wait()
        yield RecordTask("r2", ("u2",), {"raw": "two"}, 2)

    def handler(task):
        if task.record_id == "r1":
            handler_started.set()
            if not release_handler.wait(timeout=5):
                raise TimeoutError("Test handler was not released.")
        return {"id": task.record_id}

    async def scenario():
        pipeline = asyncio.create_task(
            run_record_pipeline(producer, handler, queue_capacity=2)
        )
        await asyncio.to_thread(handler_started.wait, 5)
        assert handler_started.is_set()
        producer_advanced.set()
        await asyncio.sleep(0)
        assert not pipeline.done()
        release_handler.set()
        return await pipeline

    results = asyncio.run(scenario())
    assert [item["id"] for item in results] == ["r1", "r2"]


def test_cancelled_pipeline_resumes_durable_pending_task_without_replaying_commit():
    checkpoint = MemoryCheckpoint()
    second_task_enqueued = asyncio.Event()
    first_record_committed = asyncio.Event()
    second_handler_started = asyncio.Event()
    should_block_second = [True]
    handled: list[str] = []

    async def producer():
        yield RecordTask("r1", ("u1",), {"raw": "one"}, 1)
        yield RecordTask("r2", ("u2",), {"raw": "two"}, 2)
        second_task_enqueued.set()
        await asyncio.Event().wait()

    async def handler(task):
        handled.append(task.record_id)
        if task.record_id == "r2" and should_block_second[0]:
            second_handler_started.set()
            await asyncio.Event().wait()
        return {"id": task.record_id, "value": task.payload["raw"]}

    async def publish(result):
        if result["id"] == "r1":
            first_record_committed.set()

    async def interrupted_run():
        pipeline = asyncio.create_task(
            run_record_pipeline(
                producer, handler, checkpoint=checkpoint, publish=publish,
                queue_capacity=1
            )
        )
        await first_record_committed.wait()
        await second_task_enqueued.wait()
        await second_handler_started.wait()
        # r1 is committed; r2 is durably queued and its handler is interrupted.
        pipeline.cancel()
        try:
            await pipeline
        except asyncio.CancelledError:
            pass

    asyncio.run(interrupted_run())
    should_block_second[0] = False

    assert [item[0] for item in checkpoint.commits] == ["r1"]
    assert [item["record_id"] for item in checkpoint.pending_tasks] == ["r2"]

    async def resumed_producer():
        if False:
            yield RecordTask("unused", (), {}, 0)

    resumed = asyncio.run(
        run_record_pipeline(
            resumed_producer, handler, checkpoint=checkpoint, queue_capacity=1
        )
    )

    assert [item["id"] for item in resumed] == ["r2"]
    assert handled == ["r1", "r2", "r2"]  # Uncommitted r2 is safely retried after cancellation.
    assert [item[0] for item in checkpoint.commits] == ["r1", "r2"]
    assert not checkpoint.pending_tasks


def test_handler_failure_preserves_committed_records_and_retries_pending_task():
    checkpoint = MemoryCheckpoint()
    handled: list[str] = []
    published: list[dict] = []
    fail_second = [True]

    async def producer():
        yield RecordTask("r1", ("u1",), {"raw": "one"}, 1)
        yield RecordTask("r2", ("u2",), {"raw": "two"}, 2)
        await asyncio.Event().wait()

    async def handler(task):
        handled.append(task.record_id)
        if task.record_id == "r2" and fail_second[0]:
            raise RuntimeError("simulated extraction worker failure")
        return {"id": task.record_id, "value": task.payload["raw"]}

    async def publish(result):
        published.append(result)

    async def failed_run():
        try:
            await run_record_pipeline(
                producer, handler, checkpoint=checkpoint, publish=publish,
                queue_capacity=1
            )
        except RuntimeError as exc:
            assert str(exc) == "simulated extraction worker failure"
        else:
            raise AssertionError("Expected the record handler failure to escape")

    asyncio.run(failed_run())

    # r1 was committed and published before r2 failed. r2 remains durable.
    assert [item[0] for item in checkpoint.commits] == ["r1"]
    assert [item["record_id"] for item in checkpoint.pending_tasks] == ["r2"]
    assert published == [{"id": "r1", "value": "one"}]

    fail_second[0] = False

    async def resumed_producer():
        if False:
            yield RecordTask("unused", (), {}, 0)

    resumed = asyncio.run(
        run_record_pipeline(
            resumed_producer, handler, checkpoint=checkpoint, publish=publish,
            queue_capacity=1
        )
    )

    assert resumed == [{"id": "r2", "value": "two"}]
    assert handled == ["r1", "r2", "r2"]
    assert [item[0] for item in checkpoint.commits] == ["r1", "r2"]
    assert published == [
        {"id": "r1", "value": "one"},
        {"id": "r2", "value": "two"},
    ]
    assert not checkpoint.pending_tasks


def test_pipeline_emits_ordered_lifecycle_events_for_queue_commit_and_publish():
    checkpoint = MemoryCheckpoint()
    events: list[dict] = []

    async def producer():
        yield RecordTask("r-lifecycle", ("page-1",), {"text": "sample"}, 1)

    async def handler(task):
        return {"id": task.record_id, "text": task.payload["text"]}

    async def publish(result):
        return None

    asyncio.run(run_record_pipeline(
        producer, handler, checkpoint=checkpoint, publish=publish,
        event_callback=events.append,
    ))

    stages = [event["stage"] for event in events]
    assert stages == [
        "record_queued",
        "record_handler_started",
        "record_handler_completed",
        "record_checkpoint_committed",
        "record_published_to_consumer",
    ]
    assert all(event["record_id"] == "r-lifecycle" for event in events)


def test_pipeline_reports_handler_failure_without_claiming_commit_or_publish():
    checkpoint = MemoryCheckpoint()
    events: list[dict] = []

    async def producer():
        yield RecordTask("r-failed", ("page-2",), {"text": "sample"}, 2)

    async def handler(task):
        raise RuntimeError("handler exploded")

    async def scenario():
        try:
            await run_record_pipeline(
                producer, handler, checkpoint=checkpoint,
                event_callback=events.append,
            )
        except RuntimeError:
            return
        raise AssertionError("Expected handler failure")

    asyncio.run(scenario())
    stages = [event["stage"] for event in events]
    assert stages == ["record_queued", "record_handler_started", "record_processing_failed"]
    assert events[-1]["component"] == "handler"
    assert not checkpoint.commits


def test_event_callback_failure_does_not_interrupt_record_processing():
    async def producer():
        yield RecordTask("r-safe", ("page-3",), {"text": "sample"}, 3)

    async def handler(task):
        return {"id": task.record_id}

    def broken_callback(event):
        raise RuntimeError("diagnostics unavailable")

    result = asyncio.run(run_record_pipeline(
        producer, handler, event_callback=broken_callback,
    ))
    assert result == [{"id": "r-safe"}]


def test_pipeline_reports_producer_failure_with_component_context():
    events: list[dict] = []

    async def producer():
        raise RuntimeError("page extraction failed")
        if False:
            yield RecordTask("unused", (), {}, 0)

    async def handler(task):
        return {}

    async def scenario():
        try:
            await run_record_pipeline(producer, handler, event_callback=events.append)
        except RuntimeError as exc:
            assert str(exc) == "page extraction failed"
        else:
            raise AssertionError("Expected producer failure")

    asyncio.run(scenario())
    failure = next(event for event in events if event["stage"] == "record_processing_failed")
    assert failure["component"] == "producer"
    assert failure["error_type"] == "RuntimeError"
    assert "page extraction failed" in failure["error"]


def test_pipeline_preserves_bridge_safe_stop_signal_and_reports_boundary():
    class _StopRequested(Exception):
        pass

    events: list[dict] = []
    handled: list[str] = []

    async def producer():
        yield RecordTask("r-stop", ("page-4",), {"text": "sample"}, 4)

    async def handler(task):
        handled.append(task.record_id)
        return {"id": task.record_id}

    def stop_callback(event):
        events.append(event)
        raise _StopRequested()

    async def scenario():
        try:
            await run_record_pipeline(
                producer, handler, event_callback=stop_callback,
            )
        except _StopRequested:
            return
        raise AssertionError("Expected safe-stop signal to propagate")

    asyncio.run(scenario())
    assert not handled
    assert [event["stage"] for event in events] == [
        "record_queued",
        "processing_stopped_at_safe_boundary",
    ]


def test_pipeline_can_publish_without_collecting_completed_payloads():
    published = []

    async def producer():
        yield RecordTask("r-stream", ("u-stream",), {"text": "large payload"}, 1)

    async def handler(task):
        return {"record_id": task.record_id, **task.payload}

    result = asyncio.run(run_record_pipeline(
        producer, handler, publish=published.append, collect_results=False,
    ))

    assert result == []
    assert published == [{"record_id": "r-stream", "text": "large payload"}]
