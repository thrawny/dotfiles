-- Rex config for every Rex server of mine: the Mac apps' local servers and
-- z13's personal server. Each server runs this file for its own sessions, so
-- the keys below act on the host the app is showing.
--
-- Agents are terminals whose program reports a status with an app, as Claude
-- Code does. Their order is the sidebar's: sessions in session.list order, then
-- each window's blocks. Keys follow the Herdr bindings in docs/herdr-app.md;
-- docs/rex.md lists them.

local TERMINAL = "com.superlogical.terminal"
local SHELL = TERMINAL .. ".shell"
-- Cmd+O visits blocked agents first, then finished ones, then working ones.
local TIER = { blocked = 1, error = 2, done = 2, working = 3 }
local HOME = os.getenv("HOME") or ""
-- The server starts without the login shell's PATH, which has moto and the
-- dotfiles scripts.
local USER_ENV = {
  PATH = table.concat({
    HOME .. "/.local/bin",
    HOME .. "/dotfiles/bin",
    HOME .. "/.nix-profile/bin",
    "/etc/profiles/per-user/" .. (os.getenv("USER") or "") .. "/bin",
    "/run/current-system/sw/bin",
    os.getenv("PATH") or "/usr/bin:/bin",
  }, ":"),
}

-- Only the M1 reaches z13: the work Mac is not on that tailnet.
local host = rex.exec({ "uname", "-n" })
if host and host.stdout:match("^thrawnym1") then
  rex.host{ label = "z13", endpoint = "ssh://thrawny@thrawny-z13" }
end

-- The record a program keeps for itself, not one of its sub-records.
local function root_record(records)
  for _, record in ipairs(records or {}) do
    if record.id == nil and record.app then
      return record
    end
  end
end

local function agents()
  rex.call("session.attach_all", { event_scope = "session" })
  local found = {}
  local listing = rex.call("session.list") or { sessions = {} }
  for _, session in ipairs(listing.sessions) do
    local view = rex.session.view{ session_id = session.session_id } or {}
    for _, window in ipairs(view.windows or {}) do
      for _, layer in ipairs(window.layers or {}) do
        for _, block in ipairs(layer.blocks or {}) do
          if block.creator_name == TERMINAL then
            local status = rex.block.call(TERMINAL, "program_status", {
              session_id = session.session_id,
              block_id = block.block_id,
            }) or {}
            local record = root_record(status.records)
            if record then
              table.insert(found, {
                session_id = session.session_id,
                window_id = window.window_id,
                block_id = block.block_id,
                state = record.state,
                updated_at = record.updated_at or "",
              })
            end
          end
        end
      end
    end
  end
  return found
end

local function index_of(list, block_id)
  for i, agent in ipairs(list) do
    if agent.block_id == block_id then
      return i
    end
  end
end

local function focus(agent)
  if not agent then
    return
  end
  rex.session.focus_block{ session_id = agent.session_id, block_id = agent.block_id }
  rex.client.queue("session.select", {
    session_id = agent.session_id,
    window_id = agent.window_id,
  })
end

