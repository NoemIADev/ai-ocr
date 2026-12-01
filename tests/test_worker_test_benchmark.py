import unittest
from unittest.mock import AsyncMock, Mock

from app.worker_test import _get_jobs_in_range


class WorkerTestBenchmarkTests(unittest.IsolatedAsyncioTestCase):
    async def test_range_query_is_inclusive_and_ordered(self):
        jobs = [Mock(id=8, status=4), Mock(id=10, status=3)]
        result = Mock()
        result.scalars.return_value.all.return_value = jobs
        session = Mock(execute=AsyncMock(return_value=result))

        found = await _get_jobs_in_range(session, 8, 10)

        self.assertEqual(found, jobs)
        statement = str(session.execute.await_args.args[0])
        self.assertIn("ai_ocr_worker_job.id >=", statement)
        self.assertIn("ai_ocr_worker_job.id <=", statement)
        self.assertIn("ORDER BY ai_ocr_worker_job.id ASC", statement)
        self.assertNotIn("ai_ocr_worker_job.status", statement.split("WHERE", 1)[1])
