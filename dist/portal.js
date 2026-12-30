// CardioFusion hospital portal (demo). All dynamic text goes through esc(); no inline event handlers (CSP).
const app=document.querySelector('#app');
const state={role:'patient',registerMode:false,user:null,doctors:[],appointments:[],patients:[],audit:[],demo:false,flash:null};

const esc=v=>{const el=document.createElement('span');el.textContent=String(v??'');return el.innerHTML};

// Every request carries this header; the server rejects state-changing requests without it (CSRF protection).
async function api(path,options={}){
  const method=options.method||'GET';
  const headers={'X-Requested-With':'cardiofusion-web',...(options.body?{'Content-Type':'application/json'}:{}),...(options.headers||{})};
  let r;
  try{r=await fetch('/api/portal'+path,{credentials:'same-origin',...options,method,headers})}
  catch{throw new Error('Cannot reach the server. Check that it is running and try again.')}
  const data=await r.json().catch(()=>({}));
  if(!r.ok){
    if(typeof data.detail==='string')throw new Error(data.detail);
    throw new Error(r.status>=500?'The server had a problem. Please try again.':'Please check your information.');
  }
  return data;
}
const post=(url,data,method='POST')=>api(url,{method,body:JSON.stringify(data)});
const todayISO=()=>{const t=new Date();return new Date(t.getTime()-t.getTimezoneOffset()*60000).toISOString().slice(0,10)};
const initials=name=>name.replace(/^Dr\.\s*/,'').split(/\s+/).filter(Boolean).map(x=>x[0]).slice(0,2).join('').toUpperCase();

function auth(){
  const {role,registerMode,demo}=state;
  const idLabel=role==='doctor'&&!registerMode?'Doctor ID':role==='admin'&&!registerMode?'Admin ID':role==='department'&&!registerMode?'Department ID':'Patient ID';
  const tabs=registerMode?'':`<div class="role-tabs" aria-label="Choose account type">${[['patient','Patient'],['doctor','Doctor'],['admin','Reception / Admin'],['department','Department staff']].map(([key,label])=>`<button type="button" data-role="${key}" class="${role===key?'active':''}" aria-pressed="${role===key}">${label}</button>`).join('')}</div>`;
  const switchText=registerMode?'Already have an account? <button type="button" class="link-button" id="switchMode">Sign in</button>':role==='patient'?'New patient? <button type="button" class="link-button" id="switchMode">Create account</button>':'';
  const demoBox=demo?'<div class="demo-note"><strong>Demo access</strong><br>Patient: PAT001 / patient123<br>Doctor: DOC001 / doctor123<br>Reception: admin / admin123<br>Sample data only. Do not enter real patient information.</div>':'';
  app.innerHTML=`<div class="auth-shell"><section class="auth-art"><div class="brand"><span class="brand-mark">✳</span> cardiofusion</div><div class="auth-story"><div class="eyebrow">A MORE CONNECTED WAY TO CARE</div><h1>Good care begins with <em>better connection.</em></h1><p>A thoughtful space for patients, doctors and reception to stay in sync.</p></div><div class="orbital"></div><div class="auth-foot">CARDIOFUSION &nbsp; / &nbsp; CARE, CONNECTED</div></section><section class="auth-panel"><div class="auth-box"><div class="eyebrow">WELCOME TO CARDIOFUSION</div><h2>${registerMode?'Create your account':'Welcome back.'}</h2><p class="muted">${registerMode?'Set up your patient account to book a consultation.':'Choose your access and sign in to continue.'}</p>${tabs}<form id="authForm" novalidate>${registerMode?'<label class="field">Full name<input name="name" autocomplete="name" required minlength="2" maxlength="100" placeholder="Enter your name"></label>':''}<label class="field">${idLabel}<input name="login" autocomplete="username" required maxlength="80" placeholder="Enter your ID"></label><label class="field">Password<input name="password" type="password" autocomplete="${registerMode?'new-password':'current-password'}" required ${registerMode?'minlength="8"':''} maxlength="128" placeholder="${registerMode?'At least 8 characters':'Enter your password'}"></label><div id="authError" aria-live="polite"></div><button class="primary full" type="submit">${registerMode?'Create account':'Sign in'}</button></form><div class="auth-switch">${switchText}</div>${demoBox}</div></section></div>`;
  app.querySelectorAll('[data-role]').forEach(b=>b.onclick=()=>{state.role=b.dataset.role;state.registerMode=false;auth()});
  const sw=document.querySelector('#switchMode');
  if(sw)sw.onclick=()=>{state.registerMode=!state.registerMode;state.role='patient';auth()};
  document.querySelector('#authForm').onsubmit=async e=>{
    e.preventDefault();
    const form=e.target, errorBox=document.querySelector('#authError');
    if(!form.checkValidity()){form.reportValidity();return}
    const values=Object.fromEntries(new FormData(form));
    try{
      if(state.registerMode){
        await post('/register',values);
        state.registerMode=false; auth();
        document.querySelector('#authError').innerHTML='<div class="success">Account created. Please sign in.</div>';
        return;
      }
      state.user=await post('/login',{...values,role:state.role});
      await dashboard();
    }catch(err){errorBox.innerHTML=`<div class="error">${esc(err.message)}</div>`}
  };
}

