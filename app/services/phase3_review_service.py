"""One dossier-level review after all individual analyses have completed."""
import json
import logging
import re
from time import monotonic

from botocore.exceptions import ClientError, ReadTimeoutError
from pydantic import ValidationError

from app.schemas.phase3_review import CSAPhase3Review, Phase3Review
from app.services.bedrock_service import BedrockService, InvalidBedrockResponseError
from app.services.prompt_loader import load_prompt

logger = logging.getLogger(__name__)

def display_safe(value):
    """Keep complete OCR JSON, but never print credentials or signed URLs."""
    if isinstance(value, dict):
        return {key: '[REDACTED]' if any(s in key.lower() for s in
                ('secret', 'token', 'password', 'api_key', 'apikey', 'authorization')) else display_safe(item)
                for key, item in value.items()}
    if isinstance(value, list):
        return [display_safe(item) for item in value]
    if isinstance(value, str):
        value = re.sub(r'https?://[^\s"<>]+', '[URL REDACTED]', value)
        value = re.sub(r'\b(?:AKIA|ASIA)[A-Z0-9]{16}\b', '[KEY REDACTED]', value)
    return value


def build_input(demand, results, *, reference_date=None):
    """Keep individual results except analysis warnings, and request context."""
    from app.services.driving_test_certificate_service import paris_reference_date
    return {
        'demandId': demand.id,
        'demandType': demand.type,
        'evaluationDate': (reference_date or paris_reference_date()).isoformat(),
        'requestContext': demand.model_dump(mode='json', exclude={'attachments'}),
        'hostingContext': {'declared': demand.hosting},
        'documents': [
            {**results.get(aid, {}), 'attachmentId': aid, 'label': attachment.filename,
             'required': attachment.required, 'role': attachment.role,
             'analysis': ({key: value for key, value in results[aid]['analysis'].items()
                           if key != 'warnings'} if results.get(aid, {}).get('analysis') is not None else None),
             **({'error': {'kind': 'analysis_unavailable', 'stage': 'phase3_input',
                          'cause': 'Aucun résultat individuel disponible.'}}
                if aid not in results else {})}
            for aid, attachment in demand.attachments.items()
        ],
    }


