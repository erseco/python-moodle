#!/usr/bin/env bash
# From the project root, activate an installation of python-moodle and run:
#   bash scripts/demo.sh
# Recording tools only: asciinema 3.2, agg 1.9, jq and DejaVu Sans Mono.
# Both CLI calls use --dry-run and require neither a site nor credentials.
set -euo pipefail

if [[ ${1:-} != --record ]]; then
    command -v python-moodle jq asciinema agg >/dev/null
    tmp=$(mktemp -d)
    trap 'rm -rf "$tmp"' EXIT
    asciinema rec --headless --return --window-size 70x16 \
        --command "bash scripts/demo.sh --record" "$tmp/demo.cast"
    agg --font-family "DejaVu Sans Mono" --font-size 22 --line-height 1.3 \
        --theme github-dark --fps-cap 12 --last-frame-duration 3 \
        "$tmp/demo.cast" docs/images/demo.gif
    exit
fi

export PYTHON_DOTENV_DISABLED=1
preview() {
    local title=$1 command=$2 i
    printf '\033[?25l\033[2J\033[H\n  \033[1;38;5;215mpython-moodle\033[0m   \033[38;5;67m/\033[0m   %s\n\n' "$title"
    printf '  \033[1;36m$\033[0m '
    for ((i=0; i<${#command}; i+=3)); do
        printf '%s' "${command:i:3}"
        sleep 0.045
    done
    printf '\n\n'
    bash -eo pipefail -c "$command" | sed 's/^/    /'
}

preview '01   Preview a new course' 'python-moodle courses create --fullname "Python Lab" \
      --shortname PY101 --dry-run --output json | jq -C .parameters'
sleep 3
preview '02   Preview a manual enrolment' 'python-moodle enrolments enrol --course-id 42 \
      --user-id 8 --role-id 5 --dry-run'