-- The agent step places after the caller's, wrapping; from outside an agent,
-- the first one going forward and the last one going back.
local function step(list, block_id, by)
  if #list == 0 then
    return nil
  end
  local i = index_of(list, block_id)
  if not i then
    return list[by > 0 and 1 or #list]
  end
  return list[(i - 1 + by) % #list + 1]
end

rex.action{
  name = "agent_goto",
  title = "Agents: Go to Number",
  args = { index = "integer" },
  run = function(ctx, args)
    focus(agents()[args.index])
  end,
}

rex.action{
  name = "agent_step",
  title = "Agents: Next or Previous",
  args = { by = "integer" },
  run = function(ctx, args)
    focus(step(agents(), ctx.block_id, args.by))
  end,
}

rex.action{
  name = "agent_attention",
  title = "Agents: Cycle Blocked, Done, Working",
  run = function(ctx)
    local ranked = {}
    for _, agent in ipairs(agents()) do
      if TIER[agent.state] then
        table.insert(ranked, agent)
      end
    end
    -- Oldest first within a tier. RFC 3339 times in one zone sort as text.
    table.sort(ranked, function(a, b)
      if TIER[a.state] ~= TIER[b.state] then
        return TIER[a.state] < TIER[b.state]
      end
      return a.updated_at < b.updated_at
    end)
    focus(step(ranked, ctx.block_id, 1))
  end,
}

rex.action{
  name = "session_shift",
  title = "Sessions: Move Down or Up",
  args = { by = "integer" },
  run = function(ctx, args)
    local listing = rex.call("session.list") or { sessions = {} }
    local ids = {}
    for _, session in ipairs(listing.sessions) do
      table.insert(ids, session.session_id)
    end
    local i
    for n, id in ipairs(ids) do
      if id == ctx.session_id then
        i = n
      end
    end
    if not i or (args.by > 0 and i == #ids) or (args.by < 0 and i == 1) then
      return
    end
    -- session.move places a session before another, or last without one.
    local before
    if args.by > 0 then
      before = ids[i + 2]
    else
      before = ids[i - 1]
    end
    rex.call("session.attach_all", { event_scope = "session" })
    rex.call("session.move", { session_id = ctx.session_id, before_session_id = before })
  end,
}

-- Show a session in the app that ran the action.
local function show(session_id, window_id)
  rex.client.queue("session.select", { session_id = session_id, window_id = window_id })
end

local function shell_layout(dir, command)
  return rex.layout.block{ flavor = SHELL, options = { cwd = dir, command = command } }
end

local function basename(dir)
  return dir:match("([^/]+)/*$") or dir
end

-- A project's main checkout and its linked worktrees, which moto's workers use.
local function checkout_dirs(dir)
  local dirs = { [dir] = true }
  local listed = rex.exec({ "git", "-C", dir, "worktree", "list", "--porcelain" }, { env = USER_ENV })
  for line in ((listed and listed.ok and listed.stdout) or ""):gmatch("[^\n]+") do
    local path = line:match("^worktree (.+)$")
    if path then
      dirs[path] = true
    end
  end
  return dirs
end

-- The session that works on dir: one labelled with the project's name that has
-- a terminal there, else one with most of its terminals there. A shell that
-- cd'd elsewhere leaves one terminal pointing at another project, so a single
-- terminal is not enough. moto's rex_backend.repo_session finds it the same way.
local function project_session(dir)
  local name = basename(dir)
  local dirs = checkout_dirs(dir)
  local best, best_matched = nil, 0
  -- Without it session.list holds only the sessions this action is attached to.
  rex.call("session.attach_all", { event_scope = "session" })
  local listing = rex.call("session.list") or { sessions = {} }
  for _, session in ipairs(listing.sessions) do
    local total, matched = 0, 0
    local view = rex.session.view{ session_id = session.session_id } or {}
    for _, window in ipairs(view.windows or {}) do
      for _, layer in ipairs(window.layers or {}) do
        for _, block in ipairs(layer.blocks or {}) do
          if block.creator_name == TERMINAL then
            total = total + 1
            local process = rex.block.call(TERMINAL, "process", {
              session_id = session.session_id,
              block_id = block.block_id,
            }) or {}
            local cwd = (process.foreground or {}).cwd or (process.child or {}).cwd
            if dirs[cwd] then
              matched = matched + 1
            end
          end
        end
      end
    end
    if session.label == name and matched > 0 then
      return session.session_id
    end
    -- The driver and the long-running services are never a project's.
    if session.label ~= "moto" and session.label ~= "background"
      and matched * 2 > total and matched > best_matched then
      best, best_matched = session.session_id, matched
    end
  end
  return best
end

-- A new tab in the project's session, or a session of its own named after it.
local function open_project(dir, command, tab_label)
  local session_id = project_session(dir)
  if session_id then
    local made = rex.session.new_window{
      session_id = session_id,
      layout = shell_layout(dir, command),
      window_label = tab_label,
    }
    if made then
      show(session_id, made.window_id)
    end
    return
  end
  local made, err = rex.call("session.create", {
    label = basename(dir),
    initial_windows = { { layout = shell_layout(dir, command), window_label = tab_label } },
  })
  if made then
    show(made.session_id)
  else
    rex.log("warn", "open_project: " .. tostring(err))
  end
end

rex.action{
  name = "project_open",
  title = "Projects: Open",
  description = "Open a tab in a project's session, or a session for it.",
  args = { dir = "string?" },
  run = function(ctx, args)
    local dir = args.dir
    if not dir then
      local listed = rex.exec({ "project-picker", "--list" }, { env = USER_ENV, timeout = 20 })
      local items = {}
      for line in ((listed and listed.stdout) or ""):gmatch("[^\n]+") do
        local shown = line:sub(1, #HOME + 1) == HOME .. "/" and "~" .. line:sub(#HOME + 1) or line
        table.insert(items, { id = line, title = basename(line), subtitle = shown, icon = "folder" })
      end
      local picked = rex.ui.pick{
        title = "Open project",
        placeholder = "Filter projects, or type a path",
        items = items,
        allow_other = true,
      }
      if picked == nil then
        return
      end
      dir = type(picked) == "table" and picked.text or picked
    end
    if dir == "~" or dir:sub(1, 2) == "~/" then
      dir = HOME .. dir:sub(2)
    end
    local real = rex.exec({ "sh", "-c", 'cd -- "$1" && pwd -P', "sh", dir })
    if not (real and real.ok) then
      rex.log("warn", "project_open: not a directory: " .. dir)
      return
    end
    open_project((real.stdout:gsub("\n$", "")), nil, nil)
  end,
}

rex.action{
  name = "moto_focus",
  title = "Moto: Go to Driver",
  description = "Show the moto driver, starting it when none runs.",
  run = function(ctx)
    local ran = rex.exec({ "moto", "focus", "--rex" }, { env = USER_ENV, timeout = 90 })
    if not (ran and ran.ok) then
      rex.log("warn", "moto focus: " .. ((ran and ran.stderr) or "did not run"))
      return
    end
    local found = rex.json.decode(ran.stdout:match("[^\n]+%s*$") or "")
    if found then
      rex.session.focus_block{ session_id = found.session_id, block_id = found.block_id }
      show(found.session_id)
    end
  end,
}

-- bin/pr-review needs the team from the private work config, which only the
-- work Mac has.
local work_config = io.open(HOME .. "/.config/work/config.toml")
if work_config then
  work_config:close()
  rex.action{
    name = "pr_review",
    title = "Review a Pull Request",
    description = "Pick a PR waiting on the team and review it in a new tab.",
    run = function(ctx)
      local made = rex.session.new_window{
        session_id = ctx.session_id,
        layout = shell_layout(HOME, { "pr-review" }),
        window_label = "review",
      }
      if made then
        show(ctx.session_id, made.window_id)
      end
    end,
  }
  rex.bind("cmd+r", "pr_review")
end

for n = 1, 9 do
  rex.bind("cmd+[Digit" .. n .. "]", "agent_goto", { index = n })
end
rex.bind("cmd+j", "agent_step", { by = 1 })
rex.bind("cmd+k", "agent_step", { by = -1 })
rex.bind("cmd+o", "agent_attention")
rex.bind("shift+cmd+j", "session_shift", { by = 1 })
rex.bind("shift+cmd+k", "session_shift", { by = -1 })
rex.bind("shift+cmd+o", "moto_focus")
rex.bind("cmd+b", "client.sidebar.toggle")
rex.bind("cmd+p", "project_open")
-- Go to Anything moves off Cmd+P to make room for projects.
rex.bind("cmd+g", "pane.go_to")

-- Panes and tabs, as in Herdr. Enter creates, W closes, M switches focus, and
-- Shift widens the scope.
rex.bind("cmd+enter", "pane.split.right")
rex.bind("shift+cmd+enter", "client.tab.new")
rex.bind("shift+cmd+w", "client.tab.close")
rex.bind("cmd+f", "pane.zoom")
rex.bind("cmd+h", "client.tab.previous")
rex.bind("cmd+l", "client.tab.next")
rex.bind("ctrl+shift+h", "client.tab.previous")
rex.bind("ctrl+shift+l", "client.tab.next")
rex.bind("cmd+u", "session.previous")
rex.bind("cmd+i", "session.next")
rex.bind("cmd+m", "pane.focus_next")
rex.bind("shift+cmd+m", "client.navigate.back")

-- Text size is the app's terminal font size setting, so one press changes every
-- tab. Rex's own zoom keys only change the current tab, so they move to Shift.
rex.bind("cmd+=", "client.setting.terminal.typography.size", { increase = 1 })
rex.bind("cmd+-", "client.setting.terminal.typography.size", { decrease = 1 })
rex.bind("cmd+0", "client.setting.terminal.typography.size", { reset = true })
rex.bind("shift+cmd+=", "client.font.increase")
rex.bind("shift+cmd+-", "client.font.decrease")
rex.bind("shift+cmd+0", "client.font.reset")

-- The Ctrl+A prefix, with the tmux-style keys Herdr has. Pressed twice, or
-- followed by A, it sends Ctrl+A to the terminal.
local PREFIX = {
  c = { "client.tab.new" },
  v = { "pane.split.right" },
  ["-"] = { "pane.split.down" },
  x = { "pane.close" },
  ["shift+x"] = { "client.tab.close" },
  z = { "pane.zoom" },
  h = { "client.tab.previous" },
  p = { "client.tab.previous" },
  l = { "client.tab.next" },
  n = { "client.tab.next" },
  j = { "agent_step", { by = 1 } },
  k = { "agent_step", { by = -1 } },
  tab = { "pane.focus_next" },
  ["shift+,"] = { "client.tab.move.backward" },
  ["shift+."] = { "client.tab.move.forward" },
  ["shift+r"] = { "client.config.reload" },
  a = { "pane.send_key", { key = "ctrl+a" } },
  ["ctrl+a"] = { "pane.send_key", { key = "ctrl+a" } },
}
for key, binding in pairs(PREFIX) do
  rex.bind("ctrl+a>" .. key, binding[1], binding[2])
end
for n = 1, 9 do
  rex.bind("ctrl+a>" .. n, "agent_goto", { index = n })
end
