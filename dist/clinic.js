// Clinic workspace: reception intake and queue, doctor consultation, department uploads, patient reports.
// Mounted into #clinicMount by portal.js. All dynamic text is escaped; no inline event handlers.
(function(){
const esc=v=>{const el=document.createElement('span');el.textContent=String(v??'');return el.innerHTML};
const SEV={urgent:'Urgent',high:'High',watch:'Watch',normal:'Normal',info:'No values found'};
const STATUS_HELP={'Waiting':'Waiting to see the doctor','With doctor':'With the doctor','Awaiting tests':'Waiting for test results','Ready for review':'Results in — doctor to review','Closed':'Closed'};
let clinicTz='UTC', pendingFlash=null;
const fmt=iso=>{
  if(!iso)return '';
  const d=new Date(/[zZ]|[+-]\d\d:\d\d$/.test(iso)?iso:iso+'Z');   // server stores naive UTC
  if(isNaN(d))return iso;
  try{return d.toLocaleString('en-GB',{timeZone:clinicTz,day:'2-digit',month:'short',year:'numeric',hour:'2-digit',minute:'2-digit'})+' '+clinicTz.split('/').pop().replace(/_/g,' ')}
  catch{return d.toISOString()}
};
// Shows a message that survives the re-render that follows a successful save.
function banner(msg,ok=true){return `<div class="${ok?'success':'error'}" role="${ok?'status':'alert'}">${esc(msg)}</div>`}
// Names the first invalid field in plain words; returns null when the form is valid.
function invalidMessage(form){
  const el=form.querySelector(':invalid'); if(!el)return null;
  const label=(el.closest('label')?.firstChild?.textContent||el.name||'a field').replace(/\s*\*\s*$/,'').trim();
  return `Check "${label}": ${el.validationMessage}`;
}

async function call(path,opts={}){
  const headers={'X-Requested-With':'cardiofusion-web',...(opts.json?{'Content-Type':'application/json'}:{})};
  let r;
  try{r=await fetch('/api/clinic'+path,{credentials:'same-origin',method:opts.method||(opts.json||opts.form?'POST':'GET'),headers,body:opts.json?JSON.stringify(opts.json):opts.form})}
  catch{throw new Error('Cannot reach the server. Check that it is running and try again.')}
  if(!r.ok){
    const d=await r.json().catch(()=>({}));
    throw new Error(typeof d.detail==='string'?d.detail:Array.isArray(d.detail)?'Please check the form fields.':`Request failed (${r.status}).`);
  }
  return (r.headers.get('content-type')||'').includes('json')?r.json():r;
}

function analysisHTML(a){
  if(!a||!a.overall)return '<p class="small-label">Not analysed.</p>';
  const findings=(a.findings||[]).length?`<table class="findings"><thead><tr><th>Item</th><th>Value</th><th>Level</th><th>What it means</th></tr></thead><tbody>${a.findings.map(f=>`<tr><td>${esc(f.parameter)}</td><td>${esc(f.value)} ${esc(f.unit)}</td><td><span class="sev-tag sev-${esc(f.severity)}">${esc(SEV[f.severity])}</span></td><td>${esc(f.message)}</td></tr>`).join('')}</tbody></table>`:'';
  const notice=a.notice?`<p class="notice">${esc(a.notice)}</p>`:'';
  const ai=a.ai_explanation
    ?`<div class="ai-box"><p><strong>AI explanation</strong> <span class="small-label">written by ${esc(a.ai_model||'an AI model')} from the report text; it is not a diagnosis</span></p><p>${esc(a.ai_explanation).replace(/\n/g,'<br>')}</p></div>`
    :(a.ai_note?`<p class="small-label">${esc(a.ai_note)}</p>`:'');
  return `<div class="analysis sev-${esc(a.overall)}"><p><span class="sev-tag sev-${esc(a.overall)}">${esc(SEV[a.overall])}</span> ${esc(a.summary)}</p>${notice}${ai}${findings}<p><strong>What to do</strong></p><ul>${(a.next_steps||[]).map(s=>`<li>${esc(s)}</li>`).join('')}</ul><p class="small-label">${esc(a.disclaimer)}</p></div>`;
}

function reportsHTML(reports,emptyText){
  if(!reports.length)return `<div class="empty">${esc(emptyText)}</div>`;
  return reports.map(r=>`<article class="report-card"><div class="card-head"><div><h4>${esc(r.title)}</h4><p class="small-label">${esc(r.test_type)} · ${esc(r.department)} · ${esc(fmt(r.uploaded_at))} · ${esc(r.patient_name)} (${esc(r.patient_code)})</p></div>${r.has_file?`<a class="row-action" href="/api/clinic/reports/${encodeURIComponent(r.id)}/file" download>Download file</a>`:''}</div>${r.results?`<pre class="results">${esc(r.results)}</pre>`:''}${analysisHTML(r.analysis)}</article>`).join('');
}

function field(label,inner){return `<label class="field">${label}${inner}</label>`}
function flashIn(el,msg,ok=true){if(el)el.innerHTML=banner(msg,ok)}
function options(list,valueKey,labelFn,selected){return list.map(x=>`<option value="${esc(x[valueKey])}" ${String(x[valueKey])===String(selected)?'selected':''}>${esc(labelFn(x))}</option>`).join('')}

// ---------- reception ----------
async function reception(root){
  const [reasons,doctors,queue,requests,departments]=await Promise.all([call('/reasons'),fetch('/api/portal/doctors',{credentials:'same-origin'}).then(r=>r.json()),call('/queue'),call('/requests'),call('/departments')]);
  const available=doctors.filter(d=>d.available);
  root.innerHTML=`<section class="card clinic-card"><div class="card-head"><div><h3>Register arrival</h3><p>Reception records the reason for the visit. The doctor sees it in their queue.</p></div></div>
  <form id="intakeForm" class="intake-form">
    <div class="form-grid">
      ${field('Full name *','<input name="name" required minlength="2" maxlength="100">')}
      ${field('Phone','<input name="phone" maxlength="20" inputmode="tel">')}
      ${field('Age','<input name="age" type="number" min="0" max="120">')}
      ${field('Sex','<select name="sex"><option value="">Select</option><option>Female</option><option>Male</option><option>Other</option></select>')}
      ${field('Existing patient ID (leave blank for a new patient)','<input name="patient_code" maxlength="30" placeholder="e.g. PAT001">')}
      ${field('Reason for visit *',`<select name="reason" required><option value="">Select</option>${reasons.reasons.map(r=>`<option>${esc(r)}</option>`).join('')}</select>`)}
      ${field('Doctor *',`<select name="doctor_id" required><option value="">Select a doctor</option>${options(available,'id',d=>`${d.name} · ${d.specialty} (${d.start_time}–${d.end_time})`)}</select>`)}
    </div>
    ${field('Details (symptoms, how long, anything the patient says)','<textarea name="details" maxlength="500" rows="2"></textarea>')}
    <label class="check"><input type="checkbox" name="create_login"> Create a patient login so the patient can see their reports (patient ID becomes the login)</label>
    ${field('Temporary password (min. 8 characters, if creating a login)','<input name="password" type="password" minlength="8" maxlength="128" autocomplete="new-password">')}
    <div id="intakeMsg" aria-live="polite"></div>
    <button class="primary" type="submit">Register arrival</button>
  </form></section>
  <section class="card clinic-card"><div class="card-head"><div><h3>Queue</h3><p>Open visits. Priority cases are listed first.</p></div></div>${queue.length?queue.map(v=>`<div class="item-row"><div class="avatar">${v.priority==='Priority'?'!':'▤'}</div><div class="row-main"><strong>${esc(v.patient_name)} <small>${esc(v.patient_code)}</small></strong><small>${esc(v.reason)}${v.details?' — '+esc(v.details):''}<br>${esc(v.doctor_name||'No doctor')} · arrived ${esc(fmt(v.arrived_at))}</small></div><span class="tag ${v.priority==='Priority'?'warn':''}">${esc(v.priority==='Priority'?'Priority':STATUS_HELP[v.status]||v.status)}</span></div>`).join(''):'<div class="empty">No open visits.</div>'}</section>
  <section class="card clinic-card"><div class="card-head"><div><h3>Excel records</h3><p>Export everything to a workbook, or add arrivals from a spreadsheet. Google Sheets can open the exported file.</p></div></div>
    <div class="actions-row"><a class="primary" href="/api/clinic/export.xlsx" download>Export records (.xlsx)</a><a class="row-action" href="/api/clinic/intake-template.xlsx" download>Download intake template</a><button class="row-action" id="testGoogle" type="button">Test Google connection</button><button class="row-action" id="syncGoogle" type="button">Sync to Google Sheets</button></div>
    <form id="importForm" class="intake-form"><label class="field">Import arrivals from a spreadsheet<input type="file" name="file" accept=".xlsx" required></label><button class="row-action" type="submit">Import arrivals</button></form>
    <div id="excelMsg" aria-live="polite"></div></section>
  <section class="card clinic-card"><div class="card-head"><div><h3>Department accounts</h3><p>Lab, radiology, cardiology and other departments upload reports with these accounts.</p></div></div>
    <div class="history">${departments.map(d=>`<span class="badge">${esc(d.name)} (${esc(d.login)})</span>`).join('')||'<span class="small-label">None yet.</span>'}</div>
    <form id="deptForm" class="intake-form"><div class="form-grid">${field('Login ID','<input name="login" required minlength="3" maxlength="30">')}${field('Department name','<input name="name" required minlength="2" maxlength="80" placeholder="e.g. Radiology">')}${field('Password','<input name="password" type="password" required minlength="8" maxlength="128">')}</div><div id="deptMsg" aria-live="polite"></div><button class="row-action" type="submit">Add department account</button></form></section>
  <section class="card clinic-card"><div class="card-head"><div><h3>Test requests</h3><p>Tests ordered by doctors and their status.</p></div></div>${requests.length?requests.slice(0,30).map(t=>`<div class="item-row"><div class="avatar">✚</div><div class="row-main"><strong>${esc(t.test_type)} → ${esc(t.department)}</strong><small>${esc(t.patient_name)} (${esc(t.patient_code)}) · ${esc(t.note||'')}</small></div><span class="tag ${t.status==='Completed'?'':'warn'}">${esc(t.status)}</span></div>`).join(''):'<div class="empty">No test requests yet.</div>'}</section>`;

  root.querySelector('#intakeForm').onsubmit=async e=>{
    e.preventDefault(); const form=e.target;
    const bad=invalidMessage(form); if(bad){flashIn(root.querySelector('#intakeMsg'),bad,false);form.reportValidity();return}
    const v=Object.fromEntries(new FormData(form));
    const body={name:v.name.trim(),phone:v.phone||null,age:v.age?Number(v.age):null,sex:v.sex||null,patient_code:v.patient_code.trim()||null,reason:v.reason,details:v.details||'',doctor_id:Number(v.doctor_id),create_login:!!form.create_login.checked,password:v.password||null};
    try{
      const r=await call('/intake',{json:body});
      pendingFlash={ok:true,msg:`Registered. Patient ID ${r.patient_code}. Priority: ${r.priority}.`};
      Clinic.reload();
    }catch(err){flashIn(root.querySelector('#intakeMsg'),err.message,false)}
  };
  root.querySelector('#importForm').onsubmit=async e=>{
    e.preventDefault(); const fd=new FormData(e.target);
    try{const r=await call('/intake/import',{form:fd});
      pendingFlash={ok:r.errors.length===0,msg:`${r.created.length} arrival(s) registered.${r.errors.length?' Problems: '+r.errors.join(' '):''}`};
      Clinic.reload();
    }catch(err){flashIn(root.querySelector('#excelMsg'),err.message,false)}
  };
  root.querySelector('#testGoogle').onclick=async()=>{
    try{const r=await call('/sync/google/status');
      if(r.error)flashIn(root.querySelector('#excelMsg'),r.error,false);
      else flashIn(root.querySelector('#excelMsg'),`Connected to "${r.title}" (tabs: ${r.tabs.join(', ')||'none yet'}). Share it with ${r.service_account} as Editor.`);
    }catch(err){flashIn(root.querySelector('#excelMsg'),err.message,false)}
  };
  root.querySelector('#syncGoogle').onclick=async()=>{
    try{const r=await call('/sync/google',{method:'POST'});flashIn(root.querySelector('#excelMsg'),`Google Sheets updated: ${Object.entries(r.rows).map(([k,v])=>`${k} ${v} rows`).join(', ')}.`)}
    catch(err){flashIn(root.querySelector('#excelMsg'),err.message,false)}
  };
  root.querySelector('#deptForm').onsubmit=async e=>{
    e.preventDefault(); const form=e.target; const bad=invalidMessage(form); if(bad){flashIn(root.querySelector('#deptMsg'),bad,false);form.reportValidity();return}
    try{await call('/departments',{json:Object.fromEntries(new FormData(form))});pendingFlash={ok:true,msg:'Department account added.'};Clinic.reload()}
    catch(err){flashIn(root.querySelector('#deptMsg'),err.message,false)}
  };
}

// ---------- doctor ----------
async function doctorView(root,user){
  root.innerHTML=`<section class="card clinic-card"><div class="card-head"><div><h3>Patient queue</h3><p>Your open visits. Priority cases are shown first.</p></div></div><div id="queueList"></div></section>
  <section class="card clinic-card" id="visitDetail"><div class="empty">Select a patient from the queue to start the consultation.</div></section>`;
  await loadQueue(root,user);
}

async function loadQueue(root){
  const list=root.querySelector('#queueList'); const queue=await call('/queue');
  list.innerHTML=queue.length?queue.map(v=>`<button type="button" class="item-row queue-item" data-visit="${v.id}"><div class="avatar">${v.priority==='Priority'?'!':'▤'}</div><div class="row-main"><strong>${esc(v.patient_name)} <small>${esc(v.patient_code)}</small></strong><small>${esc(v.reason)}${v.age?` · ${esc(v.age)} y`:''}${v.sex?` · ${esc(v.sex)}`:''}<br>${esc(v.details||'No details given')} · arrived ${esc(fmt(v.arrived_at))}</small></div><span class="tag ${v.priority==='Priority'?'warn':''}">${esc(v.priority==='Priority'?'Priority':STATUS_HELP[v.status]||v.status)}</span></button>`).join(''):'<div class="empty">No open visits.</div>';
  list.querySelectorAll('[data-visit]').forEach(b=>b.onclick=()=>openVisit(root,Number(b.dataset.visit)));
}

async function openVisit(root,id){
  const box=root.querySelector('#visitDetail');
  box.innerHTML='<p class="small-label">Loading…</p>';
  try{
    const d=await call('/visits/'+id); const v=d.visit;
    const open=d.requests.filter(r=>r.status==='Requested');
    const testTypes=await call('/test-types');
    const rx=d.prescriptions.map(p=>`<div class="item-row"><div class="avatar">℞</div><div class="row-main"><strong>${esc(p.medicines)}</strong><small>${esc(p.instructions||'')} · ${esc(fmt(p.created_at))}</small></div></div>`).join('')||'<div class="empty">No prescriptions yet.</div>';
    box.innerHTML=`<div class="detail-head"><div><p class="eyebrow">VISIT ${v.id} · ${esc(v.priority.toUpperCase())}</p><h3>${esc(v.patient_name)} <small>${esc(v.patient_code)}</small></h3><p>${esc(v.reason)}${v.age?` · ${esc(v.age)} years`:''}${v.sex?` · ${esc(v.sex)}`:''} · arrived ${esc(fmt(v.arrived_at))}</p><p class="small-label">${esc(v.details||'No details given at reception.')}</p></div><span class="tag">${esc(STATUS_HELP[v.status]||v.status)}</span></div>
    <div class="tests-header"><h4>Consultation notes</h4></div>${v.notes?`<pre class="results">${esc(v.notes)}</pre>`:'<p class="small-label">No notes yet.</p>'}
    ${v.status!=='Closed'?`<form id="noteForm" class="intake-form">${field('Add a note or query for this patient','<textarea name="notes" rows="2" required maxlength="2000"></textarea>')}<button class="row-action" type="submit">Save note</button></form>`:''}
    <div class="tests-header"><h4>Reports and results</h4></div>${reportsHTML(d.reports,'No reports for this patient yet.')}
    <div class="tests-header"><h4>Prescription</h4></div>${rx}
    ${v.status!=='Closed'?`<form id="rxForm" class="intake-form">${field('Medicines (name, strength, dose, how often, how long)','<textarea name="medicines" rows="3" required minlength="3" maxlength="2000"></textarea>')}${field('Instructions for the patient','<textarea name="instructions" rows="2" maxlength="2000"></textarea>')}<button class="row-action" type="submit">Save prescription</button></form>
    <form id="testForm" class="intake-form"><div class="form-grid">${field('Test or scan needed',`<select name="test_type">${testTypes.map(t=>`<option>${esc(t.test_type)}</option>`).join('')}</select>`)}${field('Department (for "Other")','<input name="department" maxlength="80" placeholder="only for Other">')}</div>${field('Note for the department','<input name="note" maxlength="300">')}<button class="row-action" type="submit">Request test</button></form>
    <div class="outcome-row"><button class="primary" type="button" id="closeComplete" ${open.length?'disabled':''}>Complete visit</button><button class="row-action" type="button" id="closeClear" ${open.length?'disabled':''}>Clear patient</button><span class="small-label">${open.length?`Waiting for ${open.length} test(s) to be reported before the visit can be closed.`:'Complete: treatment finished. Clear: no further action needed.'}</span></div>`:`<p class="notice">Visit closed: ${esc(v.outcome)}.</p>`}
    <div class="tests-header"><h4>Case summary</h4><button class="row-action" type="button" id="caseSummary">What happened?</button></div><div id="caseOut"></div>
    <div id="visitMsg" aria-live="polite"></div>`;
    const reload=()=>openVisit(root,id).then(()=>loadQueue(root));
    const note=box.querySelector('#noteForm'); if(note)note.onsubmit=async e=>{e.preventDefault();try{await call(`/visits/${id}/consult`,{json:{notes:new FormData(note).get('notes')}});reload()}catch(err){flashIn(box.querySelector('#visitMsg'),err.message,false)}};
    const rx2=box.querySelector('#rxForm'); if(rx2)rx2.onsubmit=async e=>{e.preventDefault();const f=Object.fromEntries(new FormData(rx2));try{await call(`/visits/${id}/prescription`,{json:f});reload()}catch(err){flashIn(box.querySelector('#visitMsg'),err.message,false)}};
    const tf=box.querySelector('#testForm'); if(tf)tf.onsubmit=async e=>{e.preventDefault();const f=Object.fromEntries(new FormData(tf));try{await call(`/visits/${id}/requests`,{json:{test_type:f.test_type,department:f.department||null,note:f.note||''}});reload()}catch(err){flashIn(box.querySelector('#visitMsg'),err.message,false)}};
    const close=(outcome)=>async()=>{try{await call(`/visits/${id}/close`,{json:{outcome}});root.querySelector('#visitDetail').innerHTML='<div class="success">Visit closed.</div>';loadQueue(root)}catch(err){flashIn(box.querySelector('#visitMsg'),err.message,false)}};
    const c1=box.querySelector('#closeComplete'); if(c1)c1.onclick=close('Complete');
    const c2=box.querySelector('#closeClear'); if(c2)c2.onclick=close('Clear');
    box.querySelector('#caseSummary').onclick=async()=>{const s=await call(`/visits/${id}/summary`);box.querySelector('#caseOut').innerHTML=`<ul class="timeline">${s.timeline.map(t=>`<li>${esc(t)}</li>`).join('')}</ul><p class="small-label">${esc(s.disclaimer)}</p>`};
    const dept=box.querySelector('#testForm select[name=test_type]'); const deptField=box.querySelector('#testForm input[name=department]');
    if(dept&&deptField){const sync=()=>{deptField.disabled=dept.value!=='Other';};dept.onchange=sync;sync();}
  }catch(err){box.innerHTML=`<div class="error">${esc(err.message)}</div>`}
}

// ---------- department ----------
async function departmentView(root){
  const testTypes=await call('/test-types');
  root.innerHTML=`<section class="card clinic-card"><div class="card-head"><div><h3>Requests for your department</h3><p>Tests the doctors have asked for. Upload the result against the request.</p></div></div><div id="reqList"></div></section>
  <section class="card clinic-card"><div class="card-head"><div><h3>Upload a report</h3><p>Attach a text PDF, PNG, JPG or CSV, and/or type the key results so they can be analysed. Patients see these reports in their own section.</p></div></div>
    <form id="uploadForm" class="intake-form"><div class="form-grid">${field('Patient ID *','<input name="patient_code" required maxlength="30">')}${field('Test type *',`<select name="test_type" required>${testTypes.map(t=>`<option>${esc(t.test_type)}</option>`).join('')}</select>`)}</div>
    ${field('Report title *','<input name="title" required minlength="3" maxlength="120">')}
    ${field('Key results (one per line, e.g. "Total cholesterol: 240 mg/dL")','<textarea name="results" rows="4" maxlength="20000"></textarea>')}
    ${field('File (text PDF, PNG, JPG or CSV, up to 5 MB)','<input name="file" type="file" accept=".pdf,.png,.jpg,.jpeg,.csv">')}
    <input type="hidden" name="request_id" value=""><div id="uploadMsg" aria-live="polite"></div><button class="primary" type="submit">Upload and analyse</button></form></section>
  <section class="card clinic-card"><div class="card-head"><div><h3>Upload results from a spreadsheet</h3><p>Columns: Patient ID, Test type, Title, Results.</p></div></div><form id="resultsImport" class="intake-form"><input type="file" name="file" accept=".xlsx" required><button class="row-action" type="submit">Import results</button><div id="importMsg" aria-live="polite"></div></form></section>
  <section class="card clinic-card"><div class="card-head"><div><h3>Uploaded by your department</h3></div></div><div id="myReports"></div></section>`;
  const reqs=(await call('/requests')).filter(r=>r.status==='Requested');
  root.querySelector('#reqList').innerHTML=reqs.length?reqs.map(r=>`<div class="item-row"><div class="avatar">✚</div><div class="row-main"><strong>${esc(r.test_type)} · ${esc(r.patient_name)} <small>${esc(r.patient_code)}</small></strong><small>${esc(r.note||'No note')} · visit: ${esc(r.visit_reason)}</small></div><button class="row-action" type="button" data-req="${r.id}" data-code="${esc(r.patient_code)}" data-type="${esc(r.test_type)}">Upload result</button></div>`).join(''):'<div class="empty">No open requests for your department.</div>';
  root.querySelectorAll('[data-req]').forEach(b=>b.onclick=()=>{const f=root.querySelector('#uploadForm');f.patient_code.value=b.dataset.code;f.test_type.value=b.dataset.type;f.request_id.value=b.dataset.req;f.title.focus();flashIn(root.querySelector('#uploadMsg'),`Uploading against request ${b.dataset.req}. Add the title and results.`)});
  root.querySelector('#uploadForm').onsubmit=async e=>{
    e.preventDefault(); const form=e.target; const bad=invalidMessage(form); if(bad){flashIn(root.querySelector('#uploadMsg'),bad,false);form.reportValidity();return}
    const fd=new FormData(form); if(!fd.get('request_id'))fd.delete('request_id');
    const file=form.file.files[0]; if(!file&&!String(fd.get('results')||'').trim()){flashIn(root.querySelector('#uploadMsg'),'Add the key results or attach a file.',false);return}
    try{const r=await call('/reports',{form:fd});
      flashIn(root.querySelector('#uploadMsg'),`Report saved. Analysis: ${SEV[r.analysis.overall]}.`);
      root.querySelector('#uploadMsg').insertAdjacentHTML('beforeend',analysisHTML(r.analysis));
      form.reset(); form.request_id.value='';
      loadMine(root);
    }catch(err){flashIn(root.querySelector('#uploadMsg'),err.message,false)}
  };
  root.querySelector('#resultsImport').onsubmit=async e=>{
    e.preventDefault();
    try{const r=await call('/reports/import',{form:new FormData(e.target)});
      flashIn(root.querySelector('#importMsg'),`${r.created.length} report(s) saved.${r.errors.length?' Problems: '+r.errors.join(' '):''}`,r.errors.length===0); loadMine(root);
    }catch(err){flashIn(root.querySelector('#importMsg'),err.message,false)}
  };
  loadMine(root);
}
async function loadMine(root){const reports=await call('/reports');root.querySelector('#myReports').innerHTML=reportsHTML(reports,'Nothing uploaded yet.')}

// ---------- patient ----------
async function patientView(root){
  root.innerHTML=`<section class="card clinic-card"><div class="card-head"><div><h3>My reports</h3><p>Results from your tests and scans, with a plain-language summary. A doctor reviews these with you.</p></div></div><div id="pReports"><div class="empty">Loading…</div></div></section>
  <section class="card clinic-card"><div class="card-head"><div><h3>My prescriptions</h3></div></div><div id="pRx"></div></section>
  <section class="card clinic-card"><div class="card-head"><div><h3>My visits</h3></div></div><div id="pVisits"></div></section>`;
  const [reports,rx,visits]=await Promise.all([call('/reports'),call('/prescriptions'),call('/visits')]);
  root.querySelector('#pReports').innerHTML=reportsHTML(reports,'No reports yet. Your doctor will tell you when results are ready.');
  root.querySelector('#pRx').innerHTML=rx.length?rx.map(p=>`<div class="item-row"><div class="avatar">℞</div><div class="row-main"><strong>${esc(p.medicines)}</strong><small>${esc(p.instructions||'')}<br>Dr ${esc(p.doctor_name)} · ${esc(fmt(p.created_at))}</small></div></div>`).join(''):'<div class="empty">No prescriptions yet.</div>';
  root.querySelector('#pVisits').innerHTML=visits.length?visits.map(v=>`<div class="item-row"><div class="avatar">▤</div><div class="row-main"><strong>${esc(v.reason)}</strong><small>${esc(fmt(v.arrived_at))}${v.doctor_name?' · '+esc(v.doctor_name):''}</small></div><span class="tag">${esc(v.status==='Closed'?'Closed':STATUS_HELP[v.status]||v.status)}</span></div>`).join(''):'<div class="empty">No visits yet.</div>';
}

const Clinic={
  async mount(el,user){
    if(!el||!user)return;
    this._el=el; this._user=user;
    el.innerHTML='<section class="card clinic-card"><p class="small-label">Loading clinic workspace…</p></section>';
    try{const c=await fetch('/api/portal/config',{credentials:'same-origin'}).then(r=>r.json());if(c.timezone)clinicTz=c.timezone}catch{}
    const root=document.createElement('div'); root.className='clinic-root';
    try{
      if(user.role==='admin')await reception(root);
      else if(user.role==='doctor')await doctorView(root,user);
      else if(user.role==='department')await departmentView(root);
      else if(user.role==='patient')await patientView(root);
      else return;
      el.innerHTML=''; if(pendingFlash){el.insertAdjacentHTML('beforeend',banner(pendingFlash.msg,pendingFlash.ok));pendingFlash=null}
      el.append(root);
    }catch(err){el.innerHTML=`<section class="card clinic-card"><div class="error">${esc(err.message)}</div></section>`}
  },
  reload(){if(this._el&&this._user)this.mount(this._el,this._user)},
};
window.Clinic=Clinic;
})();
