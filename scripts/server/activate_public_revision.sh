#!/usr/bin/env bash
set -Eeuo pipefail

revision="${1:-}"
git_root="${2:-${FACTORTESTER_REMOTE_GIT_ROOT:-/opt/factortester}}"
container_root="${3:-${FACTORTESTER_REMOTE_CONTAINER_ROOT:-/opt/factortester-container}}"
production_env="${4:-${FACTORTESTER_REMOTE_PUBLIC_ENV:-/etc/factortester-container/public.env}}"
release_retention="${5:-${FACTORTESTER_PUBLIC_RELEASE_RETENTION:-3}}"
native_build_id="${6:-}"
prepare_only="${7:-0}"
cleanup_releases="${8:-0}"
python_cache_root="${9:-${TR_PUBLIC_PYTHON_CACHE_ROOT:-$container_root/python-deps-cache}}"
if [[ -n "$python_cache_root" ]] && ! [[ "$python_cache_root" =~ ^/[A-Za-z0-9._/-]+$ &&
  "$python_cache_root" != / && "$python_cache_root/" != *"/../"* && "$python_cache_root/" != *"/./"* ]]; then
  echo "Python dependency cache must be a safe absolute directory" >&2
  exit 2
fi
[[ "$cleanup_releases" == "0" || "$cleanup_releases" == "1" ]] || {
  echo "cleanup-releases must be 0 or 1" >&2
  exit 2
}
release_root="$container_root/releases"
release_path="$release_root/$revision"
next_env="$production_env.next-$revision"
rollback_env="$production_env.before-$revision"
deployment_log="$git_root/deployments.log"
publish_lock="$git_root/.publish.lock"

[[ "$prepare_only" == "0" || "$prepare_only" == "1" ]] || {
  echo "prepare-only must be 0 or 1" >&2
  exit 2
}

[[ "$revision" =~ ^[0-9a-f]{40}$ ]] || {
  echo "revision must be a full Git SHA" >&2
  exit 2
}
[[ "$release_retention" =~ ^[1-9][0-9]*$ ]] || {
  echo "FACTORTESTER_PUBLIC_RELEASE_RETENTION must be a positive integer" >&2
  exit 2
}
[[ "$native_build_id" =~ ^[0-9a-f]{64}$ ]] || { echo "verified native build identity required" >&2; exit 2; }
native_context="$container_root/native-wheels/$native_build_id"
[[ -f "$native_context/checksums.sha256" && "$(cat "$native_context/build-id.txt")" == "$native_build_id" ]] || { echo "missing native artifact context" >&2; exit 2; }
(cd "$native_context" && sha256sum -c checksums.sha256)
for command in awk chmod date docker find flock git install python3 sed sudo touch; do
  command -v "$command" >/dev/null || {
    echo "missing deployment command: $command" >&2
    exit 2
  }
done
[[ -d "$git_root/repo.git" ]] || {
  echo "missing public bare repository: $git_root/repo.git" >&2
  exit 2
}
sudo test -f "$production_env"
git --git-dir="$git_root/repo.git" cat-file -e "$revision^{commit}"

cleanup_old_application_releases() {
  local app_container_id current_image_ref expected_suffix image_repository
  local image_inventory
  local created_at repository tag release_candidate
  local keep_count=0
  declare -A keep_revisions=()
  declare -A blocked_worktrees=()

  while IFS=$'\t' read -r _ deployed_revision state; do
    [[ "$state" == "verified" ]] || continue
    [[ "$deployed_revision" =~ ^[0-9a-f]{40}$ ]] || continue
    [[ -z "${keep_revisions[$deployed_revision]:-}" ]] || continue
    keep_revisions["$deployed_revision"]=1
    ((keep_count += 1))
    ((keep_count >= release_retention)) && break
  done < <(
    awk '{ lines[NR] = $0 } END { for (i = NR; i >= 1; i--) print lines[i] }' \
      "$deployment_log"
  )
  keep_revisions["$revision"]=1

  if ! app_container_id="$(
    sudo env FACTORTESTER_PUBLIC_DOCKER_ENV_FILE="$production_env" \
      bash "$public_script" container-id factortester-public
  )" || [[ -z "$app_container_id" ]]; then
    echo "Warning: cannot identify the application container; skipping release cleanup" >&2
    return 0
  fi
  if ! current_image_ref="$(
    sudo docker inspect --format '{{.Config.Image}}' "$app_container_id"
  )"; then
    echo "Warning: cannot identify the application image; skipping release cleanup" >&2
    return 0
  fi
  expected_suffix=":$revision"
  if [[ "$current_image_ref" != *"$expected_suffix" ]]; then
    echo "Warning: current image is not tagged with $revision; skipping release cleanup" >&2
    return 0
  fi
  image_repository="${current_image_ref%"$expected_suffix"}"
  if ! image_inventory="$(
    sudo docker image ls --format '{{.Repository}}\t{{.Tag}}\t{{.CreatedAt}}'
  )"; then
    echo "Warning: cannot list application images; skipping release cleanup" >&2
    return 0
  fi

  while IFS=$'\t' read -r repository tag created_at; do
    [[ "$repository" == "$image_repository" ]] || continue
    [[ "$tag" =~ ^[0-9a-f]{40}$ ]] || continue
    [[ -z "${keep_revisions[$tag]:-}" ]] || continue
    if ! sudo docker image rm "$repository:$tag"; then
      blocked_worktrees["$tag"]=1
      echo "Warning: could not remove old application image $repository:$tag" >&2
      continue
    fi
    echo "Removed old application image $tag (created $created_at)"
  done <<< "$image_inventory"

  while IFS= read -r release_candidate; do
    tag="${release_candidate##*/}"
    [[ "$tag" =~ ^[0-9a-f]{40}$ ]] || continue
    [[ -z "${keep_revisions[$tag]:-}" ]] || continue
    [[ -z "${blocked_worktrees[$tag]:-}" ]] || continue
    if ! git --git-dir="$git_root/repo.git" worktree remove "$release_candidate"; then
      echo "Warning: could not remove old release worktree $release_candidate" >&2
    else
      echo "Removed old application worktree $tag"
    fi
  done < <(find "$release_root" -mindepth 1 -maxdepth 1 -type d -print)
}