function shell(){
  const labels={patient:['My care','My appointments'],doctor:['Doctor workspace','My patients'],admin:['Reception desk','Hospital overview'],department:['Department','Clinical reports']}[state.user.role];
  app.innerHTML=`<div class="shell"><aside class="sidebar"><div class="brand"><span class="brand-mark">✳</span> cardiofusion</div><div class="nav-title">WORKSPACE</div><a class="nav-link active" href="#overview">▦ &nbsp; Overview</a><a class="nav-link" href="#doctors">✳ &nbsp; Doctors</a><a class="nav-link" href="#appointments">▤ &nbsp; ${labels[1]}</a>${state.user.role==='admin'?'<a class="nav-link" href="#audit">≡ &nbsp; Audit log</a>':''}<div class="side-bottom"><div class="side-user">${esc(state.user.name)}<small>${esc(labels[0])}</small></div><button id="logout" class="logout">Sign out</button></div></aside><main class="main" id="overview"><div class="topbar"><div><small>CARDIOFUSION / ${esc(labels[0]).toUpperCase()}</small><h1>${esc(labels[0])}</h1></div><span class="pill"><i></i> ${state.demo?'Demo workspace':'Clinic workspace'}</span></div><div class="welcome"><div class="eyebrow">${state.user.role==='patient'?'YOUR CARE, SIMPLIFIED':state.user.role==='doctor'?'YOUR PATIENTS, AT A GLANCE':'A MORE ORGANIZED CARE JOURNEY'}</div><h2>Hello, ${esc(state.user.name)}.</h2><p>${state.user.role==='patient'?'Find your doctor and plan your next visit.':state.user.role==='doctor'?'Review your upcoming consultations and patient details.':'Manage doctor availability and patient visits in one place.'}</p></div><div id="flash" aria-live="polite"></div><div id="clinicMount"></div><section id="stats" class="metrics"></section><div id="content" class="layout"></div><p class="notice">Local demo with fictional data. Do not enter real patient information.</p></main></div><dialog id="modal" class="dialog"><div class="dialog-inner"><div class="dialog-top"><h2 id="modalTitle"></h2><button class="close" id="closeModal" aria-label="Close">✕</button></div><div id="modalBody"></div></div></dialog>`;
  document.querySelector('#logout').onclick=logout;
  document.querySelector('#closeModal').onclick=()=>document.querySelector('#modal').close();
}

async function logout(){
  await api('/logout',{method:'POST'}).catch(()=>{});
  Object.assign(state,{user:null,role:'patient',registerMode:false,appointments:[],patients:[],audit:[]});
  auth();
}

