"""Tests locaux du routage et du contrat phase 3 ; Bedrock est simulé."""
import unittest
from unittest.mock import Mock, patch

from app.schemas.demand import DemandPayload
from app.services.document_analysis_service import review_documents
from app.services.phase3_review_service import build_input, review_phase3
from app.services.prompt_loader import load_prompt


def analysis(category, status='COMPLIANT', data=None):
    return dict(documentType=category, status=status, confidence=0.9,
                data=data or {}, checks=[], warnings=[], summary='Constats documentaires de cette pièce.')


class MisplacedDocumentsTests(unittest.TestCase):
    def run_documents(self, documents, *, empty_address=False):
        attachments, answers = {}, []
        for aid, label, category, status, role in documents:
            attachments[aid] = dict(filename=label, role=role,
                                    refs=[dict(ref=aid, extention='pdf')])
            answers.append(dict(documentType=category, detectedDocument='Document reconnu'))
            if category not in ('UNKNOWN', 'OTHER'):
                answers.append(analysis(category, status))
        if empty_address:
            attachments['empty'] = dict(filename='Justificatif de domicile', refs=[])
        demand = DemandPayload(id=42, website=1, type=2, attachments=attachments)
        s3 = Mock(download=Mock(return_value=b'%PDF-mocked'))
        with patch('app.services.document_analysis_service.BedrockService'), patch(
            'app.services.document_analysis_service._analyse', side_effect=answers
        ) as analyse:
            result = review_documents(demand, s3)
        return demand, result['attachments'], analyse, s3

    def test_correct_deposit_preserves_analysis(self):
        _, entries, calls, s3 = self.run_documents([
            ('a', 'Justificatif de domicile', 'PROOF_OF_ADDRESS', 'COMPLIANT', None)])
        self.assertEqual(entries['a']['analysis'], analysis('PROOF_OF_ADDRESS'))
        self.assertFalse(entries['a']['routing']['misplaced'])
        self.assertEqual(calls.call_count, 2)
        s3.download.assert_called_once_with('a')
        # Les mêmes pages sont réutilisées ; aucune préparation/téléchargement redondant.
        self.assertEqual(calls.call_args_list[0].args[1], calls.call_args_list[1].args[1][:-1])

    def test_driving_licence_in_address_block_uses_actual_specialist(self):
        demand, entries, calls, _ = self.run_documents([
            ('a', 'Justificatif de domicile', 'DRIVING_LICENCE', 'COMPLIANT', None)])
        entry = entries['a']
        self.assertEqual(entry['prompt'], 'permis_conduire_system_prompt')
        self.assertEqual(entry['expectedType'], 'PROOF_OF_ADDRESS')
        self.assertTrue(entry['routing']['misplaced'])
        self.assertEqual(entry['analysis']['documentType'], 'DRIVING_LICENCE')
        payload = build_input(demand, entries)
        self.assertEqual([d['analysis']['documentType'] for d in payload['documents']], ['DRIVING_LICENCE'])
        self.assertNotIn('PROOF_OF_ADDRESS', [d['analysis']['documentType'] for d in payload['documents']])
        self.assertEqual(calls.call_count, 2)

    def test_swapped_documents_both_reach_global_review(self):
        demand, entries, _, _ = self.run_documents([
            ('address', 'Justificatif de domicile', 'DRIVING_LICENCE', 'COMPLIANT', None),
            ('licence', 'Permis de conduire', 'PROOF_OF_ADDRESS', 'COMPLIANT', None)])
        documents = build_input(demand, entries)['documents']
        self.assertEqual({d['analysis']['documentType'] for d in documents}, {'DRIVING_LICENCE', 'PROOF_OF_ADDRESS'})
        self.assertTrue(all(d['routing']['misplaced'] for d in documents))
        self.assertEqual([d['attachmentId'] for d in documents], ['address', 'licence'])

    def test_empty_address_block_does_not_hide_address_elsewhere(self):
        demand, entries, _, _ = self.run_documents([
            ('other', 'Permis de conduire', 'PROOF_OF_ADDRESS', 'COMPLIANT', None)], empty_address=True)
        payload = build_input(demand, entries)
        self.assertEqual(payload['documents'][0]['analysis']['documentType'], 'PROOF_OF_ADDRESS')
        self.assertIsNone(payload['documents'][1]['analysis'])
        self.assertEqual(payload['documents'][1]['error']['kind'], 'missing_document')
        # Règles de sélection vérifiées dans le prompt, sans simuler une décision métier.
        for name in ('adress_change_conformity', 'administrative_situation_conformity'):
            prompt = load_prompt(name)
            self.assertIn('Avant de déclarer une', prompt)
            self.assertIn('autres blocs', prompt)
            self.assertIn('sans véritable JDD, ce besoin reste manquant', prompt)

    def test_misplaced_invalid_document_keeps_nonconformity(self):
        _, entries, _, _ = self.run_documents([
            ('a', 'Justificatif de domicile', 'DRIVING_LICENCE', 'NON_COMPLIANT', None)])
        self.assertTrue(entries['a']['routing']['misplaced'])
        self.assertEqual(entries['a']['analysis']['status'], 'NON_COMPLIANT')

    def test_host_identity_is_not_assigned_to_holder(self):
        demand, entries, _, _ = self.run_documents([
            ('a', 'Justificatif de domicile hébergeur', 'IDENTITY_CARD', 'COMPLIANT', 'HOST')])
        doc = build_input(demand, entries)['documents'][0]
        self.assertEqual(doc['role'], 'HOST')
        self.assertEqual(doc['routing']['declaredRole'], 'HOST')
        self.assertEqual(doc['routing']['resolvedRole'], 'UNKNOWN')
        self.assertEqual(doc['routing']['roleStatus'], 'TO_VERIFY')
        self.assertIn("Une identité d'hébergeur ne remplace jamais automatiquement", load_prompt('adress_change_conformity'))

    def test_unknown_document_error_is_preserved(self):
        demand, entries, calls, _ = self.run_documents([
            ('a', 'Carte grise', 'UNKNOWN', 'COMPLIANT', None)])
        self.assertNotIn('analysis', entries['a'])
        self.assertEqual(entries['a']['error']['kind'], 'unsupported_document')
        self.assertEqual(entries['a']['routing']['detectedType'], 'UNKNOWN')
        self.assertEqual(calls.call_count, 1)
        self.assert_model_conclusion_preserved(demand, entries)

    def assert_model_conclusion_preserved(self, demand, entries):
        approved = dict(demandId=42, status='COMPLIANT', automaticValidationAllowed=True,
            attachmentReviews=[dict(id=aid, status=entry['analysis']['status'], summary='Pièce évaluée.')
                               for aid, entry in entries.items() if entry.get('analysis') is not None],
            checks=[dict(checkId='identity', point='Identité', documents=['a'],
                         status='COMPLIANT', explanation='Correspondance')],
            prerequisiteBlockers=[], manualReviewReasons=[], summary='Conforme')
        client = Mock(model_id='test')
        client.extract_tool_input.return_value = approved
        reviewed = review_phase3(demand, entries, prompt_name='adress_change_conformity',
                                 bedrock_factory=lambda **kwargs: client)
        if any(entry.get('error') for entry in entries.values()):
            self.assertEqual(reviewed['status'], 'MANUAL_REVIEW_REQUIRED')
            self.assertIsNotNone(reviewed['error'])
        else:
            self.assertEqual(reviewed['status'], 'COMPLIANT')
            self.assertIsNone(reviewed['error'])
            self.assertEqual(reviewed['checks'], approved['checks'])

    def test_technical_error_prevents_compliant_conclusion(self):
        demand = DemandPayload(id=42, website=1, type=2, attachments={
            'a': dict(filename='Justificatif de domicile', refs=[dict(ref='a', extention='pdf')])})
        with patch('app.services.document_analysis_service.BedrockService'), patch(
            'app.services.document_analysis_service._analyse', side_effect=RuntimeError('offline')):
            entries = review_documents(demand, Mock(download=Mock(return_value=b'%PDF-mocked')))['attachments']
        self.assertEqual(entries['a']['error']['kind'], 'technical_error')
        self.assertEqual(entries['a']['error']['stage'], 'classification_prompt')
        self.assert_model_conclusion_preserved(demand, entries)

    def test_multiple_pdf_and_recto_verso_refs_are_reused(self):
        demand = DemandPayload(id=42, website=1, attachments={'a': dict(filename='JDD', refs=[
            dict(ref='recto', extention='pdf'), dict(ref='verso', extention='pdf')])})
        answers = [dict(documentType='DRIVING_LICENCE', detectedDocument='Permis'), analysis('DRIVING_LICENCE')]
        s3 = Mock(download=Mock(return_value=b'%PDF-mocked'))
        with patch('app.services.document_analysis_service.BedrockService'), patch(
            'app.services.document_analysis_service._analyse', side_effect=answers) as calls:
            result = review_documents(demand, s3)
        self.assertEqual(s3.download.call_count, 2)
        for call in calls.call_args_list:
            self.assertEqual(sum('document' in block for block in call.args[1]), 2)
        self.assertIn('analysis', result['attachments']['a'])

    def test_specialized_analysis_error_is_not_missing_or_invalid_document(self):
        demand = DemandPayload(id=42, website=1, type=2, attachments={
            'a': dict(filename='Justificatif de domicile', refs=[dict(ref='a', extention='pdf')])})
        classification = dict(documentType='DRIVING_LICENCE', detectedDocument='Permis')
        for failure, kind in ((RuntimeError('offline'), 'technical_error'), ({'bad': 'json'}, 'invalid_response')):
            with self.subTest(kind=kind), patch('app.services.document_analysis_service.BedrockService'), patch(
                'app.services.document_analysis_service._analyse', side_effect=[classification, failure]):
                entries = review_documents(demand, Mock(download=Mock(return_value=b'%PDF-mocked')))['attachments']
            self.assertEqual(entries['a']['error']['kind'], kind)
            self.assertTrue(entries['a']['routing']['misplaced'])
            self.assertNotIn('analysis', entries['a'])
            self.assert_model_conclusion_preserved(demand, entries)

    def test_ambiguous_specialized_analysis_cannot_approve(self):
        demand, entries, _, _ = self.run_documents([
            ('a', 'Justificatif de domicile', 'DRIVING_LICENCE', 'MANUAL_REVIEW_REQUIRED', None)])
        self.assertEqual(entries['a']['analysis']['status'], 'MANUAL_REVIEW_REQUIRED')
        self.assert_model_conclusion_preserved(demand, entries)
