"""Analyse individuelle : routage, fichiers, Bedrock, contrat de sortie."""
import io
import json
import logging
import re
import traceback
from copy import deepcopy
from typing import Literal

from botocore.exceptions import ClientError, ReadTimeoutError
from PIL import Image
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from app.schemas.document_analysis import ANALYSIS_MODELS, DocumentRouting
from app.schemas.ffve import FFVEAnalysis, FFVEContractError
from app.schemas.demand import DemandPayload
from app.schemas.driving_test_certificate import DrivingTestCertificateAnalysis
from app.services.driving_test_certificate_service import paris_reference_date
from app.processors.driving_test_certificate import DrivingTestCertificateProcessor
from app.services.bedrock_service import BedrockService, InvalidBedrockResponseError
from app.services.identity_document_service import (
    _normalized, GENERIC_IDENTITY_PROMPT, IDENTITY_CARD_PROMPT, PASSPORT_PROMPT,
    RESIDENCE_PERMIT_PROMPT, DRIVING_LICENCE_PROMPT,
    prompt_for_identity_label, prompt_for_driving_licence_role,
)
from app.services.prompt_loader import load_prompt
from app.services.phase3_review_service import display_safe

logger = logging.getLogger(__name__)
DIAGNOSTICS_VERSION = "document-analysis-v3"
PROMPTS = {
    'IDENTITY_CARD': IDENTITY_CARD_PROMPT,
    'DRIVING_LICENCE': 'permis_conduire_system_prompt',
    'DRIVING_TEST_CERTIFICATE': DrivingTestCertificateProcessor.prompt_name,
    'PASSPORT': PASSPORT_PROMPT,
    'RESIDENCE_PERMIT': RESIDENCE_PERMIT_PROMPT,
    'VEHICLE_REGISTRATION': 'carte_grise_system_prompt',
    'PROOF_OF_ADDRESS': 'justificatif_domicile_system_prompt',
    'CERFA_REGISTRATION': 'cerfa_immatriculation',
    'CERFA_MANDATE': 'cerfa_mandat',
    'CERFA_TRANSFER': 'cerfa_cession',
    'TECHNICAL_INSPECTION': 'controle_technique_system_prompt',
    'HOSTING_CERTIFICATE': 'attestation_hebergement_system_prompt',
    'FAMILY_RECORD_BOOK': 'livret_famille_system_prompt',
    'FFVE_CERTIFICATE': 'ffve_prompt',
    'VEHICLE_INSURANCE': 'prompt_assurance_vehicule',
}


