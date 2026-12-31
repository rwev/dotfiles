# Native JSON overrides stay local. Invalid input is backed up, not discarded.
json_is_object() {
  jq -e -s 'length == 1 and (.[0] | type == "object")' "$@" >/dev/null 2>&1
}

# Shared jq helpers. Arrays are leaves, but Claude sandbox lists merge entry by entry.
JSON_LEAF_DEFS='
  def at($p): try getpath($p) catch null;
  def leaves: [paths(type != "object" or length == 0) | select(all(.[]; type == "string"))];
  def put($p; $v): reduce range(1; $p | length) as $i (.;
    if (at($p[:$i]) | type) == "object" then . else setpath($p[:$i]; {}) end) | setpath($p; $v);
  def names: map(join(".")) | join(", ");
  def sandbox_list($p; $docs):
    $p[0] == "sandbox" and ($docs | all(at($p) | type | . == "array" or . == "null"));
  def add_new($more): reduce $more[] as $v (.; if index([$v]) then . else . + [$v] end);
'

# Move each app change since the last run into the next local file. A local edit
# to the same key wins.
keep_app_changes() {
  local live="$1" last="$2" next_local="$3" tracked="$4" local_override="$5" kind="$6" tmp="$3.kept" kept dropped
  json_is_object "$live" && json_is_object "$last" || return 0
  jq -n --slurpfile live "$live" --slurpfile last "$last" --slurpfile local "$next_local" \
    --slurpfile tracked "$tracked" --arg kind "$kind" "$JSON_LEAF_DEFS"'
    $live[0] as $live | $last[0] as $last | $local[0] as $local | $tracked[0] as $tracked
    | def untouched($p): ($local | at($p)) as $v | $v == null or $v == ($last | at($p));
    # A local sandbox list holds only additions, so compare it by entry and keep repo defaults out of it.
    ([($live, $last) | leaves[]] | unique
      | map(. as $p | select($kind == "claude" and sandbox_list($p; [$live, $last, $local])))) as $lists
    | [$lists[] | . as $p
        | ($live | at($p) // []) as $now | ($last | at($p) // []) as $before
        | ($local | at($p) // []) as $old | (($tracked | at($p) | arrays) // []) as $defaults
        | ($before - $now) as $gone
        | {
            p: $p,
            new: (($old - $gone) | add_new($now - $before - $defaults)),
            changed: ($old - ($old - $gone) != [] or $now - $before - $defaults - $old != []),
            dropped: ($defaults - ($defaults - $gone) != [])
          }] as $merged
    | [$live | leaves[] | . as $p | select(($lists | index([$p])) == null
        and ($live | at($p)) != ($last | at($p)) and untouched($p))] as $kept
    | [$last | leaves[] | . as $p | select(($lists | index([$p])) == null
        and ($live | at($p)) == null and untouched($p))] as $removed
    | [$merged[] | select(.changed)] as $changed
    | {
        local: (reduce $changed[] as $list
          (reduce $kept[] as $p ($local | delpaths($removed); put($p; $live | at($p)));
           put($list.p; $list.new))),
        kept: ($kept + [$changed[].p] | names),
        dropped: ([$removed[] | . as $p | select(($tracked | at($p)) != null)]
          + [$merged[] | select(.dropped) | .p] | names)
      }' > "$tmp" || return
  kept="$(jq -r .kept "$tmp")" || return
  dropped="$(jq -r .dropped "$tmp")" || return
  [[ -z "$kept" ]] || info "Keeping settings changed in the app, now in $(display_path "$local_override"): $kept"
  [[ -z "$dropped" ]] || warn "Removed in the app, but this repo sets them again: $dropped"
  jq -e --slurpfile local "$next_local" '.local == $local[0]' "$tmp" >/dev/null ||
    jq .local "$tmp" > "$next_local"
}

# With no copy from an earlier run, an app change looks the same as a changed default.
report_replaced_settings() {
  local live="$1" next="$2" local_override="$3" kind="$4" replaced
  json_is_object "$live" || return 0
  replaced="$(jq -nr --slurpfile live "$live" --slurpfile next "$next" --arg kind "$kind" "$JSON_LEAF_DEFS"'
    $live[0] as $live | $next[0] as $next
    | [$live | leaves[] | . as $p | select(($live | at($p)) != ($next | at($p)))
        | select($kind != "claude" or (sandbox_list($p; [$live, $next])
            and ($live | at($p) // []) - ($next | at($p) // []) == [] | not))] | names')" || return
  [[ -z "$replaced" ]] ||
    warn "Replacing these values in $(display_path "$live"): $replaced. To keep one, copy it from the backup to $(display_path "$local_override") and rerun."
}

# A local deny list replaces the tracked one, so new deny rules can go missing.
warn_missing_deny_rules() {
  local tracked="$1" next="$2" local_override="$3" missing
  missing="$(jq -nr --slurpfile tracked "$tracked" --slurpfile next "$next" '
    ($next[0].permissions.deny? // []) as $deny | $tracked[0].permissions.deny // []
    | if ($deny | type) == "array" then . - $deny else . end | join(", ")')" || return
  [[ -z "$missing" ]] || warn "The deny list in $(display_path "$local_override") leaves out: $missing"
}

# Fill a sibling temporary file before the backup moves the old one, so a failed write leaves it in place.
apply_json_file() {
  local src="$1" dest="$2" backup="$3" verb=create tmp=""
  if [[ -f "$dest" && ! -L "$dest" ]] && cmp -s "$src" "$dest"; then
    unchanged "$dest"
    return
  fi
  [[ ! -e "$dest" && ! -L "$dest" ]] || verb=update
  if ! $DRY_RUN; then
    tmp="$(mktemp "${dest}.tmp.XXXXXX")" || return
    cp "$src" "$tmp" || { rm "$tmp"; return 1; }
  fi
  if $backup && [[ "$verb" == update ]]; then
    backup_file "$dest" || { [[ -z "$tmp" ]] || rm "$tmp"; return 1; }
  fi
  $DRY_RUN || mv "$tmp" "$dest" || { rm "$tmp"; return 1; }
  changed "$verb" "$dest"
}

# Calculate both files in $work before the first write to either one.
merge_json_in() {
  local work="$1" dotfiles_src="$2" dest="$3" local_override="$4" kind="$5" last="$6"
  local next_local="$1/local.json" next="$1/next.json" captured="" empty='{}' status_command=""
  local local_backup=false last_backup=false
  local old_persona='~/.claude/output-styles/my-humble-servant.md' persona='~/.agents/personas/my-humble-servant.md'
  if ! json_is_object "$dotfiles_src"; then
    error "Expected one JSON object in $(display_path "$dotfiles_src")"
    return 1
  fi
  if [[ -L "$dest" ]]; then
    if [[ "$(readlink "$dest")" != "$dotfiles_src" && -f "$dest" ]]; then
      captured="$(cat "$dest")" || return
    fi
  elif [[ -f "$dest" && ! -e "$local_override" && ! -L "$local_override" ]]; then
    captured="$(cat "$dest")" || return
  fi
  if [[ -L "$local_override" && -f "$local_override" ]]; then
    captured="$(cat "$local_override")" || return
  fi
  if [[ -f "$local_override" && ! -L "$local_override" ]]; then
    cat "$local_override" > "$next_local" || return
    # Preserve both sources when an override already exists.
    if [[ -n "$captured" ]] && printf '%s' "$captured" | json_is_object && json_is_object "$local_override"; then
      printf '%s' "$captured" | jq --slurpfile local "$local_override" '. * $local[0]' > "$next_local" || return
    fi
  else
    printf '%s\n' "${captured:-$empty}" > "$next_local" || return
  fi
  if ! json_is_object "$next_local"; then
    printf '%s\n' "$empty" > "$next_local" || return
  fi
  if [[ -L "$local_override" ]] || { [[ -e "$local_override" ]] && ! json_is_object "$local_override"; }; then
    local_backup=true
  fi
  if [[ "$kind" == opencode ]] &&
    jq -e --arg old "$old_persona" '.instructions | type == "array" and any(.[]; . == $old)' "$next_local" >/dev/null; then
    jq --arg old "$old_persona" --arg new "$persona" '.instructions |= map(if . == $old then $new else . end)' \
      "$next_local" > "$work/migrated.json" || return
    mv "$work/migrated.json" "$next_local" || return
  fi
  if [[ -f "$dest" && ! -L "$dest" ]]; then
    keep_app_changes "$dest" "$last" "$next_local" "$dotfiles_src" "$local_override" "$kind" || return
  fi
  if [[ "$kind" == claude && "$CLAUDE_DIR" != "$HOME/.claude" ]]; then
    printf -v status_command '%q' "$CLAUDE_DIR/statusline.sh"
  fi
  jq -s --arg command "$status_command" --arg kind "$kind" "$JSON_LEAF_DEFS"'
    if $command != "" then .[0].statusLine.command = $command else . end
    | . as [$tracked, $local]
    | reduce ($tracked | leaves[] | . as $p
        | select($kind == "claude" and $p[0] == "sandbox" and ($tracked | at($p) | type) == "array"
            # Not at(), which reads a path through a local string as null.
            and ($local | try (getpath($p) | type | . == "array" or . == "null") catch false))) as $p
      ($tracked * $local; setpath($p; [] | add_new(($tracked | at($p)) + ($local | at($p) // []))))' \
    "$dotfiles_src" "$next_local" > "$next" || return
  if [[ ! -f "$last" && -f "$dest" && ! -L "$dest" ]]; then
    report_replaced_settings "$dest" "$next" "$local_override" "$kind" || return
  fi
  if [[ "$kind" == claude ]]; then
    warn_missing_deny_rules "$dotfiles_src" "$next" "$local_override" || return
  fi
  if [[ -L "$last" || -d "$last" ]]; then
    last_backup=true
  fi
  apply_json_file "$next_local" "$local_override" "$local_backup" || return
  apply_json_file "$next" "$dest" true || return
  apply_json_file "$next" "$last" "$last_backup"
}

merge_json_file() {
  local dotfiles_src="$1" dest="$2" local_override="$3" kind="${4:-}" last="${2%.json}.generated.json" work status=0
  ensure_directory "$(dirname "$dest")"
  if $DRY_RUN; then
    if [[ ! -e "$dest" && ! -L "$dest" && ! -e "$local_override" && ! -L "$local_override" &&
      ! -e "$last" && ! -L "$last" ]]; then
      changed create "$local_override"
      changed create "$dest"
      changed create "$last"
      return
    fi
    if ! command -v jq &>/dev/null; then
      info "Did not compare the content of $(display_path "$dest"): jq is missing."
      return
    fi
  fi
  work="$(mktemp -d "${TMPDIR:-/tmp}/dotfiles-merge.XXXXXX")" || return
  merge_json_in "$work" "$dotfiles_src" "$dest" "$local_override" "$kind" "$last" || status=$?
  rm -rf "$work"
  return "$status"
}

# Add missing bare-table TOML defaults and keep existing values.
toml_config_has_key() {
  local file="$1" section="$2" key="$3"
  awk -v wanted_section="$section" -v wanted_key="$key" '
    /^[[:space:]]*\[[^]]+\]/ {
      section = $0
      sub(/^[[:space:]]*\[/, "", section)
      sub(/\].*$/, "", section)
      next
    }
    section == wanted_section && $0 ~ "^[[:space:]]*" wanted_key "[[:space:]]*=" { found = 1; exit }
    END { exit !found }
  ' "$file"
}

toml_insert_default() {
  DOTFILES_TOML_DEFAULT="$3" awk -v section="$2" '
    BEGIN { line = ENVIRON["DOTFILES_TOML_DEFAULT"] }
    /^[[:space:]]*\[[^]]+\][[:space:]]*(#.*)?$/ {
      table = $0
      sub(/^[[:space:]]*\[/, "", table)
      sub(/\].*$/, "", table)
      if (section == "" && !added) { print line; added = 1 }
      if (section != "" && inside && table != section) { print line; inside = 0 }
      if (section != "" && table == section) { inside = 1; found = 1 }
    }
    { print }
    END {
      if (section == "" && !added) print line
      if (section != "" && inside) print line
      if (section != "" && !found) {
        print ""
        print "[" section "]"
        print line
      }
    }
  ' "$1"
}

# The bare-table helpers cannot safely merge alternate TOML forms.
grok_config_can_add_defaults() {
  awk '
    FNR == NR {
      if ($0 ~ /^\[[a-z_][a-z_0-9.]*\]$/) {
        table = substr($0, 2, length($0) - 2)
        defaults[table] = 1
      }
      next
    }
    /^[[:space:]]*\[/ {
      if ($0 !~ /^[[:space:]]*\[[a-z_][a-z_0-9]*(\.[a-z_][a-z_0-9]*)*\][[:space:]]*(#.*)?$/) unsafe = 1
      section = $0
      sub(/^[[:space:]]*\[/, "", section)
      sub(/\].*$/, "", section)
      next
    }
    /"""|\047\047\047/ { unsafe = 1 }
    /^[^=]*["\047][^=]*=/ { unsafe = 1 }
    /^[[:space:]]*[a-z_][a-z_0-9.[:space:]]*=/ {
      key = $0
      sub(/=.*/, "", key)
      gsub(/[[:space:]]/, "", key)
      if (index(key, ".")) unsafe = 1
      value = $0
      sub(/^[^=]*=[[:space:]]*/, "", value)
      if (value ~ /^\{/) unsafe = 1
      path = section == "" ? key : section "." key
      for (table in defaults) {
        if (path == table || index(table, path ".") == 1) unsafe = 1
      }
    }
    END { exit unsafe }
  ' "$2" "$1"
}

install_grok_config() {
  local dest="$1" src="$DOTFILES_DIR/.grok/config.toml" tmp section="" key line continuation status_command="" command_path added=""
  if ! $DRY_RUN && [[ "$GROK_DIR" != "$HOME/.grok" ]]; then
    command_path="$GROK_DIR/statusline.sh"
    command_path="${command_path//\'/\'\\\'\'}"
    status_command="$(printf "'%s'" "$command_path" | jq -Rs .)" || return
  fi
  ensure_directory "$(dirname "$dest")"
  if [[ ! -e "$dest" && ! -L "$dest" ]]; then
    if [[ -z "$status_command" ]]; then
      run cp "$src" "$dest"
    elif ! $DRY_RUN; then
      tmp="$(mktemp "${dest}.tmp.XXXXXX")" || return
      if ! GROK_STATUS_COMMAND="$status_command" awk '
        $0 == "command = \"~/.grok/statusline.sh\"" { print "command = " ENVIRON["GROK_STATUS_COMMAND"]; next }
        { print }
      ' "$src" > "$tmp"; then
        rm "$tmp"
        return 1
      fi
      mv "$tmp" "$dest" || { rm "$tmp"; return 1; }
    fi
    changed create "$dest"
    return
  fi
  [[ -f "$dest" ]] || { error "Not a config file: $(display_path "$dest")"; return 1; }
  if ! grok_config_can_add_defaults "$dest" "$src"; then
    warn "Preserving alternate Grok TOML syntax; add missing tracked defaults locally"
    unchanged "$dest"
    return
  fi
  while IFS= read -r line; do
    if [[ "$line" =~ ^\[([a-z_][a-z_0-9.]*)\]$ ]]; then
      section="${BASH_REMATCH[1]}"
      continue
    fi
    [[ "$line" =~ ^([a-z_][a-z_0-9]*)[[:space:]]*= ]] || continue
    key="${BASH_REMATCH[1]}"
    if [[ "$line" =~ =[[:space:]]*\[[[:space:]]*$ ]]; then
      while IFS= read -r continuation; do
        line+=$'\n'"$continuation"
        [[ "$continuation" =~ ^[[:space:]]*\][[:space:]]*$ ]] && break
      done
    fi
    toml_config_has_key "$dest" "$section" "$key" && continue
    if [[ "$section" == ui.status_line && "$key" == command && -n "$status_command" ]]; then
      line="command = $status_command"
    fi
    added+="${added:+, }${section:+$section.}$key"
    $DRY_RUN && continue
    tmp="$(mktemp "${dest}.tmp.XXXXXX")"
    if ! toml_insert_default "$dest" "$section" "$line" > "$tmp"; then
      rm "$tmp"
      return 1
    fi
    if [[ -L "$dest" ]]; then
      backup_file "$dest" || { rm "$tmp"; return 1; }
    fi
    mv "$tmp" "$dest" || { rm "$tmp"; return 1; }
  done < "$src"
  if [[ -z "$added" ]]; then
    unchanged "$dest"
    return
  fi
  # A real run backs up a link at the first insert; a preview reports it here.
  if $DRY_RUN && [[ -L "$dest" ]]; then
    backup_file "$dest" || return
  fi
  changed add "$dest" "$added"
}
