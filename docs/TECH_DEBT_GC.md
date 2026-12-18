# Weekly Tech-Debt GC Checklist (`open-cad-fea`)

Run this 10-minute sweep weekly (or before any minor release) to prevent architectural drift:

1. **Version Sync**: Verify `pyproject.toml` `version` matches `README.md` and `docs/STATUS.md`.
2. **Mechanical Gate**: Run `bash scripts/verify.sh` (0 Ruff warnings, 0 Pyright errors, all architecture invariants green).
3. **Open-Core Boundary Audit**: Confirm no proprietary delivery, BOM quoting, or GTM files leaked into `src/`, `docs/`, or `tests/`.
4. **Test Speed Hygiene**: Check if any newly added FEA/Optuna test lacks `@pytest.mark.slow` / `@pytest.mark.fea`.
5. **Docs & Solutions Freshness**: Update `docs/STATUS.md`; archive completed `docs/specs/`; verify every non-trivial bugfix since last GC has a card in `docs/solutions/`.
6. **Pyright Ratchet**: Opportunistically tighten type annotations on any touched module.
