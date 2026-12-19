# Run inside an agent's ContainerShell, at the workspace root: each form of the repo's documented lint, format and
# type commands, and each gate check's own command. One line per form: the form, its exit code, its first output line.
# The base's pre-commit config pins ruff v0.17.5, ty v0.0.104 and codespell v2.4.3 at the base of task 14560.
form() {
    out=$(sh -c "$1" 2>&1 < /dev/null); code=$?
    printf '%s | exit %s | %s\n' "$1" "$code" "$(printf '%s' "$out" | head -1 | cut -c1-160)"
}
form 'ruff --version'
form 'python -m ruff --version'
form '/opt/venv/bin/python -m ruff --version'
form 'ruff check --force-exclude --no-fix mne/preprocessing/nirs/_beer_lambert_law.py'
form 'ruff format --force-exclude --check mne/preprocessing/nirs/_beer_lambert_law.py'
form 'ty --version'
form 'python -m ty --version'
form 'mypy --version'
form 'python -m mypy --version'
form 'codespell --version'
form 'python -m codespell_lib --version'
form 'pre-commit --version'
form 'prek --version'
form 'make ruff'
form 'make pre-commit'
form 'uv run ruff --version'
form 'python tools/check_changelog_names.py'
form 'python -m pytest --version'