const doctorRows=()=>state.doctors.length?state.doctors.map(d=>`<div class="doctor-row"><div class="avatar">${esc(initials(d.name))}</div><div class="row-main"><strong>${esc(d.name)}</strong><small>${esc(d.specialty)} · ${esc(d.start_time)}–${esc(d.end_time)}<br>${state.user.role==='admin'?esc(d.doctor_code):''}</small></div><span class="tag ${d.available?'':'off'}">${d.available?'Available':'Unavailable'}</span>${state.user.role==='admin'?`<button class="row-action" data-edit-doctor="${d.id}">Edit</button>`:state.user.role==='patient'&&d.available?`<button class="row-action" data-book="${d.id}">Book</button>`:''}</div>`).join(''):'<div class="empty">No doctors on the roster yet.</div>';

const appointmentRows=()=>state.appointments.length?state.appointments.map(a=>`<div class="item-row"><div class="avatar">▤</div><div class="row-main"><strong>${esc(state.user.role==='patient'?a.doctor_name:a.patient_name)}</strong><small>${esc(a.appointment_date)} · ${esc(a.appointment_time)} · ${esc(a.specialty)}<br>${esc(a.reason)}${state.user.role!=='patient'?' · '+esc(a.patient_code):''}</small></div><span class="tag ${a.status==='Scheduled'?'':'off'}">${esc(a.status)}</span>${state.user.role!=='doctor'?`<button class="row-action" data-cancel="${a.id}">Cancel</button>`:''}</div>`).join(''):'<div class="empty">No appointments yet.</div>';

const patientRows=()=>state.patients.length?state.patients.map(p=>`<div class="item-row"><div class="avatar">${esc(initials(p.name))}</div><div class="row-main"><strong>${esc(p.name)}</strong><small>${esc(p.patient_code)} · ${esc(p.reason||'No reason recorded')}</small></div>${p.patient_code==='PAT001'?'<a class="row-action" href="/doctor.html" target="_blank" rel="noopener">Sample reports</a>':''}</div>`).join(''):'<div class="empty">No patient records yet.</div>';

const auditRows=()=>state.audit.length?state.audit.map(a=>`<div class="item-row"><div class="avatar">≡</div><div class="row-main"><strong>${esc(a.action.replaceAll('_',' '))}</strong><small>${esc(a.at.replace('T',' '))} UTC · ${esc(a.actor)}${a.target?'<br>'+esc(a.target):''}</small></div></div>`).join(''):'<div class="empty">No activity recorded yet.</div>';

async function dashboard(){
  try{
    const staff=['admin','doctor'].includes(state.user.role);
    const [doctors,appointments,patients,audit]=await Promise.all([
      api('/doctors'),api('/appointments'),
      staff?api('/patients'):Promise.resolve([]),
      state.user.role==='admin'?api('/audit?limit=30'):Promise.resolve([]),
    ]);
    Object.assign(state,{doctors,appointments,patients,audit});
    shell(); render();
  }catch(e){
    if(/sign in/i.test(e.message)){state.user=null;auth();return}
    app.innerHTML=`<div class="error">${esc(e.message)}</div>`;
  }
}

