"""Optional plain-language explanation of a report, written by a Claude model.

Off by default. It runs only when the clinic sets CF_AI_ANALYSIS=1 and ANTHROPIC_API_KEY.
When it runs, the report text and the rule-based summary are sent to Anthropic.
Patient names and IDs are never sent.
"""
import os
import requests

API_URL = 'https://api.anthropic.com/v1/messages'
MODEL = os.environ.get('CF_AI_MODEL', 'claude-sonnet-5-6')
MAX_REPORT_CHARS = 6000
SYSTEM = ('You help clinicians read lab and imaging reports. Explain in plain language what the report shows, '
          'which values are abnormal and what they could mean, and suggest sensible next steps for the doctor to consider. '
          'Do not diagnose. Say when a value is missing or unclear. Keep the answer under 200 words.')

def enabled():
    return os.environ.get('CF_AI_ANALYSIS') == '1' and bool(os.environ.get('ANTHROPIC_API_KEY'))

def explain(report_text, rule_summary, session=None):
    """Return (explanation, note). Both are empty strings when the feature is off."""
    if not enabled() or not report_text.strip():
        return '', ''
    body = {
        'model': MODEL,
        'max_tokens': 600,
        'system': SYSTEM,
        'messages': [{'role': 'user', 'content': f'Rule-based summary: {rule_summary}\n\nReport text:\n{report_text[:MAX_REPORT_CHARS]}'}],
    }
    headers = {'x-api-key': os.environ['ANTHROPIC_API_KEY'], 'anthropic-version': '2023-06-01', 'content-type': 'application/json'}
    client = session or requests
    try:
        resp = client.post(API_URL, headers=headers, json=body, timeout=30)
        resp.raise_for_status()
        text = ''.join(block.get('text', '') for block in resp.json().get('content', []) if block.get('type') == 'text').strip()
    except Exception:
        return '', 'The AI explanation is unavailable right now. The rule-based result still applies.'
    if not text:
        return '', 'The AI service returned no explanation.'
    return text, ''
