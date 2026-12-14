# Sourced by the hooks: the venv's tools folder, .venv/Scripts (Windows) or .venv/bin.
cd "${CLAUDE_PROJECT_DIR:-.}" || exit 1
if [ -d .venv/Scripts ]; then VENV=.venv/Scripts; else VENV=.venv/bin; fi
