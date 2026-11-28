#!/usr/bin/env bash
# pre-commit.sh – Run before every git commit
# Enforces zero secrets in the repository using gitleaks

set -euo pipefail

echo "🔍 Scanning for secrets with gitleaks..."

if command -v gitleaks &>/dev/null; then
  gitleaks detect --config .gitleaks.toml --source . --no-git
  echo "✅ No secrets detected."
else
  echo "⚠️  gitleaks not installed. Install from https://github.com/gitleaks/gitleaks"
  echo "   Skipping secret scan (not recommended for CI)."
fi

echo "🔍 Running Python syntax check..."
python -m py_compile zone3/audit_log.py zone3/kill_switch.py zone3/orchestrator.py zone3/mock_zones.py main.py
echo "✅ Syntax OK."