class DocumentClassification(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    documentType: Literal[
        'IDENTITY_CARD', 'PASSPORT', 'DRIVING_LICENCE', 'DRIVING_TEST_CERTIFICATE', 'RESIDENCE_PERMIT',
        'VEHICLE_REGISTRATION', 'PROOF_OF_ADDRESS', 'CERFA_REGISTRATION',
        'CERFA_MANDATE', 'CERFA_TRANSFER', 'TECHNICAL_INSPECTION', 'HOSTING_CERTIFICATE',
        'FAMILY_RECORD_BOOK', 'FFVE_CERTIFICATE', 'VEHICLE_INSURANCE', 'OTHER', 'UNKNOWN',
    ]
    detectedDocument: str = Field(min_length=1, max_length=120, pattern=r"^[^\r\n<>]+$")


def category_for_label(filename: str) -> str | None:
    label = _normalized(filename)
    if 'ffve' in label or 'federation francaise des vehicules' in label:
        return 'FFVE_CERTIFICATE'
    if 'autre' in label:
        return None
    if re.search(r'\bcepc\b', label) or 'driving test certificate' in label:
        return 'DRIVING_TEST_CERTIFICATE'
    if 'permis' in label and (
        ('certificat' in label and 'examen' in label)
        or ('attestation' in label and 'reussite' in label and 'examen' in label)
    ) and not any(word in label for word in ('code', 'convocation', 'inscription')):
        return 'DRIVING_TEST_CERTIFICATE'
    # Ces libellés ne désignent ni le CEPC ni le permis définitif.
    if any(word in label for word in ('convocation', 'inscription')) or (
        'code' in label and ('reussite' in label or 'attestation' in label)
    ):
        return None
    if 'assurance' in label and 'habitation' in label:
        return 'PROOF_OF_ADDRESS'
    if ('assurance' in label and any(word in label for word in ('vehicule', 'auto', 'voiture', 'vehicle'))) or 'carte verte' in label or 'vehicle insurance' in label:
        return 'VEHICLE_INSURANCE'
    if 'hebergement' in label and ('attestation' in label or 'signe' in label):
        return 'HOSTING_CERTIFICATE'
    if 'livret' in label and 'famille' in label:
        return 'FAMILY_RECORD_BOOK'
    if '15776' in label or ('cession' in label and ('cerfa' in label or 'certificat' in label)):
        return 'CERFA_TRANSFER'
    if '13757' in label:
        return 'CERFA_MANDATE'
    if '13750' in label:
        return 'CERFA_REGISTRATION'
    if 'cerfa' in label:
        if 'mandat' in label or 'manda' in label:
            return 'CERFA_MANDATE'
        if 'immatriculation' in label or 'changement adresse' in label or "changement d'adresse" in label:
            return 'CERFA_REGISTRATION'
        return None
    if 'carte grise' in label:
        return 'VEHICLE_REGISTRATION'
    if 'justificatif' in label and 'domicile' in label or 'jdd' in label.split():
        return 'PROOF_OF_ADDRESS'
    if 'controle technique' in label:
        return 'TECHNICAL_INSPECTION'
    prompt = prompt_for_identity_label(filename)
    if prompt == GENERIC_IDENTITY_PROMPT:
        return None
    return {IDENTITY_CARD_PROMPT: 'IDENTITY_CARD', PASSPORT_PROMPT: 'PASSPORT',
            RESIDENCE_PERMIT_PROMPT: 'RESIDENCE_PERMIT',
            DRIVING_LICENCE_PROMPT: 'DRIVING_LICENCE'}[prompt]


def _blocks_for_files(contents, bedrock, diagnostic=None):
    diagnostic = diagnostic if diagnostic is not None else {}
    diagnostic["stage"] = "file_preparation"
    blocks, qualities = [], []
    for index, (reference, content) in enumerate(contents, 1):
        diagnostic['fileIndex'] = index
        if not content:
            raise ValueError('Fichier téléchargé vide')
        if content[:4] == b'%PDF' or reference.extention.lower().lstrip('.') == 'pdf':
            blocks.append({'document': {'format': 'pdf', 'name': f'document {index}', 'source': {'bytes': content}}})
            qualities.append({'fileIndex': index, 'format': 'pdf', 'preprocessingSkipped': True})
        else:
            with Image.open(io.BytesIO(content)) as image:
                image.load()
                report = bedrock.image_preprocessor.preprocess_with_report(image)
            qualities.append({'fileIndex': index, 'readable': report.quality.readable,
                              'warnings': list(report.quality.warnings)})
            for version, picture in (('original', report.original), ('optimisé (même page)', report.processed)):
                blocks.append({'text': f'Fichier {index} — {version}'})
                blocks.append({'image': {'format': 'jpeg', 'source': {'bytes': bedrock.image_to_jpeg_bytes(picture)}}})
    diagnostic.pop("fileIndex", None)
    return blocks, qualities


def _normalise_analysis_data(raw_response, model):
    # Preserve the existing tolerance for JSON-encoded data, except insurance/CEPC.
    raw_response = deepcopy(raw_response)
    data = raw_response.get('data')
    if (isinstance(data, str) and model not in
            (ANALYSIS_MODELS['VEHICLE_INSURANCE'], DrivingTestCertificateAnalysis)):
        try:
            decoded_data = json.loads(data)
            if isinstance(decoded_data, dict):
                raw_response['data'] = decoded_data
        except json.JSONDecodeError:
            pass
    return raw_response


def _analyse(bedrock, blocks, prompt, model, *, max_tokens=8000, diagnostic=None,
             validate_response=None, page_count=None):
    diagnostic = diagnostic if diagnostic is not None else {}
    prefix = "classification" if model is DocumentClassification else "analysis"
    from app.services.metrics_service import metrics_service
    metrics_service.set_context(phase=1 if model is DocumentClassification else 2)
    def read_response(response):
        diagnostic["stage"] = prefix + "_response"
        diagnostic["stopReason"] = response.get("stopReason") if isinstance(response, dict) else None
        try:
            return bedrock.extract_tool_input(response)
        except InvalidBedrockResponseError as exc:
            # Preserve public response blocks, never reasoning content.
            output = response.get("output") if isinstance(response, dict) else None
            message = output.get("message") if isinstance(output, dict) else None
            content = message.get("content") if isinstance(message, dict) else None
            exc.raw_response = [
                {key: block[key] for key in ("text", "toolUse") if key in block}
                for block in content if isinstance(block, dict) and ("text" in block or "toolUse" in block)
            ] if isinstance(content, list) else []
            raise

    def validate(response):
        raw = _normalise_analysis_data(read_response(response), model)
        diagnostic['stage'] = 'classification_structure' if model is DocumentClassification else 'response_structure'
        try:
            validated = (validate_response or model.model_validate)(raw)
            if isinstance(validated, FFVEAnalysis) and page_count is not None:
                validated.validate_pages(page_count)
        except (ValidationError, InvalidBedrockResponseError, FFVEContractError) as exc:
            exc.raw_response = raw
            raise

    diagnostic["stage"] = prefix + "_request"
    try:
        response = bedrock.converse(
            validator=validate, validation_stage=prefix + ':' + model.__name__,
            modelId=bedrock.model_id, system=[{"text": prompt}],
            messages=[{"role": "user", "content": [*blocks, {"text":
                "Respecte le prompt système et retourne le résultat avec l'outil document_analysis."}]}],
            toolConfig=bedrock._tool_config(model), inferenceConfig={"maxTokens": max_tokens},
        )
    except (ClientError, ReadTimeoutError):
        # A transport failure during the second generation is still a request error.
        diagnostic['stage'] = prefix + '_request'
        diagnostic.pop('stopReason', None)
        raise
    return _normalise_analysis_data(read_response(response), model)


def _download_files(attachment, s3, diagnostic):
    diagnostic['stage'] = 's3_download'
    contents = []
    for index, ref in enumerate(attachment.refs, 1):
        diagnostic['fileIndex'] = index
        contents.append((ref, s3.download(ref.ref)))
    diagnostic.pop('fileIndex', None)
    return contents


def _error_details(exc, diagnostic):
    details = {**diagnostic, 'exceptionType': type(exc).__name__}
    if isinstance(exc, ValidationError):
        # Pydantic's str(exc) includes the OCR input; keep only field names/types.
        details['cause'] = '; '.join(
            '.'.join(map(str, error['loc'])) + ': ' + error['type']
            for error in exc.errors(include_input=False, include_context=False)
        )
    elif isinstance(exc, ClientError):
        error = exc.response.get('Error', {})
        metadata = exc.response.get('ResponseMetadata', {})
        details.update(awsCode=error.get('Code'), requestId=metadata.get('RequestId'),
                       httpStatus=metadata.get('HTTPStatusCode'))
        details['cause'] = error.get('Message', type(exc).__name__)
    else:
        details['cause'] = str(exc)[:1000] or type(exc).__name__
    return details


def review_documents(demand: DemandPayload, s3, *, profile=None, reference_date=None) -> dict:
    """Conserve les décisions Bedrock ; aucun contrôle métier ni phase 3 ici."""
    results = {}
    bedrock = None
    reference_day = reference_date or paris_reference_date()
    reference_date = reference_day.isoformat()
    for attachment_id, attachment in demand.attachments.items():
        from app.services.metrics_service import metrics_service
        metric_context = metrics_service.set_context(
            phase=1, document_id=str(attachment_id), document_type=None,
        )
        routing = DocumentRouting(
            attachmentId=attachment_id, depositLabel=attachment.filename,
            expectedType=category_for_label(attachment.filename), declaredRole=attachment.role,
        )
        entry = {"id": attachment_id, "filename": attachment.filename,
                 "expectedType": routing.expectedType, "routing": routing.model_dump(mode="json")}
        results[attachment_id] = entry
        if not attachment.refs or all(not ref.ref.strip() for ref in attachment.refs):
            entry["error"] = {"kind": "missing_document", "stage": "input",
                              "cause": "Aucune référence de fichier fournie."}
            continue
        diagnostic = {"stage": "routing"}
        raw_response = None
        try:
            diagnostic["stage"] = "bedrock_initialization"
            bedrock = bedrock or BedrockService(profile=profile)
            contents = _download_files(attachment, s3, diagnostic)
            blocks, qualities = _blocks_for_files(contents, bedrock, diagnostic)
            entry.update(imageQuality=qualities, sources=[{"s3Key": ref.ref} for ref in attachment.refs])
            diagnostic["stage"] = "classification_prompt"
            raw_response = _analyse(
                bedrock, blocks, load_prompt("document_classification"),
                DocumentClassification, max_tokens=500, diagnostic=diagnostic,
            )
            diagnostic["stage"] = "classification_structure"
            classification = DocumentClassification.model_validate(raw_response).model_dump()
            entry["classification"] = classification
            category = classification["documentType"]
            metrics_service.set_context(phase=2, document_type=category)
            active_metrics = metrics_service.current()
            if active_metrics is not None:
                for call in active_metrics["calls"]:
                    if call.get("phase") == 1 and call.get("document_id") == str(attachment_id):
                        call["document_type"] = category
            routing.detectedType = category
            routing.misplaced = (category != routing.expectedType
                                 if routing.expectedType and category in PROMPTS else None)
            entry["routing"] = routing.model_dump(mode="json")
            logger.info("Classification pièce id=%s, bloc=%s, type=%s, mal rangée=%s, rôle à vérifier=%s",
                        attachment_id, display_safe(attachment.filename), category, routing.misplaced, routing.declaredRole)
            raw_response = None
            if category not in PROMPTS:
                entry["error"] = {"kind": "unsupported_document", "stage": "routing",
                                  "cause": "Type non pris en charge ou non identifiable : vérification manuelle nécessaire.",
                                  "documentType": category,
                                  "detectedDocument": classification["detectedDocument"]}
                logger.warning("Pièce id=%s, type=%s : vérification manuelle nécessaire", attachment_id, category)
                continue
            prompt_name = (prompt_for_driving_licence_role(attachment.filename)
                           if category == "DRIVING_LICENCE" and routing.misplaced is not True else PROMPTS[category])
            entry["prompt"] = prompt_name
            diagnostic["stage"] = "prompt_loading"
            prompt = load_prompt(prompt_name)
            logger.info("Analyse pièce id=%s, type=%s, prompt=%s", attachment_id, category, prompt_name)
            # Une date de référence est un contexte technique pour l'ancienneté du JDD.
            # Aucune donnée de demande, ni démarche CA/CT/DC, n'est transmise en phase 2.
            analysis_blocks = (blocks if category in ("VEHICLE_INSURANCE", "DRIVING_TEST_CERTIFICATE") else
                               [*blocks, {"text": "Date de référence : " + reference_date}])
            if category == 'FFVE_CERTIFICATE':
                page_count = 0
                for reference, content in contents:
                    if content[:4] == b'%PDF' or reference.extention.lower().lstrip('.') == 'pdf':
                        import pypdfium2
                        with pypdfium2.PdfDocument(content) as pdf:
                            page_count += len(pdf)
                    else:
                        page_count += 1
                entry['pageCount'] = page_count
            if category == 'DRIVING_TEST_CERTIFICATE':
                entry['processor'] = DrivingTestCertificateProcessor.__name__
                entry['phase'] = 2
                logger.info('Pièce id=%s, bloc=%s : processeur=%s, prompt=%s, réorientation permis→CEPC=%s',
                            attachment_id, display_safe(attachment.filename), entry['processor'], prompt_name,
                            routing.expectedType == 'DRIVING_LICENCE')
                validated = DrivingTestCertificateProcessor().process_blocks(
                    bedrock, analysis_blocks, prompt=prompt, diagnostic=diagnostic, reference_date=reference_day,
                )
            else:
                model = ANALYSIS_MODELS[category]
                raw_response = _analyse(bedrock, analysis_blocks, prompt, model, diagnostic=diagnostic,
                                        page_count=entry.get('pageCount'))
                diagnostic["stage"] = "response_structure"
                raw_response = _normalise_analysis_data(raw_response, model)
                validated = model.model_validate(raw_response)
            if isinstance(validated, FFVEAnalysis):
                validated.validate_pages(entry['pageCount'])
            entry["analysis"] = validated.model_dump(mode="json", exclude_unset=True)
            if isinstance(validated, DrivingTestCertificateAnalysis):
                logger.info('Pièce id=%s : identification CEPC=%s, phase=2, statut=%s, motifs=%s',
                            attachment_id, validated.identificationStatus, validated.status,
                            display_safe([c.reason for c in validated.checks if c.status in ('NON_COMPLIANT', 'MANUAL_REVIEW_REQUIRED')]))
                logger.info('Pièce id=%s : résultat CEPC phases 1 et 2=%s', attachment_id,
                             json.dumps(display_safe(entry['analysis']), ensure_ascii=False))
            else:
                logger.info("Pièce id=%s terminée : décision Bedrock=%s", attachment_id,
                            validated.identification.status if isinstance(validated, FFVEAnalysis) else validated.status)
        except Exception as exc:
            error = _error_details(exc, diagnostic)
            error["kind"] = ("invalid_response" if isinstance(exc, (ValidationError, InvalidBedrockResponseError, FFVEContractError))
                             else "technical_error")
            entry["error"] = error
            recovered = raw_response if raw_response is not None else getattr(exc, "raw_response", None)
            if recovered is not None:
                # Non validé, donc jamais présenté comme une analyse fiable ou conforme.
                entry["rawResponse"] = recovered
            logger.error("Pièce id=%s, étape=%s, erreur=%s, cause=%s", attachment_id,
                         error["stage"], error["exceptionType"], display_safe(error["cause"]),
                         extra={"error_stack": traceback.format_tb(exc.__traceback__)})
            if (error["kind"] in ("technical_error", "invalid_response")
                    and error.get("stage") not in ("classification_request", "analysis_request",
                                                    "classification_response", "response_structure")):
                metrics_service.record_error(error["exceptionType"], phase=1 if error.get("stage", "").startswith("classification") else 2,
                                             document_id=str(attachment_id),
                                             category="s3" if error.get("stage") == "s3_download" else "document_processing")
        finally:
            metrics_service.reset_context(metric_context)
    # Comptage pour l'orchestration, sans réinterpréter les contrôles des documents.
    summary = {"COMPLIANT": 0, "NON_COMPLIANT": 0, "MANUAL_REVIEW_REQUIRED": 0, "errors": 0}
    for entry in results.values():
        if "analysis" in entry:
            if 'identificationStatus' in entry['analysis']:
                phase1 = summary.setdefault('phase1', {'identified': 0, 'other_document': 0, 'undetermined': 0})
                status = {'identified': 'identified', 'not_identified': 'other_document',
                          'uncertain': 'undetermined'}[entry['analysis']['identificationStatus']]
                phase1[status] += 1
                summary[entry['analysis']['status']] += 1
            elif entry['analysis']['documentType'] == 'FFVE_CERTIFICATE':
                phase1 = summary.setdefault('phase1', {'identified': 0, 'other_document': 0, 'undetermined': 0})
                phase1[entry['analysis']['identification']['status']] += 1
            else:
                summary[entry["analysis"]["status"]] += 1
        else:
            summary["errors"] += 1
    logger.info("Demande id=%s : %s pièce(s), résumé=%s, analyses individuelles terminées",
                demand.id, len(results), summary)
    return {"demandId": demand.id, "attachments": results, "summary": summary,
            "review": {"status": "MANUAL_REVIEW_REQUIRED", "issues": [], "reason": "PHASE_3_NOT_RUN", "summary": "La revue du dossier n’a pas été exécutée."}}
