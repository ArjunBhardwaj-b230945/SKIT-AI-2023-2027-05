/**
 * TaxSathi – API Configuration & Fetch Utility
 * ---------------------------------------------
 * Centralises the backend base URL so it can be changed
 * in exactly ONE place when the deployed URL is available.
 *
 * Exports:
 *   apiPost(endpoint, body)              — unauthenticated POST (login, signup)
 *   chatPost(endpoint, body, token)      — authenticated POST for AI chat
 *   apiGet(endpoint, token)              — authenticated GET for data endpoints
 *   apiAuthPost(endpoint, body, token)   — authenticated POST for tax / ITR endpoints
 *   apiDownload(endpoint, token, name)   — authenticated GET for binary/JSON file downloads
 *   ENDPOINTS, CHAT_ENDPOINTS            — endpoint path constants
 */

'use strict';

/* ── Base URL ─────────────────────────────────────
   Change this ONE value when the backend moves to
   a production / staging URL.
   ─────────────────────────────────────────────── */
export const API_BASE_URL = 'http://127.0.0.1:8000';

/* ── Endpoints (for reference / auto-complete) ── */
export const ENDPOINTS = {
  // ── Authentication ──────────────────────────────
  SIGNIN: '/auth/login',
  SIGNUP: '/auth/signup',

  // ── Tax Records (CRUD + summary) ────────────────
  TAX_RECORDS:         '/tax-records',
  TAX_RECORDS_SUMMARY: '/tax-records/summary',

  // ── Tax Computation & Profiles ──────────────────
  TAX_COMPUTE:          '/tax/compute',
  TAX_RECONCILE:        '/tax/reconcile-documents',
  TAX_PROFILES:         '/tax/profiles',

  // ── ITR Filing Pipeline ─────────────────────────
  ITR_SUBMIT:            '/itr/submit',
  ITR_FILINGS:           '/itr/filings',
  ITR_VALIDATE_CBDT:     '/itr/validate-cbdt',
  ITR_PIPELINE_GENERATE: '/itr/pipeline/generate',
  ITR_PIPELINE_RESUME:   '/itr/pipeline/resume',
  ITR_PIPELINE_SESSIONS: '/itr/pipeline/sessions',

  // ── Application Dashboard & Export ──────────────
  APP_DASHBOARD: '/application/dashboard',
  APP_EXPORT:    '/application/export',

  // ── Audit Log (current user) ────────────────────
  AUDIT_MY_LOGS: '/audit/my-logs',
};

/* ── AI Chat base URL (FastAPI backend) ── */
export const CHAT_API_BASE_URL = 'http://127.0.0.1:8000';

export const CHAT_ENDPOINTS = {
  CHAT: '/chat',
};

/**
 * Makes a POST request to the TaxSathi AI chat backend with Bearer auth.
 *
 * @param {string} endpoint  - e.g. '/chat'
 * @param {object} body      - Plain JS object; will be JSON-serialised
 * @param {string} token     - JWT access token (from auth.js getToken())
 * @returns {Promise<{ ok: boolean, status: number, data: object }>}
 *
 * Throws only on genuine network failures (no internet, CORS hard-block, etc.)
 */
export async function chatPost(endpoint, body, token) {
  const url = `${CHAT_API_BASE_URL}${endpoint}`;

  let response;
  try {
    response = await fetch(url, {
      method:  'POST',
      headers: {
        'Content-Type': 'application/json',
        'Accept':       'application/json',
        'Authorization': `Bearer ${token}`,
      },
      body: JSON.stringify(body),
    });
  } catch (networkError) {
    throw new NetworkError(
      'Unable to reach the AI server. Please check that the backend is running at ' +
      CHAT_API_BASE_URL + ' and that CORS is configured correctly.'
    );
  }

  let data = {};
  try {
    data = await response.json();
  } catch (_) {
    data = { message: response.statusText || 'Unknown server response' };
  }

  return {
    ok:     response.ok,
    status: response.status,
    data,
  };
}

/**
 * Makes a POST request to the TaxSathi backend.
 *
 * @param {string} endpoint  - e.g. '/auth/login'
 * @param {object} body      - Plain JS object; will be JSON-serialised
 * @returns {Promise<{ ok: boolean, status: number, data: object }>}
 *
 * Throws only on genuine network failures (no internet, CORS hard-block, etc.)
 * HTTP error status codes (400, 401, 409…) are returned as resolved values
 * so the caller can display appropriate messages without try/catch nesting.
 */
export async function apiPost(endpoint, body) {
  const url = `${API_BASE_URL}${endpoint}`;

  let response;
  try {
    response = await fetch(url, {
      method:  'POST',
      headers: {
        'Content-Type': 'application/json',
        'Accept':       'application/json',
      },
      body: JSON.stringify(body),
    });
  } catch (networkError) {
    // fetch() only throws on genuine network failures
    // (no server, DNS failure, CORS preflight hard-blocked, etc.)
    throw new NetworkError(
      'Unable to reach the server. Please check that the backend is running at ' +
      API_BASE_URL + ' and that CORS is configured correctly.'
    );
  }

  // Parse JSON body — guard against non-JSON responses (e.g. HTML error pages)
  let data = {};
  try {
    data = await response.json();
  } catch (_) {
    data = { message: response.statusText || 'Unknown server response' };
  }

  return {
    ok:     response.ok,          // true for 2xx
    status: response.status,
    data,
  };
}

