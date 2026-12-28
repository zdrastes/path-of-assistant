#!/usr/bin/env bash
# Run only from the fork's trusted main checkout. Never execute upstream code in this job.
set -euo pipefail
tag=$1
[[ "$tag" =~ ^v[0-9]+\.[0-9]+\.[0-9]+$ ]]
version=$(sed -nE 's/^ +version="([0-9]+\.[0-9]+\.[0-9]+)",.*/v\1/p' backend/app/main.py)
[[ "$version" =~ ^v[0-9]+\.[0-9]+\.[0-9]+$ ]]
if [[ "$version" == "$tag" || "$(printf '%s\n' "$tag" "$version" | sort -V | tail -1)" != "$tag" ]]; then
  echo "Already at $version or newer than $tag." >> "$GITHUB_STEP_SUMMARY"
  exit 0
fi
branch="integration/$tag"
git fetch --no-tags https://github.com/ariftahab/path-of-assistant.git "refs/tags/$tag"
upstream=$(git rev-parse 'FETCH_HEAD^{commit}')
[[ "$(git rev-parse HEAD)" == "$GITHUB_SHA" ]]
git config user.name "github-actions[bot]"
git config user.email "41898282+github-actions[bot]@users.noreply.github.com"

# Compute the merge without checking out upstream files in a write-enabled job.
# Recompute on retries. An existing integration branch is not proof of a clean merge.
if ! tree=$(git merge-tree --write-tree --no-messages "$GITHUB_SHA" "$upstream"); then
  echo "Merge blocked for $tag. Resolve conflicts with $upstream manually and review before release." >> "$GITHUB_STEP_SUMMARY"
  exit 1
fi
git read-tree "$tree"
git restore --source="$GITHUB_SHA" --staged -- .github
tree=$(git write-tree)
git read-tree "$GITHUB_SHA"
git show "$tree:backend/app/main.py" | grep -F "version=\"${tag#v}\"," >/dev/null

if git show-ref --verify --quiet "refs/remotes/origin/$branch"; then
  candidate=$(git rev-parse "refs/remotes/origin/$branch")
  if [[ "$(git show -s --format='%T %P' "$candidate")" != "$tree $GITHUB_SHA $upstream" ]]; then
    echo "$branch differs from the clean merge. Review it manually." >> "$GITHUB_STEP_SUMMARY"
    exit 1
  fi
else
  candidate=$(git commit-tree "$tree" -p "$GITHUB_SHA" -p "$upstream" -m "Integrate upstream $tag")
  git push origin "$candidate:refs/heads/$branch"
fi
echo "candidate=$candidate" >> "$GITHUB_OUTPUT"
echo "release_tag=$tag" >> "$GITHUB_OUTPUT"
echo "Testing [$branch](https://github.com/zdrastes/path-of-assistant/commit/$candidate) for automatic release. Fork workflows retained." >> "$GITHUB_STEP_SUMMARY"
