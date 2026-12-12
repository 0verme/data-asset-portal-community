#!/usr/bin/env bash
# Local bare origin and a scripted PR endpoint; never contacts GitHub.
set -euo pipefail
script=$(cd "$(dirname "$0")" && pwd)/release-sync-pr.sh
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
export GITHUB_REPOSITORY=example/dap GITHUB_STEP_SUMMARY="$tmp/summary"
export PR_FIXTURE="$tmp/pr" PATH="$tmp/bin:$PATH"
mkdir "$tmp/bin"
cat > "$tmp/bin/gh" <<'GH'
#!/usr/bin/env bash
set -eu
case "$1 ${2-}" in
  'api --method') cat "$PR_FIXTURE" ;;
  'pr create')
    [[ -z $(cat "$PR_FIXTURE") && -z ${DENY_CREATE:-} ]] || exit 1
    echo 'https://github.com/example/dap/pull/1' | tee "$PR_FIXTURE" ;;
  'pr close') : > "$PR_FIXTURE" ;;
  *) exit 2 ;;
esac
GH
chmod +x "$tmp/bin/gh"
touch "$PR_FIXTURE"
git init --bare -q -b main "$tmp/origin.git"
git init -q -b main "$tmp/work"
cd "$tmp/work"
git remote add origin "$tmp/origin.git"
git config user.name fixture
git config user.email fixture@example.invalid
mkdir -p frontend website/future/nested
echo '{"version":"1.0.0"}' > frontend/package.json
touch frontend/release.json frontend/package-lock.json website/{index,404}.html website/future/nested/{index,404}.html
git add . && git commit -qm baseline && git push -q origin main
base=$(git rev-parse HEAD)
ref=refs/heads/automation/release-version-sync
sync_fixture() {
  git checkout -q --detach "$base"
  # Change every relevant output, including a future nested page.
  echo "{\"version\":\"$1\"}" > frontend/package.json
  for file in frontend/release.json frontend/package-lock.json website/{index,404}.html website/future/nested/{index,404}.html; do
    echo "$1" > "$file"
  done
  bash "$script"
}
remote_head() { git --git-dir="$tmp/origin.git" rev-parse "$ref"; }

# Capture the expected Actions annotation so the passing CI test is quiet.
if DENY_CREATE=1 sync_fixture 1.1.0 > "$tmp/denied.log" 2>&1; then exit 1; fi
grep -q '^::error::Could not open the PR' "$tmp/denied.log"
first=$(remote_head)
[[ $(git --git-dir="$tmp/origin.git" show "$ref:frontend/release.json") == '1.1.0' ]]
grep -q 'compare/main' "$GITHUB_STEP_SUMMARY"
[[ -z $(cat "$PR_FIXTURE") ]]
sync_fixture 1.1.0
[[ $(remote_head) == "$first" && -s "$PR_FIXTURE" ]]
sync_fixture 1.1.0
[[ $(remote_head) == "$first" ]]
sync_fixture 1.2.0
[[ $(remote_head) != "$first" ]]
for page in index 404; do
  [[ $(git --git-dir="$tmp/origin.git" show "$ref:website/future/nested/$page.html") == '1.2.0' ]]
done
[[ $(git --git-dir="$tmp/origin.git" rev-parse main) == "$base" ]]
git checkout -q --detach "$base"
bash "$script"
[[ ! -s "$PR_FIXTURE" ]]
# Retain a merged sync branch, then revert the release on main.
merged=$(remote_head)
git checkout -q main
git merge -q --no-ff -m "merge synchronization" "$merged"
git revert --no-edit -m 1 HEAD
git push -q origin main
base=$(git rev-parse HEAD)
sync_fixture 1.2.0
restored=$(remote_head)
[[ $restored != "$merged" && $(git rev-parse "$restored^") == "$base" ]]
[[ $(git rev-parse "$restored^{tree}") == "$(git rev-parse "$merged^{tree}")" ]]
[[ $(git --git-dir="$tmp/origin.git" rev-parse main) == "$base" && -s "$PR_FIXTURE" ]]
echo 'PASS: denied PR creation, retry, duplicate, newer release, nested route, merged-then-reverted sync, already synchronized, protected target untouched.'