install -d "$release_root"
exec 9>"$publish_lock"
flock -n 9 || {
  echo "another public release is in progress" >&2
  exit 75
}
chmod 0600 "$publish_lock"
touch "$deployment_log"
chmod 0600 "$deployment_log"

if [[ ! -e "$release_path/.git" ]]; then
  git --git-dir="$git_root/repo.git" worktree add \
    --detach "$release_path" "$revision" >/dev/null
fi
[[ "$(git -C "$release_path" rev-parse HEAD)" == "$revision" ]]

sudo cp "$production_env" "$next_env"
sudo sed -i \
  "s/^FACTORTESTER_REVISION=.*/FACTORTESTER_REVISION=$revision/" \
  "$next_env"
sudo chmod 0600 "$next_env"
if sudo grep -q '^TR_NATIVE_WHEEL_CONTEXT=' "$next_env"; then
  sudo sed -i "s|^TR_NATIVE_WHEEL_CONTEXT=.*|TR_NATIVE_WHEEL_CONTEXT=$native_context|" "$next_env"
else
  printf 'TR_NATIVE_WHEEL_CONTEXT=%s\n' "$native_context" | sudo tee -a "$next_env" >/dev/null
fi


public_script="$release_path/scripts/server/factortester_public_container.sh"
old_revision="$(
  sudo sed -n 's/^FACTORTESTER_REVISION=//p' "$production_env" | head -n 1
)"
[[ "$old_revision" =~ ^[0-9a-f]{40}$ ]] || {
  echo "Current production revision is invalid: $old_revision" >&2
  exit 1
}
# A stale env revision selects the wrong dependency cache and rollback image.
# Refuse before building or stopping anything; reconcile deployment state first.
current_container="$(sudo env FACTORTESTER_PUBLIC_DOCKER_ENV_FILE="$production_env" \
  bash "$public_script" container-id factortester-public)"
[[ -n "$current_container" ]] || { echo "current application container is missing" >&2; exit 1; }
current_image="$(sudo docker inspect --format '{{.Config.Image}}' "$current_container")"
[[ "$current_image" == *":$old_revision" ]] || {
  echo "configured revision does not match running application; reconcile before release" >&2
  exit 1
}
if sudo grep -q '^FACTORTESTER_PUBLIC_CACHE_FROM=' "$next_env"; then
  sudo sed -i \
    "s|^FACTORTESTER_PUBLIC_CACHE_FROM=.*|FACTORTESTER_PUBLIC_CACHE_FROM=factortester-public:$old_revision|" \
    "$next_env"
else
  echo "FACTORTESTER_PUBLIC_CACHE_FROM=factortester-public:$old_revision" \
    | sudo tee -a "$next_env" >/dev/null
fi
nautilus_revision="$(git -C "$release_path" rev-parse HEAD:vendor/nautilus_trader)"
cache_plan="$(sudo env FACTORTESTER_PUBLIC_DOCKER_ENV_FILE="$next_env" \
  FACTORTESTER_NAUTILUS_VENDOR_REVISION="$nautilus_revision" \
  TR_PUBLIC_PYTHON_SOURCE_ROOT="$release_root/$old_revision" \
  TR_PUBLIC_PYTHON_SOURCE_IMAGE="$current_image" \
  TR_PUBLIC_PYTHON_CACHE_ROOT="$python_cache_root" \
  bash "$public_script" python-cache-plan)"
