-- SPDX-License-Identifier: GPL-2.0-only
-- Copyright (C) 2026 OmniNull — https://github.com/OmniNull/OmniWM

return {
    options = {
        indicator = {
            type = "choice",
            title = "Workspace indicator",
            default = "pills",
            choices = { "pills", "underline", "dots", "numbers", "minimal" },
        },
        compact = {
            type = "boolean",
            title = "Compact workspace groups",
            default = false,
        },
        occupiedBackground = {
            type = "boolean",
            title = "Highlight occupied workspaces",
            default = false,
        },
        showColumnGroups = {
            type = "boolean",
            title = "Show Niri column groups",
            default = false,
        },
        -- dotfiles: hide empty workspaces past this position (0 shows all).
        alwaysShown = {
            type = "number",
            title = "Always show the first N workspaces",
            default = 0,
            min = 0,
            max = 20,
            step = 1,
        },
    },
}
