/**
 * TaxSathi – ITR-1 (Sahaj) Preparation & Draft Generation (Phase D)
 * ------------------------------------------------------------------
 * Integrates backend-supported ITR-1 endpoints:
 *   - POST /itr/pipeline/generate
 *   - POST /itr/pipeline/resume
 *   - GET  /itr/pipeline/sessions
 *   - GET  /itr/pipeline/sessions/{thread_id}
 *   - GET  /itr/pipeline/sessions/{thread_id}/download?format=pdf|json
 *   - POST /itr/validate-cbdt
 *   - POST /itr/submit
 *   - GET  /itr/filings
 *   - GET  /itr/filings/{filing_id}/receipt?format=pdf|json
 *
 * Strict frontend boundaries:
 *   - Provisional ITR-1 (Sahaj) scope only (ITR-2/3/4 excluded).
 *   - No localStorage/sessionStorage persistence of PAN, Aadhaar, bank, or financial values.
 *   - No frontend tax calculation formulas or silent zeroing of missing financial values.
 *   - Explicit user confirmation required before application-record submission.
 */

'use strict';

import {
  apiAuthPost,
  apiDownload,
  apiGet,
  ENDPOINTS,
  NetworkError,
} from './api.js';
import { getToken, isLoggedIn, signOut } from './auth.js';
import {
  isRequired,
  isValidEmail,
  isValidName,
  setButtonLoading,
  clearButtonLoading,
} from './validation.js';

// ══ Auth guard ═══════════════════════════════════════════════════
if (!isLoggedIn()) {
  window.location.replace('login.html');
}

// ══ Centralized Tax Year Configuration ═══════════════════════════
/**
 * Target AY 2026-27 (FY 2025-26) is provisional; backend tax computation
 * currently applies AY 2025-26 (Budget 2024) slabs.
 */
export const SUPPORTED_ITR_YEAR_PAIRS = Object.freeze([
  Object.freeze({
    assessment_year: '2026-27',
    financial_year:  '2025-26',
    ayLabel:         'AY 2026-27 (Provisional Target)',
    fyLabel:         'FY 2025-26 (Provisional Target)',
  }),
  Object.freeze({
    assessment_year: '2025-26',
    financial_year:  '2024-25',
    ayLabel:         'AY 2025-26 (Backend Rule Baseline)',
    fyLabel:         'FY 2024-25 (Backend Rule Baseline)',
  }),
]);

export const DEFAULT_ITR_YEAR_PAIR = SUPPORTED_ITR_YEAR_PAIRS[0];

const PAN_REGEX    = /^[A-Z]{5}[0-9]{4}[A-Z]$/;
const TAN_REGEX    = /^[A-Z]{4}[0-9]{5}[A-Z]$/;
const IFSC_REGEX   = /^[A-Z]{4}0[A-Z0-9]{6}$/;
const BANK_REGEX   = /^\d{6,30}$/;
const MOBILE_REGEX = /^\d{10}$/;
const VALID_VERIFICATION_MODES = new Set([
  'aadhaar_otp',
  'net_banking',
  'bank_account',
  'demat',
  'offline',
]);

// ══ DOM references ═══════════════════════════════════════════════
const userEmailEl         = document.getElementById('itrUserEmail');
const signOutBtn          = document.getElementById('itrSignOutBtn');
const sessionNoticeEl     = document.getElementById('itrSessionNotice');
const formValidationAlert = document.getElementById('itrFormValidationAlert');
const itrForm             = document.getElementById('itrFilingForm');

const assessmentYearEl    = document.getElementById('itrAssessmentYear');
const financialYearEl     = document.getElementById('itrFinancialYear');
const regimeEl            = document.getElementById('itrRegime');
const eligibilityEl       = document.getElementById('itrEligibilityConfirm');

const fullNameEl          = document.getElementById('itrFullName');
const userPanEl           = document.getElementById('itrUserPan');
const dobEl               = document.getElementById('itrDateOfBirth');
const aadhaarEl           = document.getElementById('itrAadhaar');
const contactEmailEl      = document.getElementById('itrContactEmail');
const mobileEl            = document.getElementById('itrMobile');
const bankAccountEl       = document.getElementById('itrBankAccount');
const bankIfscEl          = document.getElementById('itrBankIfsc');
const otherIncomeEl       = document.getElementById('itrOtherIncome');
const housingLoanEl       = document.getElementById('itrHousingLoanInterest');

const form16ContainerEl   = document.getElementById('form16Container');
const addForm16Btn        = document.getElementById('addForm16Btn');

const f26asPanEl          = document.getElementById('f26asPan');
const f26asTdsEl          = document.getElementById('f26asTdsDeposited');
const f26asAdvanceEl      = document.getElementById('f26asAdvanceTax');
const f26asSelfAssessEl   = document.getElementById('f26asSelfAssessment');

const resetItrFormBtn     = document.getElementById('resetItrFormBtn');
const resumePipelineBtn   = document.getElementById('resumePipelineBtn');
const generateDraftBtn    = document.getElementById('generateDraftBtn');

const pipelinePanelEl     = document.getElementById('itrPipelinePanel');
const pipelineMetaEl      = document.getElementById('itrPipelineMeta');
const pipelineStatusPill  = document.getElementById('itrPipelineStatusPill');
const statusAnnounceEl    = document.getElementById('itrStatusAnnouncement');
const initialStateEl      = document.getElementById('itrInitialState');
const loadingStateEl      = document.getElementById('itrLoadingState');
const loadingTextEl       = document.getElementById('itrLoadingText');
const apiErrorAlertEl     = document.getElementById('itrApiErrorAlert');
const interruptNoticeEl   = document.getElementById('itrInterruptNotice');
const interruptTitleEl    = document.getElementById('itrInterruptTitle');
const interruptMsgEl      = document.getElementById('itrInterruptMessage');
const flagsSectionEl      = document.getElementById('itrFlagsSection');
const flagsListEl         = document.getElementById('itrFlagsList');
const draftContentEl      = document.getElementById('itrDraftContent');
const draftThreadInfoEl   = document.getElementById('itrDraftThreadInfo');
const draftPartsGridEl    = document.getElementById('itrDraftPartsGrid');

const runCbdtCheckBtn     = document.getElementById('runCbdtCheckBtn');
const downloadDraftPdfBtn = document.getElementById('downloadDraftPdfBtn');
const downloadDraftJsonBtn= document.getElementById('downloadDraftJsonBtn');

const submitBoxEl         = document.getElementById('itrSubmitBox');
const verificationModeEl  = document.getElementById('itrVerificationMode');
const submitConfirmEl     = document.getElementById('itrSubmitConfirmCheckbox');
const submitErrorAlertEl  = document.getElementById('itrSubmitErrorAlert');
const submitItrBtn        = document.getElementById('submitItrBtn');

const receiptCardEl       = document.getElementById('itrSubmissionReceiptCard');
const receiptAckEl        = document.getElementById('receiptAckNumber');
const receiptDetailsEl    = document.getElementById('receiptDetailsText');
const downloadReceiptPdfBtn  = document.getElementById('downloadReceiptPdfBtn');
const downloadReceiptJsonBtn = document.getElementById('downloadReceiptJsonBtn');

const refreshSessionsBtn  = document.getElementById('refreshSessionsBtn');
const sessionsStateEl     = document.getElementById('sessionsHistoryState');
const sessionsListEl      = document.getElementById('sessionsHistoryList');

const refreshFilingsBtn   = document.getElementById('refreshFilingsBtn');
const filingsStateEl      = document.getElementById('filingsHistoryState');
const filingsListEl       = document.getElementById('filingsHistoryList');

// ══ Module State (in-memory only) ════════════════════════════════
let signOutTimerId        = null;
let sessionInvalidated    = false;
let isPipelineInFlight    = false;
let isSubmitInFlight      = false;
let isSessionsInFlight    = false;
let isFilingsInFlight     = false;
let sessionsRefreshCooldownTimerId = null;
let filingsRefreshCooldownTimerId  = null;
let activePipelineReqId   = 0;
let activeSubmitReqId     = 0;
let activeSessionsReqId   = 0;
let activeFilingsReqId    = 0;
let form16Counter         = 0;

let currentThreadId         = null;
let currentPipelineStatus   = null;
let currentSessionInterrupted = false;
let currentDraft            = null;
let currentDraftMeta        = null; // { assessment_year, financial_year }
let currentPayloadSnap      = null;
let lastSubmittedFiling     = null;

// ══ JWT & Session Handling ═══════════════════════════════════════
function decodeJwtPayload(jwtToken) {
  if (typeof jwtToken !== 'string') return null;
  const parts = jwtToken.split('.');
  if (parts.length !== 3 || !parts[0] || !parts[1] || !parts[2]) return null;
  try {
    const normalized = parts[1].replace(/-/g, '+').replace(/_/g, '/');
    const padded = normalized.padEnd(normalized.length + ((4 - (normalized.length % 4)) % 4), '=');
    const parsed = JSON.parse(atob(padded));
    return parsed && typeof parsed === 'object' && !Array.isArray(parsed) ? parsed : null;
  } catch (_) {
    return null;
  }
}

function hasValidJwtSession(jwtToken) {
  const payload = decodeJwtPayload(jwtToken);
  if (!payload || typeof payload.exp !== 'number' || !Number.isFinite(payload.exp)) {
    return false;
  }
  return payload.exp > Date.now() / 1000;
}

function handleInvalidSession(
  message = 'Your session is missing, invalid, or expired. Redirecting to sign in…'
) {
  sessionInvalidated = true;
  activePipelineReqId++;
  activeSubmitReqId++;
  activeSessionsReqId++;
  activeFilingsReqId++;
  isPipelineInFlight = false;
  isSubmitInFlight   = false;
  isSessionsInFlight = false;
  isFilingsInFlight  = false;
  if (sessionsRefreshCooldownTimerId !== null) {
    clearTimeout(sessionsRefreshCooldownTimerId);
    sessionsRefreshCooldownTimerId = null;
  }
  if (filingsRefreshCooldownTimerId !== null) {
    clearTimeout(filingsRefreshCooldownTimerId);
    filingsRefreshCooldownTimerId = null;
  }

  if (pipelinePanelEl) pipelinePanelEl.setAttribute('aria-busy', 'false');
  if (loadingStateEl)  loadingStateEl.hidden = true;
  if (sessionsStateEl && sessionsStateEl.textContent === 'Loading pipeline sessions…') {
    sessionsStateEl.textContent = 'Your session is missing, invalid, or expired.';
  }
  if (filingsStateEl && filingsStateEl.textContent === 'Loading application ITR filings…') {
    filingsStateEl.textContent = 'Your session is missing, invalid, or expired.';
  }
  if (generateDraftBtn)  clearButtonLoading(generateDraftBtn);
  if (resumePipelineBtn) clearButtonLoading(resumePipelineBtn);
  if (submitItrBtn)      clearButtonLoading(submitItrBtn);

  setFormControlsDisabled(true);
  if (generateDraftBtn)  generateDraftBtn.disabled  = true;
  if (resumePipelineBtn) resumePipelineBtn.disabled = true;
  if (resetItrFormBtn)   resetItrFormBtn.disabled   = true;
  if (submitItrBtn)      submitItrBtn.disabled      = true;
  if (runCbdtCheckBtn)   runCbdtCheckBtn.disabled   = true;
  if (downloadDraftPdfBtn)  downloadDraftPdfBtn.disabled  = true;
  if (downloadDraftJsonBtn) downloadDraftJsonBtn.disabled = true;
  if (refreshSessionsBtn) {
    refreshSessionsBtn.disabled    = true;
    refreshSessionsBtn.textContent = 'Refresh';
  }
  if (refreshFilingsBtn) {
    refreshFilingsBtn.disabled    = true;
    refreshFilingsBtn.textContent = 'Refresh';
  }

  if (sessionNoticeEl) {
    sessionNoticeEl.textContent = message;
    sessionNoticeEl.classList.add('is-visible');
  }
  announceStatus(message);

  if (signOutTimerId === null) {
    signOutTimerId = setTimeout(() => {
      signOut();
    }, 3000);
  }
}

function ensureActiveTokenOrInvalidate() {
  if (sessionInvalidated) return null;
  const token = getToken();
  if (!token || !hasValidJwtSession(token)) {
    handleInvalidSession();
    return null;
  }
  return token;
}