# A prepare-only run may already have produced this exact image. Reusing it
# must not reserve another build's disk/RAM or restart the native builder.
reuse_status=0
python_deps_id="$(python3 -c 'import json,sys; print(json.load(sys.stdin)["identity"])' <<< "$cache_plan")"
python3 "$release_path/scripts/server/public_prebuilt_image.py" \
  --image "factortester-public:$revision" --revision "$revision" \
  --nautilus-revision "$nautilus_revision" --python-deps-id "$python_deps_id" || reuse_status=$?
if [[ "$reuse_status" == "3" ]]; then
snapshot_mib="$(python3 -c 'import json,sys; print(json.load(sys.stdin)["snapshot_mib"])' <<< "$cache_plan")"
sudo bash "$release_path/scripts/server/check_public_build_capacity.sh" \
  --cache-root "$python_cache_root" --snapshot-mib "$snapshot_mib"
sudo env FACTORTESTER_PUBLIC_DOCKER_ENV_FILE="$next_env" \
  FACTORTESTER_NAUTILUS_VENDOR_REVISION="$nautilus_revision" \
  TR_PUBLIC_PYTHON_SOURCE_ROOT="$release_root/$old_revision" \
  TR_PUBLIC_PYTHON_SOURCE_IMAGE="$current_image" \
  TR_PUBLIC_PYTHON_CACHE_ROOT="$python_cache_root" \
  bash "$public_script" build factortester-public
elif [[ "$reuse_status" != "0" ]]; then
  exit "$reuse_status"
fi
if [[ "$prepare_only" == "1" ]]; then
  # The new immutable source/image is available for reviewed migration jobs.
  # Keep the running application and its configuration untouched. Activation
  # repeats the version/cache checks and obtains a new backup before stopping it.
  printf '{"status":"prepared","revision":"%s","native_build_id":"%s","application_activated":false}\n' \
    "$revision" "$native_build_id"
  exit 0
fi
postgres_before="$(
  sudo env FACTORTESTER_PUBLIC_DOCKER_ENV_FILE="$production_env" \
    bash "$public_script" container-id postgresql-control
)"
[[ -n "$postgres_before" ]]
postgres_before="$(sudo docker inspect --format '{{.Id}}' "$postgres_before")"
postgres_table_count_before="$(
  sudo env FACTORTESTER_PUBLIC_DOCKER_ENV_FILE="$production_env" \
    bash "$public_script" control-table-count | tr -d '\r\n'
)"
[[ "$postgres_table_count_before" =~ ^[0-9]+$ ]]
sudo env FACTORTESTER_PUBLIC_DOCKER_ENV_FILE="$production_env" \
  bash "$public_script" backup
sudo cp "$production_env" "$rollback_env"
sudo chmod 0600 "$rollback_env"

switched=0
app_stopped=0
graph_migration_started=0
graph_migration_attempt="$(date -u +%Y%m%dT%H%M%SZ)-$$"
switch_env="$production_env.switch-$revision"
rollback() {
  status=$?
  trap - ERR INT TERM
  local rollback_ok=1
  if [[ "$switched" == "1" ]]; then
    echo "Public release failed; rolling back to $old_revision" >&2
  fi
  if [[ "$switched" == "1" || "$app_stopped" == "0" ]]; then
    if ! sudo env FACTORTESTER_PUBLIC_DOCKER_ENV_FILE="$production_env" \
      bash "$public_script" stop-app; then
      echo "Rollback stopped: could not stop the current application" >&2
      rollback_ok=0
    else
      app_stopped=1
    fi
  fi
  if [[ "$graph_migration_started" == "1" && "$rollback_ok" == "1" ]]; then
    echo "Restoring pre-cutover SQLite and Graph-file snapshot" >&2
    if ! sudo env FACTORTESTER_PUBLIC_DOCKER_ENV_FILE="$next_env" \
      bash "$public_script" restore-graph-removal "$graph_migration_attempt"; then
      echo "Rollback stopped: pre-cutover data restoration failed; application remains stopped" >&2
      rollback_ok=0
    fi
  fi
  if [[ "$rollback_ok" == "1" ]]; then
    if [[ "$switched" == "1" ]]; then
      if ! sudo cp "$rollback_env" "$production_env"; then
        echo "Rollback stopped: could not restore prior release configuration" >&2
        rollback_ok=0
      fi
    fi
    if [[ "$rollback_ok" == "1" ]]; then
      old_script="$release_root/$old_revision/scripts/server/factortester_public_container.sh"
      if ! sudo env FACTORTESTER_PUBLIC_DOCKER_ENV_FILE="$production_env" \
        bash "$old_script" restart-app; then
        echo "Rollback could not restart prior application $old_revision" >&2
        rollback_ok=0
      fi
    fi
  fi
  if ! sudo rm -f "$switch_env"; then
    echo "Warning: could not remove the temporary release configuration" >&2
  fi
  exit "$status"
}
trap rollback ERR INT TERM

