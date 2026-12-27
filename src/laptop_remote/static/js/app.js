// ─────────────────────────────────────────────────────────────────
//  APPLICATION ENTRYPOINT, PIN PAIRING OVERLAY & PWA REGISTRATION
// ─────────────────────────────────────────────────────────────────
function showPinOverlay() {
  const pinOverlay = document.getElementById('pinOverlay');
  const hiddenInput = document.getElementById('pinInputHidden');
  if (!pinOverlay || pinOverlay.classList.contains('visible')) return;
  if (typeof activeOverlay !== 'undefined' && activeOverlay) closeOverlay(activeOverlay, false, true);
  if (history.state?.remoteOverlay) history.replaceState(null, '');
  setBackgroundInert(true);
  pinOverlay.style.display = 'flex';
  pinOverlay.removeAttribute('inert');
  pinOverlay.setAttribute('aria-hidden', 'false');
  pinOverlay.classList.add('visible');
  if (hiddenInput) {
    hiddenInput.value = '';
    hiddenInput.disabled = false;
    setTimeout(() => { if (pinOverlay.classList.contains('visible')) hiddenInput.focus(); }, 50);
  }
  document.querySelectorAll('.pin-box').forEach((box, index) => {
    box.textContent = '';
    box.classList.remove('filled');
    box.classList.toggle('active-caret', index === 0);
  });
  const error = document.getElementById('pinError');
  if (error) { error.hidden = true; error.textContent = ''; }
  const progress = document.getElementById('pinProgress');
  if (progress) progress.hidden = true;
}

function hidePinOverlay() {
  const pinOverlay = document.getElementById('pinOverlay');
  const hiddenInput = document.getElementById('pinInputHidden');
  if (!pinOverlay || !pinOverlay.classList.contains('visible')) return;
  hiddenInput?.blur();
  pinOverlay.classList.remove('visible');
  pinOverlay.setAttribute('inert', '');
  pinOverlay.setAttribute('aria-hidden', 'true');
  if (!activeOverlay) setBackgroundInert(false);
  setTimeout(() => {
    if (!pinOverlay.classList.contains('visible')) {
      pinOverlay.style.display = 'none';
      checkFirstRunOnboarding();
    }
  }, 280);
}

async function submitPin(pin) {
  try {
    const r = await fetch('/pair', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ pin })
    });
    const data = await r.json();
    if (r.ok) {
      localStorage.setItem('session_token', data.token);
      hidePinOverlay();
      showToast('🔑 Successfully paired!');
      connectSocket(data.token);
      return { ok: true };
    }
    return { ok: false, error: data.error || 'Invalid Pairing PIN' };
  } catch (e) {
    return { ok: false, error: 'Connection failed' };
  }
}

