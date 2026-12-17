-- Prints the working folder of every Rex pane whose foreground program is a
-- coding agent, skipping sessions whose label is in rex.args.exclude
-- (comma-separated). blueprint-serve --repos runs it with `rex do`.
local agents = { claude = true, codex = true, pi = true, opencode = true, gemini = true, amp = true }

local excluded = {}
for label in string.gmatch(rex.args.exclude or "", "[^,]+") do
  excluded[label] = true
end

-- Nix wraps programs as .NAME-wrapped, so normalise the executable name too.
local function is_agent(process)
  if not process then return false end
  local argv0 = (process.argv0 or ""):match("[^/]*$")
  local name = (process.name or ""):gsub("^%.", ""):gsub("%-wrapped$", "")
  return agents[argv0] or agents[name] or false
end

local folders = {}
local sessions = assert(rex.call("session.list"))
for _, session in ipairs(sessions.sessions or {}) do
  if not excluded[session.label or ""] then
    -- A script's connection must attach to a session before it can list its blocks.
    rex.call("session.attach", { session_id = session.session_id })
    local blocks = rex.call("session.list_blocks", { session_id = session.session_id })
    for _, block in ipairs(blocks and blocks.blocks or {}) do
      if block.creator_name == "com.superlogical.terminal" then
        local process = rex.call("block.method", {
          session_id = session.session_id,
          block_id = block.block_id,
          method = "process",
        })
        local foreground = process and process.foreground
        if is_agent(foreground) and foreground.cwd then
          folders[#folders + 1] = foreground.cwd
        end
      end
    end
    rex.call("session.detach", { session_id = session.session_id })
  end
end
return { folders = folders }
