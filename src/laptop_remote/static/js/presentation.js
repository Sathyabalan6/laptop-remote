// ─────────────────────────────────────────────────────────────────
//  PRESENTATION MODE TIMER, COUNTER & LASER POINTER LOGIC
// ─────────────────────────────────────────────────────────────────
let elapsedSeconds = 0;
let timerInterval = null;
let timerStarted = false;

function startPresentationTimer() {
  if (timerStarted) return;
  timerStarted = true;
  timerInterval = setInterval(() => {
    elapsedSeconds++;
    const mm = String(Math.floor(elapsedSeconds / 60)).padStart(2, '0');
    const ss = String(elapsedSeconds % 60).padStart(2, '0');
    const el = document.getElementById('elapsedTimer');
    if (el) el.textContent = `${mm}:${ss}`;
  }, 1000);
}

let timerPaused = false;

function togglePresentationTimer() {
  vibrate(15);
  if (!timerStarted) {
    startPresentationTimer();
    return;
  }
  timerPaused = !timerPaused;
  const label = document.getElementById('timerLabel');
  if (timerPaused) {
    if (timerInterval) {
      clearInterval(timerInterval);
      timerInterval = null;
    }
    if (label) label.textContent = 'Paused ⏸';
    if (typeof showToast === 'function') showToast('⏱️ Timer paused');
  } else {
    timerInterval = setInterval(() => {
      elapsedSeconds++;
      const mm = String(Math.floor(elapsedSeconds / 60)).padStart(2, '0');
      const ss = String(elapsedSeconds % 60).padStart(2, '0');
      const el = document.getElementById('elapsedTimer');
      if (el) el.textContent = `${mm}:${ss}`;
    }, 1000);
    if (label) label.textContent = 'Elapsed ▶';
    if (typeof showToast === 'function') showToast('⏱️ Timer resumed');
  }
}

function resetPresentationTimer() {
  vibrate(25);
  if (timerInterval) {
    clearInterval(timerInterval);
    timerInterval = null;
  }
  elapsedSeconds = 0;
  timerStarted = false;
  timerPaused = false;
  const el = document.getElementById('elapsedTimer');
  if (el) el.textContent = '00:00';
  const label = document.getElementById('timerLabel');
  if (label) label.textContent = 'Elapsed';
  if (typeof showToast === 'function') showToast('⏱️ Timer reset to 00:00');
}

let slideIndex = 1;

function updateSlideCounter() {
  const el = document.getElementById('slideCounter');
  if (el) el.textContent = String(slideIndex);
}

async function slideCtrl(action) {
  if (!(await send(action))) return;
  if (action === 'next_slide') slideIndex += 1;
  else if (action === 'prev_slide') slideIndex = Math.max(1, slideIndex - 1);
  updateSlideCounter();
}

function setSlideIndex(val) {
  const parsed = Number.parseInt(val, 10);
  if (!Number.isNaN(parsed) && parsed >= 1 && parsed <= 999) {
    slideIndex = parsed;
    updateSlideCounter();
    vibrate(15);
    if (typeof showToast === 'function') {
      showToast('Local slide counter set to ' + slideIndex);
    }
  }
}

function openSlidePickerModal() {
  vibrate(15);
  const input = document.getElementById('slidePickerInput');
  if (input) input.value = slideIndex;
  if (typeof openOverlay === 'function') {
    openOverlay('slidePickerModal', 'slidePickerInput');
  }
}

function closeSlidePickerModal() {
  if (typeof closeOverlay === 'function') {
    closeOverlay('slidePickerModal');
  }
}

function stepSlideNumber(delta) {
  vibrate(12);
  const input = document.getElementById('slidePickerInput');
  if (input) {
    const cur = Number.parseInt(input.value, 10) || 1;
    input.value = Math.max(1, cur + delta);
  }
}

function saveSlidePickerNumber() {
  const input = document.getElementById('slidePickerInput');
  if (input) {
    setSlideIndex(input.value);
  }
  closeSlidePickerModal();
}

let restartConfirmTimeout = null;

function resetPresentation() {
  const btn = document.getElementById('restartBtn');
  const label = btn ? btn.querySelector('span') : null;
  if (btn && !btn.classList.contains('confirming')) {
    btn.classList.add('confirming');
    btn.setAttribute('title', 'Tap again to reset local counter');
    if (label) label.textContent = '⚠️ Tap again to confirm reset';
    vibrate(20);
    if (typeof showToast === 'function') showToast('⚠️ Tap again to reset local counter');
    
    clearTimeout(restartConfirmTimeout);
    restartConfirmTimeout = setTimeout(() => {
      btn.classList.remove('confirming');
      if (label) label.textContent = 'Reset local counter and timer';
      btn.setAttribute('title', 'Reset local counter and timer');
    }, 3000);
    return;
  }

  if (btn) {
    btn.classList.remove('confirming');
    if (label) label.textContent = 'Reset local counter and timer';
    btn.setAttribute('title', 'Reset local counter and timer');
  }
  clearTimeout(restartConfirmTimeout);

  slideIndex = 1;
  updateSlideCounter();
  elapsedSeconds = 0;
  const t = document.getElementById('elapsedTimer');
  if (t) t.textContent = '00:00';
  vibrate([30, 50]);
  if (typeof showToast === 'function') showToast('⏮️ Local counter and timer reset');
  if (typeof closeAllPopovers === 'function') closeAllPopovers();
}

