"""Rule-based analysis of typed results and report text.

This is decision support for a clinician, not a diagnosis. Thresholds follow common guideline cut-offs
(ACC/AHA 2017 blood pressure, NCEP ATP III lipids, ADA glucose and HbA1c). Every output must be reviewed by a doctor.
"""
import re

DISCLAIMER=('Rule-based decision support (fixed clinical thresholds, not a trained model) from the typed values and report wording. It is not a diagnosis. '
            'A doctor must review this before any action is taken.')

SEVERITY_ORDER={'normal':0,'info':1,'watch':2,'high':3,'urgent':4}

NUM=r'(\d+(?:\.\d+)?)'

def _first_number(text):
    m=re.search(NUM,text)
    return float(m.group(1)) if m else None

def _bp(text):
    m=re.search(r'(\d{2,3})\s*/\s*(\d{2,3})',text)
    return (float(m.group(1)),float(m.group(2))) if m else (None,None)

# Ordered: the first keyword that matches a line decides which parameter it is.
PARAMETERS=[
    ('blood_pressure',r'blood pressure|\bbp\b'),
    ('systolic',r'systolic'),
    ('diastolic',r'diastolic'),
    ('ldl',r'\bldl\b'),
    ('hdl',r'\bhdl\b'),
    ('triglycerides',r'triglycerid'),
    ('total_cholesterol',r'cholesterol'),
    ('hba1c',r'hba1c|a1c'),
    ('glucose',r'glucose|blood sugar|\bfbs\b'),
    ('heart_rate',r'heart rate|\bpulse\b'),
    ('hemoglobin',r'h(a)?emoglobin|\bhb\b'),
    ('troponin',r'troponin'),
    ('ejection_fraction',r'ejection fraction|\blvef\b|\bef\b'),
    ('creatinine',r'creatinine'),
]

UNITS={'blood_pressure':'mmHg','systolic':'mmHg','diastolic':'mmHg','ldl':'mg/dL','hdl':'mg/dL','triglycerides':'mg/dL',
       'total_cholesterol':'mg/dL','hba1c':'%','glucose':'mg/dL','heart_rate':'bpm','hemoglobin':'g/dL',
       'troponin':'ng/mL','ejection_fraction':'%','creatinine':'mg/dL'}

LABELS={'blood_pressure':'Blood pressure','systolic':'Systolic blood pressure','diastolic':'Diastolic blood pressure',
        'ldl':'LDL cholesterol','hdl':'HDL cholesterol','triglycerides':'Triglycerides','total_cholesterol':'Total cholesterol',
        'hba1c':'HbA1c','glucose':'Blood glucose','heart_rate':'Heart rate','hemoglobin':'Haemoglobin',
        'troponin':'Troponin','ejection_fraction':'Ejection fraction','creatinine':'Creatinine'}

def extract_values(text):
    """Return {parameter: value} (blood pressure as (systolic, diastolic)) from lines such as 'Total cholesterol: 240 mg/dL'."""
    values={}
    for line in text.splitlines():
        low=line.lower()
        for key,pattern in PARAMETERS:
            if re.search(pattern,low):
                if key in values: break
                if key=='blood_pressure':
                    s,d=_bp(line)
                    if s is None: continue      # e.g. "Systolic BP: 150 mmHg" is handled by the systolic rule
                    values[key]=(s,d)
                else:
                    v=_first_number(line.split(':',1)[-1] if ':' in line else line)
                    if v is not None: values[key]=v
                break
    return values

def _finding(param,value,severity,message,suggestion=''):
    shown=f'{value[0]:g}/{value[1]:g}' if isinstance(value,tuple) else f'{value:g}'
    return {'parameter':LABELS.get(param,param),'value':shown,'unit':UNITS.get(param,''),'severity':severity,'message':message,'suggestion':suggestion}

