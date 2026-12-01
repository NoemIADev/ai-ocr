import unittest
from contextlib import ExitStack
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

import requests

from app import worker
from app.models.worker_job import JobType


class WorkerTests(unittest.IsolatedAsyncioTestCase):
    async def test_processing_persists_result_and_sends_configured_webhook(self):
        for webhook_url in (None, "https://example.test/webhook"):
            with self.subTest(webhook_url=webhook_url), ExitStack() as stack:
                session = AsyncMock()
                job = SimpleNamespace(
                    id=1, demand_id=2, website_id=3, webhook_url=webhook_url,
                    payload={"demand": {"id": 2, "website": 3}},
                )
                repo = stack.enter_context(patch.object(worker, "WorkerJobRepository")).return_value
                repo.mark_done = AsyncMock()
                repo.mark_failed = AsyncMock()
                website = stack.enter_context(patch.object(worker, "WebsiteRepository")).return_value
                website.find_by_id = AsyncMock(return_value=SimpleNamespace(
                    s3_profile=None, s3_bucket="test", bedrock_profile=None,
                ))
                stack.enter_context(patch.object(worker, "S3Service"))
                result = {"demandId": 2, "attachments": {}, "review": {
                    "status": "NON_COMPLIANT", "score": 0.98,
                    "summary": "Le mandat est absent.", "checks": []}}
                stack.enter_context(patch.object(worker, "review", return_value=result))
                body = {"status": "success", "code": 200, "data": {
                    "demandId": 2, "attachments": {}, "review": {
                        "status": "NON_COMPLIANT", "issues": [], "summary": "Le mandat est absent."}}}
                post = stack.enter_context(patch.object(worker.requests, "post"))

                await worker._process_job(session, job)

                repo.mark_done.assert_awaited_once_with(job, result)
                session.commit.assert_awaited_once()
                repo.mark_failed.assert_not_awaited()
                if webhook_url:
                    post.assert_called_once_with(webhook_url, json=body, timeout=10)
                    post.return_value.raise_for_status.assert_called_once()
                else:
                    post.assert_not_called()

    async def test_analysis_failure_is_persisted_and_webhook_failure_is_recorded(self):
        session = AsyncMock()
        job = SimpleNamespace(id=1, demand_id=2, website_id=3,
                              webhook_url="https://example.test/webhook", payload=None)
        with patch.object(worker, "WorkerJobRepository") as factory, \
                patch.object(worker.requests, "post", side_effect=requests.ConnectionError("offline")) as post, \
                self.assertLogs(worker.logger, level="ERROR"):
            repo = factory.return_value
            repo.mark_failed = AsyncMock()
            repo.mark_webhook_failed = AsyncMock()
            await worker._process_job(session, job)

        session.rollback.assert_awaited_once()
        session.refresh.assert_awaited_once_with(job)
        repo.mark_failed.assert_awaited_once_with(job, "ValueError")
        session.commit.assert_awaited_once()
        self.assertEqual(post.call_args.kwargs["json"]["status"], "error")
        repo.mark_webhook_failed.assert_awaited_once_with(job)

    async def test_main_claims_jobs_before_processing(self):
        session = AsyncMock()
        job = Mock(id=1)
        with patch.object(worker, "AsyncSessionLocal") as sessions, \
                patch.object(worker, "WorkerJobRepository") as repositories, \
                patch.object(worker, "_process_job", new_callable=AsyncMock) as process, \
                patch.object(worker, "configure_logging"):
            sessions.return_value.__aenter__.return_value = session
            repositories.return_value.claim_pending = AsyncMock(return_value=[job])
            await worker.main()

        repositories.return_value.claim_pending.assert_awaited_once_with(
            JobType.DEMAND, worker.settings.DEMAND_WORKER_BATCH_SIZE,
        )
        process.assert_awaited_once_with(session, job, debug=False)
