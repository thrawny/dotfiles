return {
    profile = "default",
    profiles = {
        -- Only what the macOS menu bar does not already show.
        default = {
            center = {},
            leading = {
                "workspaces",
                "scratchpads",
            },
            trailing = {
                "media",
            },
            -- The fork in config/omniwm/shell-widgets/workspaces hides empty workspaces after the 4th.
            widgets = {
                workspaces = {
                    alwaysShown = 4,
                },
            },
            -- Not full width, so macOS keeps the menu bar and its tray icons visible.
            workspaceBar = {
                backgroundOpacity = 0.1,
                fullWidth = false,
                height = 24,
                position = "overlappingMenuBar",
                reserveLayoutSpace = false,
                showItemBackgrounds = true,
                systemStatsButton = false,
            },
        },
    },
}
