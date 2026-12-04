export type Edition = 'personal' | 'commercial';
export type ProfileName = 'light' | 'balanced' | 'power';

export interface LicenseLedgerEntry {
  plugin_id: string;
  name: string;
  category: string;
  code_license_spdx: string;
  weights_license_spdx: string;
  commercial_ok: boolean;
  license_verified: boolean;
  notice_file?: string | null;
  warning?: string;
  notes: string;
}

export interface GateEvaluation {
  allowed: boolean;
  reason: string;
  statusLabel: 'Allowed' | 'Blocked (Unverified)' | 'Blocked (Non-Commercial)' | 'Blocked (Unlisted)';
}

export interface SegmentValidationResult {
  valid: boolean;
  durationMs: number | null;
  error: string | null;
}

function isPlainObject(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value);
}

/**
 * Recursively merge override into base without mutating either input.
 * Mirrors engine/core/config.py::deep_merge.
 */
export function deepMerge<T extends Record<string, unknown>>(
  base: T,
  override: Record<string, unknown>,
): Record<string, unknown> {
  const result: Record<string, unknown> = structuredClone(base);
  for (const [key, overrideValue] of Object.entries(override)) {
    const baseValue = result[key];
    if (isPlainObject(baseValue) && isPlainObject(overrideValue)) {
      result[key] = deepMerge(baseValue, overrideValue);
    } else {
      result[key] = structuredClone(overrideValue);
    }
  }
  return result;
}

/**
 * Recommend hardware profile from detected GPU VRAM in GB.
 * Mirrors engine/core/config.py::recommend_profile_name.
 */
export function recommendProfile(vramGb: number | null): ProfileName {
  if (vramGb === null || Number.isNaN(vramGb) || vramGb < 6) {
    return 'light';
  }
  if (vramGb < 12) {
    return 'balanced';
  }
  return 'power';
}

/**
 * Evaluate the 2-lock edition gate for a plugin.
 * Mirrors engine/contracts/plugin_registry.py::PluginRegistry.evaluate_gate.
 */
export function evaluateLicenseGate(
  params: {
    plugin_id: string;
    commercial_ok: boolean;
    license_verified: boolean;
    in_ledger?: boolean;
  },
  edition: Edition,
): GateEvaluation {
  if (edition === 'personal') {
    return {
      allowed: true,
      statusLabel: 'Allowed',
      reason: 'Allowed in personal edition.',
    };
  }

  if (params.in_ledger === false) {
    return {
      allowed: false,
      statusLabel: 'Blocked (Unlisted)',
      reason: `Blocked in commercial edition: '${params.plugin_id}' is missing from compliance/third_party_licenses.json.`,
    };
  }

  if (!params.commercial_ok) {
    return {
      allowed: false,
      statusLabel: 'Blocked (Non-Commercial)',
      reason: `Blocked in commercial edition: '${params.plugin_id}' has commercial_ok=False.`,
    };
  }

  if (!params.license_verified) {
    return {
      allowed: false,
      statusLabel: 'Blocked (Unverified)',
      reason: `Blocked in commercial edition: '${params.plugin_id}' has license_verified=False and requires legal audit.`,
    };
  }

  return {
    allowed: true,
    statusLabel: 'Allowed',
    reason: 'Allowed in commercial edition (commercial_ok=True and license_verified=True).',
  };
}

/**
 * Validate strict integer millisecond segment boundaries.
 * Mirrors engine/contracts/schemas.py::Segment.
 */
export function validateSegmentMs(startMs: unknown, endMs: unknown): SegmentValidationResult {
  if (typeof startMs !== 'number' || !Number.isInteger(startMs) || startMs < 0) {
    return {
      valid: false,
      durationMs: null,
      error: 'start_ms must be a non-negative integer (ms).',
    };
  }
  if (typeof endMs !== 'number' || !Number.isInteger(endMs) || endMs < 0) {
    return {
      valid: false,
      durationMs: null,
      error: 'end_ms must be a non-negative integer (ms).',
    };
  }
  if (endMs <= startMs) {
    return {
      valid: false,
      durationMs: null,
      error: `end_ms (${endMs}) must be greater than start_ms (${startMs}).`,
    };
  }
  return {
    valid: true,
    durationMs: endMs - startMs,
    error: null,
  };
}