// ══ General Formatting & UI Helpers ══════════════════════════════
function announceStatus(text) {
  if (statusAnnounceEl) statusAnnounceEl.textContent = text;
}

function isPlainObject(val) {
  return Boolean(val) && typeof val === 'object' && !Array.isArray(val);
}

function isStrictResponseNumber(val) {
  return typeof val === 'number' && Number.isFinite(val);
}

function formatINR(amount) {
  if (!isStrictResponseNumber(amount)) return '—';
  return new Intl.NumberFormat('en-IN', {
    style:                 'currency',
    currency:              'INR',
    minimumFractionDigits: 0,
    maximumFractionDigits: 2,
  }).format(amount);
}

function formatTimestamp(isoString) {
  if (typeof isoString !== 'string' || !isoString.trim()) return '—';
  const ms = Date.parse(isoString);
  if (!Number.isFinite(ms)) return '—';
  return new Date(ms).toLocaleString('en-IN', {
    day:    '2-digit',
    month:  'short',
    year:   'numeric',
    hour:   '2-digit',
    minute: '2-digit',
    hour12: true,
  });
}

function getTodayIsoDate() {
  const now = new Date();
  return [
    String(now.getFullYear()),
    String(now.getMonth() + 1).padStart(2, '0'),
    String(now.getDate()).padStart(2, '0'),
  ].join('-');
}

function setFieldError(inputEl, errorEl, message) {
  if (inputEl) {
    inputEl.classList.add('is-invalid');
    inputEl.classList.remove('is-valid');
    inputEl.setAttribute('aria-invalid', 'true');
  }
  if (errorEl) {
    errorEl.textContent = message;
    errorEl.classList.add('is-visible');
  }
}

function clearFieldError(inputEl, errorEl, markValid = false) {
  if (inputEl) {
    inputEl.classList.remove('is-invalid');
    if (markValid) inputEl.classList.add('is-valid');
    else inputEl.classList.remove('is-valid');
    inputEl.removeAttribute('aria-invalid');
  }
  if (errorEl) {
    errorEl.textContent = '';
    errorEl.classList.remove('is-visible');
  }
}

function setBanner(el, message, variant = 'error') {
  if (!el) return;
  if (el.classList.contains('alert')) {
    el.classList.toggle('alert-success', variant === 'success');
    el.classList.toggle('alert-error', variant !== 'success');
  }
  if (message) {
    el.textContent = message;
    el.classList.add('is-visible');
  } else {
    el.textContent = '';
    el.classList.remove('is-visible');
  }
}

function syncValidationBannerIfResolved() {
  if (!itrForm || !formValidationAlert || !formValidationAlert.classList.contains('is-visible')) return;
  if (!itrForm.querySelector('.is-invalid')) {
    setBanner(formValidationAlert, '');
  }
}

function focusFirstInvalidField() {
  if (!itrForm) return;
  const first = itrForm.querySelector('.is-invalid');
  if (first && typeof first.focus === 'function') {
    first.focus();
    if (typeof first.scrollIntoView === 'function') {
      first.scrollIntoView({ behavior: 'smooth', block: 'center' });
    }
  }
}

function setFormControlsDisabled(disabled) {
  if (!itrForm) return;
  itrForm.querySelectorAll('fieldset').forEach((fs) => {
    fs.disabled = disabled;
  });
}

function setPipelineLoadingUi(loading, message = 'Running ITR-1 generation pipeline…') {
  if (pipelinePanelEl) pipelinePanelEl.setAttribute('aria-busy', loading ? 'true' : 'false');
  if (loadingStateEl)  loadingStateEl.hidden = !loading;
  if (loadingTextEl && message) loadingTextEl.textContent = message;

  if (generateDraftBtn) {
    if (loading) setButtonLoading(generateDraftBtn);
    else clearButtonLoading(generateDraftBtn);
    generateDraftBtn.disabled = loading || sessionInvalidated;
  }
  if (resumePipelineBtn) {
    if (loading && !resumePipelineBtn.hidden) setButtonLoading(resumePipelineBtn);
    else clearButtonLoading(resumePipelineBtn);
    if (loading) {
      resumePipelineBtn.disabled = true;
    } else {
      updateResumeButtonState();
    }
  }
  if (resetItrFormBtn) resetItrFormBtn.disabled = loading || sessionInvalidated;
  setFormControlsDisabled(loading || sessionInvalidated);
}

// ══ Strict Field Validators (No silent zeroing) ══════════════════
function validateExplicitAmount(inputEl, label) {
  if (!inputEl) return { valid: false, value: null, error: `${label} field is missing.` };
  if (inputEl.validity && inputEl.validity.badInput) {
    return { valid: false, value: null, error: `${label} must be a valid non-negative number.` };
  }
  const raw = typeof inputEl.value === 'string' ? inputEl.value.trim() : '';
  if (raw === '') {
    return { valid: false, value: null, error: `${label} is required (enter 0 if none).` };
  }
  if (!/^-?(?:\d+(?:\.\d+)?|\.\d+)$/.test(raw)) {
    return { valid: false, value: null, error: `${label} must be a valid decimal number.` };
  }
  const num = Number(raw);
  if (!Number.isFinite(num)) {
    return { valid: false, value: null, error: `${label} must be a finite numeric amount.` };
  }
  if (num < 0) {
    return { valid: false, value: null, error: `${label} cannot be negative.` };
  }
  return { valid: true, value: num, error: '' };
}

function validatePanValue(inputEl, label) {
  const raw = inputEl && typeof inputEl.value === 'string' ? inputEl.value.trim().toUpperCase() : '';
  if (inputEl && raw !== inputEl.value) inputEl.value = raw;
  if (!raw) return { valid: false, value: null, error: `${label} is required.` };
  if (!PAN_REGEX.test(raw)) {
    return { valid: false, value: null, error: `${label} must match 10-character PAN format (e.g. 5 letters, 4 digits, 1 letter).` };
  }
  return { valid: true, value: raw, error: '' };
}

function validateOptionalTan(inputEl) {
  const raw = inputEl && typeof inputEl.value === 'string' ? inputEl.value.trim().toUpperCase() : '';
  if (inputEl && raw !== inputEl.value) inputEl.value = raw;
  if (!raw) return { valid: true, value: '', error: '' };
  if (!TAN_REGEX.test(raw)) {
    return { valid: false, value: null, error: 'Employer TAN must be 10 characters (4 letters, 5 digits, 1 letter).' };
  }
  return { valid: true, value: raw, error: '' };
}

function validateRequiredDob(inputEl) {
  if (!inputEl) return { valid: false, value: null, error: 'Date of Birth is required.' };
  if (inputEl.validity && inputEl.validity.badInput) {
    return { valid: false, value: null, error: 'Enter a valid calendar date in YYYY-MM-DD format.' };
  }
  const raw = typeof inputEl.value === 'string' ? inputEl.value.trim() : '';
  if (!raw) return { valid: false, value: null, error: 'Date of Birth is required.' };
  const match = raw.match(/^(\d{4})-(\d{2})-(\d{2})$/);
  if (!match) return { valid: false, value: null, error: 'Date of Birth must use YYYY-MM-DD format.' };
  const y = Number(match[1]);
  const m = Number(match[2]);
  const d = Number(match[3]);
  const utc = new Date(Date.UTC(y, m - 1, d));
  if (utc.getUTCFullYear() !== y || utc.getUTCMonth() + 1 !== m || utc.getUTCDate() !== d) {
    return { valid: false, value: null, error: 'Date of Birth is not a valid calendar date.' };
  }
  if (raw > getTodayIsoDate()) {
    return { valid: false, value: null, error: 'Date of Birth cannot be a future date.' };
  }
  return { valid: true, value: raw, error: '' };
}

function validateOptionalAadhaar(inputEl) {
  const raw = inputEl && typeof inputEl.value === 'string' ? inputEl.value.replace(/[\s-]+/g, '').trim() : '';
  if (!raw) return { valid: true, value: null, error: '' };
  if (!/^\d{4}$|^\d{12}$/.test(raw)) {
    return { valid: false, value: null, error: 'Aadhaar must be either 4 digits (last 4) or 12 digits.' };
  }
  return { valid: true, value: raw, error: '' };
}

function validateBankAccount(inputEl) {
  const raw = inputEl && typeof inputEl.value === 'string' ? inputEl.value.trim() : '';
  if (!raw) return { valid: false, value: null, error: 'Bank Account Number is required.' };
  if (!BANK_REGEX.test(raw)) {
    return { valid: false, value: null, error: 'Bank Account Number must contain 6 to 30 digits.' };
  }
  return { valid: true, value: raw, error: '' };
}

function validateIfsc(inputEl) {
  const raw = inputEl && typeof inputEl.value === 'string' ? inputEl.value.trim().toUpperCase() : '';
  if (inputEl && raw !== inputEl.value) inputEl.value = raw;
  if (!raw) return { valid: false, value: null, error: 'Bank IFSC Code is required.' };
  if (!IFSC_REGEX.test(raw)) {
    return { valid: false, value: null, error: 'IFSC must be 11 characters: 4 letters, 0, then 6 alphanumeric characters.' };
  }
  return { valid: true, value: raw, error: '' };
}

function validateYearPair(ay, fy) {
  const matched = SUPPORTED_ITR_YEAR_PAIRS.some(
    (p) => p.assessment_year === ay && p.financial_year === fy
  );
  if (!matched) {
    return { valid: false, error: 'Selected Assessment Year and Financial Year must match a supported pair.' };
  }
  return { valid: true, error: '' };
}

// ══ Year Selector Init ═══════════════════════════════════════════
function initYearSelectors() {
  if (!assessmentYearEl || !financialYearEl) return;
  assessmentYearEl.textContent = '';
  financialYearEl.textContent  = '';

  SUPPORTED_ITR_YEAR_PAIRS.forEach((pair) => {
    const ayOpt = document.createElement('option');
    ayOpt.value       = pair.assessment_year;
    ayOpt.textContent = pair.ayLabel;
    assessmentYearEl.appendChild(ayOpt);

    const fyOpt = document.createElement('option');
    fyOpt.value       = pair.financial_year;
    fyOpt.textContent = pair.fyLabel;
    financialYearEl.appendChild(fyOpt);
  });

  assessmentYearEl.value = DEFAULT_ITR_YEAR_PAIR.assessment_year;
  financialYearEl.value  = DEFAULT_ITR_YEAR_PAIR.financial_year;

  assessmentYearEl.addEventListener('change', () => {
    const pair = SUPPORTED_ITR_YEAR_PAIRS.find((p) => p.assessment_year === assessmentYearEl.value);
    if (pair) financialYearEl.value = pair.financial_year;
    validateYearPairUi();
    markDraftStaleIfInputsChanged();
  });

  financialYearEl.addEventListener('change', () => {
    const pair = SUPPORTED_ITR_YEAR_PAIRS.find((p) => p.financial_year === financialYearEl.value);
    if (pair) assessmentYearEl.value = pair.assessment_year;
    validateYearPairUi();
    markDraftStaleIfInputsChanged();
  });
}

function validateYearPairUi() {
  const ayErr = document.getElementById('itrAssessmentYearError');
  const fyErr = document.getElementById('itrFinancialYearError');
  const res = validateYearPair(assessmentYearEl.value, financialYearEl.value);
  if (!res.valid) {
    setFieldError(assessmentYearEl, ayErr, res.error);
    setFieldError(financialYearEl, fyErr, res.error);
  } else {
    clearFieldError(assessmentYearEl, ayErr, true);
    clearFieldError(financialYearEl, fyErr, true);
  }
  syncValidationBannerIfResolved();
  return res.valid;
}

// ══ Dynamic Multi-Employer Form 16 Cards ═════════════════════════
const FORM16_NUMERIC_SPECS = [
  { name: 'gross_salary',             label: 'Gross Salary u/s 17(1) (₹ / year)',    hint: 'Annual gross salary from this employer (enter 0 if none).' },
  { name: 'hra_exempt_10_13a',        label: 'HRA Exemption u/s 10(13A) (₹ / year)', hint: 'Exempt HRA on Form 16 (enter 0 if none).' },
  { name: 'standard_deduction_16_ia', label: 'Standard Deduction u/s 16(ia) (₹)',    hint: 'Standard deduction on Form 16 (enter 0 if none).' },
  { name: 'professional_tax_16_iii',  label: 'Professional Tax u/s 16(iii) (₹)',     hint: 'Tax on employment deducted (enter 0 if none).' },
  { name: 'deduction_80c',            label: 'Section 80C on Form 16 (₹ / year)',    hint: 'Enter 0 if none.' },
  { name: 'deduction_80ccd_1b',       label: 'Section 80CCD(1B) NPS (₹ / year)',     hint: 'Enter 0 if none.' },
  { name: 'deduction_80d',            label: 'Section 80D Medical Insurance (₹)',    hint: 'Enter 0 if none.' },
  { name: 'tds_deducted',             label: 'TDS Deducted by Employer (₹ / year)', hint: 'Total TDS under Section 192 (enter 0 if none).' },
];

