"""Excel (.xlsx) and Google Sheets helpers. Google Sheets can also open the exported .xlsx directly."""
import io, os
from urllib.parse import quote
from openpyxl import Workbook, load_workbook
from openpyxl.styles import Font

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

def push_to_google(sheets,sheet_id=None,credentials_file=None,session=None):
    """Write each sheet into the Google spreadsheet, creating missing tabs and replacing their contents.

    Needs a service account whose email has been shared as an editor on the spreadsheet.
    `session` may be supplied (for example, a test double) instead of an authorised Google session.
    """
    sheet_id=sheet_id or os.environ.get('GOOGLE_SHEET_ID')
    credentials_file=credentials_file or os.environ.get('GOOGLE_SERVICE_ACCOUNT_FILE')
    if not sheet_id or not credentials_file:
        raise RuntimeError('Google Sheets is not configured. Set GOOGLE_SHEET_ID and GOOGLE_SERVICE_ACCOUNT_FILE.')
    if session is None:
        from google.oauth2.service_account import Credentials
        from google.auth.transport.requests import AuthorizedSession
        session=AuthorizedSession(Credentials.from_service_account_file(credentials_file,scopes=SCOPES))
    base=f'{SHEETS_API}/{sheet_id}'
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
    return {'sheets':list(sheets),'rows':{name:len(rows) for name,rows in sheets.items()}}
