# Security Policy

## Supported Versions

Only the latest release on `main` receives security fixes and updates:

| Version | Supported |
| ------- | --------- |
| `0.1.x` | Yes |
| `< 0.1.0` | No |

## Threat Model & Protections

- **Strict host-side validation:** Specs (`ProjectSpec`, `GeometrySpec`, `DesignSpec`, `ChangeSet`, `CatalogExport`) are validated with Pydantic v2 (`extra="forbid"`, `allow_inf_nan=False`) before any Blender subprocess launches.
- **Isolated headless Blender execution:** Blender is invoked with explicit argument lists (no shell interpolation), `--factory-startup`, `--python-exit-code 1`, bounded execution timeouts, and isolated `BLENDER_USER_CONFIG`, `BLENDER_USER_SCRIPTS`, and `BLENDER_USER_DATAFILES` directories.
- **Benchmark integrity & isolation:** `freeze_public.py` audits public packages against leakage markers and hidden target color strings using explicit runtime exceptions (never `assert`), `package_run.py` verifies `SHA256SUMS.txt` and rejects symlinks, path traversal, and Windows reserved device names, and `evaluate_run.py` re-renders contestant `.blend` scenes independently in isolated environments.
- **Report safety:** HTML review packs escape all interpolated identifiers, actions, fingerprints, and notes with `html.escape`.

## Reporting a Vulnerability

Please report suspected security vulnerabilities privately via GitHub Private Vulnerability Reporting rather than opening a public issue:

- **Private Advisory Form:** https://github.com/Apartman36/blender-material-bench/security/advisories/new
- **Published Advisories:** https://github.com/Apartman36/blender-material-bench/security/advisories

When reporting, please include:

- Step-by-step reproduction details or proof of concept
- Affected component (`src/blender_material_bench/` CLI/worker/QA or `benchmarks/material_edit_v1/` tooling)
- Python, Blender, and OS versions

## Response Timeline & Coordinated Disclosure Policy

- **Initial acknowledgement:** within **48 hours** of receipt
- **Triage & severity assessment:** within **5 business days**
- **Coordinated disclosure window:** **90 days** from the initial report, or earlier by mutual agreement once a patch and release are published
- **Remediation:** Confirmed vulnerabilities are patched privately via GitHub Security Advisories, released on GitHub Releases, and credited to the reporter upon request
