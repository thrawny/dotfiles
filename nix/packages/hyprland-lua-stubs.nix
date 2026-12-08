# Hyprland's LuaLS stubs (hl.meta.lua), generated from the same source the
# hyprland package builds. Hyprland itself is Linux-only, but the generator is
# plain Python, so this builds on macOS too and lua_ls gets the types there.
{
  hyprland,
  python3,
  runCommand,
}:
runCommand "hyprland-lua-stubs-${hyprland.version}" { nativeBuildInputs = [ python3 ]; } ''
  cp -r ${hyprland.src} src
  chmod -R u+w src
  python3 -I src/meta/generateLuaStubs.py --root src
  install -Dm644 src/meta/hl.meta.lua $out/hl.meta.lua
''
