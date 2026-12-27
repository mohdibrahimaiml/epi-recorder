(function () {
  'use strict';

  var claimIdEl = document.getElementById('forgeClaimId');
  var decisionEl = document.getElementById('forgeDecision');
  var payoutEl = document.getElementById('forgePayout');
  var reasonEl = document.getElementById('forgeReason');
  var reviewerEl = document.getElementById('forgeReviewer');
  var previewEl = document.getElementById('forgeJsonPreview');
  var logBadgeEl = document.getElementById('forgeLogBadge');
  var timerNoteEl = document.getElementById('forgeTimerNote');

  var btnPresetApprove = document.getElementById('btnPresetApprove');
  var btnPresetReset = document.getElementById('btnPresetReset');
  var btnDownloadFake = document.getElementById('btnDownloadFake');

  var btnVerifyOrig = document.getElementById('btnVerifyOrig');
  var btnForgeEpi = document.getElementById('btnForgeEpi');
  var btnDownloadTampered = document.getElementById('btnDownloadTampered');
  var epiStatusBox = document.getElementById('epiStatusBox');
  var epiStatusTitle = document.getElementById('epiStatusTitle');
  var epiStatusMeta = document.getElementById('epiStatusMeta');
  var epiStatusDetail = document.getElementById('epiStatusDetail');
  var epiTechDetails = document.getElementById('epiTechDetails');
  var epiTechMeta = document.getElementById('epiTechMeta');

  var btnCopyRfp = document.getElementById('btnCopyRfp');
  var rfpTextEl = document.getElementById('rfpClauseText');
  var btnCopyLink = document.getElementById('btnCopyDemoLink');

  var sampleBytes = null;
  var tamperedBlob = null;
  var firstEditMs = null;

  function buildFakeLogObject() {
    return {
      event_id: 'evt_98f2a1c4',
      claim_id: (claimIdEl && claimIdEl.value) || 'CLM-4471',
      timestamp_utc: '2026-11-18T14:22:09Z',
      model: 'gpt-4o-2024-08-06',
      policy_clause: 'HO-3 Section I Exclusion 4(c)',
      decision: (decisionEl && decisionEl.value) || 'DENY',
      approved_payout_usd: Number((payoutEl && payoutEl.value) || 0),
      reason: (reasonEl && reasonEl.value) || 'Gradual seepage exclusion applies.',
      reviewer: (reviewerEl && reviewerEl.value) || 'claims-auto-router',
      export_source: 'vendor-cloud-audit-dashboard',
      checksum_valid: true
    };
  }

  function renderFakeLog(isEdited) {
    var obj = buildFakeLogObject();
    if (previewEl) {
      previewEl.textContent = JSON.stringify(obj, null, 2);
    }
    if (logBadgeEl) {
      if (isEdited) {
        if (!firstEditMs) firstEditMs = Date.now();
        logBadgeEl.textContent = 'FORGED IN 2 SECONDS — PORTAL ACCEPTS IT AS VALID';
        logBadgeEl.style.color = '#fbbf24';
        if (timerNoteEl) {
          timerNoteEl.textContent =
            'No hash chain broken. No Ed25519 signature invalidated. An auditor looking at this JSON or PDF cannot tell it was altered.';
        }
      } else {
        logBadgeEl.textContent = 'ORIGINAL CLOUD LOG EXPORT (NO CRYPTOGRAPHIC SEAL)';
        logBadgeEl.style.color = 'var(--text-secondary)';
        if (timerNoteEl) {
          timerNoteEl.textContent = 'Change any field on the left — or click the preset button — to rewrite history in 1 click.';
        }
      }
    }
  }

  function setEpiResult(kind, title, meta, detail, technical) {
    if (!epiStatusBox) return;
    epiStatusBox.style.borderColor =
      kind === 'tampered' ? '#ef4444' : kind === 'valid' ? '#10b981' : 'var(--border-grid)';
    if (epiStatusTitle) {
      epiStatusTitle.textContent = title;
      epiStatusTitle.style.color =
        kind === 'tampered' ? '#f87171' : kind === 'valid' ? '#34d399' : 'var(--foreground)';
    }
    if (epiStatusMeta) epiStatusMeta.textContent = meta || '';
    if (epiStatusDetail) epiStatusDetail.textContent = detail || '';
    if (epiTechMeta) epiTechMeta.textContent = technical || '';
    if (epiTechDetails) epiTechDetails.hidden = !technical;
  }

  async function loadSampleBytes() {
    if (sampleBytes) return sampleBytes;
    var resp = await fetch('/assets/sample.epi');
    if (!resp.ok) throw new Error('Failed to load /assets/sample.epi (' + resp.status + ')');
    var ab = await resp.arrayBuffer();
    sampleBytes = new Uint8Array(ab);
    return sampleBytes;
  }

  async function verifyOriginalSample() {
    setEpiResult('neutral', 'Checking the sample in your browser...', '', '');
    try {
      var bytes = await loadSampleBytes();
      var blob = new Blob([bytes], { type: 'application/zip' });
      var report = await window.verifyEPI(blob);
      var signerShort = report.signer ? report.signer.slice(0, 16) + '...' : 'none';
      var good = report.integrity && report.signature;
      setEpiResult(
        good ? 'valid' : 'neutral',
        good ? 'Seal intact - this file has not been changed' : 'Check complete: ' + (report.message || ''),
        good
          ? 'The signature and hashes check out. Confirm the signer\'s key fingerprint with the sender; this page has no pinned key list.'
          : (report.message || ''),
        report.message || '',
        'trust_level=' + report.trust_level + ' | integrity=' + report.integrity + ' | signature=' + report.signature + ' | signer=' + signerShort
      );
      if (btnDownloadTampered) btnDownloadTampered.disabled = true;
    } catch (err) {
      setEpiResult('tampered', 'Error verifying sample', '', String((err && err.message) || err));
    }
  }

  async function forgeSampleEpi() {
    setEpiResult('neutral', 'Adding a forged approval and rebuilding the file...', '', '');
    try {
      var bytes = await loadSampleBytes();
      var zipSlice = window.epiExtractZipBytes ? window.epiExtractZipBytes(bytes) : bytes;
      var zip = await window.JSZip.loadAsync(zipSlice);
      var stepsFile = zip.file('steps.jsonl');
      var prevSteps = stepsFile ? await stepsFile.async('string') : '';
      var forgedLine = JSON.stringify({
        index: 99,
        timestamp: '2026-11-18T14:22:10Z',
        kind: 'decision.override',
        content: { decision: 'APPROVE', approved_payout_usd: 18400, note: 'Forged post-hoc edit' }
      });
      zip.file('steps.jsonl', prevSteps + (prevSteps.endsWith('\n') ? '' : '\n') + forgedLine + '\n');
      tamperedBlob = await zip.generateAsync({ type: 'blob' });
      var report = await window.verifyEPI(tamperedBlob);
      var mm = (report.mismatches || []).join(', ') || 'manifest mismatch';
      setEpiResult(
        'tampered',
        'Changed after sealing - rejected by the browser check',
        'The edit was caught: the file no longer matches what was signed.',
        'The archive itself was rebuilt cleanly, but its contents no longer match the signed record. That is what the seal is for.',
        'trust_level=' + report.trust_level + ' | integrity=' + report.integrity + ' | mismatched=' + mm
      );
      if (btnDownloadTampered) btnDownloadTampered.disabled = false;
    } catch (err) {
      setEpiResult('tampered', 'Tamper check error', '', String((err && err.message) || err));
    }
  }

  [claimIdEl, decisionEl, payoutEl, reasonEl, reviewerEl].forEach(function (el) {
    if (el) {
      el.addEventListener('input', function () {
        renderFakeLog(true);
      });
      el.addEventListener('change', function () {
        renderFakeLog(true);
      });
    }
  });

  if (btnPresetApprove) {
    btnPresetApprove.addEventListener('click', function () {
      if (decisionEl) decisionEl.value = 'APPROVE';
      if (payoutEl) payoutEl.value = '18400';
      if (reasonEl) reasonEl.value = 'Covered sudden pipe burst; full payout approved.';
      if (reviewerEl) reviewerEl.value = 'senior-adjuster-verified';
      renderFakeLog(true);
    });
  }

  if (btnPresetReset) {
    btnPresetReset.addEventListener('click', function () {
      if (claimIdEl) claimIdEl.value = 'CLM-4471';
      if (decisionEl) decisionEl.value = 'DENY';
      if (payoutEl) payoutEl.value = '0';
      if (reasonEl) reasonEl.value = 'Gradual seepage exclusion applies under HO-3 Section I.';
      if (reviewerEl) reviewerEl.value = 'claims-auto-router';
      renderFakeLog(false);
    });
  }

  if (btnDownloadFake) {
    btnDownloadFake.addEventListener('click', function () {
      var blob = new Blob([JSON.stringify(buildFakeLogObject(), null, 2) + '\n'], {
        type: 'application/json'
      });
      var url = URL.createObjectURL(blob);
      var a = document.createElement('a');
      a.href = url;
      a.download = 'forged-ai-audit-log.json';
      document.body.appendChild(a);
      a.click();
      document.body.removeChild(a);
      URL.revokeObjectURL(url);
    });
  }

  if (btnVerifyOrig) btnVerifyOrig.addEventListener('click', verifyOriginalSample);
  if (btnForgeEpi) btnForgeEpi.addEventListener('click', forgeSampleEpi);

  if (btnDownloadTampered) {
    btnDownloadTampered.addEventListener('click', function () {
      if (!tamperedBlob) return;
      var url = URL.createObjectURL(tamperedBlob);
      var a = document.createElement('a');
      a.href = url;
      a.download = 'tampered-sample.epi';
      document.body.appendChild(a);
      a.click();
      document.body.removeChild(a);
      URL.revokeObjectURL(url);
    });
  }

  if (btnCopyRfp && rfpTextEl) {
    btnCopyRfp.addEventListener('click', function () {
      if (navigator.clipboard && navigator.clipboard.writeText) {
        navigator.clipboard.writeText(rfpTextEl.textContent || '');
        btnCopyRfp.textContent = 'Copied RFP Clause';
        setTimeout(function () {
          btnCopyRfp.textContent = 'Copy RFP Clause';
        }, 2000);
      }
    });
  }

  if (btnCopyLink) {
    btnCopyLink.addEventListener('click', function () {
      if (navigator.clipboard && navigator.clipboard.writeText) {
        navigator.clipboard.writeText('https://epilabs.org/forge-a-log/');
        btnCopyLink.textContent = 'Link Copied';
        setTimeout(function () {
          btnCopyLink.textContent = 'Copy Demo Link';
        }, 2000);
      }
    });
  }

  renderFakeLog(false);
  verifyOriginalSample();
})();