document.addEventListener('DOMContentLoaded', () => {
  const pinOverlay = document.getElementById('pinOverlay');
  const hiddenInput = document.getElementById('pinInputHidden');
  const pinBoxes = document.querySelectorAll('.pin-box');
  const pinError = document.getElementById('pinError');
  const wifiHelp = document.getElementById('wifiHelpCard');
  const pinProgress = document.getElementById('pinProgress');
  let pairingPending = false;

  if (pinOverlay && hiddenInput) {
    pinOverlay.addEventListener('click', () => {
      hiddenInput.focus();
    });

    hiddenInput.addEventListener('input', async e => {
      if (pairingPending) return;
      const val = e.target.value.replace(/\D/g, '').slice(0, 6);
      e.target.value = val;
      
      pinBoxes.forEach((box, idx) => {
        box.textContent = val[idx] || '';
        box.classList.toggle('filled', !!val[idx]);
        box.classList.toggle('active-caret', idx === (val.length < 6 ? val.length : -1));
      });
      
      if (pinError) { pinError.hidden = true; pinError.textContent = ''; }
      if (wifiHelp) wifiHelp.classList.add('hidden');
      
      if (val.length === 6) {
        pairingPending = true;
        hiddenInput.blur();
        hiddenInput.disabled = true;
        if (pinProgress) pinProgress.hidden = false;
        vibrate(20);
        const res = await submitPin(val);
        pairingPending = false;
        hiddenInput.disabled = false;
        if (pinProgress) pinProgress.hidden = true;
        if (!res.ok) {
          if (wifiHelp) {
            if (res.error === 'Connection failed') {
              wifiHelp.classList.remove('hidden');
            } else {
              wifiHelp.classList.add('hidden');
            }
          }
          if (pinError) {
            pinError.textContent = res.error;
            pinError.hidden = false;
          }
          vibrate([40, 40, 40]);
          hiddenInput.value = '';
          pinBoxes.forEach((box, idx) => {
            box.textContent = '';
            box.classList.remove('filled');
            box.classList.toggle('active-caret', idx === 0);
          });
          if (res.error && !res.error.toLowerCase().includes('locked') && pinOverlay.classList.contains('visible')) {
            hiddenInput.focus();
          }
        }
      }
    });
  }

  const searchInput = document.getElementById('searchInput');
  const searchClearBtn = document.getElementById('searchClearBtn');
  if (searchInput) {
    searchInput.addEventListener('input', () => {
      if (searchClearBtn) {
        searchClearBtn.classList.toggle('visible', searchInput.value.length > 0);
      }
      handleLiveTyping(searchInput);
    });
    searchInput.addEventListener('keydown', e => {
      if (e.key === 'Enter') {
        e.preventDefault();
        submitSearch(true);
      }
    });
    // Tapping anywhere in the search box (padding / icon area) should focus the
    // input so the on-screen keyboard opens reliably.
    const searchWrapper = searchInput.closest('.search-input-wrapper');
    if (searchWrapper) {
      searchWrapper.addEventListener('click', () => {
        if (document.activeElement !== searchInput) searchInput.focus();
      });
    }
  }

  // Restore both logical state and the initially rendered controls.
  switchTab(currentTab, true);
  syncQuickDeckUI();
  document.getElementById('btnExpandTrackpad')?.addEventListener('click', () => {
    setTrackpadFocus(!document.body.classList.contains('trackpad-focus'));
  });
  document.querySelector('nav[role="tablist"]')?.addEventListener('keydown', e => {
    const order = getTabOrder();
    const index = order.indexOf(currentTab);
    let next;
    if (e.key === 'ArrowLeft') next = order[(index - 1 + order.length) % order.length];
    if (e.key === 'ArrowRight') next = order[(index + 1) % order.length];
    if (e.key === 'Home') next = order[0];
    if (e.key === 'End') next = order[order.length - 1];
    if (next) {
      e.preventDefault();
      switchTab(next);
      document.getElementById('tab-btn-' + next)?.focus();
    }
  });
  // Initialize socket & preset UI state
  setPreset(currentPreset, true);
  connectSocket(localStorage.getItem('session_token') || '');
  if (typeof io === 'undefined') setInterval(checkConnection, 15000);

  // Register PWA service worker
  if (window.isSecureContext && 'serviceWorker' in navigator) {
    navigator.serviceWorker.register('/sw.js', { scope: '/' }).catch(error => console.warn('Offline shell unavailable:', error));
  }

  // Check if first-run onboarding tutorial should be shown
  checkFirstRunOnboarding();
});

function openOnboardingModal() {
  if (typeof openOverlay === 'function') {
    openOverlay('onboardingModal');
  }
}

function closeOnboardingModal(markSeen = false) {
  if (markSeen && typeof localStorage !== 'undefined') {
    localStorage.setItem('onboarding_seen', 'true');
  }
  if (typeof closeOverlay === 'function') {
    closeOverlay('onboardingModal');
  }
}

let onboardingTimer;
function checkFirstRunOnboarding() {
  if (typeof localStorage !== 'undefined' && !localStorage.getItem('onboarding_seen')) {
    clearTimeout(onboardingTimer);
    onboardingTimer = setTimeout(() => {
      const pinOverlay = document.getElementById('pinOverlay');
      const isPinActive = pinOverlay && pinOverlay.classList.contains('visible');
      if (!isPinActive && !activeOverlay && !localStorage.getItem('onboarding_seen') && document.getElementById('statusLabel')?.textContent === 'Connected') {
        openOnboardingModal();
      }
    }, 700);
  }
}

if (typeof window !== 'undefined') {
  window.openOnboardingModal = openOnboardingModal;
  window.closeOnboardingModal = closeOnboardingModal;
}
