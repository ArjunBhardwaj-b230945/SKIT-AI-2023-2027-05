/**
 * TaxSathi – Tax Computation Module (Phase C, Steps 6.1–6.10)
 * ------------------------------------------------------------
 * Step 6.1:  Auth guard, sign-out handler, and computeTaxComparison() API connector.
 * Step 6.2:  Financial input form DOM references & TaxComputationRequest payload mapping.
 * Step 6.3:  Strict financial amount & optional DOB validation.
 * Step 6.4:  Centralized provisional year configuration (AY 2026-27 / FY 2025-26).
 * Step 6.5:  Authenticated form submission, in-flight locking, duplicate prevention.
 * Step 6.6:  Backend-driven dual-regime comparison and dynamic slab table rendering.
 * Step 6.7:  Initial, loading, success, snapshot-based stale-input, reset, and error states.
 * Step 6.8:  Strict 3-segment JWT validation, token-bound session checks, HTTP 401 sign-out.
 * Step 6.9:  Calculation-only consistency (no persistence calls or browser storage).
 * Step 6.10: Checkbox error mapping, strict response validation, safe exception handling.
 */

'use strict';

import { apiAuthPost, ENDPOINTS, NetworkError } from './api.js';
import { getToken, isLoggedIn, signOut } from './auth.js';

// ══ Auth guard ═══════════════════════════════════════════════════
if (!isLoggedIn()) {
  window.location.replace('login.html');
}

// ══ Centralized Tax Year Configuration (Step 6.4) ════════════════
/**
 * Provisional supported Assessment Year ↔ Financial Year pairs.
 * Update this single centralized list once the backend verifies rules
 * for FY 2025-26 / AY 2026-27 or confirms additional years.
 */
export const SUPPORTED_TAX_YEAR_PAIRS = Object.freeze([
  Object.freeze({
    assessment_year: '2026-27',
    financial_year:  '2025-26',
    ayLabel:         'AY 2026-27 (Provisional)',
    fyLabel:         'FY 2025-26 (Provisional)',
  }),
]);

export const DEFAULT_TAX_YEAR_PAIR = SUPPORTED_TAX_YEAR_PAIRS[0];

const VALID_RECOMMENDED_REGIMES = new Set([
  'New Regime (115BAC)',
  'Old Regime',
  'Either (Equal)',
]);

// ══ DOM references ═══════════════════════════════════════════════
const userEmailEl         = document.getElementById('taxUserEmail');
const signOutBtn          = document.getElementById('taxSignOutBtn');
const sessionNoticeEl     = document.getElementById('taxSessionNotice');
const formValidationAlert = document.getElementById('taxFormValidationAlert');
const taxForm             = document.getElementById('taxComputationForm');
const calculateTaxBtn     = document.getElementById('calculateTaxBtn');
const resetTaxFormBtn     = document.getElementById('resetTaxFormBtn');

const assessmentYearEl = document.getElementById('assessmentYear');
const financialYearEl  = document.getElementById('financialYear');
const dateOfBirthEl    = document.getElementById('dateOfBirth');

const isMetroCityEl              = document.getElementById('isMetroCity');
const parentsAreSeniorCitizensEl = document.getElementById('parentsAreSeniorCitizens');

const resultsSectionEl    = document.getElementById('taxResultsSection');
const resultsMetaEl       = document.getElementById('taxResultsMeta');
const statusAnnounceEl    = document.getElementById('taxStatusAnnouncement');
const initialStateEl      = document.getElementById('taxInitialState');
const loadingStateEl      = document.getElementById('taxLoadingState');
const apiErrorAlertEl     = document.getElementById('taxApiErrorAlert');
const resultContentEl     = document.getElementById('taxResultContent');

const DEFAULT_INITIAL_TEXT =
  'Enter your annual financial details above and select Calculate & Compare to view a provisional Old vs New tax regime breakdown.';
const STALE_INPUT_TEXT =
  'Financial inputs were modified after your last calculation. Select Calculate & Compare to compute updated provisional results.';

/**
 * Declarative map of all INR numeric fields grouped by backend payload section.
 * Excludes backend-calculated fields (standard_deduction, section_80tta_ttb)
 * and unsupported rental fields (gross_rent_received, municipal_taxes_paid).
 */
const NUMERIC_FIELD_GROUPS = {
  salary: [
    { key: 'gross_salary',         id: 'grossSalary',      errorId: 'grossSalaryError',      label: 'Gross Salary u/s 17(1)' },
    { key: 'perquisites_17_2',     id: 'perquisites172',   errorId: 'perquisites172Error',   label: 'Perquisites u/s 17(2)' },
    { key: 'profits_in_lieu_17_3', id: 'profitsInLieu173', errorId: 'profitsInLieu173Error', label: 'Profits in Lieu u/s 17(3)' },
    { key: 'hra_received',         id: 'hraReceived',      errorId: 'hraReceivedError',      label: 'HRA Received' },
    { key: 'actual_rent_paid',     id: 'actualRentPaid',   errorId: 'actualRentPaidError',   label: 'Actual Rent Paid' },
    { key: 'professional_tax',     id: 'professionalTax',  errorId: 'professionalTaxError',  label: 'Professional Tax' },
  ],
  house_property: [
    { key: 'housing_loan_interest', id: 'housingLoanInterest', errorId: 'housingLoanInterestError', label: 'Housing Loan Interest' },
  ],
  other_sources: [
    { key: 'savings_interest',       id: 'savingsInterest',      errorId: 'savingsInterestError',      label: 'Savings Interest' },
    { key: 'fixed_deposit_interest', id: 'fixedDepositInterest', errorId: 'fixedDepositInterestError', label: 'FD / RD Interest' },
    { key: 'dividend_income',        id: 'dividendIncome',       errorId: 'dividendIncomeError',       label: 'Dividend Income' },
    { key: 'other_income',           id: 'otherIncome',          errorId: 'otherIncomeError',          label: 'Other Taxable Income' },
  ],
  deductions: [
    { key: 'section_80c',             id: 'section80c',           errorId: 'section80cError',           label: 'Section 80C' },
    { key: 'section_80ccc',           id: 'section80ccc',         errorId: 'section80cccError',         label: 'Section 80CCC' },
    { key: 'section_80ccd_1',         id: 'section80ccd1',        errorId: 'section80ccd1Error',        label: 'Section 80CCD(1)' },
    { key: 'section_80ccd_1b',        id: 'section80ccd1b',       errorId: 'section80ccd1bError',       label: 'Section 80CCD(1B)' },
    { key: 'section_80d_self_family', id: 'section80dSelfFamily', errorId: 'section80dSelfFamilyError', label: 'Section 80D (Self & Family)' },
    { key: 'section_80d_parents',     id: 'section80dParents',    errorId: 'section80dParentsError',    label: 'Section 80D (Parents)' },
    { key: 'section_80e',             id: 'section80e',           errorId: 'section80eError',           label: 'Section 80E' },
    { key: 'section_80g',             id: 'section80g',           errorId: 'section80gError',           label: 'Section 80G' },
  ],
  taxes_paid: [
    { key: 'tds_salary',          id: 'tdsSalary',         errorId: 'tdsSalaryError',         label: 'TDS on Salary' },
    { key: 'tds_other',           id: 'tdsOther',          errorId: 'tdsOtherError',          label: 'TDS from Other Sources' },
    { key: 'advance_tax',         id: 'advanceTax',        errorId: 'advanceTaxError',        label: 'Advance Tax' },
    { key: 'self_assessment_tax', id: 'selfAssessmentTax', errorId: 'selfAssessmentTaxError', label: 'Self-Assessment Tax' },
  ],
};

