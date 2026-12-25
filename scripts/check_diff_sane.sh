#!/bin/sh
# check_diff_sane.sh - fail when one commit shrinks a tracked text file without
# notice, or leaves README.md without its top-level sections.
#
# Usage: scripts/check_diff_sane.sh [COMMIT]
#   COMMIT defaults to HEAD. It is compared with its first parent (the empty
#   tree for a root commit).
#
# Fails (exit status 1) when, in that one commit:
#   - a tracked text file loses more than 20% of its lines, or
#   - a tracked text file loses more than 200 lines, or
#   - README.md has fewer than 12 top-level headings ("## " lines outside
#     code fences; README.md has one "# " title).
# "Loses" means the line count of the file after the commit is lower than
# before. Binary files are not checked. The script only reads git; it changes
# nothing and installs no hook.

set -u

if [ $# -gt 1 ]; then
    echo "usage: $0 [COMMIT]" >&2
    exit 2
fi

commit=${1:-HEAD}
if ! full=$(git rev-parse --verify --quiet "$commit^{commit}"); then
    echo "not a commit: $commit" >&2
    echo "usage: $0 [COMMIT]" >&2
    exit 2
fi
short=$(git rev-parse --short "$full")
if parent=$(git rev-parse --verify --quiet "$full^1"); then
    base=$parent
else
    base=$(git hash-object -t tree /dev/null)
fi

fail=0
tmp=$(mktemp) || exit 2
trap 'rm -f "$tmp"' EXIT INT TERM

if ! git diff --numstat --no-renames "$base" "$full" > "$tmp"; then
    exit 2
fi

changed=$(wc -l < "$tmp" | tr -d ' ')
echo "commit $short: $changed file(s) changed"

TAB=$(printf '\t')
while IFS="$TAB" read -r added deleted path; do
    [ -n "${path:-}" ] || continue
    case "$added$deleted" in
        *-*)
            echo "skip $path binary"
            continue
            ;;
    esac
    before=$(git show "$base:$path" 2>/dev/null | wc -l | tr -d ' ')
    after=$(git show "$full:$path" 2>/dev/null | wc -l | tr -d ' ')
    if [ "$after" -lt "$before" ]; then
        removed=$((before - after))
    else
        removed=0
    fi
    pct=$(awk -v r="$removed" -v b="$before" \
        'BEGIN { if (b > 0) printf "%.1f", 100 * r / b; else print "0.0" }')
    state=ok
    reason=
    if [ "$removed" -gt 200 ]; then
        state=FAIL
        reason="lost $removed lines (> 200)"
    fi
    if [ "$before" -gt 0 ] && [ $((removed * 5)) -gt "$before" ]; then
        state=FAIL
        reason="lost $removed of $before lines ($pct% > 20%)"
    fi
    if [ "$state" = FAIL ]; then
        fail=1
    fi
    if [ -n "$reason" ]; then
        printf '%-4s %s before=%s after=%s removed=%s (%s%%) %s\n' \
            "$state" "$path" "$before" "$after" "$removed" "$pct" "$reason"
    else
        printf '%-4s %s before=%s after=%s removed=%s (%s%%)\n' \
            "$state" "$path" "$before" "$after" "$removed" "$pct"
    fi
done < "$tmp"

headings=0
if git cat-file -e "$full:README.md" 2>/dev/null; then
    headings=$(git show "$full:README.md" |
        awk '/^```/ { fence = !fence; next } !fence && /^## / { n++ } END { print n + 0 }')
fi
if [ "$headings" -lt 12 ]; then
    echo "FAIL README.md top-level headings=$headings (< 12)"
    fail=1
else
    echo "ok   README.md top-level headings=$headings"
fi

if [ "$fail" -ne 0 ]; then
    echo "RESULT: FAIL ($short)"
    exit 1
fi
echo "RESULT: PASS ($short)"
exit 0