def review_phase3(demand, results, *, prompt_name, profile=None, job_id=None, observer=None, debug=False, bedrock_factory=None, reference_date=None):
    started = monotonic()
    def emit(tag, **values):
        logger.debug('[PHASE 3][%s] %s', tag, json.dumps(display_safe(values), ensure_ascii=False))

    payload = build_input(demand, results, reference_date=reference_date)
    emit('PREPROCESSING_DIAGNOSTICS', imageQuality={
        aid: entry.get('imageQuality', []) for aid, entry in results.items()})
    emit('INPUT', payload=payload)
    for doc in payload['documents']:
        routing = doc.get('routing', {})
        logger.info('Phase 3 : pièce id=%s, bloc=%s, type=%s, mal rangée=%s, rôle déclaré=%s, analyse=%s, erreur=%s',
                    doc['attachmentId'], display_safe(doc['label']), routing.get('detectedType'),
                    routing.get('misplaced'), doc['role'],
                    (doc.get('analysis') or {}).get('status'), (doc.get('error') or {}).get('kind'))
    response_model = (CSAPhase3Review if prompt_name == 'administrative_situation_conformity'
                      else Phase3Review)
    performed = False
    error = None
    stage = 'prompt_loading'
    def validate_response(response):
        nonlocal stage
        stage = 'response_validation'
        raw_review = bedrock.extract_tool_input(response)
        emit('RESPONSE', response=raw_review)
        raw_review = dict(raw_review)
        raw_review.pop('automaticValidationAllowed', None)
        checks = raw_review.get('checks', [])
        if isinstance(checks, list):
            raw_review['checks'] = [check for check in checks
                                    if not isinstance(check, dict) or check.get('status') != 'NOT_APPLICABLE']
        review = response_model.model_validate(raw_review)
        expected_ids = [doc['attachmentId'] for doc in payload['documents']
                        if doc.get('analysis') is not None]
        returned_ids = [item.id for item in review.attachmentReviews]
        if len(returned_ids) != len(set(returned_ids)):
            raise InvalidBedrockResponseError('La validation contextuelle contient des identifiants dupliqués.',
                                              raw_response=raw_review)
        if len(returned_ids) != len(expected_ids) or set(returned_ids) != set(expected_ids):
            raise InvalidBedrockResponseError('La validation contextuelle ne correspond pas aux documents analysés.',
                                              raw_response=raw_review)
        documents_by_id = {doc['attachmentId']: doc for doc in payload['documents']}
        for item in review.attachmentReviews:
            document = documents_by_id[item.id]
            error = document.get('error') or {}
            if error and error.get('kind') != 'missing_document' and item.status == 'COMPLIANT':
                raise InvalidBedrockResponseError(
                    'Une erreur technique ou une analyse indisponible ne peut pas valider une pièce.',
                    raw_response=raw_review,
                )
        return review

    try:
        prompt = load_prompt(prompt_name)
        # Some prompt files also contain notes and sources for developers.
        if '## Prompt\n' in prompt:
            prompt = prompt.split('## Prompt\n', 1)[1].split('## Notes d’intégration', 1)[0].strip()
        stage = 'bedrock_initialization'
        bedrock = (bedrock_factory or BedrockService)(profile=profile)
        stage = 'bedrock_call'
        performed = True
        from app.services.metrics_service import metrics_service
        with metrics_service.call_context(phase=3, document_id=None, document_type=None):
            response = bedrock.converse(
                validator=validate_response, validation_stage='phase3:' + prompt_name,
                modelId=bedrock.model_id, system=[{'text': prompt}],
                messages=[{'role': 'user', 'content': [{'text': json.dumps(payload, ensure_ascii=False)}]}],
                toolConfig=bedrock._tool_config(response_model), inferenceConfig={'maxTokens': 12000})
        review = validate_response(response)
        if review.status == 'COMPLIANT' and any(
            doc.get('error') and doc['error'].get('kind') != 'missing_document'
            for doc in payload['documents']
        ):
            raise ValueError('Une analyse en échec technique ne permet pas de conclure à la conformité.')
    except Exception as exc:
        if isinstance(exc, ValueError):
            from app.services.metrics_service import metrics_service
            metrics_service.record_error(type(exc).__name__, phase=3, category="phase3_guard")
        elif stage in ('prompt_loading', 'bedrock_initialization'):
            from app.services.metrics_service import metrics_service
            metrics_service.record_error(type(exc).__name__, phase=3,
                                         category='phase3_prompt' if stage == 'prompt_loading' else 'phase3_setup')
        if isinstance(exc, (ClientError, TimeoutError, ReadTimeoutError)):
            stage = 'bedrock_call'
        cause = ('BEDROCK_TIMEOUT' if isinstance(exc, (TimeoutError, ReadTimeoutError)) else
                 'INVALID_STRUCTURED_RESPONSE' if stage == 'response_validation' else
                 'PROMPT_UNAVAILABLE' if stage == 'prompt_loading' else 'BEDROCK_REQUEST_FAILED')
        error = {'stage': stage, 'type': type(exc).__name__, 'cause': cause}
        if isinstance(exc, ValidationError):
            error['validationErrors'] = [e['type'] for e in exc.errors(include_input=False, include_context=False)]
            error['validationDetails'] = [
                {'location': list(e['loc']), 'type': e['type']}
                for e in exc.errors(include_input=False, include_context=False)
            ]
        emit('ERROR', **error)
        message = ('Le service d’analyse n’a pas répondu à temps.' if cause == 'BEDROCK_TIMEOUT' else
                   'La réponse du service d’analyse est incomplète ou incohérente.' if cause == 'INVALID_STRUCTURED_RESPONSE' else
                   'Le service d’analyse n’a pas pu effectuer la vérification du dossier.')
        logger.error('%s Une vérification manuelle est nécessaire.', message)
        review = Phase3Review(demandId=demand.id,
            scenario='UNDETERMINED', status='MANUAL_REVIEW_REQUIRED',
            checks=[], prerequisiteBlockers=[], manualReviewReasons=[message],
            summary=message + ' Une vérification manuelle du dossier est nécessaire.')
    for check in review.checks:
        logger.info('Phase 3 : contrôle=%s, statut=%s, pièces prises en compte=%s',
                    display_safe(check.checkId), check.status, display_safe(check.documents))
    if review.manualReviewReasons:
        logger.warning('Phase 3 : vérification manuelle, motifs=%s', display_safe(review.manualReviewReasons))
    result = review.model_dump(mode='json')
    result.update(prompt=prompt_name, bedrockExecuted=performed, error=error, durationSeconds=round(monotonic()-started, 3))
    emit('RESULT', result=result)
    if observer:
        observer('SUMMARY', display_safe(result))
    return result
