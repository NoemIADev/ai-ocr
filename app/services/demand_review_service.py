"""Adaptateur de présentation pour le webhook historique du worker normal."""
import logging

from app.schemas.demand import AttachmentRef, AttachmentPayload, DemandPayload
from app.services.document_analysis_service import review_documents
from app.services.phase3_prompt_selector import select_phase3_route, phase3_not_run_reason
from app.services.phase3_review_service import review_phase3, display_safe
from app.services.driving_test_certificate_service import paris_reference_date

logger = logging.getLogger(__name__)


def review(demand: DemandPayload, s3, *, profile=None, job_id=None, observer=None, debug=False, documents_observer=None, reference_date=None) -> dict:
    reference_date = reference_date or paris_reference_date()
    result = review_documents(demand, s3, profile=profile,
                              **({'reference_date': reference_date} if reference_date is not None else {}))
    if documents_observer is not None:
        documents_observer(result["attachments"])
    # Le parcours titulaire couvre explicitement le CEPC ; conserver le
    # garde-fou des autres démarches sans convertir le certificat en permis.
    route = select_phase3_route(demand)
    if (route is None or route.code != 'CT') and any(entry.get('classification', {}).get('documentType') == 'DRIVING_TEST_CERTIFICATE'
           for entry in result['attachments'].values()):
        result['review'] = {'status': 'MANUAL_REVIEW_REQUIRED', 'issues': [], 'reason': 'CEPC_PHASE_3_NOT_CONFIGURED',
                            'summary': 'La prise en compte du CEPC en phase 3 n’est pas configurée.'}
        route = select_phase3_route(demand)
        reason = (phase3_not_run_reason(demand, route) if route is None or route.prompt_name is None
                  else 'La prise en compte du CEPC en phase 3 n’est pas configurée.')
        result['review']['message'] = reason
        logger.info('Phase 3 non exécutée : %s', display_safe(reason))
        if observer is not None:
            observer('NOT_RUN', {'message': reason})
        return result
    route = select_phase3_route(demand)
    if route is not None and route.prompt_name is not None:
        if observer is not None:
            observer('START', {'demandId': demand.id, 'demandType': demand.type,
                'prompt': route.prompt_name, 'documentCount': len(demand.attachments),
                'analysisCount': sum(e.get('analysis') is not None for e in result['attachments'].values())})
        result["review"] = review_phase3(
            demand, result["attachments"], prompt_name=route.prompt_name,
            profile=profile, job_id=job_id, observer=observer, debug=debug, reference_date=reference_date,
        )
    else:
        reason = phase3_not_run_reason(demand, route)
        result['review'] = {'status': 'MANUAL_REVIEW_REQUIRED', 'issues': [],
                            'reason': 'PHASE_3_NOT_RUN', 'summary': reason}
        if observer is not None:
            observer('NOT_RUN', {'message': reason})
    return result
