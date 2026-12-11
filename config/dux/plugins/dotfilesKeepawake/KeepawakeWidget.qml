import QtQuick
import qs.Common
import qs.DCommon.Widgets
import qs.Modules.Plugins

// Polls `keepawake status` like the custom shell's Caffeine service.
PluginComponent {
    id: root

    property bool awake: false

    function refresh() {
        Proc.runCommand("dotfilesKeepawake.status", ["keepawake", "status"], (stdout, exitCode) => {
            if (exitCode !== 0)
                return;
            try {
                const state = JSON.parse(stdout);
                root.awake = state.active === true && state.paused !== true;
            } catch (error) {
                console.warn("dotfilesKeepawake: bad status JSON", error);
            }
        }, 0);
    }

    pillClickAction: () => Proc.runCommand("dotfilesKeepawake.toggle", ["keepawake", "toggle"], () => root.refresh(), 0)

    Timer {
        interval: 5000
        running: true
        repeat: true
        triggeredOnStart: true
        onTriggered: root.refresh()
    }

    horizontalBarPill: Component {
        DIcon {
            name: root.awake ? "coffee" : "coffee"
            size: root.iconSize
            color: root.awake ? Theme.primary : Theme.surfaceVariantText
        }
    }

    verticalBarPill: Component {
        DIcon {
            name: root.awake ? "coffee" : "coffee"
            size: root.iconSize
            color: root.awake ? Theme.primary : Theme.surfaceVariantText
        }
    }
}
