import QtQuick
import qs.Common
import qs.DCommon.Widgets
import qs.Modules.Plugins

// Session %, all-models week % and session time left per provider, from
// `quotabar snapshot`, like the custom bar. Nix writes the themed logos
// claude.svg and openai.svg next to this file.
PluginComponent {
    id: root

    property var providers: []

    function summary(provider) {
        if (!provider.available || provider.summary === "—")
            return "--";
        const parts = provider.summary.split(" ");
        // The summary prefers Claude's Fable-only week; show the all-models week.
        const week = provider.windows.find(window => window.id === "secondary");
        if (week && parts.length > 1 && provider.windows.some(window => window.id === "primary"))
            parts[1] = week.expired ? "?" : Math.round(week.used_percent) + "%";
        return parts.join(" ");
    }

    function refresh() {
        Proc.runCommand("dotfilesAgentUsage.snapshot", ["quotabar", "snapshot"], (stdout, exitCode) => {
            if (exitCode !== 0)
                return;
            try {
                // Codex is hidden for now; add "codex" to show it again.
                const shown = ["claude"];
                root.providers = (JSON.parse(stdout).providers || []).filter(provider => shown.includes(provider.id));
            } catch (error) {
                console.warn("dotfilesAgentUsage: bad snapshot JSON", error);
            }
        }, 0);
    }

    pillClickAction: () => Proc.runCommand("dotfilesAgentUsage.popup", ["quotabar", "popup"], () => {}, 0)

    Timer {
        interval: 30000
        running: true
        repeat: true
        triggeredOnStart: true
        onTriggered: root.refresh()
    }

    horizontalBarPill: Component {
        Row {
            spacing: Theme.spacingS
            Repeater {
                model: root.providers
                Row {
                    required property var modelData
                    spacing: Theme.spacingXS
                    anchors.verticalCenter: parent.verticalCenter
                    Image {
                        anchors.verticalCenter: parent.verticalCenter
                        source: Qt.resolvedUrl(modelData.id === "claude" ? "claude.svg" : "openai.svg")
                        sourceSize: Qt.size(root.iconSize, root.iconSize)
                        width: root.iconSize
                        height: root.iconSize
                    }
                    StyledText {
                        anchors.verticalCenter: parent.verticalCenter
                        text: root.summary(modelData)
                        font.pixelSize: root.textSize
                        color: modelData.severity === "critical" ? Theme.error : modelData.severity === "warning" ? Theme.warning : Theme.surfaceText
                    }
                }
            }
        }
    }
}
