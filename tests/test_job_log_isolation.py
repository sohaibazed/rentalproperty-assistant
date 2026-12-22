import asyncio
import logging

from rental_agent import db
from rental_agent.web.jobs import _Capture


def test_concurrent_job_logs_are_isolated():
    first, second = _Capture(1, 10), _Capture(2, 20)
    logger = logging.getLogger("test.job.isolation")
    logger.setLevel(logging.INFO)
    logger.addHandler(first)
    logger.addHandler(second)

    async def run(account, job, message):
        token = db.current_account.set(account)
        run_token = db.current_job_run.set(job)
        try:
            await asyncio.to_thread(logger.info, message)
        finally:
            db.current_job_run.reset(run_token)
            db.current_account.reset(token)

    async def both():
        await asyncio.gather(run(1, 10, "first only"), run(2, 20, "second only"))
        await run(1, 99, "wrong job")
        logger.info("unrelated")

    try:
        asyncio.run(both())
        assert len(first.lines) == len(second.lines) == 1
        assert "first only" in first.lines[0]
        assert "second only" in second.lines[0]
    finally:
        logger.removeHandler(first)
        logger.removeHandler(second)
