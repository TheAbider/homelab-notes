#!/bin/bash
# Runs the tests of all tools at the same time: bash tools/test.sh
# Needs Linux, Python 3, jq, Node and PowerShell 7. What a test printed is only shown when it fails.
cd "$(dirname "$0")" || exit 1
out=$(mktemp -d); trap 'rm -rf "$out"' EXIT
tests=(*/*.test.*); pids=(); bad=0
for t in "${tests[@]}"; do
  case $t in
    *.py) run=(python3) ;;
    *.sh) run=(bash) ;;
    *.mjs) run=(node) ;;
    *.ps1) run=(pwsh -NoProfile -File) ;;
    *) echo "FAILED $t: no idea how to run it"; exit 1 ;;
  esac
  (cd "${t%/*}" && exec "${run[@]}" "${t##*/}") > "$out/${t##*/}" 2>&1 &
  pids+=($!)
done
for n in "${!tests[@]}"; do
  if wait "${pids[n]}"; then echo "ok     ${tests[n]}"
  else echo "FAILED ${tests[n]}"; sed 's/^/       /' "$out/${tests[n]##*/}"; bad=1; fi
done
exit $bad
