"""Excel (.xlsx) and Google Sheets helpers. Google Sheets can also open the exported .xlsx directly."""
import io, json, os
from urllib.parse import quote
import requests
from openpyxl import Workbook, load_workbook
from openpyxl.styles import Font

try:
    from google.auth.exceptions import GoogleAuthError as _AuthError
except ImportError:  # google-auth not installed: no authentication errors to map
    _AuthError = None
_AUTH_ERRORS = (_AuthError,) if _AuthError else ()

SCOPES=['https://www.googleapis.com/auth/spreadsheets']
SHEETS_API='https://sheets.googleapis.com/v4/spreadsheets'

def _cell(v):
    return '' if v is None else v

def build_workbook(sheets):
    """sheets: {sheet_name: [[header...], [row...], ...]} -> .xlsx bytes."""
    wb=Workbook(); wb.remove(wb.active)
    for name,rows in sheets.items():
        ws=wb.create_sheet(name[:31])
        for row in rows: ws.append([_cell(v) for v in row])
        # Text that starts with = would be stored as a formula; force every string to be plain text.
        for row in ws.iter_rows():
            for cell in row:
                if isinstance(cell.value,str) and cell.value[:1] in ('=','+','-','@'):
                    cell.data_type='s'
        if ws.max_row:
            for cell in ws[1]: cell.font=Font(bold=True)
    bio=io.BytesIO(); wb.save(bio); return bio.getvalue()

def read_first_sheet(content):
    """Return the first worksheet as a list of rows (tuples). Raises ValueError for files that are not .xlsx."""
    try:
        wb=load_workbook(io.BytesIO(content),read_only=True,data_only=True)
    except Exception as exc:
        raise ValueError('The file is not a valid Excel (.xlsx) workbook.') from exc
    rows=[tuple(r) for r in wb.worksheets[0].iter_rows(values_only=True)]
    wb.close()
    return rows

class SheetsError(Exception):
    """A Google Sheets problem with a message that can be shown to the person who configured it."""

def _service_account_email(credentials_file):
    try:
        with open(credentials_file, encoding='utf-8') as fh:
            return json.load(fh).get('client_email', 'the service account email in the key file')
    except (OSError, ValueError):
        return 'the service account email in the key file'

def _http_message(exc, credentials_file):
    status = exc.response.status_code if exc.response is not None else None
    if status == 403:
        return ('Google refused access. Share the spreadsheet with ' + _service_account_email(credentials_file)
                + ' as an Editor, and make sure the Google Sheets API is enabled for the key\'s project.')
    if status == 404:
        return 'Spreadsheet not found. Check GOOGLE_SHEET_ID: it is the long ID in the sheet\'s URL.'
    if status == 401:
        return 'Google rejected the service account key. Create a new key in Google Cloud and set GOOGLE_SERVICE_ACCOUNT_FILE to it.'
    return f'Google Sheets returned an error (HTTP {status}). Try again in a minute.'

def _auth_message(exc):
    detail = str(exc.args[0]) if getattr(exc, 'args', None) else str(exc)
    return ('Google rejected the service account key: ' + detail
            + '. Check that the key file is current and belongs to the project whose API is enabled.')

def _network_message():
    return 'Could not reach Google Sheets. Check the server\'s internet connection and try again.'

def _authorised_session(credentials_file):
    try:
        from google.oauth2.service_account import Credentials
        from google.auth.transport.requests import AuthorizedSession
        return AuthorizedSession(Credentials.from_service_account_file(credentials_file, scopes=SCOPES))
    except FileNotFoundError as exc:
        raise SheetsError(f'The service account key file was not found: {credentials_file}') from exc
    except (ValueError, KeyError) as exc:
        raise SheetsError('The service account key file is not a valid Google key (JSON).') from exc

def _config(sheet_id, credentials_file):
    sheet_id = sheet_id or os.environ.get('GOOGLE_SHEET_ID')
    credentials_file = credentials_file or os.environ.get('GOOGLE_SERVICE_ACCOUNT_FILE')
    if not sheet_id or not credentials_file:
        raise SheetsError('Google Sheets is not configured. Set GOOGLE_SHEET_ID and GOOGLE_SERVICE_ACCOUNT_FILE.')
    return sheet_id, credentials_file

def check_connection(sheet_id=None, credentials_file=None, session=None):
    """Read the spreadsheet's title and tabs without changing anything."""
    sheet_id, credentials_file = _config(sheet_id, credentials_file)
    session = session or _authorised_session(credentials_file)
    try:
        meta = session.get(f'{SHEETS_API}/{sheet_id}', params={'fields': 'properties.title,sheets.properties.title'})
        meta.raise_for_status()
    except requests.HTTPError as exc:
        raise SheetsError(_http_message(exc, credentials_file)) from exc
    except _AUTH_ERRORS as exc:
        raise SheetsError(_auth_message(exc)) from exc
    except requests.RequestException as exc:
        raise SheetsError(_network_message()) from exc
    data = meta.json()
    return {'title': data.get('properties', {}).get('title', ''),
            'tabs': [s['properties']['title'] for s in data.get('sheets', [])],
            'service_account': _service_account_email(credentials_file)}

def push_to_google(sheets,sheet_id=None,credentials_file=None,session=None):
    """Write each sheet into the Google spreadsheet, creating missing tabs and replacing their contents.

    Needs a service account whose email has been shared as an editor on the spreadsheet.
    `session` may be supplied (for example, a test double) instead of an authorised Google session.
    """
    sheet_id,credentials_file=_config(sheet_id,credentials_file)
    if session is None:
        session=_authorised_session(credentials_file)
    base=f'{SHEETS_API}/{sheet_id}'
    try:
        meta=session.get(base,params={'fields':'sheets.properties.title'}); meta.raise_for_status()
        existing={s['properties']['title'] for s in meta.json().get('sheets',[])}
        missing=[name for name in sheets if name not in existing]
        if missing:
            r=session.post(base+':batchUpdate',json={'requests':[{'addSheet':{'properties':{'title':name}}} for name in missing]})
            r.raise_for_status()
        for name,rows in sheets.items():
            rng=quote(f"'{name}'",safe='')
            session.post(f'{base}/values/{rng}:clear',json={}).raise_for_status()
            values=[[str(_cell(v)) for v in row] for row in rows]
            target=quote("'"+name+"'!A1",safe='')
            session.put(f"{base}/values/{target}",params={'valueInputOption':'RAW'},json={'values':values}).raise_for_status()
    except requests.HTTPError as exc:
        raise SheetsError(_http_message(exc,credentials_file)) from exc
    except _AUTH_ERRORS as exc:
        raise SheetsError(_auth_message(exc)) from exc
    except requests.RequestException as exc:
        raise SheetsError(_network_message()) from exc
    return {'sheets':list(sheets),'rows':{name:len(rows) for name,rows in sheets.items()}}
