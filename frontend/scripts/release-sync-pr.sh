#!/usr/bin/env bash
# Run from a fresh checkout of main after synchronizing and rendering.
set -euo pipefail

branch=automation/release-version-sync
ref="refs/heads/$branch"
repo=${GITHUB_REPOSITORY:?}
compare="https://github.com/$repo/compare/main...$branch?expand=1"

git diff --check
git add -- frontend/release.json frontend/package.json frontend/package-lock.json ':(glob)website/**/404.html' ':(glob)website/**/index.html'
# Fail if the renderer starts writing files outside the sync contract.
if [[ -n $(git ls-files --others --exclude-standard) ]] || ! git diff --quiet; then
  echo "::error::Unexpected generated files. Check the release sync paths."
  exit 1
fi

pr=$(gh api --method GET "repos/$repo/pulls" -f state=open -f base=main \
  -f "head=${repo%%/*}:$branch" --jq '.[0].html_url // empty')

if git diff --cached --quiet; then
  if [[ -n $pr ]]; then
    gh pr close "$pr" --comment 'The main branch already matches the current stable Release.'
  fi
  echo 'The published version is already synchronized on main.' >> "$GITHUB_STEP_SUMMARY"
  exit 0
fi

# Only replace this reserved ref, and only if it still points to the SHA we read.
remote=$(git ls-remote --heads origin "$ref")
expected=${remote%%$'\t'*}
tree=$(git write-tree)
previous_tree=
previous_base=
if [[ -n $expected ]]; then
  git fetch --no-tags --depth=2 origin "$ref"
  previous_tree=$(git rev-parse 'FETCH_HEAD^{tree}')
  previous_base=$(git rev-parse --verify -q 'FETCH_HEAD^' || true)
fi
# A retained head may have been merged and then reverted on main. Its tree
# still matches, but it cannot open a new PR unless based on the current main.
if [[ $tree != "$previous_tree" || $(git rev-parse HEAD) != "$previous_base" ]]; then
  git -c user.name='github-actions[bot]' \
    -c user.email='41898282+github-actions[bot]@users.noreply.github.com' \
    commit -m "chore(release): sync product metadata to v$(node -p "require('./frontend/package.json').version")"
  git push --force-with-lease="$ref:$expected" origin "HEAD:$ref"
fi

if [[ -z $pr ]]; then
  echo "Prepared branch: [Open the synchronization PR]($compare)." >> "$GITHUB_STEP_SUMMARY"
  pr=$(gh pr create --repo "$repo" --base main --head "$branch" \
    --title 'chore(release): synchronize the published product version' \
    --body 'Synchronizes the npm snapshot and generated website with the latest stable GitHub Release. Review the diff and approve the workflow runs for this head before merging. Refs #718') || {
      echo "::error::Could not open the PR. A maintainer can open $compare and run the normal PR checks."
      exit 1
    }
fi
echo "Review [the synchronization PR]($pr) and approve its CI runs if prompted." >> "$GITHUB_STEP_SUMMARY"
