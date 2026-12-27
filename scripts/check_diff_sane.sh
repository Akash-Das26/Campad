#!/bin/sh
# check_diff_sane.sh - fail when one commit shrinks a tracked text file without
# notice, or leaves a documentation file without its top-level sections.
#
# Usage: scripts/check_diff_sane.sh [COMMIT]
#   COMMIT defaults to HEAD. It is compared with its first parent (the empty
#   tree for a root commit).
#
# Fails (exit status 1) when, in that one commit:
#   - a tracked text file loses more than 20% of its lines, or
#   - a tracked text file loses more than 200 lines, or
#   - a documentation file that exists in the commit has fewer than its
#     minimum number of top-level "## " headings (outside code fences):
#       README.md            min 7  (actual 9 - margin 2)
#       docs/research-log.md min 5  (actual 7 - margin 2)
# "Loses" means the line count of the file after the commit is lower than
# before. Renames are detected as renames (git diff --find-renames): a rename
# compares the old path with the new path and only a real line loss fails.
# A real deletion lowers the count to 0. Binary files are not checked. A file
# not in the commit is skipped for the heading check. The script only reads git
# and changes nothing.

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

if ! git diff --name-status --find-renames --no-ext-diff "$base" "$full" > "$tmp"; then
    exit 2
fi

changed=$(wc -l < "$tmp" | tr -d ' ')
echo "commit $short: $changed file(s) changed"

TAB=$(printf '\t')
while IFS="$TAB" read -r status p1 p2; do
    [ -n "${status:-}" ] || continue
    case "$status" in
        R*)
            oldpath=$p1
            path=$p2
            label="$oldpath -> $path"
            ;;
        D*)
            oldpath=$p1
            path=$p1
            label="$path"
            ;;
        *)
            oldpath=$p1
            path=$p1
            label="$path"
            ;;
    esac
    num=$(git diff --numstat --find-renames --no-ext-diff "$base" "$full" \
        -- "$oldpath" "$path" 2>/dev/null | head -n 1)
    case "$num" in
        -"$TAB"-*)
            echo "skip $path binary"
            continue
            ;;
    esac
    before=$(git show "$base:$oldpath" 2>/dev/null | wc -l | tr -d ' ')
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
            "$state" "$label" "$before" "$after" "$removed" "$pct" "$reason"
    else
        printf '%-4s %s before=%s after=%s removed=%s (%s%%)\n' \
            "$state" "$label" "$before" "$after" "$removed" "$pct"
    fi
done < "$tmp"

for spec in "README.md:7" "docs/research-log.md:5"; do
    path=${spec%:*}
    min=${spec#*:}
    if git cat-file -e "$full:$path" 2>/dev/null; then
        headings=$(git show "$full:$path" |
            awk '/^```/ { fence = !fence; next } !fence && /^## / { n++ } END { print n + 0 }')
        if [ "$headings" -lt "$min" ]; then
            echo "FAIL $path top-level headings=$headings (< $min)"
            fail=1
        else
            echo "ok   $path top-level headings=$headings"
        fi
    else
        echo "skip $path not in commit"
    fi
done

if [ "$fail" -ne 0 ]; then
    echo "RESULT: FAIL ($short)"
    exit 1
fi
echo "RESULT: PASS ($short)"
exit 0
