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
if git show-ref --verify --quiet "refs/remotes/origin/$branch"; then
  # A previous run or a maintainer may already have resolved conflicts.
  candidate=$(git rev-parse "refs/remotes/origin/$branch")
  git merge-base --is-ancestor "$upstream" "$candidate"
  git merge-base --is-ancestor "$GITHUB_SHA" "$candidate" || {
    echo "Refresh $branch with current main before retrying." >> "$GITHUB_STEP_SUMMARY"
    exit 1
  }
else
  git config user.name "github-actions[bot]"
  git config user.email "41898282+github-actions[bot]@users.noreply.github.com"
  git switch -c "$branch"
  if ! git merge --no-ff --no-commit "$upstream"; then
    echo "Merge blocked for $tag. Create $branch locally from main and merge upstream commit $upstream. Conflicts:" >> "$GITHUB_STEP_SUMMARY"
    git diff --name-only --diff-filter=U >> "$GITHUB_STEP_SUMMARY"
    exit 1
  fi
  # Review upstream automation separately. Do not give it the fork's token.
  git restore --source="$GITHUB_SHA" --staged --worktree -- .github
  git commit -m "Integrate upstream $tag for review"
  candidate=$(git rev-parse HEAD)
  git push origin "HEAD:refs/heads/$branch"
fi
git show "$candidate:backend/app/main.py" | grep -F "version=\"${tag#v}\"," >/dev/null
echo "candidate=$candidate" >> "$GITHUB_OUTPUT"
echo "Review [$branch](https://github.com/zdrastes/path-of-assistant/compare/main...$branch) after CI. Upstream workflow changes require separate review." >> "$GITHUB_STEP_SUMMARY"