function render(){
  const {user,doctors,appointments,patients}=state;
  const available=doctors.filter(d=>d.available).length;
  const flash=state.flash; state.flash=null;
  if(flash)document.querySelector('#flash').innerHTML=`<div class="success" role="status">${esc(flash)}</div>`;
  if(window.Clinic)window.Clinic.mount(document.querySelector('#clinicMount'),user);
  document.querySelector('#stats').innerHTML=`<div class="metric"><small>HOSPITAL HOURS</small><strong>09:00 – 18:00</strong></div><div class="metric"><small>AVAILABLE DOCTORS</small><strong>${available}</strong></div><div class="metric"><small>${user.role==='patient'?'MY APPOINTMENTS':user.role==='doctor'?'MY CONSULTATIONS':'PATIENT RECORDS'}</small><strong>${user.role==='admin'?patients.length:appointments.length}</strong></div>`;
  const docCard=`<section class="card" id="doctors"><div class="card-head"><div><h3>Our doctors</h3><p>Availability & consultation hours</p></div>${user.role==='admin'?'<button class="row-action" id="addDoctor">+ Add doctor</button>':`<span class="tag">${available} available</span>`}</div>${doctorRows()}</section>`;
  const aptCard=`<section class="card" id="appointments"><div class="card-head"><div><h3>${user.role==='patient'?'My appointments':user.role==='doctor'?'My consultations':'Appointments'}</h3><p>Scheduled visits${appointments.some(a=>a.status!=='Scheduled')?' · items marked "Needs rescheduling" must be cancelled and booked again':''}</p></div>${user.role==='patient'?'<button class="row-action" id="bookAppointment">+ Book</button>':''}</div>${appointmentRows()}</section>`;
  const patientCard=`<section class="card"><div class="card-head"><div><h3>${user.role==='doctor'?'My patients':'Patient records'}</h3><p>${user.role==='doctor'?'Patients with assigned appointments':'Reception list'}</p></div>${user.role==='admin'?'<button class="row-action" id="addPatient">+ Add patient</button>':''}</div>${patientRows()}</section>`;
  const auditCard=`<section class="card" id="audit"><div class="card-head"><div><h3>Audit log</h3><p>Latest 30 actions. Passwords are never recorded.</p></div></div>${auditRows()}</section>`;
  const hoursCard=`<section class="card"><div class="card-head"><div><h3>Hospital hours</h3><p>Consultation timings</p></div></div><div class="history"><span class="badge">Daily · 09:00 – 18:00</span><span class="badge">30 min appointments</span></div></section>`;
  document.querySelector('#content').innerHTML=user.role==='department'?'':user.role==='patient'
    ? `<div class="stack">${docCard}</div><div class="stack">${aptCard}${hoursCard}</div>`
    : user.role==='doctor'
    ? `<div class="stack">${aptCard}</div><div class="stack">${patientCard}${docCard}</div>`
    : `<div class="stack">${docCard}${aptCard}</div><div class="stack">${patientCard}${auditCard}</div>`;
  document.querySelectorAll('[data-book]').forEach(b=>b.onclick=()=>bookModal(Number(b.dataset.book)));
  document.querySelectorAll('[data-edit-doctor]').forEach(b=>b.onclick=()=>doctorModal(Number(b.dataset.editDoctor)));
  document.querySelectorAll('[data-cancel]').forEach(b=>b.onclick=()=>cancelAppointment(Number(b.dataset.cancel)));
  const bind=(id,fn)=>{const el=document.querySelector(id);if(el)el.onclick=fn};
  bind('#bookAppointment',()=>bookModal());
  bind('#addPatient',patientModal);
  bind('#addDoctor',addDoctorModal);
}

async function cancelAppointment(id){
  if(!confirm('Cancel this appointment? The time slot will become available again.'))return;
  try{await api('/appointments/'+id,{method:'DELETE'});state.flash='Appointment cancelled.';await dashboard()}
  catch(err){state.flash=null;showFlashError(err.message)}
}

function showFlashError(message){
  const box=document.querySelector('#flash');
  if(box)box.innerHTML=`<div class="error" role="alert">${esc(message)}</div>`;
}

// Opens the dialog. onSubmit returns the success message; errors stay inside the dialog.
function modal(title,content,onSubmit){
  const d=document.querySelector('#modal');
  document.querySelector('#modalTitle').textContent=title;
  document.querySelector('#modalBody').innerHTML=content;
  d.showModal();
  const form=d.querySelector('form');
  const errorBox=d.querySelector('.inline-error');
  form.onsubmit=async e=>{
    e.preventDefault();
    if(!form.checkValidity()){form.reportValidity();return}
    const button=form.querySelector('button.primary');button.disabled=true;
    try{
      const message=await onSubmit(Object.fromEntries(new FormData(form)));
      state.flash=message;
      d.close();
      await dashboard();
    }catch(err){errorBox.textContent=err.message}
    finally{button.disabled=false}
  };
}