def _rate_value(param,value):
    if param=='blood_pressure':
        s,d=value
        if s>=180 or d>=120: return 'urgent','Blood pressure is in the crisis range.','Seek urgent medical care now, especially with chest pain, breathlessness, weakness or confusion.'
        if s>=140 or d>=90: return 'high','Blood pressure is in the stage 2 hypertension range.','Ask the doctor to review treatment soon. Do not stop prescribed medicines without advice.'
        if s>=130 or d>=80: return 'watch','Blood pressure is in the stage 1 hypertension range.','Reduce salt, be more active and recheck. Discuss at the next visit.'
        if s>=120: return 'watch','Blood pressure is elevated.','Lifestyle changes and recheck in a few weeks.'
        if s<90 or d<60: return 'watch','Blood pressure is low.','If dizzy or faint, sit or lie down and seek advice.'
        return 'normal','Blood pressure is within the normal range.',''
    rules={
        'systolic':lambda v:('high','Systolic pressure is high.','Discuss blood pressure treatment with the doctor.') if v>=140 else ('watch','Systolic pressure is elevated.','Recheck and discuss at the next visit.') if v>=120 else ('normal','Systolic pressure is within the normal range.',''),
        'diastolic':lambda v:('high','Diastolic pressure is high.','Discuss blood pressure treatment with the doctor.') if v>=90 else ('watch','Diastolic pressure is elevated.','Recheck and discuss at the next visit.') if v>=80 else ('normal','Diastolic pressure is within the normal range.',''),
        'total_cholesterol':lambda v:('high','Total cholesterol is high (240 mg/dL or more).','Discuss diet, activity and whether cholesterol medicine is needed.') if v>=240 else ('watch','Total cholesterol is borderline high (200–239 mg/dL).','Diet and activity changes; recheck in 3–12 months.') if v>=200 else ('normal','Total cholesterol is desirable (under 200 mg/dL).',''),
        'ldl':lambda v:('high','LDL cholesterol is high (160 mg/dL or more).','Discuss cholesterol treatment with the doctor.') if v>=160 else ('watch','LDL cholesterol is above the optimal range.','Diet and activity changes; recheck.') if v>=130 else ('normal','LDL cholesterol is within the optimal range.',''),
        'hdl':lambda v:('watch','HDL ("good") cholesterol is low (under 40 mg/dL).','Regular activity and stopping smoking can help.') if v<40 else ('normal','HDL cholesterol is acceptable.',''),
        'triglycerides':lambda v:('high','Triglycerides are very high (500 mg/dL or more).','Discuss urgently with the doctor; risk of pancreatitis.') if v>=500 else ('watch','Triglycerides are high (200 mg/dL or more).','Reduce sugar and alcohol; recheck.') if v>=200 else ('normal','Triglycerides are within the normal range.',''),
        'glucose':lambda v:('high','Glucose is in the diabetes range (126 mg/dL or more fasting).','Doctor should confirm with a repeat test and plan care.') if v>=126 else ('high','Glucose is low (under 70 mg/dL).','Eat or drink something sugary if symptomatic and seek advice.') if v<70 else ('watch','Glucose is in the prediabetes range (100–125 mg/dL fasting).','Diet and activity changes; recheck.') if v>=100 else ('normal','Glucose is within the normal fasting range.',''),
        'hba1c':lambda v:('high','HbA1c is in the diabetes range (6.5% or more).','Doctor should confirm and plan treatment.') if v>=6.5 else ('watch','HbA1c is in the prediabetes range (5.7–6.4%).','Diet and activity changes; recheck.') if v>=5.7 else ('normal','HbA1c is within the normal range.',''),
        'heart_rate':lambda v:('high','Heart rate is fast at rest (over 120 bpm).','Seek advice promptly, especially with palpitations or chest discomfort.') if v>120 else ('watch','Heart rate is slow (under 50 bpm).','Discuss with the doctor, especially if tired or dizzy.') if v<50 else ('normal','Heart rate is within the typical resting range.',''),
        'hemoglobin':lambda v:('high','Haemoglobin is markedly low (under 8 g/dL).','Doctor review soon; may need urgent assessment.') if v<8 else ('watch','Haemoglobin is low (under 12 g/dL).','Discuss the cause (diet, bleeding, iron) with the doctor.') if v<12 else ('normal','Haemoglobin is within the usual range.',''),
        'troponin':lambda v:('urgent','Troponin is above the common reference limit (0.04 ng/mL). This can indicate heart muscle injury.','Seek urgent medical care now. Check the laboratory reference range on the report.') if v>0.04 else ('normal','Troponin is within the common reference range.',''),
        'ejection_fraction':lambda v:('high','Ejection fraction is reduced (under 40%).','Doctor should review heart function and treatment.') if v<40 else ('watch','Ejection fraction is mildly reduced (40–49%).','Discuss at the next cardiology review.') if v<50 else ('normal','Ejection fraction is within the normal range.',''),
        'creatinine':lambda v:('watch','Creatinine is above the usual adult range (1.3 mg/dL).','Kidney function check; tell the doctor about any medicines being taken.') if v>1.3 else ('normal','Creatinine is within the usual range.',''),
    }
    sev,msg,sug=rules[param](value)
    return sev,msg,sug