/**
 * Makes an authenticated GET request to the TaxSathi backend.
 * Used for all data-retrieval endpoints that require a valid JWT.
 *
 * @param {string} endpoint  - e.g. ENDPOINTS.TAX_RECORDS_SUMMARY
 * @param {string} token     - JWT access token (from auth.js getToken())
 * @returns {Promise<{ ok: boolean, status: number, data: object }>}
 *
 * Throws only on genuine network failures (no internet, CORS hard-block, etc.)
 */
export async function apiGet(endpoint, token) {
  const url = `${API_BASE_URL}${endpoint}`;

  let response;
  try {
    response = await fetch(url, {
      method:  'GET',
      headers: {
        'Accept':        'application/json',
        'Authorization': `Bearer ${token}`,
      },
    });
  } catch (networkError) {
    throw new NetworkError(
      'Unable to reach the server. Please check that the backend is running at ' +
      API_BASE_URL + ' and that CORS is configured correctly.'
    );
  }

  let data = {};
  try {
    data = await response.json();
  } catch (_) {
    data = { message: response.statusText || 'Unknown server response' };
  }

  return {
    ok:     response.ok,
    status: response.status,
    data,
  };
}


/**
 * Makes an authenticated POST request to the TaxSathi backend.
 * Used for tax computation, ITR submission, and profile endpoints that
 * require a valid JWT — distinct from the unauthenticated apiPost()
 * used for login and registration.
 *
 * @param {string} endpoint  - e.g. ENDPOINTS.TAX_COMPUTE
 * @param {object} body      - Plain JS object; will be JSON-serialised
 * @param {string} token     - JWT access token (from auth.js getToken())
 * @returns {Promise<{ ok: boolean, status: number, data: object }>}
 *
 * Throws only on genuine network failures (no internet, CORS hard-block, etc.)
 */
export async function apiAuthPost(endpoint, body, token) {
  const url = `${API_BASE_URL}${endpoint}`;

  let response;
  try {
    response = await fetch(url, {
      method:  'POST',
      headers: {
        'Content-Type':  'application/json',
        'Accept':        'application/json',
        'Authorization': `Bearer ${token}`,
      },
      body: JSON.stringify(body),
    });
  } catch (networkError) {
    throw new NetworkError(
      'Unable to reach the server. Please check that the backend is running at ' +
      API_BASE_URL + ' and that CORS is configured correctly.'
    );
  }

  let data = {};
  try {
    data = await response.json();
  } catch (_) {
    data = { message: response.statusText || 'Unknown server response' };
  }

  return {
    ok:     response.ok,
    status: response.status,
    data,
  };
}


/**
 * Extracts a safe basename filename from a Content-Disposition header.
 * Falls back to defaultFilename if absent or invalid.
 *
 * @param {string|null} headerValue
 * @param {string} defaultFilename
 * @returns {string}
 */
function parseDownloadFilename(headerValue, defaultFilename) {
  if (!headerValue || typeof headerValue !== 'string') return defaultFilename;

  const utf8Match = headerValue.match(/filename\*=UTF-8''([^;]+)/i);
  const stdMatch  = headerValue.match(/filename="?([^";]+)"?/i);
  const rawName   = utf8Match ? utf8Match[1] : (stdMatch ? stdMatch[1] : '');

  if (!rawName) return defaultFilename;

  try {
    const decoded = decodeURIComponent(rawName).trim();
    const safe    = decoded.replace(/[\\/:"*?<>|]/g, '_');
    return safe || defaultFilename;
  } catch (_) {
    return defaultFilename;
  }
}

/**
 * Makes an authenticated GET request to download a binary (PDF) or JSON file
 * with Bearer auth and parses the filename from Content-Disposition.
 *
 * @param {string} endpoint          - e.g. '/itr/pipeline/sessions/{id}/download?format=pdf'
 * @param {string} token             - JWT access token
 * @param {string} [defaultFilename] - Fallback filename if header is absent
 * @returns {Promise<{ ok: boolean, status: number, data: object|null, blob: Blob|null, filename: string|null }>}
 */
export async function apiDownload(endpoint, token, defaultFilename = 'taxsathi-download') {
  const url = `${API_BASE_URL}${endpoint}`;

  let response;
  try {
    response = await fetch(url, {
      method:  'GET',
      headers: {
        'Authorization': `Bearer ${token}`,
      },
    });
  } catch (networkError) {
    throw new NetworkError(
      'Unable to reach the server. Please check that the backend is running at ' +
      API_BASE_URL + ' and that CORS is configured correctly.'
    );
  }

  if (!response.ok) {
    let data = {};
    try {
      data = await response.json();
    } catch (_) {
      data = { message: response.statusText || 'Download failed' };
    }
    return {
      ok:       false,
      status:   response.status,
      data,
      blob:     null,
      filename: null,
    };
  }

  const blob        = await response.blob();
  const disposition = response.headers.get('Content-Disposition');
  const filename    = parseDownloadFilename(disposition, defaultFilename);

  return {
    ok:       true,
    status:   response.status,
    data:     null,
    blob,
    filename,
  };
}

/**
 * Custom error class for network-level failures
 * (distinct from HTTP error responses).
 */
export class NetworkError extends Error {
  constructor(message) {
    super(message);
    this.name = 'NetworkError';
  }
}
