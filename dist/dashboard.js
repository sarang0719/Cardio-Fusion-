// Dashboard content is deliberately limited to application status, not patient readings.
const stage=document.querySelector('.heart-stage');
stage.insertAdjacentHTML('beforeend','<div class="stage-label"><span>RESEARCH WORKSPACE</span><strong>CardioFusion<br>overview</strong><small>Explore clinical data models</small></div><div class="stage-chip"><i></i><span>Clinical model<strong id="heroModelStatus">Checking connection</strong></span></div>');
const hero=document.querySelector('.hero-copy');
hero.insertAdjacentHTML('beforeend','<div class="quick-grid"><a href="#ai"><span class="quick-icon">✦</span><span><strong>Clinical AI</strong><small>Open research model</small></span><b>↗</b></a><a href="#workspace" id="reportShortcut"><span class="quick-icon">▤</span><span><strong>Report review</strong><small>Extract PDF text</small></span><b>↗</b></a><a href="#workspace" id="ecgShortcut"><span class="quick-icon">⌁</span><span><strong>ECG preview</strong><small>View CSV waveform</small></span><b>↗</b></a></div>');
document.querySelector('#reportShortcut').addEventListener('click',()=>document.querySelector('[data-panel="report"]').click());
document.querySelector('#ecgShortcut').addEventListener('click',()=>document.querySelector('[data-panel="ecg"]').click());
fetch('/api/model').then(r=>{if(!r.ok)throw Error();document.querySelector('#heroModelStatus').textContent='Research model ready'}).catch(()=>{document.querySelector('#heroModelStatus').textContent='Start local server'});
document.querySelector('#clinicalForm').addEventListener('submit',()=>{document.querySelector('#saved').textContent='Inputs remain in this page for review; they are not saved or sent to the AI form.'});
