import io
import json
import unittest
from contextlib import redirect_stdout
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app import worker_test
from app.models.worker_job import JobStatus, JobType, WorkerJob


class WorkerSelectionTests(unittest.IsolatedAsyncioTestCase):
    async def test_only_pending_job_with_configured_id_is_selected(self):
        engine = create_engine("sqlite://")
        WorkerJob.__table__.create(engine)
        with Session(engine) as database:
            database.add_all([
                WorkerJob(id=1, demand_id=999, status=JobStatus.PENDING, type=JobType.DEMAND),
                WorkerJob(id=2, demand_id=241531, status=JobStatus.DONE, type=JobType.DEMAND),
                WorkerJob(id=3, demand_id=241531, status=JobStatus.PENDING, type=99),
                WorkerJob(id=500, demand_id=241531, status=JobStatus.PENDING, type=JobType.DEMAND),
                WorkerJob(id=501, demand_id=241531, status=JobStatus.PENDING, type=JobType.DEMAND),
            ])
            database.commit()
            session = MagicMock()
            session.execute = AsyncMock(side_effect=database.execute)
            with patch.object(worker_test, "JOB_ID", 501):
                job = await worker_test._get_pending_job_by_id(session)
            self.assertEqual(job.id, 501)
            for job_id in (2, 3, 123, 241531):
                with self.subTest(job_id=job_id), patch.object(worker_test, "JOB_ID", job_id):
                    self.assertIsNone(await worker_test._get_pending_job_by_id(session))
        engine.dispose()

    async def test_invalid_id_stops_before_database_access(self):
        for value in (0, -1, "241531", None, True):
            with self.subTest(value=value), patch.object(worker_test, "JOB_ID", value), patch.object(
                worker_test, "AsyncSessionLocal"
            ) as factory, self.assertLogs(worker_test.logger, level="ERROR") as logs:
                await worker_test.run_worker_test()
                factory.assert_not_called()
                self.assertIn("JOB_ID invalide", "\n".join(logs.output))

    async def test_missing_job_stops_and_matching_job_is_processed_once(self):
        for job in (None, object()):
            with self.subTest(job=job), patch.object(worker_test, "JOB_ID", 501), patch.object(
                worker_test, "AsyncSessionLocal"
            ) as factory, patch.object(
                worker_test, "_get_pending_job_by_id", new_callable=AsyncMock, return_value=job
            ), patch.object(worker_test, "_process_job_test", new_callable=AsyncMock) as process:
                with self.assertLogs(worker_test.logger, level="INFO") as logs:
                    await worker_test.run_worker_test()
                if job is None:
                    process.assert_not_awaited()
                    self.assertIn("Aucun dossier en attente trouvé pour le job 501", "\n".join(logs.output))
                else:
                    process.assert_awaited_once_with(factory.return_value.__aenter__.return_value, job)


class WorkerConfidenceDisplayTests(unittest.IsolatedAsyncioTestCase):
    async def test_test_worker_displays_confidence_and_historical_webhook(self):
        for score in (0, 0.98, None):
            with self.subTest(score=score):
                job = SimpleNamespace(id=501, payload={'demand': {'id': 1, 'website': 2, 'type': 10}})
                result = {'demandId': 1, 'attachments': {}, 'review': {
                    'status': 'NON_COMPLIANT', 'score': score, 'checks': [],
                    'manualReviewReasons': [], 'summary': 'Le mandat est absent.'}}
                output = io.StringIO()
                with patch.object(worker_test, 'AsyncSessionLocal'), patch.object(
                    worker_test, '_get_pending_job_by_id', new_callable=AsyncMock, return_value=job
                ), patch.object(worker_test, '_process_job_test', new_callable=AsyncMock,
                                return_value=result), redirect_stdout(output):
                    await worker_test.run_worker_test()
                text = output.getvalue()
                if score is not None:
                    self.assertIn(f'Score de confiance : {score} / 1', text)
                else:
                    self.assertNotIn('Score de confiance', text)
                self.assertNotIn('Poids non conformes', text)
                webhook = json.loads(text.split('JSON WEBHOOK COMPLET', 1)[1])
                self.assertEqual(webhook, {'status': 'success', 'code': 200, 'data': {
                    'demandId': 1, 'attachments': {}, 'review': {
                        'status': 'NON_COMPLIANT', 'issues': [], 'summary': 'Le mandat est absent.'}}})
