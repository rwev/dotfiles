link_zshrc_files() {
  link_file "$DOTFILES_DIR/.zshrc"           "$HOME/.zshrc.core"
  link_file "$DOTFILES_DIR/.zsh_plugins.txt" "$HOME/.zsh_plugins.txt"
}

install_zshrc() {
  link_zshrc_files
  ensure_zshrc_loader
}

link_gitconfig() {
  link_file "$DOTFILES_DIR/.gitconfig"       "$HOME/.gitconfig"
}

# Keep ~/.zshrc untracked so other installers can append PATH and init lines.
ensure_zshrc_loader() {
  local zshrc="$HOME/.zshrc" tmp verb=create read_only=false
  local marker='source "$HOME/.zshrc.core"'

  # A preview leaves the link in place, so do not read through it.
  if [[ -L "$zshrc" ]]; then
    backup_file "$zshrc"
  elif [[ -f "$zshrc" ]]; then
    if grep -q '^[^#]*source "\$HOME/\.zshrc\.core"' "$zshrc"; then
      unchanged "$zshrc"
      return
    fi
    verb=add
  fi
  if ! $DRY_RUN; then
    tmp="$(mktemp "${zshrc}.tmp.XXXXXX")"
    # The redirect below keeps the mode that this copy sets.
    [[ ! -f "$zshrc" ]] || cp -p "$zshrc" "$tmp"
    if [[ ! -w "$tmp" ]]; then
      read_only=true
      chmod u+w "$tmp"
    fi
    # Bash 3.2 does not apply set -e to a failed redirect on a group.
    {
      printf '%s\n' "$marker" &&
        if [[ -f "$zshrc" ]]; then
          printf '\n' && cat "$zshrc"
        fi
    } > "$tmp" || { rm -f "$tmp"; return 1; }
    ! $read_only || chmod u-w "$tmp"
    mv "$tmp" "$zshrc"
  fi
  changed "$verb" "$zshrc" "loader line"
}

# Set zsh as the default shell
set_default_shell() {
  local zsh_path
  zsh_path="$(command -v zsh || true)"

  if [[ -z "$zsh_path" ]]; then
    if $DRY_RUN; then
      changed update "default shell" "zsh, after installation"
      return
    fi
    error "zsh not found in PATH after install — cannot set as default shell"
    exit 1
  fi

  # Add to /etc/shells if missing
  if ! grep -qxF "$zsh_path" /etc/shells 2>/dev/null; then
    run sudo sh -c "echo '$zsh_path' >> /etc/shells"
    changed add /etc/shells "$zsh_path"
  fi

  if [[ "${SHELL:-}" == "$zsh_path" ]]; then
    unchanged "default shell ($zsh_path)"
    return
  fi

  $DRY_RUN || info "Changing default shell to $zsh_path (will prompt for password)"
  run chsh -s "$zsh_path"
  changed update "default shell" "$zsh_path"
  $DRY_RUN || info "Re-login to apply the new default shell."
}

# Bootstrap antidote
install_antidote() {
  if [[ -d "$ANTIDOTE_DIR" ]]; then
    unchanged "$ANTIDOTE_DIR"
    return
  fi

  run git clone --depth=1 https://github.com/mattmc3/antidote.git "$ANTIDOTE_DIR"
  changed create "$ANTIDOTE_DIR" "antidote plugin manager"
}