function createForm16InputField(idx, spec, type = 'number') {
  const group = document.createElement('div');
  group.className = 'form-group';

  const inputId = `f16_${idx}_${spec.name}`;
  const errorId = `${inputId}_err`;
  const hintId  = `${inputId}_hint`;

  const label = document.createElement('label');
  label.className = 'form-label';
  label.htmlFor   = inputId;
  label.textContent = spec.label + ' ';
  if (spec.required !== false) {
    const req = document.createElement('span');
    req.className = 'required-mark';
    req.setAttribute('aria-hidden', 'true');
    req.textContent = '*';
    label.appendChild(req);
  }
  group.appendChild(label);

  const input = document.createElement('input');
  input.id          = inputId;
  input.dataset.f16Field = spec.name;
  input.autocomplete = 'off';

  if (type === 'number') {
    const wrapper = document.createElement('div');
    wrapper.className = 'input-wrapper';

    const prefix = document.createElement('span');
    prefix.className = 'input-prefix-inr';
    prefix.setAttribute('aria-hidden', 'true');
    prefix.textContent = '₹';

    input.type        = 'number';
    input.className   = 'form-control has-inr-prefix';
    input.min         = '0';
    input.step        = 'any';
    input.inputMode   = 'decimal';
    input.required    = true;
    input.placeholder = 'Enter amount (0 if none)';

    wrapper.appendChild(prefix);
    wrapper.appendChild(input);
    group.appendChild(wrapper);
  } else {
    input.type        = 'text';
    input.className   = 'form-control';
    input.placeholder = spec.placeholder || '';
    if (spec.maxLength) input.maxLength = spec.maxLength;
    if (spec.required !== false) input.required = true;
    group.appendChild(input);
  }

  const descIds = [];
  if (spec.hint) {
    const hintEl = document.createElement('p');
    hintEl.id          = hintId;
    hintEl.className   = 'field-hint';
    hintEl.textContent = spec.hint;
    group.appendChild(hintEl);
    descIds.push(hintId);
  }

  const errEl = document.createElement('p');
  errEl.id        = errorId;
  errEl.className = 'field-error';
  errEl.setAttribute('role', 'alert');
  group.appendChild(errEl);
  descIds.push(errorId);

  input.setAttribute('aria-describedby', descIds.join(' '));

  // Attach live validation
  const validateSelf = () => {
    let check;
    if (type === 'number') {
      check = validateExplicitAmount(input, spec.label);
    } else if (spec.name === 'employee_pan') {
      check = validatePanValue(input, 'Form 16 Employee PAN');
    } else if (spec.name === 'employer_tan') {
      check = validateOptionalTan(input);
    } else {
      const val = input.value.trim();
      check = isRequired(val)
        ? { valid: true, value: val, error: '' }
        : { valid: false, value: null, error: `${spec.label} is required.` };
    }

    if (!check.valid) {
      setFieldError(input, errEl, check.error);
    } else {
      const markValid = type === 'number' || Boolean(input.value.trim());
      clearFieldError(input, errEl, markValid);
    }
    syncValidationBannerIfResolved();
    markDraftStaleIfInputsChanged();
  };

  input.addEventListener('input', validateSelf);
  input.addEventListener('blur', validateSelf);

  return group;
}

function updateForm16CardTitlesAndButtons() {
  if (!form16ContainerEl) return;
  const cards = Array.from(form16ContainerEl.querySelectorAll('.form16-item-card'));
  cards.forEach((card, i) => {
    const titleEl = card.querySelector('.form16-item-title');
    if (titleEl) titleEl.textContent = `Employer Form 16 #${i + 1}`;
    const removeBtn = card.querySelector('.form16-remove-btn');
    if (removeBtn) {
      removeBtn.disabled = cards.length <= 1;
      removeBtn.setAttribute('aria-disabled', cards.length <= 1 ? 'true' : 'false');
    }
  });
}

function addForm16Card() {
  if (!form16ContainerEl) return;
  const idx = ++form16Counter;

  const card = document.createElement('div');
  card.className = 'form16-item-card';
  card.dataset.f16Idx = String(idx);

  const header = document.createElement('div');
  header.className = 'form16-item-header';

  const title = document.createElement('h3');
  title.className = 'form16-item-title';
  header.appendChild(title);

  const removeBtn = document.createElement('button');
  removeBtn.type        = 'button';
  removeBtn.className   = 'btn btn-outline btn-sm form16-remove-btn';
  removeBtn.textContent = 'Remove';
  removeBtn.addEventListener('click', () => {
    const cards = form16ContainerEl.querySelectorAll('.form16-item-card');
    if (cards.length <= 1) return;
    card.remove();
    updateForm16CardTitlesAndButtons();
    syncValidationBannerIfResolved();
    markDraftStaleIfInputsChanged();
  });
  header.appendChild(removeBtn);
  card.appendChild(header);

  const grid = document.createElement('div');
  grid.className = 'itr-form-grid';

  grid.appendChild(createForm16InputField(idx, {
    name:        'employer_name',
    label:       'Employer Name',
    placeholder: 'Legal employer name',
    maxLength:   120,
  }, 'text'));

  grid.appendChild(createForm16InputField(idx, {
    name:        'employee_pan',
    label:       'Employee PAN (in Form 16)',
    placeholder: '10-character PAN',
    maxLength:   10,
    hint:        'Cross-validated with Taxpayer PAN and Form 26AS PAN.',
  }, 'text'));

  grid.appendChild(createForm16InputField(idx, {
    name:        'employer_tan',
    label:       'Employer TAN (Optional)',
    placeholder: '10-character TAN (optional)',
    maxLength:   10,
    required:    false,
  }, 'text'));

  FORM16_NUMERIC_SPECS.forEach((spec) => {
    grid.appendChild(createForm16InputField(idx, spec, 'number'));
  });

  card.appendChild(grid);
  form16ContainerEl.appendChild(card);
  updateForm16CardTitlesAndButtons();
}

// ══ Form Validation & Payload Builder ════════════════════════════
function validateAndBuildPipelinePayload() {
  let hasErrors = false;

  // 1. Year pair & regime & eligibility
  const ay = assessmentYearEl ? assessmentYearEl.value.trim() : '';
  const fy = financialYearEl ? financialYearEl.value.trim() : '';
  const yrCheck = validateYearPair(ay, fy);
  if (!yrCheck.valid) {
    hasErrors = true;
    setFieldError(assessmentYearEl, document.getElementById('itrAssessmentYearError'), yrCheck.error);
    setFieldError(financialYearEl, document.getElementById('itrFinancialYearError'), yrCheck.error);
  } else {
    clearFieldError(assessmentYearEl, document.getElementById('itrAssessmentYearError'), true);
    clearFieldError(financialYearEl, document.getElementById('itrFinancialYearError'), true);
  }

  const regimeVal = regimeEl ? regimeEl.value : '';
  if (regimeVal !== 'new' && regimeVal !== 'old') {
    hasErrors = true;
    setFieldError(regimeEl, document.getElementById('itrRegimeError'), 'Select Old or New tax regime.');
  } else {
    clearFieldError(regimeEl, document.getElementById('itrRegimeError'), true);
  }

  if (!eligibilityEl || !eligibilityEl.checked) {
    hasErrors = true;
    setFieldError(
      eligibilityEl,
      document.getElementById('itrEligibilityError'),
      'You must confirm ITR-1 (Sahaj) eligibility before generating a draft.'
    );
  } else {
    clearFieldError(eligibilityEl, document.getElementById('itrEligibilityError'));
  }

  // 2. Taxpayer & Bank details
  const fullNameVal = fullNameEl ? fullNameEl.value.trim() : '';
  if (!isRequired(fullNameVal) || !isValidName(fullNameVal) || fullNameVal.length > 100) {
    hasErrors = true;
    setFieldError(
      fullNameEl,
      document.getElementById('itrFullNameError'),
      'Enter a valid full name (at least 2 letters).'
    );
  } else {
    clearFieldError(fullNameEl, document.getElementById('itrFullNameError'), true);
  }

  const panCheck = validatePanValue(userPanEl, 'Taxpayer PAN');
  if (!panCheck.valid) {
    hasErrors = true;
    setFieldError(userPanEl, document.getElementById('itrUserPanError'), panCheck.error);
  } else {
    clearFieldError(userPanEl, document.getElementById('itrUserPanError'), true);
  }

  const dobCheck = validateRequiredDob(dobEl);
  if (!dobCheck.valid) {
    hasErrors = true;
    setFieldError(dobEl, document.getElementById('itrDateOfBirthError'), dobCheck.error);
  } else {
    clearFieldError(dobEl, document.getElementById('itrDateOfBirthError'), true);
  }

  const aadhaarCheck = validateOptionalAadhaar(aadhaarEl);
  if (!aadhaarCheck.valid) {
    hasErrors = true;
    setFieldError(aadhaarEl, document.getElementById('itrAadhaarError'), aadhaarCheck.error);
  } else {
    clearFieldError(aadhaarEl, document.getElementById('itrAadhaarError'), aadhaarCheck.value !== null);
  }

  const emailRaw = contactEmailEl ? contactEmailEl.value.trim() : '';
  if (emailRaw && !isValidEmail(emailRaw)) {
    hasErrors = true;
    setFieldError(contactEmailEl, document.getElementById('itrContactEmailError'), 'Enter a valid email address.');
  } else {
    clearFieldError(contactEmailEl, document.getElementById('itrContactEmailError'), Boolean(emailRaw));
  }

  const mobileRaw = mobileEl ? mobileEl.value.trim() : '';
  if (mobileRaw && !MOBILE_REGEX.test(mobileRaw)) {
    hasErrors = true;
    setFieldError(mobileEl, document.getElementById('itrMobileError'), 'Mobile number must be 10 digits.');
  } else {
    clearFieldError(mobileEl, document.getElementById('itrMobileError'), Boolean(mobileRaw));
  }

  const bankCheck = validateBankAccount(bankAccountEl);
  if (!bankCheck.valid) {
    hasErrors = true;
    setFieldError(bankAccountEl, document.getElementById('itrBankAccountError'), bankCheck.error);
  } else {
    clearFieldError(bankAccountEl, document.getElementById('itrBankAccountError'), true);
  }

  const ifscCheck = validateIfsc(bankIfscEl);
  if (!ifscCheck.valid) {
    hasErrors = true;
    setFieldError(bankIfscEl, document.getElementById('itrBankIfscError'), ifscCheck.error);
  } else {
    clearFieldError(bankIfscEl, document.getElementById('itrBankIfscError'), true);
  }

  const otherIncomeCheck = validateExplicitAmount(otherIncomeEl, 'Other Income');
  if (!otherIncomeCheck.valid) {
    hasErrors = true;
    setFieldError(otherIncomeEl, document.getElementById('itrOtherIncomeError'), otherIncomeCheck.error);
  } else {
    clearFieldError(otherIncomeEl, document.getElementById('itrOtherIncomeError'), true);
  }

  const housingLoanCheck = validateExplicitAmount(housingLoanEl, 'Housing Loan Interest');
  if (!housingLoanCheck.valid) {
    hasErrors = true;
    setFieldError(housingLoanEl, document.getElementById('itrHousingLoanInterestError'), housingLoanCheck.error);
  } else {
    clearFieldError(housingLoanEl, document.getElementById('itrHousingLoanInterestError'), true);
  }

  // 3. Form 16 entries
  const form16Cards = form16ContainerEl
    ? Array.from(form16ContainerEl.querySelectorAll('.form16-item-card'))
    : [];
  const form16List = [];

  if (form16Cards.length === 0) {
    hasErrors = true;
  } else {
    form16Cards.forEach((card) => {
      const idx = card.dataset.f16Idx;
      const getInput = (name) => document.getElementById(`f16_${idx}_${name}`);
      const getErr   = (name) => document.getElementById(`f16_${idx}_${name}_err`);

      const empNameEl = getInput('employer_name');
      const empName   = empNameEl ? empNameEl.value.trim() : '';
      if (!isRequired(empName)) {
        hasErrors = true;
        setFieldError(empNameEl, getErr('employer_name'), 'Employer Name is required.');
      } else {
        clearFieldError(empNameEl, getErr('employer_name'), true);
      }

      const empPanEl    = getInput('employee_pan');
      const empPanCheck = validatePanValue(empPanEl, 'Form 16 Employee PAN');
      if (!empPanCheck.valid) {
        hasErrors = true;
        setFieldError(empPanEl, getErr('employee_pan'), empPanCheck.error);
      } else {
        clearFieldError(empPanEl, getErr('employee_pan'), true);
      }

      const tanEl    = getInput('employer_tan');
      const tanCheck = validateOptionalTan(tanEl);
      if (!tanCheck.valid) {
        hasErrors = true;
        setFieldError(tanEl, getErr('employer_tan'), tanCheck.error);
      } else {
        clearFieldError(tanEl, getErr('employer_tan'), Boolean(tanCheck.value));
      }

      const entry = {
        employer_name: empName,
        employee_pan:  empPanCheck.value || '',
        employer_tan:  tanCheck.value || '',
      };

      FORM16_NUMERIC_SPECS.forEach((spec) => {
        const numEl = getInput(spec.name);
        const check = validateExplicitAmount(numEl, spec.label);
        if (!check.valid) {
          hasErrors = true;
          setFieldError(numEl, getErr(spec.name), check.error);
        } else {
          clearFieldError(numEl, getErr(spec.name), true);
          entry[spec.name] = check.value;
        }
      });

      form16List.push(entry);
    });
  }

  // 4. Form 26AS Summary
  const f26PanCheck = validatePanValue(f26asPanEl, 'Form 26AS PAN');
  if (!f26PanCheck.valid) {
    hasErrors = true;
    setFieldError(f26asPanEl, document.getElementById('f26asPanError'), f26PanCheck.error);
  } else {
    clearFieldError(f26asPanEl, document.getElementById('f26asPanError'), true);
  }

  const f26TdsCheck = validateExplicitAmount(f26asTdsEl, 'Form 26AS Total TDS Deposited');
  if (!f26TdsCheck.valid) {
    hasErrors = true;
    setFieldError(f26asTdsEl, document.getElementById('f26asTdsDepositedError'), f26TdsCheck.error);
  } else {
    clearFieldError(f26asTdsEl, document.getElementById('f26asTdsDepositedError'), true);
  }

  const f26AdvCheck = validateExplicitAmount(f26asAdvanceEl, 'Advance Tax Paid');
  if (!f26AdvCheck.valid) {
    hasErrors = true;
    setFieldError(f26asAdvanceEl, document.getElementById('f26asAdvanceTaxError'), f26AdvCheck.error);
  } else {
    clearFieldError(f26asAdvanceEl, document.getElementById('f26asAdvanceTaxError'), true);
  }

  const f26SelfCheck = validateExplicitAmount(f26asSelfAssessEl, 'Self-Assessment Tax Paid');
  if (!f26SelfCheck.valid) {
    hasErrors = true;
    setFieldError(f26asSelfAssessEl, document.getElementById('f26asSelfAssessmentError'), f26SelfCheck.error);
  } else {
    clearFieldError(f26asSelfAssessEl, document.getElementById('f26asSelfAssessmentError'), true);
  }

  if (hasErrors) {
    setBanner(formValidationAlert, 'Please correct the highlighted fields before continuing.');
    return null;
  }

  setBanner(formValidationAlert, '');

  return {
    form16_list: form16List,
    form26as: {
      pan:                      f26PanCheck.value,
      total_tds_deposited:      f26TdsCheck.value,
      advance_tax_paid:         f26AdvCheck.value,
      self_assessment_tax_paid: f26SelfCheck.value,
    },
    user_input: {
      full_name:             fullNameVal,
      pan:                   panCheck.value,
      date_of_birth:         dobCheck.value,
      aadhaar_number:        aadhaarCheck.value,
      email:                 emailRaw || null,
      mobile:                mobileRaw || null,
      bank_account_number:   bankCheck.value,
      bank_ifsc:             ifscCheck.value,
      regime:                regimeVal,
      assessment_year:       ay,
      financial_year:        fy,
      other_income:          otherIncomeCheck.value,
      housing_loan_interest: housingLoanCheck.value,
    },
  };
}

