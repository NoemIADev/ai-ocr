"""Réponses simulées : aucun client réseau réel."""
import json

from copy import deepcopy
from pathlib import Path

# Explicit current tool responses, independent of the unchanged prose prompts.
_SAMPLES = json.loads((Path(__file__).parent / 'fixtures' / 'document_analyses.json').read_text())


def analysis(category='CERFA_REGISTRATION', status=None):
    result = deepcopy(_SAMPLES[category])
    if category not in ('FFVE_CERTIFICATE', 'DRIVING_TEST_CERTIFICATE'):
        result['status'] = status or result['status']
        result['confidence'] = 0.91
    return result


def response(data):
    return {'output': {'message': {'content': [{'toolUse': {
        'name': 'document_analysis', 'input': data,
    }}]}}}


def attachment(label, refs=True):
    return {'filename': label, 'refs': [{'ref': 'file.pdf', 'extention': 'pdf'}] if refs else []}
