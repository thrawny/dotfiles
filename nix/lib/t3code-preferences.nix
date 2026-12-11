{
  pkgs,
  # The desktop app's interface, code and terminal font, set by name: T3's font
  # picker on Linux lists only a few fonts. Null leaves the app's choice alone.
  font ? null,
}:
let
  inherit (pkgs) lib;
  themeLib = import ./theme.nix { inherit lib; };
  theme = themeLib.loadTheme ../themes/monokai.json;
  s = theme.semantic;
  g = theme.applications.ghostty;
  t = theme.applications.t3code;
  # Ghostty's neutral greys, as in Rex, with the accent kept to actions and focus.
  # No canvas and accent seeds: T3 would tint every surface with the accent's hue.
  # Roles left out fall back to T3's stock dark palette, which is neutral too.
  colors = {
    canvas = g.background;
    chrome = g.background;
    toolbar = g.background;
    toolbarForeground = g.foreground;
    toolbarBorder = t.border;
    toolbarControl = t.surface;
    toolbarControlForeground = g.foreground;
    toolbarControlHover = t.rowHover;
    surfaceRaised = t.surface;
    surfaceOverlay = t.raised;
    text = g.foreground;
    textMuted = t.muted;
    inherit (t) surface border input;
    focus = s.accent;
    inherit (s) accent error warning;
    accentForeground = g.background;
    secondary = t.surface;
    secondaryForeground = g.foreground;
    muted = t.surface;
    mutedForeground = t.muted;
    placeholder = t.muted;
    secondaryLabel = t.muted;
    iconMuted = t.muted;
    update = s.accent;
    updateForeground = s.accent;
    updateSurface = t.raised;
    accentSurface = t.raised;
    accentSurfaceForeground = g.foreground;
    messageSurface = t.raised;
    messageForeground = g.foreground;
    messageAction = s.accent;
    messageActionForeground = g.background;
    messageActionHover = builtins.elemAt theme.terminal.bright 1;
    codeBackground = t.sidebar;
    codeForeground = g.foreground;
    searchMatchBackground = g.selectionBackground;
    searchMatchForeground = g.foreground;
    searchMatchActiveBackground = theme.syntax.string;
    searchMatchActiveForeground = g.background;
    inherit (t) sidebar;
    sidebarForeground = g.foreground;
    sidebarMutedForeground = t.sidebarMuted;
    sidebarControlSurface = t.surface;
    sidebarRowHover = t.rowHover;
    sidebarRowActive = t.raised;
    inherit (t) sidebarRowSelected;
    sidebarBorder = t.border;
    terminalBackground = g.background;
    terminalForeground = g.foreground;
    terminalCursor = g.cursor;
    terminalSelection = g.selectionBackground;
    terminalScrollbar = t.border;
    terminalScrollbarHover = t.input;
  };
  t3codeTheme = pkgs.writeText "t3code-theme-monokai.json" (
    builtins.toJSON {
      version = 1;
      name = "Monokai";
      appearance = "dark";
      inherit colors;
    }
  );
  # Published themes carry no syntax colors; a theme imported in the app does.
  # Same colors, plus code colors keyed by Highlights token type.
  syn = theme.syntax;
  style = color: { inherit color; };
  importTheme = pkgs.writeText "t3code-monokai-import.json" (
    builtins.toJSON {
      version = 1;
      name = "Monokai Dotfiles";
      appearance = "dark";
      inherit colors;
      syntax.dark = {
        foreground = style syn.variable;
        comment = style syn.comment // {
          font_style = "italic";
        };
        string = style syn.string;
        "string.escape" = style syn.number;
        number = style syn.number;
        boolean = style syn.number;
        constant = style syn.number;
        keyword = style syn.keyword;
        operator = style syn.operator;
        function = style syn.function;
        type = style syn.type;
        variable = style syn.variable;
        property = style syn.variable;
        punctuation = style syn.punctuation;
        tag = style syn.keyword;
        attribute = style syn.type;
      };
    }
  );
in
pkgs.writeShellApplication {
  name = "t3code-preferences";
  runtimeInputs = [
    pkgs.coreutils
    pkgs.jq
  ];
  text = ''
    export T3CODE_THEME=${t3codeTheme}
  ''
  + lib.optionalString (font != null) ''
    export T3CODE_FONT=${lib.escapeShellArg font}
  ''
  + builtins.readFile ../../scripts/t3code-preferences;
  passthru = { inherit importTheme; };
}