function captureCurrentInputsSnapshot() {
  if (!itrForm) return '';
  const fields = Array.from(itrForm.querySelectorAll('input, select')).map((el) => {
    const val = el.type === 'checkbox' ? el.checked : (typeof el.value === 'string' ? el.value.trim() : '');
    return [el.id || el.name, val];
  });
  return JSON.stringify(fields);
}

function markDraftStaleIfInputsChanged() {
  if (!currentDraft || !currentPayloadSnap) return;
  if (captureCurrentInputsSnapshot() === currentPayloadSnap) return;
  // Disable submission & CBDT re-check on stale draft until regenerated/resumed
  if (submitBoxEl) submitBoxEl.hidden = true;
  if (runCbdtCheckBtn) runCbdtCheckBtn.disabled = true;
  if (pipelineMetaEl) {
    pipelineMetaEl.textContent =
      'Inputs modified since last draft generation. Generate or Resume pipeline for updated draft figures.';
  }
}

// ══ Safe Error Resolution (incl. 422, 503 DB unavailable) ═══════
function resolveApiErrorMessage(status, data, context = 'ITR') {
  if (status === 'network') {
    return 'Unable to reach the ITR backend service. Please check your connection and try again.';
  }
  if (status === 503) {
    return 'The ITR database or persistence service is temporarily unavailable (pending database setup/migrations).';
  }
  if (typeof status === 'number' && status >= 500 && status <= 599) {
    return `The ${context} service encountered a server error. Please try again later.`;
  }
  switch (status) {
    case 400:
      return 'The request could not be processed. Please review your inputs and try again.';
    case 403:
      return 'You do not have permission to access this ITR resource.';
    case 404:
      return 'The requested ITR session or filing record was not found.';
    case 422:
      return 'Some submitted values were rejected by server validation. Please review your inputs and try again.';
    case 429:
      return 'Too many requests. Please wait a moment and try again.';
    default:
      return 'An unexpected error occurred while processing the ITR request. Please try again.';
  }
}

// ══ Pipeline & CBDT Rendering ════════════════════════════════════
function setStatusPill(statusText) {
  if (!pipelineStatusPill) return;
  const clean = typeof statusText === 'string' ? statusText.trim().toLowerCase() : 'neutral';
  const validClasses = new Set(['complete', 'interrupted', 'incomplete', 'error', 'neutral']);
  const cls = validClasses.has(clean) ? clean : 'neutral';
  pipelineStatusPill.className   = `status-pill status-pill--${cls}`;
  pipelineStatusPill.textContent = statusText || 'Not Generated';
}

function renderFlagsList(flags) {
  if (!flagsSectionEl || !flagsListEl) return;
  flagsListEl.textContent = '';

  if (!Array.isArray(flags) || flags.length === 0) {
    flagsSectionEl.hidden = true;
    return;
  }

  flags.forEach((flag) => {
    if (!isPlainObject(flag)) return;
    const sev = flag.severity === 'error' || flag.severity === 'warning' ? flag.severity : 'info';

    const li = document.createElement('li');
    li.className = `flag-item flag-item--${sev}`;

    const meta = document.createElement('span');
    meta.className   = 'flag-meta';
    meta.textContent = `${sev.toUpperCase()} · ${flag.stage || 'validation'} · ${flag.field || 'general'}`;

    const issue = document.createElement('span');
    issue.textContent = typeof flag.issue === 'string' ? flag.issue : 'Validation issue reported.';

    li.appendChild(meta);
    li.appendChild(issue);
    flagsListEl.appendChild(li);
  });

  flagsSectionEl.hidden = flagsListEl.children.length === 0;
}

function buildDraftPartCard(titleText, rows) {
  const card = document.createElement('article');
  card.className = 'draft-part-card';

  const header = document.createElement('div');
  header.className   = 'draft-part-header';
  header.textContent = titleText;
  card.appendChild(header);

  rows.forEach(({ label, value, highlight }) => {
    const row = document.createElement('div');
    row.className = highlight ? 'draft-row draft-row--highlight' : 'draft-row';

    const lEl = document.createElement('span');
    lEl.className   = 'draft-row-label';
    lEl.textContent = label;

    const vEl = document.createElement('span');
    vEl.className   = 'draft-row-value';
    vEl.textContent = value;

    row.appendChild(lEl);
    row.appendChild(vEl);
    card.appendChild(row);
  });

  return card;
}

function syncCbdtSavedSessionNote(show) {
  if (!draftContentEl || !runCbdtCheckBtn) return;
  let noteEl = document.getElementById('itrCbdtUnavailableNote');
  if (!noteEl && show) {
    const barEl = draftContentEl.querySelector('.draft-download-bar');
    if (!barEl) return;
    noteEl = document.createElement('p');
    noteEl.id              = 'itrCbdtUnavailableNote';
    noteEl.className       = 'itr-section-desc';
    noteEl.setAttribute('role', 'note');
    noteEl.style.flex      = '1 1 100%';
    noteEl.style.marginTop = 'var(--space-1)';
    noteEl.textContent     =
      'CBDT re-check is unavailable for saved sessions because the original form inputs are not restored. Generate or resume a draft with matching form inputs to validate again.';
    barEl.appendChild(noteEl);
  }
  if (noteEl) {
    noteEl.hidden = !show;
  }
  if (show && noteEl) {
    runCbdtCheckBtn.setAttribute('aria-describedby', noteEl.id);
  } else {
    runCbdtCheckBtn.removeAttribute('aria-describedby');
  }
}

function renderDraftItr1(draft) {
  if (!draftContentEl || !draftPartsGridEl) return;
  draftPartsGridEl.textContent = '';

  if (!isPlainObject(draft)) {
    draftContentEl.hidden = true;
    return;
  }

  const partA = isPlainObject(draft.part_a_general) ? draft.part_a_general : {};
  const partB = isPlainObject(draft.part_b_gross_total_income) ? draft.part_b_gross_total_income : {};
  const partC = isPlainObject(draft.part_c_deductions_and_taxable_income) ? draft.part_c_deductions_and_taxable_income : {};
  const partD = isPlainObject(draft.part_d_tax_computation) ? draft.part_d_tax_computation : {};

  draftPartsGridEl.appendChild(buildDraftPartCard('Part A — General Information', [
    { label: 'ITR Form',          value: typeof draft.form === 'string' ? draft.form : 'ITR-1 (Sahaj)' },
    { label: 'Assessment Year',   value: typeof draft.assessment_year === 'string' ? draft.assessment_year : '—' },
    { label: 'Full Name',         value: typeof partA.full_name === 'string' ? partA.full_name : '—' },
    { label: 'PAN',               value: typeof partA.pan === 'string' ? partA.pan : '—' },
    { label: 'Date of Birth',     value: typeof partA.date_of_birth === 'string' ? partA.date_of_birth : '—' },
    { label: 'Regime Opted',      value: typeof partA.regime_opted === 'string' ? partA.regime_opted.toUpperCase() : '—' },
  ]));

  draftPartsGridEl.appendChild(buildDraftPartCard('Part B — Gross Total Income', [
    { label: 'B1. Gross Salary',             value: formatINR(partB.b1_gross_salary) },
    { label: 'B2. Exempt Allowances (Sec 10)', value: formatINR(partB.b2_allowances_exempt_10) },
    { label: 'B4. Standard Deduction 16(ia)',  value: formatINR(partB.b4_standard_deduction_16_ia) },
    { label: 'B5. Income from Other Sources',  value: formatINR(partB.b5_income_other_sources) },
    { label: 'Gross Total Income (Backend)',   value: formatINR(partB.b_gross_total_income), highlight: true },
  ]));

  draftPartsGridEl.appendChild(buildDraftPartCard('Part C — Deductions & Taxable Income', [
    { label: 'C1. Section 80C',             value: formatINR(partC.c1_section_80c) },
    { label: 'C2. Section 80CCD(1B)',       value: formatINR(partC.c2_section_80ccd_1b) },
    { label: 'C3. Section 80D',             value: formatINR(partC.c3_section_80d) },
    { label: 'C19. Total Chapter VI-A',     value: formatINR(partC.c19_total_deductions) },
    { label: 'C20. Net Taxable Income',     value: formatINR(partC.c20_total_taxable_income), highlight: true },
  ]));

  draftPartsGridEl.appendChild(buildDraftPartCard('Part D — Tax Computation & Bank', [
    { label: 'D1. Tax on Total Income',       value: formatINR(partD.d1_tax_on_total_income) },
    { label: 'D2. Rebate u/s 87A',            value: formatINR(partD.d2_rebate_87a) },
    { label: 'D3. Marginal Relief',           value: formatINR(partD.d3_marginal_relief) },
    { label: 'D4. Health & Ed. Cess (4%)',    value: formatINR(partD.d4_health_education_cess) },
    { label: 'D5. Total Tax Payable',         value: formatINR(partD.d5_total_tax_payable), highlight: true },
    { label: 'D10. Total Taxes Paid',         value: formatINR(partD.d10_total_taxes_paid) },
    { label: 'D13. Estimated Refund Due',     value: formatINR(partD.d13_refund_due) },
    { label: 'D14. Balance Tax Payable',      value: formatINR(partD.d14_balance_tax_payable) },
    { label: 'Refund Bank Account / IFSC',    value: `${partD.bank_account_number || '—'} / ${partD.bank_ifsc || '—'}` },
  ]));

  if (draftThreadInfoEl) {
    draftThreadInfoEl.textContent = `Session Thread ID: ${currentThreadId || '—'} · Provisional Backend Output`;
  }

  draftContentEl.hidden = false;
  if (runCbdtCheckBtn) {
    const isSynced = Boolean(currentPayloadSnap) && captureCurrentInputsSnapshot() === currentPayloadSnap;
    runCbdtCheckBtn.disabled = !isSynced;
    if (isSynced) {
      runCbdtCheckBtn.removeAttribute('title');
    } else {
      runCbdtCheckBtn.title = 'Generate or resume a draft from the current form inputs to run CBDT validation.';
    }
    syncCbdtSavedSessionNote(!isSynced);
  }
  if (downloadDraftPdfBtn)  downloadDraftPdfBtn.disabled  = !currentThreadId;
  if (downloadDraftJsonBtn) downloadDraftJsonBtn.disabled = !currentThreadId;
}

