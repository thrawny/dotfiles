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
-- Cmd+O visits agents with a blocked or finished state you have not looked at
-- yet, blocked first, as the sidebar's blue dot does.
local TIER = { blocked = 1, error = 2, done = 2 }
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

-- The record that decides an agent's state: the program's own record, unless
-- the moto decorator marks the worker blocked on a question. Other records
-- with an id are the program's background tasks.
local function deciding_record(records)
  local root
  for _, record in ipairs(records or {}) do
    if record.id == "moto" and record.state == "blocked" then
      return record
    end
    if record.id == nil and record.app then
      root = record
    end
  end
  return root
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
            local record = deciding_record(status.records)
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

-- A step places after the caller's, wrapping; from outside an agent,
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
  run = function(_, args)
    focus(agents()[args.index])
  end,
}

-- Block id to the updated_at of the blocked or finished state it was visited in. Rex
-- does not expose its own viewed flag to Lua. The table lives in a state file
-- so a config reload keeps it. A new turn changes updated_at, so the agent
-- counts again once it finishes or blocks again.
local STATE_DIR = (os.getenv("XDG_STATE_HOME") or (HOME .. "/.local/state")) .. "/rex"
local VISITS = STATE_DIR .. "/visits.json"
rex.exec({ "mkdir", "-p", STATE_DIR })

local function load_visits()
  local file = io.open(VISITS)
  if not file then
    return {}
  end
  local text = file:read("*a")
  file:close()
  local data = rex.json.decode(text)
  return type(data) == "table" and data or {}
end

local visited = load_visits()

local function save_visits()
  local tmp = VISITS .. ".tmp"
  local file = io.open(tmp, "w")
  if not file then
    return
  end
  file:write(rex.json.encode(visited) or "{}")
  file:close()
  os.rename(tmp, VISITS)
end

local function mark_visited(agent)
  if agent and TIER[agent.state] and visited[agent.block_id] ~= agent.updated_at then
    visited[agent.block_id] = agent.updated_at
    save_visits()
  end
end

-- Init.lua gets no events, so a `rex do` script reports each tab that
-- becomes its session's active window, whether by mouse, key or script.
rex.action{
  name = "agent_visit_window",
  title = "Agents: Count a Window's Focus as a Visit",
  args = { session_id = "string", window_id = "string" },
  run = function(_, args)
    local view = rex.session.view{ session_id = args.session_id } or {}
    for _, window in ipairs(view.windows or {}) do
      if window.window_id == args.window_id and window.focused_block_id then
        local status = rex.block.call(TERMINAL, "program_status", {
          session_id = args.session_id,
          block_id = window.focused_block_id,
        }) or {}
        local record = deciding_record(status.records)
        if record then
          mark_visited({
            block_id = window.focused_block_id,
            state = record.state,
            updated_at = record.updated_at or "",
          })
        end
      end
    end
  end,
}

-- One watcher per server. It outlives config reloads, and a server restart
-- loads this file again, which starts a new one.
local WATCHER = (os.getenv("XDG_CONFIG_HOME") or (HOME .. "/.config")) .. "/rex/visits.lua"
local WATCHER_PID = STATE_DIR .. "/visits-watcher.pid"

local function watcher_running()
  local file = io.open(WATCHER_PID)
  if not file then
    return false
  end
  local pid = file:read("*l")
  file:close()
  local ps = pid and rex.exec({ "ps", "-p", pid, "-o", "command=" })
  return ps ~= nil and ps.ok and ps.stdout:find("visits.lua", 1, true) ~= nil
end

if not watcher_running() then
  local handle = rex.exec.start({ "rex", "do", "--all", WATCHER }, { env = USER_ENV, detach = true })
  local file = handle and io.open(WATCHER_PID, "w")
  if handle and file then
    file:write(handle.pid .. "\n")
    file:close()
  end
end

local function notify(text)
  local shown = rex.exec({ "osascript", "-e", "display notification \"" .. text .. "\" with title \"Rex\"" })
  if not (shown and shown.ok) then
    rex.log("info", text)
  end
end

rex.action{
  name = "agent_attention",
  title = "Agents: Cycle Unvisited Blocked, Then Done",
  args = { peek = "boolean?" },
  run = function(ctx, args)
    local ranked = {}
    local current = agents()
    local open = {}
    for _, agent in ipairs(current) do
      open[agent.block_id] = true
    end
    local pruned = false
    for block_id in pairs(visited) do
      if not open[block_id] then
        visited[block_id] = nil
        pruned = true
      end
    end
    if pruned then
      save_visits()
    end
    for _, agent in ipairs(current) do
      if agent.block_id == ctx.block_id then
        mark_visited(agent)
      end
      if TIER[agent.state] and visited[agent.block_id] ~= agent.updated_at then
        table.insert(ranked, agent)
      end
    end
    -- Oldest wait first. RFC 3339 times in one zone sort as text, and the
    -- block id breaks ties, so repeat presses keep the order.
    table.sort(ranked, function(a, b)
      if TIER[a.state] ~= TIER[b.state] then
        return TIER[a.state] < TIER[b.state]
      end
      if a.updated_at ~= b.updated_at then
        return a.updated_at < b.updated_at
      end
      return a.block_id < b.block_id
    end)
    local target = step(ranked, ctx.block_id, 1)
    if args and args.peek then
      local order = {}
      for _, agent in ipairs(ranked) do
        table.insert(order, agent.state .. " " .. agent.updated_at .. " " .. agent.block_id)
      end
      return { order = order, target = target and target.block_id }
    end
    if not target or target.block_id == ctx.block_id then
      notify("Nothing needs you")
      return
    end
    mark_visited(target)
    focus(target)
  end,
}

