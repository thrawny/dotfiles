-- Coffee cup for dotfiles-keepawake.service: lit while anything keeps the
-- machine awake. Left click toggles an indefinite manual session.

noctalia.setUpdateInterval(5000)

-- Why the last toggle failed, such as the battery being below its floor.
local toggleError = nil

local function show(state)
    local awake = state.active == true and state.paused ~= true
    barWidget.setGlyph(awake and "coffee" or "coffee-off")
    barWidget.setGlyphColor(awake and "primary" or "on_surface_variant")

    local rows = {}
    if toggleError ~= nil then
        table.insert(rows, { key = "Toggle failed", value = toggleError })
    end
    if state.error ~= nil and state.error ~= "" then
        table.insert(rows, { key = "Error", value = state.error })
    elseif state.paused == true then
        table.insert(rows, { key = "Keep awake", value = "paused" })
    else
        table.insert(rows, { key = "Keep awake", value = awake and "on" or "off" })
    end
    for _, reason in ipairs(state.reasons or {}) do
        table.insert(rows, { key = "Because", value = tostring(reason) })
    end
    for _, rule in ipairs(state.rules or {}) do
        table.insert(rows, { key = rule.name, value = rule.active and "active" or "waiting" })
    end
    barWidget.setTooltip(rows)
end

local function refresh()
    noctalia.runAsync("keepawake status", function(result)
        if result.exitCode ~= 0 then
            barWidget.setGlyph("coffee-off")
            barWidget.setTooltip("keepawake status failed: " .. (result.stderr or ""))
            return
        end
        local state = noctalia.json.decode(result.stdout)
        if type(state) == "table" then
            show(state)
        end
    end)
end

function update()
    refresh()
end

function onClick()
    noctalia.runAsync("keepawake toggle", function(result)
        if result.exitCode ~= 0 then
            local message = string.gsub(result.stderr or "", "^keepawake: ", "")
            toggleError = string.gsub(message, "%s+$", "")
        else
            toggleError = nil
        end
        refresh()
    end)
end

refresh()