function canResumeCurrentSession() {
  return (
    !sessionInvalidated &&
    Boolean(currentThreadId) &&
    currentPipelineStatus === 'interrupted' &&
    currentSessionInterrupted &&
    Boolean(currentPayloadSnap)
  );
}

function updateResumeButtonState() {
  if (!resumePipelineBtn) return;
  const canResume = canResumeCurrentSession();
  resumePipelineBtn.hidden   = !canResume;
  resumePipelineBtn.disabled = !canResume || isPipelineInFlight || isSubmitInFlight;
}

function renderPipelineResponse(data, requestPayloadMeta = null, payloadSnap = null) {
  if (!isPlainObject(data) || typeof data.thread_id !== 'string' || typeof data.status !== 'string') {
    setBanner(apiErrorAlertEl, 'An unexpected response was received from the ITR pipeline.');
    if (initialStateEl) initialStateEl.hidden = false;
    return;
  }

  currentThreadId           = data.thread_id;
  currentPipelineStatus     = data.status;
  currentSessionInterrupted = data.status === 'interrupted' && data.interrupted !== false;
  currentDraft              = isPlainObject(data.draft_itr1) ? data.draft_itr1 : null;
  currentPayloadSnap        = typeof payloadSnap === 'string' && payloadSnap.length > 0 ? payloadSnap : null;
  if (requestPayloadMeta) {
    currentDraftMeta = {
      assessment_year: requestPayloadMeta.user_input.assessment_year,
      financial_year:  requestPayloadMeta.user_input.financial_year,
    };
  } else if (currentDraft && typeof currentDraft.assessment_year === 'string') {
    const matched = SUPPORTED_ITR_YEAR_PAIRS.find((p) => p.assessment_year === currentDraft.assessment_year);
    currentDraftMeta = {
      assessment_year: currentDraft.assessment_year,
      financial_year:  matched ? matched.financial_year : DEFAULT_ITR_YEAR_PAIR.financial_year,
    };
  }

  if (initialStateEl) initialStateEl.hidden = true;
  setBanner(apiErrorAlertEl, '');
  setStatusPill(data.status);

  if (pipelineMetaEl) {
    const ayLabel = currentDraftMeta ? currentDraftMeta.assessment_year : (assessmentYearEl ? assessmentYearEl.value : '—');
    const sourceSuffix = currentPayloadSnap ? 'Provisional' : 'Provisional · Saved Session';
    pipelineMetaEl.textContent = `Thread ${currentThreadId} · Iteration ${data.loop_count ?? 0} · AY ${ayLabel} (${sourceSuffix})`;
  }

  // Interrupt notice & Resume button visibility
  if (interruptNoticeEl && interruptTitleEl && interruptMsgEl) {
    if (data.interrupted || data.status === 'interrupted' || data.status === 'incomplete') {
      interruptTitleEl.textContent = data.status === 'incomplete'
        ? 'Pipeline Incomplete (Maximum Resume Attempts Reached): '
        : `Pipeline Interrupted (${data.interrupt_node || 'review'}): `;
      const baseInterruptMsg =
        data.interrupt_message || data.cbdt_error_summary || 'Please correct highlighted issues and resume.';
      interruptMsgEl.textContent =
        currentSessionInterrupted && !currentPayloadSnap
          ? `${baseInterruptMsg} Saved session inputs are not restored from history, so Resume is disabled; enter full details and generate a new draft.`
          : baseInterruptMsg;
      interruptNoticeEl.hidden = false;
    } else {
      interruptNoticeEl.hidden = true;
    }
  }

  updateResumeButtonState();

  renderFlagsList(data.flags);

  if (currentDraft) {
    renderDraftItr1(currentDraft);
  } else if (draftContentEl) {
    draftContentEl.hidden = true;
  }

  // Explicit confirmation box only when complete & zero blocking errors
  const hasBlocking = Array.isArray(data.blocking_errors) && data.blocking_errors.length > 0;
  if (submitBoxEl) {
    submitBoxEl.hidden = !(data.status === 'complete' && currentDraft && !hasBlocking);
  }
  if (submitConfirmEl) submitConfirmEl.checked = false;
  updateSubmitButtonEnabled();

  announceStatus(`ITR-1 pipeline status: ${data.status}.`);
}

// ══ Pipeline Generate / Resume / CBDT Actions ════════════════════
async function handlePipelineAction(mode) {
  if (isPipelineInFlight || isSubmitInFlight || sessionInvalidated) return;

  const requestToken = ensureActiveTokenOrInvalidate();
  if (!requestToken) return;

  if (mode === 'resume') {
    if (!currentThreadId) {
      setBanner(apiErrorAlertEl, 'No active interrupted pipeline session to resume. Generate a new draft first.');
      updateResumeButtonState();
      return;
    }
    if (!canResumeCurrentSession()) {
      setBanner(
        apiErrorAlertEl,
        currentPipelineStatus === 'incomplete'
          ? 'This pipeline session has reached the maximum resume attempts and cannot be resumed. Generate a new draft instead.'
          : 'Resume is disabled because the original form inputs for this session were not restored and validated. Generate a new draft instead.'
      );
      updateResumeButtonState();
      return;
    }
  }

  const payload = validateAndBuildPipelinePayload();
  if (!payload) {
    focusFirstInvalidField();
    announceStatus('Please correct the highlighted validation errors.');
    return;
  }

  const endpoint = mode === 'resume'
    ? ENDPOINTS.ITR_PIPELINE_RESUME
    : ENDPOINTS.ITR_PIPELINE_GENERATE;

  const body = mode === 'resume'
    ? {
        thread_id:   currentThreadId,
        form16_list: payload.form16_list,
        form26as:    payload.form26as,
        user_input:  payload.user_input,
      }
    : payload;

  const reqId = ++activePipelineReqId;
  isPipelineInFlight = true;
  const submittedSnap = captureCurrentInputsSnapshot();

  setBanner(apiErrorAlertEl, '');
  if (interruptNoticeEl) interruptNoticeEl.hidden = true;
  if (initialStateEl)    initialStateEl.hidden    = true;
  if (receiptCardEl)     receiptCardEl.hidden     = true;
  setPipelineLoadingUi(
    true,
    mode === 'resume' ? 'Resuming ITR-1 generation pipeline…' : 'Running ITR-1 generation pipeline…'
  );
  announceStatus('Submitting data to ITR-1 pipeline…');

  try {
    const response = await apiAuthPost(endpoint, body, requestToken);
    const latestToken = getToken();

    if (sessionInvalidated || reqId !== activePipelineReqId) return;
    if (!latestToken || !hasValidJwtSession(latestToken)) {
      handleInvalidSession();
      return;
    }
    if (latestToken !== requestToken) {
      setBanner(apiErrorAlertEl, 'Your session changed during the request. Please try again.');
      if (!currentDraft && initialStateEl) initialStateEl.hidden = false;
      return;
    }

    if (response.status === 401) {
      handleInvalidSession();
      return;
    }

    if (!response.ok) {
      setBanner(apiErrorAlertEl, resolveApiErrorMessage(response.status, response.data, 'ITR pipeline'));
      if (!currentDraft && initialStateEl) initialStateEl.hidden = false;
      return;
    }

    renderPipelineResponse(response.data, payload, submittedSnap);
    // Refresh pipeline sessions list (safe non-blocking)
    loadPipelineSessions();
  } catch (err) {
    const latestToken = getToken();
    if (sessionInvalidated || reqId !== activePipelineReqId) return;
    if (!latestToken || !hasValidJwtSession(latestToken)) {
      handleInvalidSession();
      return;
    }
    if (latestToken !== requestToken) {
      setBanner(apiErrorAlertEl, 'Your session changed during the request. Please try again.');
      if (!currentDraft && initialStateEl) initialStateEl.hidden = false;
      return;
    }

    const msg = err instanceof NetworkError
      ? resolveApiErrorMessage('network', null)
      : 'An unexpected error occurred while processing the ITR pipeline response.';
    setBanner(apiErrorAlertEl, msg);
    if (!currentDraft && initialStateEl) initialStateEl.hidden = false;
    announceStatus(msg);
  } finally {
    if (reqId === activePipelineReqId) {
      isPipelineInFlight = false;
      setPipelineLoadingUi(false);
    }
  }
}