sudo env FACTORTESTER_PUBLIC_DOCKER_ENV_FILE="$production_env" \
  bash "$public_script" stop-app
app_stopped=1

graph_plan="$(sudo env FACTORTESTER_PUBLIC_DOCKER_ENV_FILE="$next_env" \
  bash "$public_script" graph-removal-dry-run)"
echo "Research Graph cutover preflight: $graph_plan"
graph_ready="$(printf '%s' "$graph_plan" | python3 -c \
  'import json,sys; print(str(json.load(sys.stdin).get("ready_to_apply", False)).lower())')"
graph_work_required="$(printf '%s' "$graph_plan" | python3 -c \
  'import json,sys; print(str(json.load(sys.stdin).get("work_required", False)).lower())')"
[[ "$graph_ready" == "true" ]] || {
  echo "Research Graph cutover preflight has blockers; old release will be restarted" >&2
  exit 1
}
if [[ "$graph_work_required" == "true" ]]; then
  graph_migration_started=1
  graph_apply="$(sudo env FACTORTESTER_PUBLIC_DOCKER_ENV_FILE="$next_env" \
    bash "$public_script" graph-removal-apply "$graph_migration_attempt")"
  echo "Research Graph cutover result: $graph_apply"
  graph_applied="$(printf '%s' "$graph_apply" | python3 -c \
    'import json,sys; print(str(json.load(sys.stdin).get("applied", False)).lower())')"
  [[ "$graph_applied" == "true" ]] || {
    echo "Research Graph cutover did not report a verified apply" >&2
    exit 1
  }
  graph_after="$(sudo env FACTORTESTER_PUBLIC_DOCKER_ENV_FILE="$next_env" \
    bash "$public_script" graph-removal-dry-run)"
  printf '%s' "$graph_after" | python3 -c '
import json, sys
before, after = json.loads(sys.argv[1]), json.load(sys.stdin)
if not after.get("ready_to_apply") or after.get("work_required"):
    raise SystemExit("Graph-free post-cutover inventory failed")
if before.get("preserved_rows") != after.get("preserved_rows"):
    raise SystemExit("ordinary table row counts changed during Graph cutover")
' "$graph_plan"
  echo "Research Graph cutover post-check passed; preserved table row counts match"
fi

sudo cp "$next_env" "$switch_env"
sudo chmod 0600 "$switch_env"
switched=1
sudo mv "$switch_env" "$production_env"
sudo env FACTORTESTER_PUBLIC_DOCKER_ENV_FILE="$production_env" \
  bash "$public_script" restart-app
app_stopped=0
sudo env FACTORTESTER_PUBLIC_DOCKER_ENV_FILE="$production_env" \
  bash "$public_script" verify
sudo env FACTORTESTER_PUBLIC_DOCKER_ENV_FILE="$production_env" \
  bash "$public_script" restore-check "$postgres_table_count_before"

postgres_after="$(
  sudo env FACTORTESTER_PUBLIC_DOCKER_ENV_FILE="$production_env" \
    bash "$public_script" container-id postgresql-control
)"
[[ -n "$postgres_after" ]]
postgres_after="$(sudo docker inspect --format '{{.Id}}' "$postgres_after")"
[[ "$postgres_before" == "$postgres_after" ]] || {
  echo "PostgreSQL container changed during application release" >&2
  exit 1
}

switched=0
trap - ERR INT TERM
if ! sudo env FACTORTESTER_PUBLIC_DOCKER_ENV_FILE="$production_env" \
  TR_PUBLIC_PYTHON_CACHE_ROOT="$python_cache_root" \
  bash "$public_script" python-cache-promote; then
  echo "Warning: Python dependency cache promotion failed; the verified application remains online" >&2
fi
if ! sudo rm -f "$next_env"; then
  echo "Warning: candidate release configuration was retained" >&2
fi
printf '%s\t%s\t%s\n' \
  "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "$revision" "verified" \
  >> "$deployment_log"
# Removing retained release worktrees/images requires explicit cleanup scope.
# The named BuildKit caches already have their own GC budget; never prune the
# host's unrelated Docker images or global builder cache during a release.
if [[ "$cleanup_releases" == "1" ]]; then
  cleanup_old_application_releases
fi
echo "Published public main $revision; PostgreSQL container preserved; release cleanup=$cleanup_releases retention=$release_retention"
