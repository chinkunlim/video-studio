# shellcheck shell=bash
# =============================================================================
# _framework.sh — sourced by the hooks (not a hook itself)
#
# Purpose:
#   Run a framework script from the project's own .agents/bin or .agents/lib, or through
#   scripts/agentctl.py when the framework lives outside the project (`external` mode,
#   SPEC-009 R1.3). In that mode a framework that cannot be found blocks the hook instead of
#   silently skipping the secret scan.
# =============================================================================
FW_PY="$(command -v python3 || command -v python || true)"

# fw_external: true when the project keeps no framework copy of its own
fw_external() { [ ! -d .agents/bin ]; }

# fw_has NAME: true when NAME can run (own copy present, or external mode where the launcher decides)
fw_has() {
  [ -n "$FW_PY" ] || return 1
  [ -f ".agents/bin/$1" ] || [ -f ".agents/lib/$1" ] || fw_external
}

# fw_run NAME ARGS...: run one framework script in this project
fw_run() {
  fw_name="$1"
  shift
  for fw_dir in .agents/bin .agents/lib; do
    if [ -f "$fw_dir/$fw_name" ]; then
      "$FW_PY" "$fw_dir/$fw_name" "$@"
      return $?
    fi
  done
  "$FW_PY" scripts/agentctl.py framework exec "$fw_name" "$@"
}

# fw_require HOOK: in external mode, find the framework once (exported for skill scripts) or block
fw_require() {
  fw_external || return 0
  if [ -n "$FW_PY" ] && AGENTCTL_FRAMEWORK_DIR="$("$FW_PY" scripts/agentctl.py framework path 2>/dev/null)" \
      && [ -n "$AGENTCTL_FRAMEWORK_DIR" ]; then
    export AGENTCTL_FRAMEWORK_DIR
    return 0
  fi
  echo "❌ [$1 BLOCKED] [RULE-SEC-001] The framework (external mode) cannot be found, so the checks cannot run."
  echo "   Run: python3 scripts/agentctl.py status  (it explains how to fetch the framework)"
  exit 1
}