-- Sessions whose tabs Cmd+J/K steps past. Rex does not expose the sidebar's
-- collapsed state, so this list stands in for it.
local SKIP_SESSIONS = { background = true }

-- Every tab of every session in sidebar order, minus the skipped sessions.
local function tabs()
  rex.call("session.attach_all", { event_scope = "session" })
  local found = {}
  local listing = rex.call("session.list") or { sessions = {} }
  for _, session in ipairs(listing.sessions) do
    local view = rex.session.view{ session_id = session.session_id } or {}
    for _, window in ipairs(view.windows or {}) do
      local blocks = {}
      for _, layer in ipairs(window.layers or {}) do
        for _, block in ipairs(layer.blocks or {}) do
          blocks[block.block_id] = true
        end
      end
      table.insert(found, {
        session_id = session.session_id,
        window_id = window.window_id,
        blocks = blocks,
        skipped = SKIP_SESSIONS[session.label] == true,
      })
    end
  end
  return found
end

rex.action{
  name = "tab_step",
  title = "Tabs: Next or Previous Across Sessions",
  args = { by = "integer" },
  run = function(ctx, args)
    local all = tabs()
    local here
    for i, tab in ipairs(all) do
      if tab.blocks[ctx.block_id] then
        here = i
      end
    end
    -- From a skipped session, or from outside any tab, the nearest kept tab
    -- in the direction of travel is the target.
    local start = here or (args.by > 0 and 0 or #all + 1)
    for n = 1, #all do
      local tab = all[(start - 1 + args.by * n) % #all + 1]
      if not tab.skipped then
        rex.client.queue("session.select", {
          session_id = tab.session_id,
          window_id = tab.window_id,
        })
        return
      end
    end
  end,
}

-- Back to the tab you came from, in any session. Pressing it again returns, so
-- it toggles between two tabs. Rex's focus history knows the order.
rex.action{
  name = "tab_toggle",
  title = "Tabs: Back to the Previous Tab",
  run = function(ctx)
    local window_id
    for _, tab in ipairs(tabs()) do
      if tab.blocks[ctx.block_id] then
        window_id = tab.window_id
      end
    end
    local back = rex.call("focus_history.reverse", { not_window_id = window_id })
    if back and back.reversed then
      rex.client.queue("session.select", {
        session_id = back.session_id,
        window_id = back.window_id,
      })
    end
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
  run = function(_, args)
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
      if type(picked) == "table" then
        dir = picked.text
      else
        dir = picked
      end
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
  run = function()
    local ran = rex.exec({ "moto", "focus", "--rex" }, { env = USER_ENV, timeout = 90 })
    if not (ran and ran.ok) then
      rex.log("warn", "moto focus: " .. ((ran and ran.stderr) or "did not run"))
      return
    end
    local found = rex.json.decode(ran.stdout:match("[^\n]+%s*$") or "")
    if found then
      rex.session.focus_block{ session_id = found.session_id, block_id = found.block_id }
      show(found.session_id, found.window_id)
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
    description = "Pick a PR waiting on the team and review it in a floating layer.",
    run = function(ctx)
      -- A floating layer, so the review sits over the tab you were in.
      local made, err = rex.session.new_layer{
        session_id = ctx.session_id,
        bounds = { 0.05, 0.05, 0.9, 0.9 },
        layout = shell_layout(HOME, { "pr-review" }),
        focus = true,
      }
      if not made then
        rex.log("warn", "pr_review: " .. tostring(err))
      end
    end,
  }
  rex.bind("cmd+r", "pr_review")
end

for n = 1, 9 do
  rex.bind("cmd+[Digit" .. n .. "]", "agent_goto", { index = n })
end
rex.bind("cmd+j", "tab_step", { by = 1 })
rex.bind("cmd+k", "tab_step", { by = -1 })
rex.bind("cmd+o", "agent_attention")
rex.bind("shift+cmd+j", "client.tab.move.forward")
rex.bind("shift+cmd+k", "client.tab.move.backward")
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
rex.bind("cmd+m", "pane.focus_next")
rex.bind("shift+cmd+m", "tab_toggle")

-- Text size is the app's terminal font size setting, so one press changes every
-- tab. Rex's own zoom keys only change the current tab, so they move to Shift.
rex.bind("cmd+=", "client.setting.terminal.typography.size", { increase = 1 })
rex.bind("cmd+-", "client.setting.terminal.typography.size", { decrease = 1 })
-- Reset goes to Ghostty's size, which the Mac defaults also use. The setting's
-- own reset goes to Rex's built-in default, which is smaller.
local function ghostty_font_size()
  local file = io.open(HOME .. "/.config/ghostty/config")
  if not file then
    return nil
  end
  local size
  for line in file:lines() do
    size = line:match("^%s*font%-size%s*=%s*([%d.]+)") or size
  end
  file:close()
  return tonumber(size)
end
local default_size = ghostty_font_size()
if default_size then
  rex.bind("cmd+0", "client.setting.terminal.typography.size", { value = default_size })
else
  rex.bind("cmd+0", "client.setting.terminal.typography.size", { reset = true })
end
rex.bind("shift+cmd+=", "client.font.increase")
rex.bind("shift+cmd+-", "client.font.decrease")
rex.bind("shift+cmd+0", "client.font.reset")
