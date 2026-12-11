import QtQuick
import Quickshell
import qs.Common

// Lists `project-picker --list` and opens the pick with hyprland-project,
// which focuses the project's workspace or creates it with one terminal.
// Worktrees and typed paths stay in the custom shell's projects mode.
Item {
    id: root

    property var pluginService: null
    property string trigger: "@"
    property var projects: []
    property double loadedAt: 0

    signal itemsChanged()

    function refresh() {
        root.loadedAt = Date.now();
        Proc.runCommand("dotfilesProjects.list", ["project-picker", "--list"], (stdout, exitCode) => {
            if (exitCode !== 0)
                return;
            root.projects = stdout.split("\n").filter(Boolean);
            root.itemsChanged();
            // The launcher asked before the list arrived; make it ask again.
            root.pluginService?.requestLauncherUpdate("dotfilesProjects");
        }, 0);
    }

    function matches(path, query) {
        let index = 0;
        const haystack = path.toLowerCase();
        for (const character of query.toLowerCase()) {
            index = haystack.indexOf(character, index);
            if (index < 0)
                return false;
            index += 1;
        }
        return true;
    }

    function getItems(query) {
        if (Date.now() - root.loadedAt > 30000)
            root.refresh();
        const home = Quickshell.env("HOME");
        return root.projects.filter(path => root.matches(path, (query || "").trim())).map(path => ({
                    name: path.split("/").pop(),
                    icon: "material:folder",
                    comment: path.startsWith(home + "/") ? "~" + path.slice(home.length) : path,
                    action: "open:" + path,
                    categories: ["Projects"]
                }));
    }

    function executeItem(item) {
        const path = item.action.slice("open:".length);
        Quickshell.execDetached(["hyprland-project", "--terminals", "1", path]);
    }

}
