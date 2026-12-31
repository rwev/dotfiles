# Install required packages
select_package_manager() {
  if command -v apt-get &>/dev/null; then
    PACKAGE_MANAGER=apt-get
  elif command -v brew &>/dev/null; then
    PACKAGE_MANAGER=brew
  elif command -v dnf &>/dev/null; then
    PACKAGE_MANAGER=dnf
  elif command -v pacman &>/dev/null; then
    PACKAGE_MANAGER=pacman
  fi
}

install_with_package_manager() {
  case "$PACKAGE_MANAGER" in
    apt-get) run sudo apt-get install -y "$@" ;;
    brew) run brew install "$@" ;;
    dnf) run sudo dnf install -y "$@" ;;
    pacman) run sudo pacman -S --noconfirm "$@" ;;
    *) return 1 ;;
  esac
}

install_packages() {
  local packages=() name

  # jq is required by agent installation.
  for name in zsh fzf git jq; do
    if command -v "$name" &>/dev/null; then
      unchanged "$name"
    else
      packages+=("$name")
    fi
  done

  [[ ${#packages[@]} -gt 0 ]] || return 0

  if [[ -z "$PACKAGE_MANAGER" ]]; then
    error "No supported package manager found. Install zsh, fzf, git, and jq manually."
    exit 1
  fi
  if [[ "$PACKAGE_MANAGER" == apt-get ]]; then
    run sudo apt-get update -qq || warn "apt-get update failed — attempting install anyway"
  fi
  if ! install_with_package_manager "${packages[@]}"; then
    error "$PACKAGE_MANAGER install failed — install required packages manually"
    exit 1
  fi
  for name in "${packages[@]}"; do
    changed add "$name" "$PACKAGE_MANAGER"
  done
}

# Install optional display tools
install_pretty_print_tools() {
  if command -v bat &>/dev/null || command -v batcat &>/dev/null; then
    unchanged bat
  elif [[ -z "$PACKAGE_MANAGER" ]]; then
    warn "No supported package manager found — install bat manually if wanted"
  elif install_with_package_manager bat; then
    changed add bat "$PACKAGE_MANAGER"
  else
    warn "Failed to install bat — install manually if wanted"
  fi

  if command -v glow &>/dev/null; then
    unchanged glow
    return
  fi

  if [[ "$PACKAGE_MANAGER" == brew || "$PACKAGE_MANAGER" == pacman || "$PACKAGE_MANAGER" == dnf ]]; then
    if install_with_package_manager glow; then
      changed add glow "$PACKAGE_MANAGER"
    else
      warn "Failed to install glow — install manually: https://github.com/charmbracelet/glow"
    fi
  elif command -v snap &>/dev/null; then
    # Not in Debian/Ubuntu's apt archives; Charm ships it via snap instead.
    if run sudo snap install glow; then
      changed add glow snap
    else
      warn "Failed to install glow via snap — install manually: https://github.com/charmbracelet/glow"
    fi
  else
    warn "glow not available via a supported package manager — install manually: https://github.com/charmbracelet/glow"
  fi
}
