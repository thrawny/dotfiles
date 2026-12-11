-- One provider's agent usage, like the custom bar's quota buttons: session
-- and weekly percentages and the time until the session resets. Nix writes
-- the themed logos next to this file. Click opens quotabar's popup.

local provider = noctalia.getConfig("provider") or "claude"
noctalia.setUpdateInterval(30000)
barWidget.setImage(provider == "claude" and "claude.svg" or "openai.svg", false, 14)

local function windowById(entry, id)
    for _, window in ipairs(entry.windows or {}) do
        if window.id == id then
            return window
        end
    end
    return nil
end

local function show(entry)
    if entry == nil or entry.available ~= true or entry.summary == "—" then
        barWidget.setText("--")
        barWidget.setColor("on_surface_variant")
        barWidget.setTooltip(entry and entry.error or "No data available")
        return
    end
    -- The summary is "session% week% time-left". It prefers Claude's
    -- Fable-only week, so use the all-models week like the custom bar.
    local parts = string.split(entry.summary, " ")
    local week = windowById(entry, "secondary")
    if week ~= nil and #parts > 1 and windowById(entry, "primary") ~= nil then
        parts[2] = week.expired and "?" or (tostring(math.floor(week.used_percent + 0.5)) .. "%")
    end
    barWidget.setText(table.concat(parts, " "))
    barWidget.setColor(entry.severity == "critical" and "error" or entry.severity == "warning" and "tertiary" or "on_surface")

    local rows = {}
    if entry.stale then
        table.insert(rows, { key = entry.name, value = "stale" })
    end
    for _, window in ipairs(entry.windows or {}) do
        local used = window.expired and "unknown" or (tostring(math.floor(window.used_percent + 0.5)) .. "%")
        table.insert(rows, { key = window.title, value = used .. " · " .. window.reset_text })
    end
    barWidget.setTooltip(rows)
end

local function refresh()
    noctalia.runAsync("quotabar snapshot", function(result)
        if result.exitCode ~= 0 then
            barWidget.setText("--")
            barWidget.setTooltip("quotabar snapshot failed")
            return
        end
        local snapshot = noctalia.json.decode(result.stdout)
        if type(snapshot) ~= "table" then
            return
        end
        for _, entry in ipairs(snapshot.providers or {}) do
            if entry.id == provider then
                show(entry)
                return
            end
        end
        show(nil)
    end)
end

function update()
    refresh()
end

function onClick()
    noctalia.runAsync("quotabar popup")
end

refresh()
