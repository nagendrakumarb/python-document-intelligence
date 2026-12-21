import asyncio

import pytest

from docintel.record_pipeline import RecordTask, run_record_pipeline


class MemoryCheckpoint:
    def __init__(self) -> None:
        self.commits: list[tuple[str, tuple[str, ...], dict, int]] = []

    def commit_record(self, record_id, unit_ids, payload, next_unit_index):
        self.commits.append((record_id, tuple(unit_ids), payload, next_unit_index))


@pytest.mark.asyncio
async def test_producer_continues_while_handler_is_working_and_publishes_each_result():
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

    pipeline = asyncio.create_task(
        run_record_pipeline(producer, handler, publish=publish, queue_capacity=2)
    )
    await handler_started.wait()
    producer_advanced.set()
    # Give the producer a scheduling turn while the first handler remains blocked.
    await asyncio.sleep(0)
    assert not pipeline.done()
    release_handler.set()

    results = await pipeline
    assert [item["id"] for item in results] == ["r1", "r2"]
    assert published == results


@pytest.mark.asyncio
async def test_each_record_is_checkpointed_before_it_is_published():
    checkpoint = MemoryCheckpoint()
    observed: list[tuple[int, dict]] = []

    async def producer():
        yield RecordTask("r1", ("u1", "u2"), {"raw": "question"}, 2)

    def handler(task):
        return {"id": task.record_id, "text": task.payload["raw"]}

    def publish(result):
        observed.append((len(checkpoint.commits), result))

    await run_record_pipeline(
        producer, handler, checkpoint=checkpoint, publish=publish
    )

    assert checkpoint.commits == [
        ("r1", ("u1", "u2"), {"id": "r1", "text": "question"}, 2)
    ]
    assert observed == [(1, {"id": "r1", "text": "question"})]


@pytest.mark.asyncio
async def test_pipeline_rejects_invalid_queue_capacity():
    async def producer():
        if False:
            yield RecordTask("unused", (), {}, 0)

    with pytest.raises(ValueError, match="queue_capacity"):
        await run_record_pipeline(producer, lambda task: {}, queue_capacity=0)