/**
 * Maps backend HTTP 422 Pydantic `loc` paths to frontend field metadata,
 * including boolean checkboxes.
 */
const BACKEND_LOC_FIELD_MAP = (() => {
  const map = {
    'assessment_year': { id: 'assessmentYear', errorId: 'assessmentYearError', label: 'Assessment Year' },
    'financial_year':  { id: 'financialYear',  errorId: 'financialYearError',  label: 'Financial Year' },
    'date_of_birth':   { id: 'dateOfBirth',    errorId: 'dateOfBirthError',    label: 'Date of Birth' },
    'salary.is_metro_city':                   { id: 'isMetroCity',              errorId: 'isMetroCityError',              label: 'Metro City Status' },
    'deductions.parents_are_senior_citizens': { id: 'parentsAreSeniorCitizens', errorId: 'parentsAreSeniorCitizensError', label: 'Parents Senior Citizen Status' },
  };
  Object.entries(NUMERIC_FIELD_GROUPS).forEach(([section, fields]) => {
    fields.forEach((field) => {
      map[`${section}.${field.key}`] = field;
    });
  });
  return map;
})();

let signOutTimerId       = null;
let isComputing          = false;
let sessionInvalidated   = false;
let hasRenderedResults   = false;
let lastComputedSnapshot = null; // In-memory only; cleared on reset / invalidation
let activeRequestId      = 0;

// ══ JWT & Session Helpers (Step 6.8) ═════════════════════════════
/**
 * Safely decodes the payload of a JWT without trusting its signature.
 * Requires exactly three non-empty JWT segments (header.payload.signature).
 * Backend remains responsible for authoritative signature verification.
 *
 * @param {string} jwtToken
 * @returns {object|null}
 */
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

/**
 * Preliminary client-side check that the stored JWT carries a finite numeric
 * `exp` claim strictly in the future.
 *
 * @param {string|null} jwtToken
 * @returns {boolean}
 */
function hasValidJwtSession(jwtToken) {
  const payload = decodeJwtPayload(jwtToken);
  if (!payload || typeof payload.exp !== 'number' || !Number.isFinite(payload.exp)) {
    return false;
  }
  return payload.exp > Date.now() / 1000;
}

/**
 * Locks computation controls during session invalidation, clears displayed
 * results and snapshots, shows the session-expired notice, and schedules signOut() once.
 */
function handleInvalidSession(
  noticeMessage = 'Your session is missing, invalid, or expired. Redirecting to sign in…'
) {
  sessionInvalidated = true;
  activeRequestId++;
  isComputing = false;

  setComputationControlsDisabled(true);
  if (calculateTaxBtn) {
    calculateTaxBtn.classList.remove('is-loading');
    calculateTaxBtn.disabled = true;
    calculateTaxBtn.setAttribute('aria-disabled', 'true');
  }
  if (resetTaxFormBtn) {
    resetTaxFormBtn.disabled = true;
  }

  clearDisplayedResults(DEFAULT_INITIAL_TEXT);
  setLoadingUi(false);
  setApiErrorBanner('');

  if (sessionNoticeEl) {
    sessionNoticeEl.textContent = noticeMessage;
    sessionNoticeEl.classList.add('is-visible');
  }
  announceStatus(noticeMessage);

  if (signOutTimerId === null) {
    signOutTimerId = setTimeout(() => {
      signOut();
    }, 3000);
  }
}

// ══ UI State Helpers ═════════════════════════════════════════════
function announceStatus(message) {
  if (statusAnnounceEl) {
    statusAnnounceEl.textContent = message;
  }
}

function setComputationControlsDisabled(disabled) {
  if (!taxForm) return;
  const fieldsets = taxForm.querySelectorAll('fieldset');
  fieldsets.forEach((fs) => {
    fs.disabled = disabled;
  });
}

function setLoadingUi(loading) {
  if (resultsSectionEl) {
    resultsSectionEl.setAttribute('aria-busy', loading ? 'true' : 'false');
  }
  if (loadingStateEl) {
    loadingStateEl.hidden = !loading;
  }
  if (calculateTaxBtn) {
    calculateTaxBtn.classList.toggle('is-loading', loading);
    calculateTaxBtn.disabled = loading || sessionInvalidated;
    if (loading || sessionInvalidated) {
      calculateTaxBtn.setAttribute('aria-disabled', 'true');
    } else {
      calculateTaxBtn.removeAttribute('aria-disabled');
    }
  }
  if (resetTaxFormBtn) {
    resetTaxFormBtn.disabled = loading || sessionInvalidated;
  }
  setComputationControlsDisabled(loading || sessionInvalidated);
}

function setApiErrorBanner(message) {
  if (!apiErrorAlertEl) return;
  if (message) {
    apiErrorAlertEl.textContent = message;
    apiErrorAlertEl.classList.add('is-visible');
  } else {
    apiErrorAlertEl.textContent = '';
    apiErrorAlertEl.classList.remove('is-visible');
  }
}

function clearDisplayedResults(initialMessage = DEFAULT_INITIAL_TEXT) {
  hasRenderedResults = false;
  lastComputedSnapshot = null;
  if (resultContentEl) {
    resultContentEl.textContent = '';
    resultContentEl.hidden = true;
  }
  if (resultsMetaEl) {
    resultsMetaEl.textContent = 'Provisional development output from POST /tax/compute';
  }
  if (initialStateEl) {
    initialStateEl.textContent = initialMessage;
    initialStateEl.hidden = false;
  }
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
    if (markValid) {
      inputEl.classList.add('is-valid');
    } else {
      inputEl.classList.remove('is-valid');
    }
    inputEl.removeAttribute('aria-invalid');
  }
  if (errorEl) {
    errorEl.textContent = '';
    errorEl.classList.remove('is-visible');
  }
}

