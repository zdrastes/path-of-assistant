#!/usr/bin/env bash
# Executed from trusted main, never from the candidate. Treat artifacts as data.
set -euo pipefail
export LC_ALL=C
[[ "$GH_REPO" == zdrastes/path-of-assistant && "$GITHUB_REF" == refs/heads/main ]]
[[ "$TAG" =~ ^v[0-9]+\.[0-9]+\.[0-9]+$ && "$CANDIDATE" =~ ^[0-9a-f]{40}$ ]]
[[ "$(git rev-parse HEAD)" == "$GITHUB_SHA" ]]
git merge-base --is-ancestor "$GITHUB_SHA" "$CANDIDATE"
git diff --exit-code "$GITHUB_SHA" "$CANDIDATE" -- .github

# A retry can resume only our own draft for this exact SHA.
find_draft() {
  gh api --paginate "repos/$GH_REPO/releases?per_page=100" --jq "
    .[] | select(.tag_name == \"$TAG\") |
    if .draft and .author.login == \"github-actions[bot]\" and .target_commitish == \"$CANDIDATE\"
    then .id else \"blocked\" end"
}
draft=$(find_draft)
[[ -z "$draft" || "$draft" =~ ^[0-9]+$ ]] || { echo "Existing or ambiguous release. Stopping."; exit 1; }

check_refs() {
  local refs main tag
  refs=$(git ls-remote --refs origin refs/heads/main "refs/heads/integration/$TAG" "refs/tags/$TAG")
  main=$(awk '$2 == "refs/heads/main" { print $1 }' <<< "$refs")
  tag=$(awk -v ref="refs/tags/$TAG" '$2 == ref { print $1 }' <<< "$refs")
  if [[ "$CANDIDATE" != "$GITHUB_SHA" ]]; then
    grep -Fxq "$CANDIDATE"$'\t'"refs/heads/integration/$TAG" <<< "$refs"
  fi
  promoted=false
  if [[ -n "$tag" ]]; then
    [[ -n "$draft" && "$tag" == "$CANDIDATE" && "$main" == "$CANDIDATE" ]] || {
      echo "Tag already exists. Refusing to replace it."
      exit 1
    }
    promoted=true
  else
    [[ "$main" == "$GITHUB_SHA" ]]
  fi
}

check_refs
mkdir upload
for file in PathOfAssistant-win.zip PathOfAssistant-Setup.exe PathOfAssistant-linux.tar.gz PathOfAssistant-macos.tar.gz install-linux.sh install-macos.sh; do
  matches=(packages/*/"$file" packages/*/*/"$file")
  found=0
  for path in "${matches[@]}"; do
    if [[ -s "$path" && ! -L "$path" ]]; then cp "$path" "upload/$file"; found=$((found+1)); fi
  done
  [[ "$found" == 1 ]]
done
cd upload
sha256sum * > SHA256SUMS

# Upload before advancing main. Retry only missing assets, never overwrite a file.
if [[ -z "$draft" ]]; then
  gh release create "$TAG" --target "$CANDIDATE" --draft --title "Path of Assistant $TAG · zdrastes" \
  --notes "Based on ariftahab/path-of-assistant $TAG. Includes Alt+E sale appraisals, 24-hour forecasts, merchant sync and manual fork updates. Reload the unpacked merchant extension after updating. macOS archive built on Linux, native macOS runtime unverified."
  draft=$(find_draft)
  [[ "$draft" =~ ^[0-9]+$ ]]
fi

# Check all seven remote digests, including SHA256SUMS, before making anything public.
assets() {
  gh api "repos/$GH_REPO/releases/$draft/assets?per_page=100" --jq \
    '.[] | if .state == "uploaded" then (.digest + "  " + .name) else "incomplete" end' | LC_ALL=C sort
}
expected=$(sha256sum * | sed 's/^/sha256:/' | LC_ALL=C sort)
actual=$(assets)
if [[ -n "$actual" ]]; then
  [[ -z "$(LC_ALL=C comm -13 <(echo "$expected") <(echo "$actual"))" ]] || {
    echo "Draft contains unexpected or changed files. Review manually."
    exit 1
  }
fi
missing=()
for file in *; do
  grep -Fxq "sha256:$(sha256sum "$file")" <<< "$actual" || missing+=("$file")
done
if (( ${#missing[@]} )); then
  gh release upload "$TAG" "${missing[@]}"
fi
[[ "$(assets)" == "$expected" ]]
[[ "$(find_draft)" == "$draft" ]]
check_refs
if [[ "$promoted" == false ]]; then
  # The ancestry check only permits fast-forward. Check both leases at push time.
  git push --atomic --force-with-lease="refs/heads/main:$GITHUB_SHA" \
    --force-with-lease="refs/tags/$TAG:" origin "$CANDIDATE:refs/heads/main" "$CANDIDATE:refs/tags/$TAG"
fi
gh api --method PATCH "repos/$GH_REPO/releases/$draft" -F draft=false -f make_latest=true --silent
