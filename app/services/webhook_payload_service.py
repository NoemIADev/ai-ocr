"""Projection publique : statut propre à chaque pièce, analyses conservées en interne."""
from copy import deepcopy
import re


def build_webhook_payload(result: dict) -> dict:
    review = result['review']
    context_reviews = {item['id']: item for item in review.get('attachmentReviews', [])}
    phase3_expected = bool(review.get('prompt'))
    attachments = {}
    for aid, entry in result.get('attachments', {}).items():
        analysis = entry.get('analysis') or {}
        error = entry.get('error') or {}
        document = ('Le mandat' if entry.get('expectedType') == 'CERFA_MANDATE'
                    or entry.get('routing', {}).get('expectedType') == 'CERFA_MANDATE'
                    or 'mandat' in entry.get('filename', '').casefold() else 'Le document')
        # Les diagnostics techniques restent dans error.cause, jamais dans le résumé.
        error_summary = {
            'missing_document': f'{document} n’a pas été fourni.',
            'unsupported_document': f'{document} n’a pas pu être identifié ou pris en charge. Une vérification manuelle est nécessaire.',
            'invalid_response': f'{document} n’a pas pu être analysé de manière fiable. Une vérification manuelle est nécessaire.',
        }.get(error.get('kind'),
              f'{document} n’a pas pu être récupéré. Une vérification manuelle est nécessaire.'
              if error.get('stage') == 's3_download' or error.get('awsCode') == 'NoSuchKey' else
              f'{document} n’a pas pu être analysé. Une vérification manuelle est nécessaire.')
        contextual = context_reviews.get(aid)
        if contextual is not None:
            status = contextual['status']
            summary = contextual['summary']
        elif phase3_expected and analysis:
            # A failed/missing phase-3 validation must never expose phase-2 COMPLIANT as contextual.
            status = 'MANUAL_REVIEW_REQUIRED'
            summary = 'La validation de cette pièce pour la démarche n’a pas pu être effectuée. Une vérification manuelle est nécessaire.'
        else:
            status = ('NON_COMPLIANT' if entry.get('error', {}).get('kind') == 'missing_document'
                      else 'MANUAL_REVIEW_REQUIRED' if analysis.get('status') is None
                      and entry.get('error', {}).get('kind') in (
                          'unsupported_document', 'invalid_response', 'technical_error')
                      else analysis.get('status'))
            summary = analysis.get('summary') or (error_summary if error else None)
        attachment = {
            'id': aid,
            'documentType': (entry.get('routing', {}).get('detectedType')
                             or analysis.get('documentType')
                             or entry.get('classification', {}).get('documentType')),
            'status': status,
            'summary': summary,
        }
        if entry.get('error'):
            attachment['error'] = {key: entry['error'][key] for key in ('kind', 'cause')
                                   if key in entry['error']}
        attachments[aid] = attachment

    issues = [{key: deepcopy(issue[key]) for key in ('code', 'attachmentIds') if key in issue}
              for issue in review.get('issues', []) if 'code' in issue or 'attachmentIds' in issue]
    for check in review.get('checks', []):
        if check['status'] == 'COMPLIANT':
            continue
        documents = check.get('documents', [])
        ids = [aid for aid in attachments if any(
            doc == aid or re.search(r'pièce\s+' + re.escape(aid) + r'(?![\w-])', doc, re.I)
            for doc in documents)]
        issue = {'code': check['checkId']}
        if ids:
            issue['attachmentIds'] = ids
        issues.append(issue)
    for blocker in review.get('prerequisiteBlockers', []):
        issue = {'code': blocker['code']}
        if blocker.get('attachmentId') is not None:
            issue['attachmentIds'] = [blocker['attachmentId']]
        issues.append(issue)
    # Comme dans le worker avant d9eed28 : un résultat produit est transmissible,
    # quels que soient la décision métier et les diagnostics d'analyse.
    return {'status': 'success', 'code': 200,
            'data': {'demandId': result.get('demandId'), 'attachments': attachments,
                     'review': {'status': review['status'], 'issues': issues,
                                'summary': review['summary']}}}
