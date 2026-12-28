#!/usr/bin/env bash
# Offline integration test. Only disposable local repositories, never the real GitHub CLI.
set -euo pipefail
scripts=$(cd "$(dirname "$0")" && pwd)
tmp=$(mktemp -d)
trap 'rm -rf -- "$tmp"' EXIT
cd "$tmp"
export GIT_ALLOW_PROTOCOL=file GIT_CONFIG_GLOBAL=/dev/null GIT_CONFIG_NOSYSTEM=1
export GITHUB_OUTPUT="$tmp/output" GITHUB_STEP_SUMMARY="$tmp/summary"
export GH_REPO=zdrastes/path-of-assistant GITHUB_REF=refs/heads/main TAG=v1.1.0
git init -q --bare origin.git
git init -q -b main checkout
cd checkout
git config user.name test
git config user.email test@example.invalid
git remote add origin "$tmp/origin.git"
git config "url.$PWD.insteadOf" https://github.com/ariftahab/path-of-assistant.git
mkdir -p .github backend/app
echo trusted > .github/test
echo '    version="1.0.0",' > backend/app/main.py
git add .
git commit -qm base
git switch -qc developer
echo upstream > .github/test
echo '    version="1.1.0",' > backend/app/main.py
git commit -qam upstream
git tag "$TAG"
git switch -q main
echo keep > fork
git add fork
git commit -qm fork
git push -q origin main
GITHUB_SHA=$(git rev-parse HEAD)
export GITHUB_SHA

reject() {
  if "$@" > "$tmp/rejected" 2>&1; then
    echo "Unexpected success: $*"
    exit 1
  fi
}
prepare="$scripts/prepare-upstream.sh"
publish="$scripts/publish-fork.sh"
bash "$prepare" v1.0.0
bash "$prepare" v0.9.9
reject bash "$prepare" v1.1.0-rc
[[ ! -s "$GITHUB_OUTPUT" ]]
bash "$prepare" "$TAG"
CANDIDATE=$(sed -n 's/^candidate=//p' "$GITHUB_OUTPUT")
export CANDIDATE
grep -Fxq "release_tag=$TAG" "$GITHUB_OUTPUT"
[[ "$(git show "$CANDIDATE:.github/test")" == trusted ]]
[[ "$(git show "$CANDIDATE:fork")" == keep ]]
[[ "$(git rev-parse HEAD)" == "$GITHUB_SHA" ]]
[[ "$(cat .github/test)" == trusted ]]
: > "$GITHUB_OUTPUT"
bash "$prepare" "$TAG"
grep -Fxq "candidate=$CANDIDATE" "$GITHUB_OUTPUT"

# Shadow gh with a local executable. Even a failed test cannot contact GitHub.
mkdir "$tmp/bin"
export PATH="$tmp/bin:$PATH" LOG="$tmp/gh"
cat > "$tmp/bin/gh" <<'MOCK'
#!/usr/bin/env bash
set -eu
echo "$*" >> "$LOG"
case "$1 $2" in
  'release create')
    [[ "$4" == --target && "$5" == "$CANDIDATE" && "$6" == --draft ]]
    echo 42 > "$LOG.draft" ;;
  'release upload')
    shift 3
    for file in "$@"; do
      echo "sha256:$(sha256sum "$file")" >> "$LOG.assets"
      [[ "${FAIL_UPLOAD:-}" != yes ]]
    done ;;
  'api --paginate')
    if [[ -f "$LOG.draft" ]]; then cat "$LOG.draft"; fi ;;
  'api repos/zdrastes/path-of-assistant/releases/42/assets?per_page=100')
    if [[ -f "$LOG.assets" ]]; then cat "$LOG.assets"; fi ;;
  'api --method')
    [[ "$3" == PATCH && "$4" == repos/zdrastes/path-of-assistant/releases/42 ]]
    [[ "$(git ls-remote origin refs/heads/main | cut -f1)" == "$CANDIDATE" ]]
    [[ "$(git ls-remote origin "refs/tags/$TAG" | cut -f1)" == "$CANDIDATE" ]]
    sha256sum -c SHA256SUMS
    [[ "${FAIL_PUBLISH:-}" != yes ]]
    echo blocked > "$LOG.draft" ;;
  *) exit 1 ;;
esac
MOCK
chmod +x "$tmp/bin/gh"
mkdir -p packages/windows packages/linux/dist packages/macos/installer
reject bash "$publish"
mv upload empty-upload
echo zip > packages/windows/PathOfAssistant-win.zip
echo exe > packages/windows/PathOfAssistant-Setup.exe
for os in linux macos; do
  echo package > "packages/$os/PathOfAssistant-$os.tar.gz"
  echo installer > "packages/$os/install-$os.sh"
done
[[ ! -e "$LOG.draft" ]]
reject env FAIL_UPLOAD=yes bash "$publish"
mv upload incomplete-upload
[[ "$(git ls-remote origin refs/heads/main | cut -f1)" == "$GITHUB_SHA" ]]
[[ -z "$(git ls-remote origin "refs/tags/$TAG")" ]]
grep -q sha256: "$LOG.assets"
echo tampered > packages/windows/PathOfAssistant-Setup.exe
reject bash "$publish"
grep -q "unexpected or changed" "$tmp/rejected"
mv upload changed-upload
echo exe > packages/windows/PathOfAssistant-Setup.exe
reject env FAIL_PUBLISH=yes bash "$publish"
mv upload failed-publish
[[ "$(git ls-remote origin refs/heads/main | cut -f1)" == "$CANDIDATE" ]]
bash "$publish"
[[ "$(cat "$LOG.draft")" == blocked ]]
[[ "$(wc -l < "$LOG.assets")" == 7 ]]
mv upload successful-upload
reject bash "$publish"
grep -q 'Existing or ambiguous' "$tmp/rejected"
: > "$LOG.draft"
git switch -q --detach "$CANDIDATE"
reject env GITHUB_SHA="$CANDIDATE" bash "$publish"
grep -q 'Tag already exists' "$tmp/rejected"
git switch -q main

# A changed integration branch, a moving main and a conflict all block automation.
git switch -qc changed "$CANDIDATE"
git commit -q --allow-empty -m changed
git push -q origin "HEAD:refs/heads/integration/$TAG"
git switch -q main
reject bash "$prepare" "$TAG"
grep -q "differs from the clean merge" "$GITHUB_STEP_SUMMARY"
reject bash "$publish"
echo '    version="1.0.1",' > backend/app/main.py
git commit -qam conflict
GITHUB_SHA=$(git rev-parse HEAD)
reject bash "$prepare" "$TAG"
grep -q 'Merge blocked' "$GITHUB_STEP_SUMMARY"
echo 'Fork release scenarios passed'