async function handleRunCbdtCheck() {
  if (isPipelineInFlight || isSubmitInFlight || sessionInvalidated) return;
  if (!currentDraft || !isPlainObject(currentDraft.part_b_gross_total_income)) {
    setBanner(apiErrorAlertEl, 'Generate an ITR-1 draft first so backend-computed income totals can be checked.');
    return;
  }
  if (!currentPayloadSnap || captureCurrentInputsSnapshot() !== currentPayloadSnap) {
    if (runCbdtCheckBtn) runCbdtCheckBtn.disabled = true;
    setBanner(
      apiErrorAlertEl,
      'CBDT validation requires a draft generated or resumed from the current form inputs. Generate or resume a draft before re-checking CBDT rules.'
    );
    return;
  }

  const requestToken = ensureActiveTokenOrInvalidate();
  if (!requestToken) return;

  const payload = validateAndBuildPipelinePayload();
  if (!payload) {
    focusFirstInvalidField();
    return;
  }

  const partB = currentDraft.part_b_gross_total_income;
  const partC = isPlainObject(currentDraft.part_c_deductions_and_taxable_income)
    ? currentDraft.part_c_deductions_and_taxable_income
    : {};

  // Use backend-reported Gross Total Income & deductions (no frontend summation formulas)
  const gti = isStrictResponseNumber(partB.b_gross_total_income) ? partB.b_gross_total_income : null;
  const via = isStrictResponseNumber(partC.c19_total_deductions) ? partC.c19_total_deductions : 0;
  const c80 = isStrictResponseNumber(partC.c1_section_80c) ? partC.c1_section_80c : 0;
  const nps = isStrictResponseNumber(partC.c2_section_80ccd_1b) ? partC.c2_section_80ccd_1b : 0;
  const d80 = isStrictResponseNumber(partC.c3_section_80d) ? partC.c3_section_80d : 0;

  if (gti === null) {
    setBanner(apiErrorAlertEl, 'Backend Gross Total Income is unavailable in the current draft.');
    return;
  }

  const tdsInForm16 = payload.form16_list.length === 1
    ? payload.form16_list[0].tds_deducted
    : (isStrictResponseNumber(currentDraft?.part_d_tax_computation?.d10_total_taxes_paid)
        ? currentDraft.part_d_tax_computation.d10_total_taxes_paid
        : payload.form16_list[0].tds_deducted);

  const cbdtPayload = {
    pan:                  payload.user_input.pan,
    aadhaar_number:       payload.user_input.aadhaar_number,
    bank_account_number:  payload.user_input.bank_account_number,
    bank_ifsc:            payload.user_input.bank_ifsc,
    gross_total_income:   gti,
    total_deductions_via: via,
    deduction_80c:        c80,
    deduction_80ccd_1b:   nps,
    deduction_80d:        d80,
    regime:               payload.user_input.regime,
    tds_claimed:          tdsInForm16,
    tds_in_26as:          payload.form26as.total_tds_deposited,
  };

  const reqId = ++activePipelineReqId;
  const wasCbdtBtnDisabled = runCbdtCheckBtn ? runCbdtCheckBtn.disabled : false;
  isPipelineInFlight = true;
  setBanner(apiErrorAlertEl, '');
  if (runCbdtCheckBtn) runCbdtCheckBtn.disabled = true;
  setPipelineLoadingUi(true, 'Running deterministic CBDT compliance checks…');

  try {
    const response = await apiAuthPost(ENDPOINTS.ITR_VALIDATE_CBDT, cbdtPayload, requestToken);
    const latestToken = getToken();
    if (sessionInvalidated || reqId !== activePipelineReqId) return;
    if (!latestToken || !hasValidJwtSession(latestToken)) {
      handleInvalidSession();
      return;
    }
    if (latestToken !== requestToken) {
      setBanner(apiErrorAlertEl, 'Your session changed during the request. Please try again.');
      return;
    }
    if (response.status === 401) {
      handleInvalidSession();
      return;
    }
    if (!response.ok) {
      setBanner(apiErrorAlertEl, resolveApiErrorMessage(response.status, response.data, 'CBDT validation'));
      return;
    }
    if (!isPlainObject(response.data) || typeof response.data.valid !== 'boolean') {
      setBanner(apiErrorAlertEl, 'An unexpected response was received from CBDT validation. Please try again.');
      return;
    }

    renderFlagsList(response.data.flags);
    if (response.data.valid) {
      if (interruptNoticeEl) interruptNoticeEl.hidden = true;
      setBanner(
        apiErrorAlertEl,
        'CBDT validation completed successfully. No blocking issues reported.',
        'success'
      );
      announceStatus('CBDT validation completed successfully. No blocking issues reported.');
    } else {
      const summaryText = typeof response.data.summary === 'string' && response.data.summary.trim()
        ? response.data.summary.trim()
        : 'Blocking errors detected.';
      if (interruptNoticeEl && interruptTitleEl && interruptMsgEl) {
        interruptTitleEl.textContent = 'CBDT Compliance Review: ';
        interruptMsgEl.textContent   = summaryText;
        interruptNoticeEl.hidden     = false;
      }
      setBanner(apiErrorAlertEl, summaryText, 'error');
      announceStatus(summaryText);
    }
  } catch (err) {
    const latestToken = getToken();
    if (sessionInvalidated || reqId !== activePipelineReqId) return;
    if (!latestToken || !hasValidJwtSession(latestToken)) {
      handleInvalidSession();
      return;
    }
    if (latestToken !== requestToken) {
      setBanner(apiErrorAlertEl, 'Your session changed during the request. Please try again.');
      return;
    }
    setBanner(
      apiErrorAlertEl,
      err instanceof NetworkError
        ? resolveApiErrorMessage('network', null)
        : 'Unexpected error while processing CBDT validation response.'
    );
  } finally {
    if (reqId === activePipelineReqId) {
      isPipelineInFlight = false;
      setPipelineLoadingUi(false);
      if (runCbdtCheckBtn) {
        runCbdtCheckBtn.disabled = sessionInvalidated ? true : wasCbdtBtnDisabled;
      }
    }
  }
}

// ══ Authenticated Binary/JSON File Download ══════════════════════
async function downloadAuthenticatedFile(endpoint, fallbackName, triggerBtn = null) {
  if (sessionInvalidated) return;
  const requestToken = ensureActiveTokenOrInvalidate();
  if (!requestToken) return;

  if (triggerBtn) triggerBtn.disabled = true;
  setBanner(apiErrorAlertEl, '');

  try {
    const res = await apiDownload(endpoint, requestToken, fallbackName);
    const latestToken = getToken();
    if (sessionInvalidated) return;
    if (!latestToken || !hasValidJwtSession(latestToken)) {
      handleInvalidSession();
      return;
    }
    if (latestToken !== requestToken) {
      setBanner(apiErrorAlertEl, 'Your session changed during the request. Please try again.');
      return;
    }

    if (res.status === 401) {
      handleInvalidSession();
      return;
    }

    if (!res.ok || !res.blob) {
      setBanner(apiErrorAlertEl, resolveApiErrorMessage(res.status, res.data, 'file download'));
      return;
    }

    const blobUrl = URL.createObjectURL(res.blob);
    const link    = document.createElement('a');
    link.href     = blobUrl;
    link.download = res.filename || fallbackName;
    link.style.display = 'none';
    document.body.appendChild(link);
    link.click();
    link.remove();
    setTimeout(() => URL.revokeObjectURL(blobUrl), 1000);
    announceStatus(`Downloaded ${link.download}.`);
  } catch (err) {
    const latestToken = getToken();
    if (sessionInvalidated) return;
    if (latestToken !== requestToken || !hasValidJwtSession(latestToken)) {
      if (!latestToken || !hasValidJwtSession(latestToken)) {
        handleInvalidSession();
      } else {
        setBanner(apiErrorAlertEl, 'Your session changed during the request. Please try again.');
      }
      return;
    }
    setBanner(
      apiErrorAlertEl,
      err instanceof NetworkError
        ? resolveApiErrorMessage('network', null)
        : 'Unable to download the requested file. Please try again.'
    );
  } finally {
    if (triggerBtn && !sessionInvalidated) triggerBtn.disabled = false;
  }
}

// ══ Explicit Confirmation & Application ITR Submission ═══════════
function updateSubmitButtonEnabled() {
  if (!submitItrBtn) return;
  const canSubmit =
    !sessionInvalidated &&
    !isPipelineInFlight &&
    !isSubmitInFlight &&
    currentPipelineStatus === 'complete' &&
    Boolean(currentDraft) &&
    Boolean(submitConfirmEl && submitConfirmEl.checked);

  submitItrBtn.disabled = !canSubmit;
  if (canSubmit) submitItrBtn.removeAttribute('aria-disabled');
  else submitItrBtn.setAttribute('aria-disabled', 'true');
}

async function handleItrSubmit() {
  if (isSubmitInFlight || isPipelineInFlight || sessionInvalidated) return;

  const requestToken = ensureActiveTokenOrInvalidate();
  if (!requestToken) return;

  if (!submitConfirmEl || !submitConfirmEl.checked) {
    setFieldError(
      submitConfirmEl,
      document.getElementById('itrSubmitConfirmError'),
      'Please confirm that you have reviewed the provisional draft and understand this creates an application record.'
    );
    updateSubmitButtonEnabled();
    return;
  }
  clearFieldError(submitConfirmEl, document.getElementById('itrSubmitConfirmError'));

  if (currentPipelineStatus !== 'complete' || !currentDraft) {
    setBanner(submitErrorAlertEl, 'A complete, non-interrupted ITR-1 draft is required before submitting.');
    return;
  }

  const partA = isPlainObject(currentDraft.part_a_general) ? currentDraft.part_a_general : {};
  const partB = isPlainObject(currentDraft.part_b_gross_total_income) ? currentDraft.part_b_gross_total_income : {};
  const partC = isPlainObject(currentDraft.part_c_deductions_and_taxable_income) ? currentDraft.part_c_deductions_and_taxable_income : {};
  const partD = isPlainObject(currentDraft.part_d_tax_computation) ? currentDraft.part_d_tax_computation : {};

  const ay = currentDraftMeta?.assessment_year || currentDraft.assessment_year;
  const fy = currentDraftMeta?.financial_year || DEFAULT_ITR_YEAR_PAIR.financial_year;
  const pan = typeof partA.pan === 'string' ? partA.pan.trim().toUpperCase() : '';
  const mode = verificationModeEl && VALID_VERIFICATION_MODES.has(verificationModeEl.value)
    ? verificationModeEl.value
    : 'aadhaar_otp';

  const gti        = partB.b_gross_total_income;
  const deductions = partC.c19_total_deductions;
  const taxable    = partC.c20_total_taxable_income;
  const taxPayable = partD.d5_total_tax_payable;
  const taxesPaid  = partD.d10_total_taxes_paid;
  const refundDue  = partD.d13_refund_due;
  const balPayable = partD.d14_balance_tax_payable;

  if (
    !PAN_REGEX.test(pan) ||
    !isStrictResponseNumber(gti) ||
    !isStrictResponseNumber(deductions) ||
    !isStrictResponseNumber(taxable) ||
    !isStrictResponseNumber(taxPayable) ||
    !isStrictResponseNumber(taxesPaid) ||
    !isStrictResponseNumber(refundDue) ||
    !isStrictResponseNumber(balPayable)
  ) {
    setBanner(submitErrorAlertEl, 'The current draft is missing required backend computation figures. Regenerate the draft and try again.');
    return;
  }

  const submitPayload = {
    assessment_year:    ay,
    financial_year:     fy,
    pan_number:         pan,
    itr_type:           'ITR-1',
    gross_total_income: gti,
    total_deductions:   deductions,
    taxable_income:     taxable,
    total_tax_payable:  taxPayable,
    taxes_paid:         taxesPaid,
    refund_or_payable:  refundDue > 0 ? refundDue : -balPayable,
    computation_payload: {
      pipeline_thread_id: currentThreadId,
      draft_itr1:         currentDraft,
    },
    verification_mode:  mode,
  };

  const reqId = ++activeSubmitReqId;
  isSubmitInFlight = true;
  setBanner(submitErrorAlertEl, '');
  if (submitItrBtn) setButtonLoading(submitItrBtn);
  updateSubmitButtonEnabled();

  try {
    const response = await apiAuthPost(ENDPOINTS.ITR_SUBMIT, submitPayload, requestToken);
    const latestToken = getToken();
    if (sessionInvalidated || reqId !== activeSubmitReqId) return;
    if (!latestToken || !hasValidJwtSession(latestToken)) {
      handleInvalidSession();
      return;
    }
    if (latestToken !== requestToken) {
      setBanner(submitErrorAlertEl, 'Your session changed during the request. Please try again.');
      return;
    }
    if (response.status === 401) {
      handleInvalidSession();
      return;
    }

    if (!response.ok || !isPlainObject(response.data) || !response.data.acknowledgement_number) {
      setBanner(submitErrorAlertEl, resolveApiErrorMessage(response.status, response.data, 'ITR submission'));
      return;
    }

    lastSubmittedFiling = response.data;
    if (receiptCardEl && receiptAckEl && receiptDetailsEl) {
      receiptAckEl.textContent = `Acknowledgement: ${response.data.acknowledgement_number}`;
      receiptDetailsEl.textContent =
        `Form ${response.data.itr_type} · AY ${response.data.assessment_year} · Status: ${response.data.filing_status} · Tax Payable: ${formatINR(response.data.total_tax_payable)} · Submitted: ${formatTimestamp(response.data.submission_timestamp)}`;
      receiptCardEl.hidden = false;
    }
    if (submitBoxEl) submitBoxEl.hidden = true;
    announceStatus(`Application ITR-1 filing recorded. Acknowledgement ${response.data.acknowledgement_number}.`);
    loadFilingsHistory();
  } catch (err) {
    const latestToken = getToken();
    if (sessionInvalidated || reqId !== activeSubmitReqId) return;
    if (!latestToken || !hasValidJwtSession(latestToken)) {
      handleInvalidSession();
      return;
    }
    if (latestToken !== requestToken) {
      setBanner(submitErrorAlertEl, 'Your session changed during the request. Please try again.');
      return;
    }
    setBanner(
      submitErrorAlertEl,
      err instanceof NetworkError
        ? resolveApiErrorMessage('network', null)
        : 'An unexpected error occurred while saving your application filing record.'
    );
  } finally {
    if (reqId === activeSubmitReqId) {
      isSubmitInFlight = false;
      if (submitItrBtn) clearButtonLoading(submitItrBtn);
      updateSubmitButtonEnabled();
    }
  }
}

