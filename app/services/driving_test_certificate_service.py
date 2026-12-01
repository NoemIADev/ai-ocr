"""Contrôle individuel CEPC déterministe à partir de l'extraction, sans phase 3."""
from dataclasses import dataclass
from datetime import date, datetime
from zoneinfo import ZoneInfo

from app.schemas.driving_test_certificate import (
    CertificateCheck, CertificateValidity, DrivingTestCertificateAnalysis,
    DrivingTestCertificateResult,
)
from app.services.technical_inspection_service import add_calendar_months


@dataclass(frozen=True)
class DrivingTestCertificateRules:
    # Quatre mois : mention CEPC conservée dans app/demo/405_permis_validité.md.
    # Champs et résultats acceptés restent à définir ; dernier jour inclus
    # selon la règle métier confirmée par l’utilisateur.
    required_fields: tuple[str, ...] | None = None
    accepted_exam_results: tuple[str, ...] | None = None
    expiry_day_included: bool | None = True


def paris_reference_date() -> date:
    return datetime.now(ZoneInfo('Europe/Paris')).date()


def _date(value):
    try:
        return date.fromisoformat(value) if isinstance(value, str) and len(value) == 10 else None
    except ValueError:
        return None


def evaluate_certificate(extraction: DrivingTestCertificateAnalysis, reference_date: date,
                         rules: DrivingTestCertificateRules | None = None) -> DrivingTestCertificateResult:
    rules = rules or DrivingTestCertificateRules()
    checks = []
    def check(code, status, reason, evidence='', pages=None):
        checks.append(CertificateCheck(code=code, status=status, reason=reason,
                                       evidence=evidence, pages=pages or []))

    identified = extraction.identificationStatus == 'identified'
    check('document_type', 'COMPLIANT' if identified else 'MANUAL_REVIEW_REQUIRED',
          'CEPC identifié.' if identified else 'La nature CEPC n’est pas confirmée ; contrôle manuel nécessaire.',
          extraction.data.documentTitle or extraction.identificationStatus)
    visual = {c.code: c for c in extraction.visualChecks}
    for code in ('readability', 'completeness'):
        item = visual.get(code)
        check(code, item.status if identified and item else 'MANUAL_REVIEW_REQUIRED',
              item.reason if identified and item else 'Constat visuel indisponible ; aucune conclusion automatique.',
              item.evidence if item else '', item.pages if item else [])
    if rules.required_fields is None:
        check('required_fields', 'MANUAL_REVIEW_REQUIRED',
              'La liste métier des champs obligatoires du CEPC n’est pas définie dans le projet.')
    else:
        missing = [f for f in rules.required_fields if not getattr(extraction.data, f)]
        check('required_fields', 'MANUAL_REVIEW_REQUIRED' if missing or not identified else 'COMPLIANT',
              'Champs nécessaires absents, illisibles ou non attribuables : ' + ', '.join(missing)
              if missing else 'Champs exigés extraits.' if identified else 'CEPC non confirmé.',
              ', '.join(rules.required_fields))
    exam = extraction.data.examResult
    if not identified or not exam or rules.accepted_exam_results is None:
        check('exam_result', 'MANUAL_REVIEW_REQUIRED',
              'Résultat non disponible ou règle d’acceptation du résultat de l’examen non définie.', exam or '')
    else:
        accepted = exam.strip().casefold() in {v.casefold() for v in rules.accepted_exam_results}
        check('exam_result', 'COMPLIANT' if accepted else 'NON_COMPLIANT',
              'Résultat conforme à la règle CEPC fournie.' if accepted else 'Résultat contraire à la règle CEPC fournie.', exam)

    start_raw = extraction.data.validityStartDate
    start = _date(start_raw) if identified else None
    # Une observation explicite d'incertitude sur cette date interdit de la retenir.
    if any(o.field == 'validityStartDate' and o.issue in ('unreadable', 'ambiguous', 'conflicting')
           for o in extraction.observations):
        start = None
    try:
        end = add_calendar_months(start, 4) if start else None
    except (ValueError, OverflowError):
        end = None
    status = 'MANUAL_REVIEW_REQUIRED'
    reason = 'Début de validité absent, illisible ou ambigu ; la date d’examen ne le remplace pas.'
    if start and end:
        if reference_date < start:
            status, reason = 'NON_COMPLIANT', 'La date de référence précède le début de validité explicite.'
        elif reference_date > end:
            status, reason = 'NON_COMPLIANT', 'La période de quatre mois calendaires est dépassée.'
        elif reference_date == end:
            if rules.expiry_day_included is None:
                reason = 'La règle d’inclusion du dernier jour n’est pas définie ; contrôle indéterminé à cette borne.'
            else:
                status = 'COMPLIANT' if rules.expiry_day_included else 'NON_COMPLIANT'
                reason = 'Dernier jour inclus par la règle fournie.' if rules.expiry_day_included else 'Dernier jour exclu par la règle fournie.'
        else:
            status, reason = 'COMPLIANT', 'Date de référence dans la période de quatre mois calendaires à compter du début de validité.'
    validity = CertificateValidity(referenceDate=reference_date.isoformat(), validityStartDate=start_raw,
        effectiveExpiryDate=end.isoformat() if end else None, rule='CEPC_FOUR_CALENDAR_MONTHS',
        status=status, reason=reason, expiryDayIncluded=rules.expiry_day_included)
    check('validity', status, reason,
          f'Début={start_raw}; fin={validity.effectiveExpiryDate}; référence={validity.referenceDate}; règle={validity.rule}')
    uncertainties = [c.reason for c in checks if c.status == 'MANUAL_REVIEW_REQUIRED']
    warnings = [o.detail for o in extraction.observations]
    if rules.expiry_day_included is None:
        warnings.append('Inclusion du dernier jour de validité non définie ; date de fin calculée comme borne de quatre mois.')
    final_status = ('NON_COMPLIANT' if any(c.status == 'NON_COMPLIANT' for c in checks) else
                    'MANUAL_REVIEW_REQUIRED' if uncertainties else 'COMPLIANT')
    summary = ' '.join(dict.fromkeys(c.reason for c in checks if c.status != 'COMPLIANT'))[:500] or extraction.summary
    return DrivingTestCertificateResult(**extraction.model_dump(exclude={'summary'}), summary=summary, status=final_status,
        checks=checks, warnings=warnings, uncertainties=uncertainties, validity=validity)
