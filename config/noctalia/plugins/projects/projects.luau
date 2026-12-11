--!nonstrict
-- Lists `project-picker --list` and opens the pick with hyprland-project,
-- which focuses the project's workspace or creates it with one terminal.
-- Worktrees and typed paths stay in the custom picker on Alt+P.

local HOME = noctalia.getenv("HOME") or ""
local REFRESH_MS = 30000

local projects = {}
local loadedAt = -REFRESH_MS
local loading = false
local lastQuery = ""

local function matches(path, query)
  local haystack = path:lower()
  local index = 1
  for character in query:lower():gmatch(".") do
    local found = haystack:find(character, index, true)
    if not found then
      return false
    end
    index = found + 1
  end
  return true
end

local function show(query)
  local text = noctalia.string.trim(query)
  local rows = {}
  for _, path in projects do
    if matches(path, text) then
      local shown = path
      if HOME ~= "" and path:sub(1, #HOME + 1) == HOME .. "/" then
        shown = "~" .. path:sub(#HOME + 1)
      end
      table.insert(rows, {
        id = path,
        title = path:match("([^/]+)$") or path,
        subtitle = shown,
        glyph = "folder",
      })
    end
  end
  launcher.setResults(query, rows)
end

local function refresh()
  if loading then
    return
  end
  loading = true
  loadedAt = noctalia.nowMs()
  noctalia.runAsync({ "project-picker", "--list" }, function(result)
    loading = false
    if result.exitCode ~= 0 then
      return
    end
    projects = {}
    for line in result.stdout:gmatch("[^\n]+") do
      table.insert(projects, line)
    end
    show(lastQuery)
  end)
end

function onQuery(query)
  lastQuery = query
  if noctalia.nowMs() - loadedAt > REFRESH_MS then
    refresh()
  end
  show(query)
end

function onActivate(id)
  if id ~= "" then
    noctalia.runAsync({ "hyprland-project", "--terminals", "1", id })
  end
end