function setFormValidationBanner(message) {
  if (!formValidationAlert) return;
  if (message) {
    formValidationAlert.textContent = message;
    formValidationAlert.classList.add('is-visible');
  } else {
    formValidationAlert.textContent = '';
    formValidationAlert.classList.remove('is-visible');
  }
}

function syncValidationBannerIfResolved() {
  if (!taxForm || !formValidationAlert || !formValidationAlert.classList.contains('is-visible')) return;
  if (!taxForm.querySelector('.is-invalid')) {
    setFormValidationBanner('');
  }
}

function focusFirstInvalidField() {
  if (!taxForm) return;
  const firstInvalid = taxForm.querySelector('.is-invalid');
  if (firstInvalid && typeof firstInvalid.focus === 'function') {
    firstInvalid.focus();
    if (typeof firstInvalid.scrollIntoView === 'function') {
      firstInvalid.scrollIntoView({ behavior: 'smooth', block: 'center' });
    }
  }
}

// ══ Strict Number, Timestamp & Input Validation Helpers ══════════
/**
 * Strict response number check: requires an actual JS number and Number.isFinite().
 * Rejects numeric strings, null, undefined, booleans, NaN, and Infinity.
 * Preserves 0 and signed numbers.
 */
function isStrictResponseNumber(value) {
  return typeof value === 'number' && Number.isFinite(value);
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

/**
 * Parses and validates computed_at as a real ISO/date timestamp.
 * Returns null if missing, empty, or unparseable.
 */
function parseAndFormatComputedTimestamp(isoString) {
  if (typeof isoString !== 'string' || !isoString.trim()) return null;
  const timestampMs = Date.parse(isoString);
  if (!Number.isFinite(timestampMs)) return null;
  return new Date(timestampMs).toLocaleString('en-IN', {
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
  const y = String(now.getFullYear());
  const m = String(now.getMonth() + 1).padStart(2, '0');
  const d = String(now.getDate()).padStart(2, '0');
  return `${y}-${m}-${d}`;
}

export function validateFinancialInput(inputEl, label = 'Amount') {
  if (!inputEl) {
    return { valid: false, value: null, error: `${label} input element is missing.` };
  }

  if (inputEl.validity && inputEl.validity.badInput) {
    return { valid: false, value: null, error: `${label} must be a valid non-negative number.` };
  }

  const raw = typeof inputEl.value === 'string' ? inputEl.value.trim() : '';
  if (raw === '') {
    return { valid: true, value: 0, error: '' };
  }

  if (!/^-?(?:\d+(?:\.\d+)?|\.\d+)$/.test(raw)) {
    return { valid: false, value: null, error: `${label} must be a valid decimal amount (digits only).` };
  }

  const parsed = Number(raw);
  if (!Number.isFinite(parsed)) {
    return { valid: false, value: null, error: `${label} must be a finite numeric amount.` };
  }

  if (parsed < 0) {
    return { valid: false, value: null, error: `${label} cannot be negative.` };
  }

  return { valid: true, value: parsed, error: '' };
}

export function validateDateOfBirthInput(inputEl) {
  if (!inputEl) {
    return { valid: true, value: null, error: '' };
  }

  if (inputEl.validity && inputEl.validity.badInput) {
    return { valid: false, value: null, error: 'Enter a valid calendar date in YYYY-MM-DD format.' };
  }

  const raw = typeof inputEl.value === 'string' ? inputEl.value.trim() : '';
  if (raw === '') {
    return { valid: true, value: null, error: '' };
  }

  const match = raw.match(/^(\d{4})-(\d{2})-(\d{2})$/);
  if (!match) {
    return { valid: false, value: null, error: 'Date of Birth must use YYYY-MM-DD format.' };
  }

  const year  = Number(match[1]);
  const month = Number(match[2]);
  const day   = Number(match[3]);

  const utcDate = new Date(Date.UTC(year, month - 1, day));
  const isRealCalendarDate =
    utcDate.getUTCFullYear() === year &&
    utcDate.getUTCMonth() + 1 === month &&
    utcDate.getUTCDate() === day;

  if (!isRealCalendarDate) {
    return { valid: false, value: null, error: 'Date of Birth is not a valid calendar date.' };
  }

  if (raw > getTodayIsoDate()) {
    return { valid: false, value: null, error: 'Date of Birth cannot be a future date.' };
  }

  return { valid: true, value: raw, error: '' };
}

export function validateTaxYearPair(assessmentYear, financialYear) {
  const matched = SUPPORTED_TAX_YEAR_PAIRS.some(
    (pair) => pair.assessment_year === assessmentYear && pair.financial_year === financialYear
  );
  if (!matched) {
    return {
      valid: false,
      error: 'Selected Assessment Year and Financial Year do not match a supported provisional pair.',
    };
  }
  return { valid: true, error: '' };
}

// ══ In-Memory Form Snapshot for Stale-Result Detection ═══════════
/**
 * Captures a deterministic, memory-only snapshot of current form values.
 * Focusing/blurring an unchanged input produces an identical snapshot and
 * will NOT invalidate displayed results.
 */
function getCurrentFormSnapshot() {
  const numericValues = {};
  Object.values(NUMERIC_FIELD_GROUPS).forEach((fields) => {
    fields.forEach(({ id, label }) => {
      const inputEl = document.getElementById(id);
      const check   = validateFinancialInput(inputEl, label);
      if (check.valid) {
        numericValues[id] = check.value;
      } else {
        const raw = inputEl && typeof inputEl.value === 'string' ? inputEl.value.trim() : '';
        numericValues[id] = inputEl && inputEl.validity && inputEl.validity.badInput
          ? '__BAD_INPUT__'
          : `__INVALID__:${raw}`;
      }
    });
  });

  const dobCheck = validateDateOfBirthInput(dateOfBirthEl);
  const dobState = dobCheck.valid
    ? dobCheck.value
    : (dateOfBirthEl && dateOfBirthEl.validity && dateOfBirthEl.validity.badInput
        ? '__BAD_DOB__'
        : `__INVALID_DOB__:${dateOfBirthEl ? dateOfBirthEl.value.trim() : ''}`);

  return JSON.stringify({
    ay:             assessmentYearEl ? assessmentYearEl.value.trim() : '',
    fy:             financialYearEl ? financialYearEl.value.trim() : '',
    dob:            dobState,
    isMetro:        Boolean(isMetroCityEl && isMetroCityEl.checked),
    parentsSenior:  Boolean(parentsAreSeniorCitizensEl && parentsAreSeniorCitizensEl.checked),
    numericValues,
  });
}

function checkAndHandleStaleResults() {
  if (!hasRenderedResults || lastComputedSnapshot === null) return;
  if (getCurrentFormSnapshot() !== lastComputedSnapshot) {
    clearDisplayedResults(STALE_INPUT_TEXT);
    announceStatus(STALE_INPUT_TEXT);
  }
}

// ══ Year selector initialisation & sync ══════════════════════════
function initTaxYearSelectors() {
  if (!assessmentYearEl || !financialYearEl) return;

  assessmentYearEl.textContent = '';
  financialYearEl.textContent  = '';

  SUPPORTED_TAX_YEAR_PAIRS.forEach((pair) => {
    const ayOpt = document.createElement('option');
    ayOpt.value       = pair.assessment_year;
    ayOpt.textContent = pair.ayLabel;
    assessmentYearEl.appendChild(ayOpt);

    const fyOpt = document.createElement('option');
    fyOpt.value       = pair.financial_year;
    fyOpt.textContent = pair.fyLabel;
    financialYearEl.appendChild(fyOpt);
  });

  assessmentYearEl.value = DEFAULT_TAX_YEAR_PAIR.assessment_year;
  financialYearEl.value  = DEFAULT_TAX_YEAR_PAIR.financial_year;

  assessmentYearEl.addEventListener('change', () => {
    const matched = SUPPORTED_TAX_YEAR_PAIRS.find(
      (pair) => pair.assessment_year === assessmentYearEl.value
    );
    if (matched) {
      financialYearEl.value = matched.financial_year;
    }
    validateYearFieldsInUi();
    syncValidationBannerIfResolved();
    checkAndHandleStaleResults();
  });

  financialYearEl.addEventListener('change', () => {
    const matched = SUPPORTED_TAX_YEAR_PAIRS.find(
      (pair) => pair.financial_year === financialYearEl.value
    );
    if (matched) {
      assessmentYearEl.value = matched.assessment_year;
    }
    validateYearFieldsInUi();
    syncValidationBannerIfResolved();
    checkAndHandleStaleResults();
  });
}

function validateYearFieldsInUi() {
  const ayErrorEl = document.getElementById('assessmentYearError');
  const fyErrorEl = document.getElementById('financialYearError');
  const ay = assessmentYearEl ? assessmentYearEl.value : '';
  const fy = financialYearEl ? financialYearEl.value : '';
  const result = validateTaxYearPair(ay, fy);

  if (!result.valid) {
    setFieldError(assessmentYearEl, ayErrorEl, result.error);
    setFieldError(financialYearEl, fyErrorEl, result.error);
  } else {
    clearFieldError(assessmentYearEl, ayErrorEl, true);
    clearFieldError(financialYearEl, fyErrorEl, true);
  }
  return result.valid;
}

// ══ Form Validation & Payload Mapping (Steps 6.2–6.4) ════════════
export function validateTaxComputationForm() {
  const errors = {};

  const ay = assessmentYearEl ? assessmentYearEl.value.trim() : '';
  const fy = financialYearEl ? financialYearEl.value.trim() : '';
  const ayErrorEl = document.getElementById('assessmentYearError');
  const fyErrorEl = document.getElementById('financialYearError');
  const yearCheck = validateTaxYearPair(ay, fy);

  if (!yearCheck.valid) {
    errors.assessment_year = yearCheck.error;
    errors.financial_year  = yearCheck.error;
    setFieldError(assessmentYearEl, ayErrorEl, yearCheck.error);
    setFieldError(financialYearEl, fyErrorEl, yearCheck.error);
  } else {
    clearFieldError(assessmentYearEl, ayErrorEl, true);
    clearFieldError(financialYearEl, fyErrorEl, true);
  }

  const dobErrorEl = document.getElementById('dateOfBirthError');
  const dobCheck   = validateDateOfBirthInput(dateOfBirthEl);
  if (!dobCheck.valid) {
    errors.date_of_birth = dobCheck.error;
    setFieldError(dateOfBirthEl, dobErrorEl, dobCheck.error);
  } else {
    clearFieldError(dateOfBirthEl, dobErrorEl, dobCheck.value !== null);
  }

  // Clear any prior server-mapped checkbox errors on fresh local validation
  clearFieldError(isMetroCityEl, document.getElementById('isMetroCityError'));
  clearFieldError(parentsAreSeniorCitizensEl, document.getElementById('parentsAreSeniorCitizensError'));

  const numericSections = {
    salary:         {},
    house_property: {},
    other_sources:  {},
    deductions:     {},
    taxes_paid:     {},
  };

  Object.entries(NUMERIC_FIELD_GROUPS).forEach(([sectionName, fields]) => {
    fields.forEach(({ key, id, errorId, label }) => {
      const inputEl = document.getElementById(id);
      const errorEl = document.getElementById(errorId);
      const check   = validateFinancialInput(inputEl, label);

      if (!check.valid) {
        errors[key] = check.error;
        setFieldError(inputEl, errorEl, check.error);
      } else {
        const hasExplicitValue = Boolean(inputEl && inputEl.value.trim() !== '');
        clearFieldError(inputEl, errorEl, hasExplicitValue);
        numericSections[sectionName][key] = check.value;
      }
    });
  });

  const isValid = Object.keys(errors).length === 0;
  if (!isValid) {
    setFormValidationBanner('Please correct the highlighted fields before calculating.');
    return { isValid: false, errors, payload: null };
  }

  setFormValidationBanner('');

  const payload = {
    assessment_year: ay,
    financial_year:  fy,
    date_of_birth:   dobCheck.value,
    salary: {
      gross_salary:         numericSections.salary.gross_salary,
      perquisites_17_2:     numericSections.salary.perquisites_17_2,
      profits_in_lieu_17_3: numericSections.salary.profits_in_lieu_17_3,
      hra_received:         numericSections.salary.hra_received,
      actual_rent_paid:     numericSections.salary.actual_rent_paid,
      is_metro_city:        Boolean(isMetroCityEl && isMetroCityEl.checked),
      professional_tax:     numericSections.salary.professional_tax,
    },
    house_property: {
      housing_loan_interest: numericSections.house_property.housing_loan_interest,
    },
    other_sources: {
      savings_interest:       numericSections.other_sources.savings_interest,
      fixed_deposit_interest: numericSections.other_sources.fixed_deposit_interest,
      dividend_income:        numericSections.other_sources.dividend_income,
      other_income:           numericSections.other_sources.other_income,
    },
    deductions: {
      section_80c:                 numericSections.deductions.section_80c,
      section_80ccc:               numericSections.deductions.section_80ccc,
      section_80ccd_1:             numericSections.deductions.section_80ccd_1,
      section_80ccd_1b:            numericSections.deductions.section_80ccd_1b,
      section_80d_self_family:     numericSections.deductions.section_80d_self_family,
      section_80d_parents:         numericSections.deductions.section_80d_parents,
      parents_are_senior_citizens: Boolean(parentsAreSeniorCitizensEl && parentsAreSeniorCitizensEl.checked),
      section_80e:                 numericSections.deductions.section_80e,
      section_80g:                 numericSections.deductions.section_80g,
    },
    taxes_paid: {
      tds_salary:          numericSections.taxes_paid.tds_salary,
      tds_other:           numericSections.taxes_paid.tds_other,
      advance_tax:         numericSections.taxes_paid.advance_tax,
      self_assessment_tax: numericSections.taxes_paid.self_assessment_tax,
    },
  };

  return { isValid: true, errors: {}, payload };
}

export function buildTaxComputationPayload() {
  const { isValid, payload } = validateTaxComputationForm();
  return isValid ? payload : null;
}

// ══ Response Validation & Result Rendering (Step 6.6 + Fixes) ════
function isPlainObject(val) {
  return Boolean(val) && typeof val === 'object' && !Array.isArray(val);
}

function isValidRegimeResult(regime) {
  if (!isPlainObject(regime)) return false;
  if (typeof regime.regime_name !== 'string' || !regime.regime_name.trim()) return false;
  if (typeof regime.is_refund !== 'boolean') return false;
  if (!Array.isArray(regime.slab_breakdown)) return false;

  const numericKeys = [
    'gross_total_income',
    'standard_deduction',
    'hra_exemption',
    'loss_from_house_property',
    'total_deductions_chapter_via',
    'net_taxable_income',
    'gross_tax_liability',
    'rebate_87a',
    'marginal_relief',
    'tax_after_rebate',
    'health_and_education_cess',
    'total_tax_payable',
    'total_taxes_paid',
    'balance_payable_or_refund',
  ];

  for (const key of numericKeys) {
    if (!isStrictResponseNumber(regime[key])) return false;
  }

  for (const slab of regime.slab_breakdown) {
    if (!isPlainObject(slab)) return false;
    if (typeof slab.slab_name !== 'string' || !slab.slab_name.trim()) return false;
    if (!isStrictResponseNumber(slab.taxable_in_slab)) return false;
    if (!isStrictResponseNumber(slab.rate_percentage)) return false;
    if (!isStrictResponseNumber(slab.tax_amount)) return false;
  }

  return true;
}

/**
 * Validates the backend TaxComputationResponse contract strictly:
 *   - Valid, parseable computed_at timestamp
 *   - Strict JS finite numbers (no numeric strings / null / NaN / Infinity)
 *   - Matching assessment_year and financial_year against submitted payload
 */
function validateTaxComputationResponse(data, expectedPayload) {
  if (!isPlainObject(data)) return { valid: false, reason: 'malformed' };
  if (typeof data.assessment_year !== 'string' || !data.assessment_year.trim()) {
    return { valid: false, reason: 'malformed' };
  }
  if (typeof data.financial_year !== 'string' || !data.financial_year.trim()) {
    return { valid: false, reason: 'malformed' };
  }
  if (
    expectedPayload &&
    (data.assessment_year !== expectedPayload.assessment_year ||
     data.financial_year !== expectedPayload.financial_year)
  ) {
    return { valid: false, reason: 'year_mismatch' };
  }
  if (parseAndFormatComputedTimestamp(data.computed_at) === null) {
    return { valid: false, reason: 'malformed' };
  }
  if (!VALID_RECOMMENDED_REGIMES.has(data.recommended_regime)) {
    return { valid: false, reason: 'malformed' };
  }
  if (!isStrictResponseNumber(data.tax_savings_with_recommended)) {
    return { valid: false, reason: 'malformed' };
  }
  if (typeof data.summary !== 'string') {
    return { valid: false, reason: 'malformed' };
  }
  if (!isValidRegimeResult(data.new_regime) || !isValidRegimeResult(data.old_regime)) {
    return { valid: false, reason: 'malformed' };
  }
  return { valid: true, reason: null };
}

/**
 * Renders backend summary text safely using DOM text nodes and <strong>
 * for **bold** markers, avoiding innerHTML on untrusted backend strings.
 */
function appendFormattedSummaryText(container, summaryText) {
  const parts = summaryText.split(/(\*\*[^*]+\*\*)/g);
  parts.forEach((part) => {
    if (part.startsWith('**') && part.endsWith('**') && part.length > 4) {
      const strong = document.createElement('strong');
      strong.textContent = part.slice(2, -2);
      container.appendChild(strong);
    } else if (part) {
      container.appendChild(document.createTextNode(part));
    }
  });
}

function buildBreakdownRow(label, valueText, highlight = false) {
  const row = document.createElement('div');
  row.className = highlight
    ? 'regime-breakdown-row regime-breakdown-row--highlight'
    : 'regime-breakdown-row';

  const labelEl = document.createElement('span');
  labelEl.className   = 'regime-breakdown-label';
  labelEl.textContent = label;

  const valueEl = document.createElement('span');
  valueEl.className   = 'regime-breakdown-value';
  valueEl.textContent = valueText;

  row.appendChild(labelEl);
  row.appendChild(valueEl);
  return row;
}

function buildRegimeCard(regime, isRecommended) {
  const card = document.createElement('article');
  card.className = isRecommended
    ? 'regime-card regime-card--recommended'
    : 'regime-card';

  // Header
  const header = document.createElement('div');
  header.className = 'regime-card-header';

  const title = document.createElement('h3');
  title.className   = 'regime-card-title';
  title.textContent = regime.regime_name;
  header.appendChild(title);

  if (isRecommended) {
    const badge = document.createElement('span');
    badge.className   = 'badge badge-primary';
    badge.textContent = 'Lower Computed Tax (Provisional)';
    header.appendChild(badge);
  }
  card.appendChild(header);

  // Outcome banner (balance_payable_or_refund + is_refund)
  const balanceNum = regime.balance_payable_or_refund;
  const outcomeBanner = document.createElement('div');
  const outcomeLabel  = document.createElement('span');
  outcomeLabel.className = 'regime-outcome-label';
  const outcomeAmount = document.createElement('span');
  outcomeAmount.className = 'regime-outcome-amount';

  if (balanceNum === 0) {
    outcomeBanner.className   = 'regime-outcome-banner regime-outcome-banner--settled';
    outcomeLabel.textContent  = 'Estimated Balance';
    outcomeAmount.textContent = 'No Outstanding Tax or Refund (₹0)';
  } else if (regime.is_refund) {
    outcomeBanner.className   = 'regime-outcome-banner regime-outcome-banner--refund';
    outcomeLabel.textContent  = 'Estimated Refund (Provisional)';
    outcomeAmount.textContent = formatINR(balanceNum);
  } else {
    outcomeBanner.className   = 'regime-outcome-banner regime-outcome-banner--payable';
    outcomeLabel.textContent  = 'Estimated Outstanding Tax (Provisional)';
    outcomeAmount.textContent = formatINR(balanceNum);
  }

  outcomeBanner.appendChild(outcomeLabel);
  outcomeBanner.appendChild(outcomeAmount);
  card.appendChild(outcomeBanner);

  // Detailed income, deduction, and tax breakdown
  const list = document.createElement('div');
  list.className = 'regime-breakdown-list';
  list.appendChild(buildBreakdownRow('Backend-Reported Gross Total Income', formatINR(regime.gross_total_income), true));
  list.appendChild(buildBreakdownRow('Standard Deduction', formatINR(regime.standard_deduction)));
  list.appendChild(buildBreakdownRow('HRA Exemption', formatINR(regime.hra_exemption)));
  list.appendChild(buildBreakdownRow('House Property Loss (Backend Value)', formatINR(regime.loss_from_house_property)));
  list.appendChild(buildBreakdownRow('Chapter VI-A Deductions', formatINR(regime.total_deductions_chapter_via)));
  list.appendChild(buildBreakdownRow('Net Taxable Income', formatINR(regime.net_taxable_income), true));
  list.appendChild(buildBreakdownRow('Gross Tax Liability', formatINR(regime.gross_tax_liability)));
  list.appendChild(buildBreakdownRow('Rebate u/s 87A', formatINR(regime.rebate_87a)));
  list.appendChild(buildBreakdownRow('Marginal Relief', formatINR(regime.marginal_relief)));
  list.appendChild(buildBreakdownRow('Tax After Rebate', formatINR(regime.tax_after_rebate)));
  list.appendChild(buildBreakdownRow('Health & Education Cess', formatINR(regime.health_and_education_cess)));
  list.appendChild(buildBreakdownRow('Total Tax Payable', formatINR(regime.total_tax_payable), true));
  list.appendChild(buildBreakdownRow('Total Taxes Paid', formatINR(regime.total_taxes_paid)));
  card.appendChild(list);

  // Dynamic tax slab breakdown table
  const slabSection = document.createElement('div');
  slabSection.className = 'slab-section';

  const slabHeading = document.createElement('h4');
  slabHeading.className   = 'slab-section-title';
  slabHeading.textContent = 'Dynamic Tax Slab Breakdown';
  slabSection.appendChild(slabHeading);

  const tableWrap = document.createElement('div');
  tableWrap.className = 'slab-table-wrap';

  const table = document.createElement('table');
  table.className = 'slab-table';
  table.setAttribute('aria-label', `${regime.regime_name} tax slab breakdown`);

  const thead = document.createElement('thead');
  const headRow = document.createElement('tr');
  ['Slab', 'Taxable Amount', 'Rate', 'Tax'].forEach((colLabel) => {
    const th = document.createElement('th');
    th.scope       = 'col';
    th.textContent = colLabel;
    headRow.appendChild(th);
  });
  thead.appendChild(headRow);
  table.appendChild(thead);

  const tbody = document.createElement('tbody');
  if (regime.slab_breakdown.length === 0) {
    const emptyRow = document.createElement('tr');
    const emptyCell = document.createElement('td');
    emptyCell.colSpan     = 4;
    emptyCell.textContent = 'No slab breakdown entries returned.';
    emptyRow.appendChild(emptyCell);
    tbody.appendChild(emptyRow);
  } else {
    regime.slab_breakdown.forEach((slab) => {
      const tr = document.createElement('tr');

      const nameTd = document.createElement('td');
      nameTd.textContent = slab.slab_name;

      const taxableTd = document.createElement('td');
      taxableTd.textContent = formatINR(slab.taxable_in_slab);

      const rateTd = document.createElement('td');
      rateTd.textContent = `${slab.rate_percentage}%`;

      const taxTd = document.createElement('td');
      taxTd.textContent = formatINR(slab.tax_amount);

      tr.appendChild(nameTd);
      tr.appendChild(taxableTd);
      tr.appendChild(rateTd);
      tr.appendChild(taxTd);
      tbody.appendChild(tr);
    });
  }
  table.appendChild(tbody);
  tableWrap.appendChild(table);
  slabSection.appendChild(tableWrap);
  card.appendChild(slabSection);

  return card;
}

function renderTaxComputationResults(data, requestSnapshot) {
  if (!resultContentEl) return;

  resultContentEl.textContent = '';

  const formattedTimestamp = parseAndFormatComputedTimestamp(data.computed_at);
  if (resultsMetaEl) {
    resultsMetaEl.textContent = [
      `AY ${data.assessment_year}`,
      `FY ${data.financial_year}`,
      'Provisional backend-reported estimate',
      `Computed ${formattedTimestamp}`,
    ].join(' · ');
  }

  // 1. Recommendation & savings summary card
  const recCard = document.createElement('div');
  recCard.className = 'tax-recommendation-card';

  const recTop = document.createElement('div');
  recTop.className = 'tax-recommendation-top';

  const recLeft = document.createElement('div');
  const recLabel = document.createElement('div');
  recLabel.className   = 'tax-recommendation-label';
  recLabel.textContent = 'Backend Regime Comparison Outcome (Provisional)';

  const recTitle = document.createElement('div');
  recTitle.className = 'tax-recommendation-regime';
  recTitle.textContent = data.recommended_regime === 'Either (Equal)'
    ? 'Either Regime (Equal Computed Tax)'
    : data.recommended_regime;

  recLeft.appendChild(recLabel);
  recLeft.appendChild(recTitle);

  const savingsBox = document.createElement('div');
  savingsBox.className = 'tax-savings-box';
  const savingsLabel = document.createElement('div');
  savingsLabel.className   = 'tax-savings-label';
  savingsLabel.textContent = 'Backend-Reported Tax Difference';
  const savingsVal = document.createElement('div');
  savingsVal.className   = 'tax-savings-value';
  savingsVal.textContent = formatINR(data.tax_savings_with_recommended);
  savingsBox.appendChild(savingsLabel);
  savingsBox.appendChild(savingsVal);

  recTop.appendChild(recLeft);
  recTop.appendChild(savingsBox);
  recCard.appendChild(recTop);

  if (data.summary.trim()) {
    const summaryP = document.createElement('p');
    summaryP.className = 'tax-summary-text';
    appendFormattedSummaryText(summaryP, data.summary.trim());
    recCard.appendChild(summaryP);
  }

  const disclaimerP = document.createElement('p');
  disclaimerP.className   = 'tax-disclaimer-text';
  disclaimerP.textContent =
    'Provisional backend-reported estimate only — tax rules remain pending backend verification. This comparison is not verified statutory tax calculation or financial advice, and no tax record has been saved.';
  recCard.appendChild(disclaimerP);

  resultContentEl.appendChild(recCard);

  // 2. Side-by-side Old vs New regime cards
  const grid = document.createElement('div');
  grid.className = 'regime-comparison-grid';

  const isNewRec = data.recommended_regime === 'New Regime (115BAC)';
  const isOldRec = data.recommended_regime === 'Old Regime';

  grid.appendChild(buildRegimeCard(data.new_regime, isNewRec));
  grid.appendChild(buildRegimeCard(data.old_regime, isOldRec));

  resultContentEl.appendChild(grid);

  if (initialStateEl) initialStateEl.hidden = true;
  setApiErrorBanner('');
  resultContentEl.hidden = false;
  hasRenderedResults   = true;
  lastComputedSnapshot = requestSnapshot;

  announceStatus('Provisional tax computation results updated.');
}

// ══ Error Mapping (Step 6.7) ═════════════════════════════════════
function applyBackendValidationErrors(data) {
  if (!data || !Array.isArray(data.detail)) {
    return false;
  }

  let mappedCount = 0;

  data.detail.forEach((item) => {
    if (!isPlainObject(item) || !Array.isArray(item.loc)) return;

    const cleanLoc = item.loc
      .filter((part) => typeof part === 'string' && part !== 'body')
      .join('.');

    const meta = BACKEND_LOC_FIELD_MAP[cleanLoc];
    if (!meta) return;

    const inputEl = document.getElementById(meta.id);
    const errorEl = meta.errorId ? document.getElementById(meta.errorId) : null;
    if (!inputEl) return;

    setFieldError(inputEl, errorEl, `Please enter a valid value for ${meta.label}.`);
    mappedCount++;
  });

  if (mappedCount > 0) {
    setFormValidationBanner('The server could not accept one or more highlighted fields. Please review and try again.');
    return true;
  }

  return false;
}

function resolveComputationErrorMessage(status, data) {
  if (status === 'network') {
    return 'Unable to reach the tax computation server. Please check your connection and try again.';
  }
  if (typeof status === 'number' && status >= 500 && status <= 599) {
    return 'The tax computation service is temporarily unavailable. Please try again later.';
  }
  switch (status) {
    case 400:
      return 'The computation request could not be processed. Please review your entered values and try again.';
    case 403:
      return 'You do not have permission to perform tax computation with this account.';
    case 422: {
      const mapped = applyBackendValidationErrors(data);
      return mapped
        ? 'Some submitted fields were rejected by validation. Please review the highlighted inputs.'
        : 'Some submitted values were not accepted by the server. Please review your inputs and try again.';
    }
    case 429:
      return 'Too many computation requests. Please wait a moment and try again.';
    default:
      return 'An unexpected error occurred while calculating taxes. Please try again.';
  }
}

// ══ Live Field & Form Event Listeners ════════════════════════════
function attachFieldListeners() {
  if (dateOfBirthEl) {
    dateOfBirthEl.max = getTodayIsoDate();

    const handleDobEvent = () => {
      const dobErrorEl = document.getElementById('dateOfBirthError');
      const check = validateDateOfBirthInput(dateOfBirthEl);
      if (!check.valid) {
        setFieldError(dateOfBirthEl, dobErrorEl, check.error);
      } else {
        clearFieldError(dateOfBirthEl, dobErrorEl, check.value !== null);
      }
      syncValidationBannerIfResolved();
      checkAndHandleStaleResults();
    };

    dateOfBirthEl.addEventListener('input', handleDobEvent);
    dateOfBirthEl.addEventListener('blur', handleDobEvent);
  }

  if (isMetroCityEl) {
    isMetroCityEl.addEventListener('change', () => {
      clearFieldError(isMetroCityEl, document.getElementById('isMetroCityError'));
      syncValidationBannerIfResolved();
      checkAndHandleStaleResults();
    });
  }

  if (parentsAreSeniorCitizensEl) {
    parentsAreSeniorCitizensEl.addEventListener('change', () => {
      clearFieldError(parentsAreSeniorCitizensEl, document.getElementById('parentsAreSeniorCitizensError'));
      syncValidationBannerIfResolved();
      checkAndHandleStaleResults();
    });
  }

  Object.values(NUMERIC_FIELD_GROUPS).forEach((fields) => {
    fields.forEach(({ id, errorId, label }) => {
      const inputEl = document.getElementById(id);
      const errorEl = document.getElementById(errorId);
      if (!inputEl) return;

      const handleNumericEvent = () => {
        const check = validateFinancialInput(inputEl, label);
        if (!check.valid) {
          setFieldError(inputEl, errorEl, check.error);
        } else {
          clearFieldError(inputEl, errorEl, inputEl.value.trim() !== '');
        }
        syncValidationBannerIfResolved();
        checkAndHandleStaleResults();
      };

      inputEl.addEventListener('input', handleNumericEvent);
      inputEl.addEventListener('blur', handleNumericEvent);
    });
  });

  if (taxForm) {
    taxForm.addEventListener('submit', handleFormSubmit);

    taxForm.addEventListener('reset', (e) => {
      if (isComputing || sessionInvalidated) {
        e.preventDefault();
        return;
      }
      setTimeout(() => {
        if (assessmentYearEl) assessmentYearEl.value = DEFAULT_TAX_YEAR_PAIR.assessment_year;
        if (financialYearEl)  financialYearEl.value  = DEFAULT_TAX_YEAR_PAIR.financial_year;
        clearFieldError(assessmentYearEl, document.getElementById('assessmentYearError'));
        clearFieldError(financialYearEl, document.getElementById('financialYearError'));
        clearFieldError(dateOfBirthEl, document.getElementById('dateOfBirthError'));
        clearFieldError(isMetroCityEl, document.getElementById('isMetroCityError'));
        clearFieldError(parentsAreSeniorCitizensEl, document.getElementById('parentsAreSeniorCitizensError'));
        Object.values(NUMERIC_FIELD_GROUPS).forEach((fields) => {
          fields.forEach(({ id, errorId }) => {
            clearFieldError(document.getElementById(id), document.getElementById(errorId));
          });
        });
        setFormValidationBanner('');
        setApiErrorBanner('');
        clearDisplayedResults(DEFAULT_INITIAL_TEXT);
        announceStatus('Form and results reset.');
      }, 0);
    });
  }
}

// ══ Authenticated Submission Handler (Steps 6.5, 6.7, 6.8) ═══════
async function handleFormSubmit(event) {
  event.preventDefault();

  if (isComputing || sessionInvalidated) return;

  const requestToken = getToken();
  if (!requestToken || !hasValidJwtSession(requestToken)) {
    handleInvalidSession();
    return;
  }

  const payload = buildTaxComputationPayload();
  if (!payload) {
    focusFirstInvalidField();
    announceStatus('Please correct the highlighted validation errors.');
    return;
  }

  const requestSnapshot  = getCurrentFormSnapshot();
  const currentRequestId = ++activeRequestId;
  let shouldFocusInvalidAfterUnlock = false;
  isComputing = true;

  clearDisplayedResults(DEFAULT_INITIAL_TEXT);
  if (initialStateEl) initialStateEl.hidden = true;
  setApiErrorBanner('');
  setLoadingUi(true);
  announceStatus('Calculating provisional tax comparison…');

  try {
    const response = await computeTaxComparison(payload, requestToken);

    // Re-verify active request, session state, exact token match, and expiry
    const latestToken = getToken();
    const tokenChanged = latestToken !== requestToken;

    if (sessionInvalidated || currentRequestId !== activeRequestId) {
      return;
    }

    if (tokenChanged) {
      // Session was replaced/signed out while request was in flight — discard previous user's response
      if (!latestToken || !hasValidJwtSession(latestToken)) {
        handleInvalidSession('Your session has changed or expired. Redirecting to sign in…');
      } else {
        setApiErrorBanner('Your session changed during calculation. Previous results were discarded; please submit again.');
        if (initialStateEl) initialStateEl.hidden = false;
        announceStatus('Session changed during calculation. Previous results discarded.');
      }
      return;
    }

    if (!latestToken || !hasValidJwtSession(latestToken)) {
      handleInvalidSession();
      return;
    }

    if (!response || typeof response !== 'object') {
      setApiErrorBanner('An unexpected response was received from the tax computation server. Please try again.');
      if (initialStateEl) initialStateEl.hidden = false;
      announceStatus('Tax computation failed due to an unexpected response.');
      return;
    }

    if (response.status === 401) {
      handleInvalidSession();
      return;
    }

    if (!response.ok) {
      const errorMsg = resolveComputationErrorMessage(response.status, response.data);
      setApiErrorBanner(errorMsg);
      if (initialStateEl) initialStateEl.hidden = false;
      announceStatus(errorMsg);
      if (response.status === 422 && taxForm && taxForm.querySelector('.is-invalid')) {
        shouldFocusInvalidAfterUnlock = true;
      }
      return;
    }

    const validation = validateTaxComputationResponse(response.data, payload);
    if (!validation.valid) {
      const malformedMsg = validation.reason === 'year_mismatch'
        ? 'The server returned results for a different Assessment Year or Financial Year than requested. Results were not displayed.'
        : 'An unexpected or incomplete response was received from the tax computation server. Please try again.';
      setApiErrorBanner(malformedMsg);
      if (initialStateEl) initialStateEl.hidden = false;
      announceStatus(malformedMsg);
      return;
    }

    renderTaxComputationResults(response.data, requestSnapshot);
  } catch (err) {
    const latestToken = getToken();
    if (sessionInvalidated || currentRequestId !== activeRequestId || latestToken !== requestToken) {
      return;
    }

    if (err instanceof NetworkError) {
      const networkMsg = resolveComputationErrorMessage('network', null);
      setApiErrorBanner(networkMsg);
      if (initialStateEl) initialStateEl.hidden = false;
      announceStatus(networkMsg);
    } else {
      const processingMsg = 'An unexpected error occurred while processing the computation response. Please try again.';
      setApiErrorBanner(processingMsg);
      if (initialStateEl) initialStateEl.hidden = false;
      announceStatus(processingMsg);
    }
  } finally {
    if (currentRequestId === activeRequestId) {
      isComputing = false;
      setLoadingUi(false);
      if (shouldFocusInvalidAfterUnlock && !sessionInvalidated) {
        focusFirstInvalidField();
      }
    }
  }
}

// ══ Page initialisation ══════════════════════════════════════════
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
    activeRequestId++;
    clearDisplayedResults(DEFAULT_INITIAL_TEXT);
    if (signOutTimerId !== null) {
      clearTimeout(signOutTimerId);
      signOutTimerId = null;
    }
    signOutBtn.disabled    = true;
    signOutBtn.textContent = 'Signing out…';
    signOut();
  });
}

initTaxYearSelectors();
attachFieldListeners();

// ══ Authenticated API integration (Step 6.1) ═════════════════════
/**
 * Calls the authenticated POST /tax/compute endpoint using the existing
 * apiAuthPost() helper and ENDPOINTS.TAX_COMPUTE constant.
 *
 * Returns the exact { ok, status, data } response from apiAuthPost()
 * without duplicating fetch logic (and propagates NetworkError on network failures).
 *
 * @param {object} payload          TaxComputationRequest payload
 * @param {string} [explicitToken]  Optional token bound to the initiating submission
 * @returns {Promise<{ ok: boolean, status: number, data: object }>}
 */
export async function computeTaxComparison(payload, explicitToken = null) {
  const token = explicitToken !== null ? explicitToken : getToken();

  if (!token || !hasValidJwtSession(token)) {
    handleInvalidSession();
    return {
      ok:     false,
      status: 401,
      data:   { detail: 'Your session is invalid or has expired. Please sign in again.' },
    };
  }

  return apiAuthPost(ENDPOINTS.TAX_COMPUTE, payload, token);
}
