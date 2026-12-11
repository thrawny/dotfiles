# Activation text that keeps a desktop app sharing the server's T3 home from
# starting its own backend there. The app then connects only to paired servers,
# and treats the one whose environment-id is in this home as its local
# environment, the source of the default theme.
{ lib, pkgs }:
state: ''
  if [[ -z "''${DRY_RUN_CMD:-}" ]]; then
    desktopSettings=${lib.escapeShellArg "${state}/userdata/desktop-settings.json"}
    desktopSettingsInput="$desktopSettings"
    [[ -f "$desktopSettingsInput" ]] || desktopSettingsInput=/dev/null
    desktopSettingsTmp=$(mktemp "$desktopSettings.XXXXXX")
    # A missing, empty or malformed file starts from {}, so the key is always written.
    ${lib.getExe pkgs.jq} -n '(input? // {}) | .localEnvironmentEnabled = false' \
      "$desktopSettingsInput" > "$desktopSettingsTmp"
    chmod 600 "$desktopSettingsTmp"
    mv "$desktopSettingsTmp" "$desktopSettings"
  fi
''