function bookModal(doctorId){
  const active=state.doctors.filter(d=>d.available);
  if(!active.length){state.flash=null;showFlashError('No doctors are available to book right now.');return}
  const options=active.map(d=>`<option value="${d.id}" ${doctorId===d.id?'selected':''}>${esc(d.name)} · ${esc(d.specialty)} (${esc(d.start_time)}–${esc(d.end_time)})</option>`).join('');
  modal('Book a consultation',`<form><label class="field">Doctor<select name="doctor_id" required><option value="">Select a doctor</option>${options}</select></label><div class="form-grid"><label class="field">Date<input type="date" name="appointment_date" required min="${todayISO()}"></label><label class="field">Time<input type="time" name="appointment_time" step="1800" min="09:00" max="17:30" required></label></div><label class="field">Reason for visit<input name="reason" required minlength="3" maxlength="240" placeholder="Reason for consultation"></label><p class="small-label">Choose a 30-minute slot within the doctor's available hours.</p><p class="inline-error" aria-live="polite"></p><button class="primary full" type="submit">Confirm appointment</button></form>`,
    async v=>{
      await post('/appointments',{doctor_id:Number(v.doctor_id),appointment_date:v.appointment_date,appointment_time:v.appointment_time,reason:v.reason});
      return `Appointment booked for ${v.appointment_date} at ${v.appointment_time}.`;
    });
}

function doctorModal(id){
  const d=state.doctors.find(x=>x.id===id);
  if(!d){showFlashError('That doctor is no longer on the roster.');return}
  modal('Edit availability',`<form><label class="field">Status<select name="available"><option value="true" ${d.available?'selected':''}>Available</option><option value="false" ${!d.available?'selected':''}>Unavailable</option></select></label><div class="form-grid"><label class="field">From<input type="time" name="start_time" value="${esc(d.start_time)}" min="09:00" max="17:30" step="1800" required></label><label class="field">Until<input type="time" name="end_time" value="${esc(d.end_time)}" min="09:30" max="18:00" step="1800" required></label></div><p class="small-label">Hospital hours: 09:00 – 18:00. Appointments outside new hours are marked "Needs rescheduling".</p><p class="inline-error" aria-live="polite"></p><button class="primary full" type="submit">Save availability</button></form>`,
    async v=>{
      if(v.start_time>=v.end_time)throw new Error('The start time must be before the end time.');
      const r=await post('/doctors/'+id,{available:v.available==='true',start_time:v.start_time,end_time:v.end_time},'PATCH');
      return r.flagged?`Availability saved. ${r.flagged} appointment(s) now fall outside the doctor's hours and are marked "Needs rescheduling".`:'Availability saved.';
    });
}

function patientModal(){
  if(!state.doctors.length){showFlashError('Add a doctor before registering patients.');return}
  modal('Add patient',`<form><label class="field">Patient ID<input name="patient_code" required minlength="2" maxlength="30"></label><label class="field">Patient name<input name="name" required minlength="2" maxlength="100"></label><label class="field">Reason for visit<input name="reason" required minlength="3" maxlength="240"></label><label class="field">Assign doctor<select name="doctor_id" required><option value="">Select a doctor</option>${state.doctors.map(d=>`<option value="${d.id}">${esc(d.name)} · ${esc(d.specialty)}</option>`).join('')}</select></label><p class="inline-error" aria-live="polite"></p><button class="primary full" type="submit">Add patient</button></form>`,
    async v=>{await post('/patients',{...v,doctor_id:Number(v.doctor_id)});return `Patient ${v.name.trim()} added.`});
}

function addDoctorModal(){
  modal('Add doctor',`<form><label class="field">Doctor ID<input name="doctor_code" required minlength="3" maxlength="30"></label><label class="field">Doctor name<input name="name" required minlength="3" maxlength="100"></label><label class="field">Specialty<input name="specialty" required minlength="2" maxlength="80"></label><label class="field">Temporary password<input name="password" type="password" required minlength="8" maxlength="128" autocomplete="new-password"></label><p class="inline-error" aria-live="polite"></p><button class="primary full" type="submit">Add doctor</button></form>`,
    async v=>{await post('/doctors',v);return `Doctor ${v.name.trim()} added. Share the temporary password securely.`});
}

// Start-up: read the server configuration (demo accounts shown only in demo mode), then restore any existing session.
api('/config').then(c=>{state.demo=!!c.demo}).catch(()=>{})
  .then(()=>api('/me'))
  .then(u=>{state.user=u;return dashboard()})
  .catch(()=>auth());