// ══ Pipeline Sessions & Submitted Filings History ═════════════════
async function loadPipelineSessions(fromManualClick = false) {
  if (!sessionsStateEl || !sessionsListEl || sessionInvalidated || isSessionsInFlight) return;
  if (fromManualClick && sessionsRefreshCooldownTimerId !== null) return;
  const requestToken = ensureActiveTokenOrInvalidate();
  if (!requestToken) return;

  const reqId     = ++activeSessionsReqId;
  const startedAt = Date.now();
  const hasRenderedItems = !sessionsListEl.hidden && sessionsListEl.children.length > 0;
  isSessionsInFlight = true;
  if (refreshSessionsBtn) {
    refreshSessionsBtn.disabled    = true;
    refreshSessionsBtn.textContent = 'Refreshing…';
  }
  if (!hasRenderedItems) {
    sessionsStateEl.textContent = 'Loading pipeline sessions…';
    sessionsStateEl.hidden      = false;
    sessionsListEl.hidden       = true;
  }

  try {
    const res = await apiGet(ENDPOINTS.ITR_PIPELINE_SESSIONS, requestToken);
    const latestToken = getToken();
    if (sessionInvalidated || reqId !== activeSessionsReqId) return;
    if (!latestToken || !hasValidJwtSession(latestToken)) {
      handleInvalidSession();
      return;
    }
    if (latestToken !== requestToken) {
      sessionsStateEl.textContent = 'Your session changed during the request. Click Refresh to retry.';
      sessionsStateEl.hidden      = false;
      return;
    }

    if (res.status === 401) {
      handleInvalidSession();
      return;
    }

    if (!res.ok || !Array.isArray(res.data)) {
      sessionsStateEl.textContent = resolveApiErrorMessage(res.status, res.data, 'session history');
      sessionsStateEl.hidden      = false;
      return;
    }

    sessionsListEl.textContent = '';
    if (res.data.length === 0) {
      sessionsListEl.hidden       = true;
      sessionsStateEl.textContent = 'No ITR-1 pipeline sessions found yet.';
      sessionsStateEl.hidden      = false;
      return;
    }

    res.data.forEach((item) => {
      if (!isPlainObject(item) || !item.thread_id) return;
      const card = document.createElement('div');
      card.className = 'history-item';

      const top = document.createElement('div');
      top.className = 'history-item-top';

      const idSpan = document.createElement('span');
      idSpan.className   = 'history-item-id';
      idSpan.textContent = `Thread ${String(item.thread_id).slice(0, 12)}…`;

      const pill = document.createElement('span');
      const st = typeof item.status === 'string' ? item.status : 'neutral';
      pill.className   = `status-pill status-pill--${st}`;
      pill.textContent = st;

      top.appendChild(idSpan);
      top.appendChild(pill);
      card.appendChild(top);

      const meta = document.createElement('p');
      meta.className   = 'history-item-meta';
      meta.textContent = `Updated: ${formatTimestamp(item.updated_at)} · Loops: ${item.loop_count ?? 0}${item.has_draft ? ' · Draft available' : ''}`;
      card.appendChild(meta);

      const actions = document.createElement('div');
      actions.className = 'history-item-actions';

      const loadBtn = document.createElement('button');
      loadBtn.type        = 'button';
      loadBtn.className   = 'btn btn-outline btn-sm';
      loadBtn.textContent = 'View Draft / Status';
      loadBtn.addEventListener('click', () => loadPipelineSessionById(item.thread_id, loadBtn));
      actions.appendChild(loadBtn);

      if (item.has_draft) {
        const pdfBtn = document.createElement('button');
        pdfBtn.type        = 'button';
        pdfBtn.className   = 'btn btn-outline btn-sm';
        pdfBtn.textContent = 'PDF';
        pdfBtn.addEventListener('click', () => {
          downloadAuthenticatedFile(
            `${ENDPOINTS.ITR_PIPELINE_SESSIONS}/${encodeURIComponent(item.thread_id)}/download?format=pdf`,
            `ITR1_Draft_${String(item.thread_id).slice(0, 8)}.pdf`,
            pdfBtn
          );
        });
        actions.appendChild(pdfBtn);
      }

      card.appendChild(actions);
      sessionsListEl.appendChild(card);
    });

    sessionsStateEl.hidden = true;
    sessionsListEl.hidden  = false;
  } catch (err) {
    const latestToken = getToken();
    if (sessionInvalidated || reqId !== activeSessionsReqId) return;
    if (!latestToken || !hasValidJwtSession(latestToken)) {
      handleInvalidSession();
      return;
    }
    if (latestToken !== requestToken) {
      sessionsStateEl.textContent = 'Your session changed during the request. Click Refresh to retry.';
      sessionsStateEl.hidden      = false;
      return;
    }
    sessionsStateEl.textContent = err instanceof NetworkError
      ? resolveApiErrorMessage('network', null)
      : 'Unable to load pipeline sessions right now.';
    sessionsStateEl.hidden      = false;
  } finally {
    if (reqId === activeSessionsReqId) {
      isSessionsInFlight = false;
      if (refreshSessionsBtn) refreshSessionsBtn.textContent = 'Refresh';
      const remainingCooldown = fromManualClick ? Math.max(0, 400 - (Date.now() - startedAt)) : 0;
      if (!sessionInvalidated && remainingCooldown > 0 && refreshSessionsBtn) {
        refreshSessionsBtn.disabled = true;
        if (sessionsRefreshCooldownTimerId !== null) clearTimeout(sessionsRefreshCooldownTimerId);
        sessionsRefreshCooldownTimerId = setTimeout(() => {
          sessionsRefreshCooldownTimerId = null;
          if (refreshSessionsBtn && !sessionInvalidated && !isSessionsInFlight) {
            refreshSessionsBtn.disabled = false;
          }
        }, remainingCooldown);
      } else if (refreshSessionsBtn) {
        refreshSessionsBtn.disabled = sessionInvalidated || sessionsRefreshCooldownTimerId !== null;
      }
    }
  }
}

async function loadPipelineSessionById(threadId, triggerBtn = null) {
  if (isPipelineInFlight || isSubmitInFlight || sessionInvalidated) return;
  const requestToken = ensureActiveTokenOrInvalidate();
  if (!requestToken) return;

  const reqId = ++activePipelineReqId;
  isPipelineInFlight = true;
  if (receiptCardEl) receiptCardEl.hidden = true;
  if (triggerBtn) triggerBtn.disabled = true;
  setPipelineLoadingUi(true, 'Loading saved ITR-1 pipeline session…');

  try {
    const res = await apiGet(
      `${ENDPOINTS.ITR_PIPELINE_SESSIONS}/${encodeURIComponent(threadId)}`,
      requestToken
    );
    const latestToken = getToken();
    if (sessionInvalidated || reqId !== activePipelineReqId) return;
    if (!latestToken || !hasValidJwtSession(latestToken)) {
      handleInvalidSession();
      return;
    }
    if (latestToken !== requestToken) {
      setBanner(apiErrorAlertEl, 'Your session changed during the request. Please try again.');
      return;
    }

    if (res.status === 401) {
      handleInvalidSession();
      return;
    }

    if (!res.ok) {
      setBanner(apiErrorAlertEl, resolveApiErrorMessage(res.status, res.data, 'pipeline session'));
      return;
    }

    renderPipelineResponse(res.data, null, null);
    if (pipelinePanelEl && typeof pipelinePanelEl.scrollIntoView === 'function') {
      pipelinePanelEl.scrollIntoView({ behavior: 'smooth', block: 'start' });
    }
  } catch (err) {
    const latestToken = getToken();
    if (sessionInvalidated || reqId !== activePipelineReqId) return;
    if (latestToken !== requestToken || !hasValidJwtSession(latestToken)) {
      if (!latestToken || !hasValidJwtSession(latestToken)) {
        handleInvalidSession();
      } else {
        setBanner(apiErrorAlertEl, 'Your session changed during the request. Please try again.');
      }
      return;
    }
    setBanner(
      apiErrorAlertEl,
      err instanceof NetworkError
        ? resolveApiErrorMessage('network', null)
        : 'Unable to load the selected pipeline session.'
    );
  } finally {
    if (triggerBtn && !sessionInvalidated) triggerBtn.disabled = false;
    if (reqId === activePipelineReqId) {
      isPipelineInFlight = false;
      setPipelineLoadingUi(false);
    }
  }
}

async function loadFilingsHistory(fromManualClick = false) {
  if (!filingsStateEl || !filingsListEl || sessionInvalidated || isFilingsInFlight) return;
  if (fromManualClick && filingsRefreshCooldownTimerId !== null) return;
  const requestToken = ensureActiveTokenOrInvalidate();
  if (!requestToken) return;

  const reqId     = ++activeFilingsReqId;
  const startedAt = Date.now();
  const hasRenderedItems = !filingsListEl.hidden && filingsListEl.children.length > 0;
  isFilingsInFlight = true;
  if (refreshFilingsBtn) {
    refreshFilingsBtn.disabled    = true;
    refreshFilingsBtn.textContent = 'Refreshing…';
  }
  if (!hasRenderedItems) {
    filingsStateEl.textContent = 'Loading application ITR filings…';
    filingsStateEl.hidden      = false;
    filingsListEl.hidden       = true;
  }

  try {
    const res = await apiGet(ENDPOINTS.ITR_FILINGS, requestToken);
    const latestToken = getToken();
    if (sessionInvalidated || reqId !== activeFilingsReqId) return;
    if (!latestToken || !hasValidJwtSession(latestToken)) {
      handleInvalidSession();
      return;
    }
    if (latestToken !== requestToken) {
      filingsStateEl.textContent = 'Your session changed during the request. Click Refresh to retry.';
      filingsStateEl.hidden      = false;
      return;
    }

    if (res.status === 401) {
      handleInvalidSession();
      return;
    }

    if (!res.ok || !Array.isArray(res.data)) {
      filingsStateEl.textContent = resolveApiErrorMessage(res.status, res.data, 'filing history');
      filingsStateEl.hidden      = false;
      return;
    }

    filingsListEl.textContent = '';
    if (res.data.length === 0) {
      filingsListEl.hidden       = true;
      filingsStateEl.textContent = 'No application ITR filings recorded yet.';
      filingsStateEl.hidden      = false;
      return;
    }

    res.data.forEach((f) => {
      if (!isPlainObject(f)) return;
      const card = document.createElement('div');
      card.className = 'history-item';

      const top = document.createElement('div');
      top.className = 'history-item-top';

      const ackSpan = document.createElement('span');
      ackSpan.className   = 'history-item-id';
      ackSpan.textContent = f.acknowledgement_number || `Filing #${f.id}`;

      const pill = document.createElement('span');
      pill.className   = 'status-pill status-pill--complete';
      pill.textContent = f.filing_status || 'submitted';

      top.appendChild(ackSpan);
      top.appendChild(pill);
      card.appendChild(top);

      const meta = document.createElement('p');
      meta.className   = 'history-item-meta';
      meta.textContent =
        `${f.itr_type || 'ITR-1'} · AY ${f.assessment_year || '—'} · Tax: ${formatINR(f.total_tax_payable)} · Submitted: ${formatTimestamp(f.submission_timestamp)}`;
      card.appendChild(meta);

      if (f.id !== undefined && f.id !== null) {
        const actions = document.createElement('div');
        actions.className = 'history-item-actions';

        const pdfBtn = document.createElement('button');
        pdfBtn.type        = 'button';
        pdfBtn.className   = 'btn btn-outline btn-sm';
        pdfBtn.textContent = 'Receipt PDF';
        pdfBtn.addEventListener('click', () => {
          downloadAuthenticatedFile(
            `${ENDPOINTS.ITR_FILINGS}/${encodeURIComponent(f.id)}/receipt?format=pdf`,
            `ITR_Receipt_${f.acknowledgement_number || f.id}.pdf`,
            pdfBtn
          );
        });

        const jsonBtn = document.createElement('button');
        jsonBtn.type        = 'button';
        jsonBtn.className   = 'btn btn-outline btn-sm';
        jsonBtn.textContent = 'Receipt JSON';
        jsonBtn.addEventListener('click', () => {
          downloadAuthenticatedFile(
            `${ENDPOINTS.ITR_FILINGS}/${encodeURIComponent(f.id)}/receipt?format=json`,
            `ITR_Receipt_${f.acknowledgement_number || f.id}.json`,
            jsonBtn
          );
        });

        actions.appendChild(pdfBtn);
        actions.appendChild(jsonBtn);
        card.appendChild(actions);
      }

      filingsListEl.appendChild(card);
    });

    filingsStateEl.hidden = true;
    filingsListEl.hidden  = false;
  } catch (err) {
    const latestToken = getToken();
    if (sessionInvalidated || reqId !== activeFilingsReqId) return;
    if (!latestToken || !hasValidJwtSession(latestToken)) {
      handleInvalidSession();
      return;
    }
    if (latestToken !== requestToken) {
      filingsStateEl.textContent = 'Your session changed during the request. Click Refresh to retry.';
      filingsStateEl.hidden      = false;
      return;
    }
    filingsStateEl.textContent = err instanceof NetworkError
      ? resolveApiErrorMessage('network', null)
      : 'Unable to load application ITR filings right now.';
    filingsStateEl.hidden      = false;
  } finally {
    if (reqId === activeFilingsReqId) {
      isFilingsInFlight = false;
      if (refreshFilingsBtn) refreshFilingsBtn.textContent = 'Refresh';
      const remainingCooldown = fromManualClick ? Math.max(0, 400 - (Date.now() - startedAt)) : 0;
      if (!sessionInvalidated && remainingCooldown > 0 && refreshFilingsBtn) {
        refreshFilingsBtn.disabled = true;
        if (filingsRefreshCooldownTimerId !== null) clearTimeout(filingsRefreshCooldownTimerId);
        filingsRefreshCooldownTimerId = setTimeout(() => {
          filingsRefreshCooldownTimerId = null;
          if (refreshFilingsBtn && !sessionInvalidated && !isFilingsInFlight) {
            refreshFilingsBtn.disabled = false;
          }
        }, remainingCooldown);
      } else if (refreshFilingsBtn) {
        refreshFilingsBtn.disabled = sessionInvalidated || filingsRefreshCooldownTimerId !== null;
      }
    }
  }
}