# Wording in free text. A match is ignored when a negation word appears shortly before it ("no stenosis").
TEXT_RULES=[
    ('urgent',r'st[- ]elevation|stemi','ST elevation is described. This needs urgent assessment.','Seek urgent medical care now.'),
    ('urgent',r'myocardial infarction|heart attack|infarct','Heart muscle damage (infarction) is described.','Seek urgent medical care now.'),
    ('high',r'stenosis|occlusion|blockage|narrowing','A narrowing or blockage of a blood vessel is described.','Doctor review soon; the cardiology team may advise further tests or treatment.'),
    ('high',r'atrial fibrillation|\bafib\b|heart block|ventricular tachycardia|arrhythmia','A heart rhythm problem is described.','Doctor review soon; keep a record of palpitations and dizziness.'),
    ('high',r'pneumonia|consolidation|fracture','A serious finding is described (infection or fracture).','Doctor review soon.'),
    ('high',r'\bmass\b|tumou?r|nodule','A mass or nodule is described; it needs specialist review.','Doctor and specialist review; do not delay the follow-up.'),
    ('watch',r'effusion|hypertrophy|valve|regurgitation','A structural finding is described (fluid, thickening or valve change).','Discuss the finding and its follow-up at the next review.'),
]
NORMAL_TEXT=r'normal sinus rhythm|within normal limits|no acute|unremarkable|no abnormality|no significant|normal study'
NEGATION=re.compile(r'\b(no|not|without|nil|absent)\b[^.;\n]{0,12}$')

def _text_findings(text):
    low=text.lower(); out=[]
    for sev,pattern,msg,sug in TEXT_RULES:
        for m in re.finditer(pattern,low):
            if NEGATION.search(low[max(0,m.start()-14):m.start()]): continue
            out.append({'parameter':'Report wording','value':m.group(0),'unit':'','severity':sev,'message':msg,'suggestion':sug})
            break
    if not out and re.search(NORMAL_TEXT,low):
        out.append({'parameter':'Report wording','value':'','unit':'','severity':'normal','message':'The report wording describes normal findings.','suggestion':''})
    return out

_SUGGEST={
    'urgent':'Seek urgent medical care now (emergency services if you have chest pain, breathlessness, fainting or weakness on one side). Tell the doctor immediately.',
    'high':'Book a doctor review soon. Do not start, stop or change medicines without advice.',
    'watch':'Discuss these results at your next visit and keep a record of any symptoms.',
    'normal':'No concerning values were found in the typed results. Continue routine care and follow-up.',
    'info':'No values or recognisable wording were found. The doctor must read the report directly.',
}

def analyse_text(text):
    """Analyse typed results and report wording. Returns a JSON-serialisable dict."""
    text=(text or '').strip()
    findings=[]
    for param,value in extract_values(text).items():
        sev,msg,sug=_rate_value(param,value)
        findings.append(_finding(param,value,sev,msg,sug))
    findings+=_text_findings(text)
    if not findings:
        overall='info'
    else:
        overall=max((f['severity'] for f in findings),key=lambda s:SEVERITY_ORDER[s])
    order=sorted(findings,key=lambda f:-SEVERITY_ORDER[f['severity']])
    next_steps=[]
    for f in order:
        if f['suggestion'] and f['suggestion'] not in next_steps and f['severity']!='normal': next_steps.append(f['suggestion'])
    if not next_steps: next_steps.append(_SUGGEST[overall])
    if overall=='urgent' and _SUGGEST['urgent'] not in next_steps: next_steps.insert(0,_SUGGEST['urgent'])
    counts={s:sum(1 for f in findings if f['severity']==s) for s in SEVERITY_ORDER}
    if findings:
        summary=f"{len(findings)} finding(s): {counts['urgent']} urgent, {counts['high']} high, {counts['watch']} to watch, {counts['normal']} normal."
    else:
        summary='No recognisable values or wording were found.'
    return {'overall':overall,'summary':summary,'findings':order,'next_steps':next_steps[:6],'disclaimer':DISCLAIMER}

def case_summary(visit,reports,requests,prescriptions):
    """Plain-language account of what happened, built from stored records (no new clinical claims)."""
    lines=[f"{visit['arrived_at'][:16].replace('T',' ')} UTC — arrived with: {visit['reason']}."]
    if visit.get('details'): lines.append(f"Details given at reception: {visit['details']}.")
    if visit.get('priority')=='Priority': lines.append('Flagged as a priority case at reception.')
    if visit.get('notes'): lines.append(f"Doctor's notes: {visit['notes']}")
    for p in prescriptions: lines.append(f"Prescription issued: {p['medicines']}.")
    for r in requests: lines.append(f"Test requested: {r['test_type']} ({r['department']}) — {r['status'].lower()}.")
    worst='info'
    for rep in reports:
        a=rep.get('analysis') or {}
        lines.append(f"Report received: {rep['title']} ({rep['department']}, {rep['uploaded_at'][:10]}). Overall: {a.get('overall','not analysed')}.")
        if a.get('overall') in SEVERITY_ORDER and SEVERITY_ORDER[a['overall']]>SEVERITY_ORDER[worst]: worst=a['overall']
    if visit.get('status')=='Closed': lines.append(f"Visit closed: {visit.get('outcome')}.")
    return {'timeline':lines,'worst_finding':worst,'disclaimer':DISCLAIMER}