let blackoutActive = false;

async function toggleBlackout() {
  if (!(await socketSend('blackout', { on: !blackoutActive }))) return;
  blackoutActive = !blackoutActive;
  const btn = document.getElementById('blackoutBtn');
  if (btn) {
    btn.classList.toggle('active', blackoutActive);
    btn.setAttribute('aria-pressed', String(blackoutActive));
  }
  vibrate(15);
}

let presenting = false;

async function togglePresentation() {
  if (!(await send(presenting ? 'present_exit' : 'present_start'))) return;
  presenting = !presenting;
  const btn = document.getElementById('presentLaunchBtn');
  const label = btn ? btn.querySelector('span') : null;
  if (presenting) {
    if (btn) btn.classList.add('active');
    if (label) label.textContent = 'Exit Presentation';
  } else {
    if (btn) btn.classList.remove('active');
    if (label) label.textContent = 'Play Slideshow';
  }
}

document.addEventListener('DOMContentLoaded', () => {
  const presentPad = document.getElementById('presentPad');
  const laserDot = document.getElementById('laserDot');

  if (!presentPad || !laserDot) return;

  function updateLaserDot(e) {
    const rect = presentPad.getBoundingClientRect();
    const touch = e.touches[0];
    if (touch) {
      const x = touch.clientX - rect.left;
      const y = touch.clientY - rect.top;
      laserDot.style.left = `${x}px`;
      laserDot.style.top = `${y}px`;
    }
  }

  let pendingPointer = null;
  let pointerThrottle = null;

  function queuePointerMove(e) {
    if (e.touches.length === 0) return;
    const rect = presentPad.getBoundingClientRect();
    const t = e.touches[0];
    const xPct = Math.max(0, Math.min(1, (t.clientX - rect.left) / rect.width));
    const yPct = Math.max(0, Math.min(1, (t.clientY - rect.top) / rect.height));
    pendingPointer = { x: xPct * screenW, y: yPct * screenH };
    if (!pointerThrottle) pointerThrottle = setTimeout(flushPointer, 20);
  }

  function flushPointer() {
    pointerThrottle = null;
    if (pendingPointer) {
      const p = pendingPointer;
      pendingPointer = null;
      socketSend('pointer_move', p);
    }
  }

  presentPad.addEventListener('touchstart', e => {
    e.preventDefault();
    vibrate(15);
    startPresentationTimer();
    if (!laserAvailable) return;
    laserDot.style.display = 'block';
    updateLaserDot(e);
    socketSend('pointer_on');
    queuePointerMove(e);
  }, { passive: false });

  presentPad.addEventListener('touchmove', e => {
    e.preventDefault();
    if (!laserAvailable) return;
    updateLaserDot(e);
    queuePointerMove(e);
  }, { passive: false });

  function endPointer(e) {
    e.preventDefault();
    if (!laserAvailable) return;
    if (pointerThrottle) { clearTimeout(pointerThrottle); flushPointer(); }
    if (e.touches.length === 0) {
      laserDot.style.display = 'none';
      socketSend('pointer_off');
    }
  }
  presentPad.addEventListener('touchend', endPointer, { passive: false });
  presentPad.addEventListener('touchcancel', endPointer, { passive: false });

  const toggle = document.getElementById('btnToggleLaserPad');
  toggle?.addEventListener('click', () => {
    const expanded = toggle.getAttribute('aria-expanded') === 'true';
    toggle.setAttribute('aria-expanded', String(!expanded));
    toggle.textContent = expanded ? 'Show pad' : 'Hide pad';
    presentPad.hidden = expanded;
    if (expanded && laserAvailable) socketSend('pointer_off');
  });
  applyLaserAvailability();
});

// Show or hide the laser controls depending on server overlay availability.
function applyLaserAvailability() {
  const section = document.getElementById('presentLaserSection');
  if (section) {
    section.style.display = laserAvailable ? 'flex' : 'none';
  }
}

if (typeof window !== 'undefined') {
  window.slideCtrl = slideCtrl;
  window.resetPresentation = resetPresentation;
  window.toggleBlackout = toggleBlackout;
  window.togglePresentation = togglePresentation;
  window.startPresentationTimer = startPresentationTimer;
  window.togglePresentationTimer = togglePresentationTimer;
  window.resetPresentationTimer = resetPresentationTimer;
  window.applyLaserAvailability = applyLaserAvailability;
  window.setSlideIndex = setSlideIndex;
  window.openSlidePickerModal = openSlidePickerModal;
  window.closeSlidePickerModal = closeSlidePickerModal;
  window.stepSlideNumber = stepSlideNumber;
  window.saveSlidePickerNumber = saveSlidePickerNumber;
}
