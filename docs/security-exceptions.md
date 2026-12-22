# Temporary security exceptions

## CVE-2026-137940 — Pillow 13.0.0

- **Status:** temporary, monitored exception; not a claim that the dependency is fixed.
- **Reason:** the CI package index currently offers Pillow 13.0.0 but not the advisory's stated fixed version, 13.1.0. Pinning 13.1.0 caused dependency installation to fail before tests could run.
- **Scope review:** repository source search found no direct Pillow import or ImageMath usage. Pillow is reported by the dependency audit as a transitive dependency.
- **Mitigation:** keep the audit visible in CI, suppress only this specific advisory ID, and do not suppress other vulnerabilities. Avoid enabling or adding ImageMath operations on untrusted image data.
- **Removal condition:** remove the exception and upgrade the dependency as soon as a patched Pillow release is installable from the configured package index.
- **Review:** re-check the upstream Pillow security advisory and dependency graph before every release.

This exception is narrow and temporary. It does not mean the project is free of known dependency vulnerabilities.