// ══ Attach Event Listeners ═══════════════════════════════════════
function attachEventListeners() {
  if (dobEl) dobEl.max = getTodayIsoDate();

  const wireValidation = (el, errorId, validatorFn, markValidOnSuccess = true) => {
    if (!el) return;
    const errorEl = document.getElementById(errorId);
    const handler = () => {
      const check = validatorFn(el);
      if (!check.valid) {
        setFieldError(el, errorEl, check.error);
      } else {
        const shouldMark = markValidOnSuccess && (el.type === 'checkbox' ? el.checked : Boolean(el.value.trim()));
        clearFieldError(el, errorEl, shouldMark);
      }
      syncValidationBannerIfResolved();
      markDraftStaleIfInputsChanged();
    };
    el.addEventListener(el.type === 'checkbox' || el.tagName === 'SELECT' ? 'change' : 'input', handler);
    el.addEventListener('blur', handler);
  };

  wireValidation(fullNameEl, 'itrFullNameError', (el) => {
    const v = el.value.trim();
    return isRequired(v) && isValidName(v) && v.length <= 100
      ? { valid: true, error: '' }
      : { valid: false, error: 'Enter a valid full name (at least 2 letters).' };
  });
  wireValidation(userPanEl, 'itrUserPanError', (el) => validatePanValue(el, 'Taxpayer PAN'));
  wireValidation(dobEl, 'itrDateOfBirthError', validateRequiredDob);
  wireValidation(aadhaarEl, 'itrAadhaarError', validateOptionalAadhaar);
  wireValidation(contactEmailEl, 'itrContactEmailError', (el) => {
    const v = el.value.trim();
    return !v || isValidEmail(v)
      ? { valid: true, error: '' }
      : { valid: false, error: 'Enter a valid email address.' };
  });
  wireValidation(mobileEl, 'itrMobileError', (el) => {
    const v = el.value.trim();
    return !v || MOBILE_REGEX.test(v)
      ? { valid: true, error: '' }
      : { valid: false, error: 'Mobile number must be 10 digits.' };
  });
  wireValidation(bankAccountEl, 'itrBankAccountError', validateBankAccount);
  wireValidation(bankIfscEl, 'itrBankIfscError', validateIfsc);
  wireValidation(otherIncomeEl, 'itrOtherIncomeError', (el) => validateExplicitAmount(el, 'Other Income'));
  wireValidation(housingLoanEl, 'itrHousingLoanInterestError', (el) => validateExplicitAmount(el, 'Housing Loan Interest'));
  wireValidation(f26asPanEl, 'f26asPanError', (el) => validatePanValue(el, 'Form 26AS PAN'));
  wireValidation(f26asTdsEl, 'f26asTdsDepositedError', (el) => validateExplicitAmount(el, 'Total TDS Deposited'));
  wireValidation(f26asAdvanceEl, 'f26asAdvanceTaxError', (el) => validateExplicitAmount(el, 'Advance Tax Paid'));
  wireValidation(f26asSelfAssessEl, 'f26asSelfAssessmentError', (el) => validateExplicitAmount(el, 'Self-Assessment Tax Paid'));
  wireValidation(eligibilityEl, 'itrEligibilityError', (el) => (
    el.checked
      ? { valid: true, error: '' }
      : { valid: false, error: 'Confirm ITR-1 (Sahaj) eligibility before generating a draft.' }
  ), false);

  if (regimeEl) {
    regimeEl.addEventListener('change', () => markDraftStaleIfInputsChanged());
  }

  if (addForm16Btn) {
    addForm16Btn.addEventListener('click', () => {
      if (isPipelineInFlight || sessionInvalidated) return;
      addForm16Card();
      markDraftStaleIfInputsChanged();
    });
  }

  if (itrForm) {
    itrForm.addEventListener('submit', (e) => {
      e.preventDefault();
      handlePipelineAction('generate');
    });

    itrForm.addEventListener('reset', (e) => {
      if (isPipelineInFlight || isSubmitInFlight || sessionInvalidated) {
        e.preventDefault();
        return;
      }
      setTimeout(() => {
        if (assessmentYearEl) assessmentYearEl.value = DEFAULT_ITR_YEAR_PAIR.assessment_year;
        if (financialYearEl)  financialYearEl.value  = DEFAULT_ITR_YEAR_PAIR.financial_year;
        if (regimeEl)         regimeEl.value         = 'new';

        // Keep exactly 1 fresh Form 16 card
        if (form16ContainerEl) {
          form16ContainerEl.textContent = '';
          form16Counter = 0;
          addForm16Card();
        }

        itrForm.querySelectorAll('.is-invalid, .is-valid').forEach((el) => {
          el.classList.remove('is-invalid', 'is-valid');
          el.removeAttribute('aria-invalid');
        });
        itrForm.querySelectorAll('.field-error').forEach((el) => {
          el.textContent = '';
          el.classList.remove('is-visible');
        });

        currentThreadId           = null;
        currentPipelineStatus     = null;
        currentSessionInterrupted = false;
        currentDraft              = null;
        currentDraftMeta          = null;
        currentPayloadSnap        = null;

        setBanner(formValidationAlert, '');
        setBanner(apiErrorAlertEl, '');
        setBanner(submitErrorAlertEl, '');
        setStatusPill('Not Generated');
        if (pipelineMetaEl) pipelineMetaEl.textContent = 'Provisional draft generation output from /itr/pipeline/generate';
        if (interruptNoticeEl) interruptNoticeEl.hidden = true;
        updateResumeButtonState();
        if (flagsSectionEl)    flagsSectionEl.hidden    = true;
        if (draftContentEl)    draftContentEl.hidden    = true;
        syncCbdtSavedSessionNote(false);
        if (submitBoxEl)       submitBoxEl.hidden       = true;
        if (receiptCardEl)     receiptCardEl.hidden     = true;
        if (initialStateEl)    initialStateEl.hidden    = false;
        announceStatus('ITR-1 preparation form reset.');
      }, 0);
    });
  }

  if (resumePipelineBtn) {
    resumePipelineBtn.addEventListener('click', () => handlePipelineAction('resume'));
  }

  if (runCbdtCheckBtn) {
    runCbdtCheckBtn.addEventListener('click', handleRunCbdtCheck);
  }

  if (downloadDraftPdfBtn) {
    downloadDraftPdfBtn.addEventListener('click', () => {
      if (!currentThreadId) return;
      downloadAuthenticatedFile(
        `${ENDPOINTS.ITR_PIPELINE_SESSIONS}/${encodeURIComponent(currentThreadId)}/download?format=pdf`,
        `ITR1_Draft_${currentThreadId.slice(0, 8)}.pdf`,
        downloadDraftPdfBtn
      );
    });
  }

  if (downloadDraftJsonBtn) {
    downloadDraftJsonBtn.addEventListener('click', () => {
      if (!currentThreadId) return;
      downloadAuthenticatedFile(
        `${ENDPOINTS.ITR_PIPELINE_SESSIONS}/${encodeURIComponent(currentThreadId)}/download?format=json`,
        `ITR1_Draft_${currentThreadId.slice(0, 8)}.json`,
        downloadDraftJsonBtn
      );
    });
  }

  if (submitConfirmEl) {
    submitConfirmEl.addEventListener('change', () => {
      if (submitConfirmEl.checked) {
        clearFieldError(submitConfirmEl, document.getElementById('itrSubmitConfirmError'));
      }
      updateSubmitButtonEnabled();
    });
  }

  if (submitItrBtn) {
    submitItrBtn.addEventListener('click', handleItrSubmit);
  }

  if (downloadReceiptPdfBtn) {
    downloadReceiptPdfBtn.addEventListener('click', () => {
      if (!lastSubmittedFiling || !lastSubmittedFiling.id) return;
      downloadAuthenticatedFile(
        `${ENDPOINTS.ITR_FILINGS}/${encodeURIComponent(lastSubmittedFiling.id)}/receipt?format=pdf`,
        `ITR_Receipt_${lastSubmittedFiling.acknowledgement_number || lastSubmittedFiling.id}.pdf`,
        downloadReceiptPdfBtn
      );
    });
  }

  if (downloadReceiptJsonBtn) {
    downloadReceiptJsonBtn.addEventListener('click', () => {
      if (!lastSubmittedFiling || !lastSubmittedFiling.id) return;
      downloadAuthenticatedFile(
        `${ENDPOINTS.ITR_FILINGS}/${encodeURIComponent(lastSubmittedFiling.id)}/receipt?format=json`,
        `ITR_Receipt_${lastSubmittedFiling.acknowledgement_number || lastSubmittedFiling.id}.json`,
        downloadReceiptJsonBtn
      );
    });
  }

  if (refreshSessionsBtn) refreshSessionsBtn.addEventListener('click', () => loadPipelineSessions(true));
  if (refreshFilingsBtn)  refreshFilingsBtn.addEventListener('click', () => loadFilingsHistory(true));
}

// ══ Page Initialisation ══════════════════════════════════════════
const initialToken = getToken();
if (!initialToken || !hasValidJwtSession(initialToken)) {
  handleInvalidSession();
} else {
  const payload = decodeJwtPayload(initialToken);
  if (payload && typeof payload.email === 'string' && payload.email.trim() && userEmailEl) {
    userEmailEl.textContent = payload.email.trim();
  }
}

if (signOutBtn) {
  signOutBtn.addEventListener('click', () => {
    sessionInvalidated = true;
    activePipelineReqId++;
    activeSubmitReqId++;
    activeSessionsReqId++;
    activeFilingsReqId++;
    if (signOutTimerId !== null) {
      clearTimeout(signOutTimerId);
      signOutTimerId = null;
    }
    if (sessionsRefreshCooldownTimerId !== null) {
      clearTimeout(sessionsRefreshCooldownTimerId);
      sessionsRefreshCooldownTimerId = null;
    }
    if (filingsRefreshCooldownTimerId !== null) {
      clearTimeout(filingsRefreshCooldownTimerId);
      filingsRefreshCooldownTimerId = null;
    }
    signOutBtn.disabled    = true;
    signOutBtn.textContent = 'Signing out…';
    signOut();
  });
}

initYearSelectors();
addForm16Card();
attachEventListeners();
updateResumeButtonState();

if (!sessionInvalidated) {
  loadPipelineSessions();
  loadFilingsHistory();
}
