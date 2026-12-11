pragma ComponentBehavior: Bound
import QtQuick
import qs.Common
import qs.DCommon.Widgets
import qs.Modules.Plugins

// Session %, all-models week % and session time left per provider, from
// `quotabar snapshot`, like the custom bar. Click for the usage windows,
// pace, spending and reset credits, as in the custom shell's quota panel.
// Nix writes the themed logos claude.svg and openai.svg next to this file.
PluginComponent {
    id: root

    // Codex is hidden for now; add "codex" to show it again.
    readonly property var shown: ["claude"]
    property var providers: []
    property string generatedAt: ""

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

    // Blue while there is room, orange near the limit and pink at it, so the
    // levels differ in more than red against green.
    function severityColor(severity) {
        return severity === "critical" ? Theme.error : severity === "warning" ? Theme.warning : Theme.info;
    }

    function logo(provider) {
        return Qt.resolvedUrl(provider.id === "claude" ? "claude.svg" : "openai.svg");
    }

    function lastUpdate() {
        const times = providers.map(provider => Date.parse(provider.updated_at || "")).filter(Number.isFinite);
        return times.length ? Qt.formatDateTime(new Date(Math.max(...times)), "HH:mm") : "unknown";
    }

    function availableCredits(provider) {
        return (provider.reset_credits?.credits || []).filter(credit => credit.available).sort((a, b) => {
            if (!a.expires_at)
                return b.expires_at ? 1 : 0;
            if (!b.expires_at)
                return -1;
            return Date.parse(a.expires_at) - Date.parse(b.expires_at);
        });
    }

    function creditExpiry(value) {
        if (!value)
            return "no expiry";
        const reference = generatedAt ? Date.parse(generatedAt) : Date.now();
        const minutes = Math.floor((Date.parse(value) - reference) / 60000);
        if (minutes <= 0)
            return "now";
        if (minutes < 60)
            return minutes + " min";
        const hours = Math.floor(minutes / 60);
        if (hours < 24)
            return hours + "h" + (minutes % 60 ? " " + (minutes % 60) + "m" : "");
        const days = Math.floor(hours / 24);
        return days + (days === 1 ? " day" : " days");
    }

    function refresh() {
        Proc.runCommand("dotfilesAgentUsage.snapshot", ["quotabar", "snapshot"], (stdout, exitCode) => {
            if (exitCode !== 0)
                return;
            try {
                const snapshot = JSON.parse(stdout);
                root.generatedAt = snapshot.generated_at || "";
                root.providers = (snapshot.providers || []).filter(provider => root.shown.includes(provider.id));
            } catch (error) {
                console.warn("dotfilesAgentUsage: bad snapshot JSON", error);
            }
        }, 0);
    }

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
                        source: root.logo(parent.modelData)
                        sourceSize: Qt.size(root.iconSize, root.iconSize)
                        width: root.iconSize
                        height: root.iconSize
                    }
                    StyledText {
                        anchors.verticalCenter: parent.verticalCenter
                        text: root.summary(parent.modelData)
                        font.pixelSize: root.textSize
                        color: parent.modelData.severity === "critical" ? Theme.error : parent.modelData.severity === "warning" ? Theme.warning : Theme.surfaceText
                    }
                }
            }
        }
    }

    popoutWidth: 400
    // PopoutComponent needs a fixed height; size it to what the providers show.
    popoutHeight: {
        let height = 110;
        for (const provider of providers) {
            height += 90 + (provider.windows || []).reduce((sum, window) => sum + (window.pace_text ? 76 : 58), 0);
            if (provider.cost)
                height += 52;
            if (availableCredits(provider).length > 0)
                height += 70;
        }
        return Math.min(height, 820);
    }

    popoutContent: Component {
        PopoutComponent {
            id: popout

            headerText: "Agent usage"
            detailsText: "Updated at " + root.lastUpdate()

            Column {
                width: parent.width
                spacing: Theme.spacingM

                Repeater {
                    model: root.providers

                    delegate: StyledRect {
                        id: card

                        required property var modelData
                        readonly property var credits: root.availableCredits(modelData)
                        readonly property string problem: modelData.error || (!modelData.available ? "No quota data available" : modelData.stale ? "Stale data · refresh pending" : "")

                        width: parent.width
                        height: cardContent.implicitHeight + Theme.spacingM * 2
                        radius: Theme.cornerRadius
                        color: Theme.surfaceContainerHigh
                        opacity: modelData.available ? 1 : 0.7

                        Column {
                            id: cardContent
                            x: Theme.spacingM
                            y: Theme.spacingM
                            width: parent.width - Theme.spacingM * 2
                            spacing: Theme.spacingM

                            Item {
                                width: parent.width
                                height: Math.max(heading.implicitHeight, actions.implicitHeight)

                                Row {
                                    id: heading
                                    anchors.verticalCenter: parent.verticalCenter
                                    spacing: Theme.spacingS

                                    Image {
                                        anchors.verticalCenter: parent.verticalCenter
                                        source: root.logo(card.modelData)
                                        sourceSize: Qt.size(18, 18)
                                        width: 18
                                        height: 18
                                    }

                                    StyledText {
                                        anchors.verticalCenter: parent.verticalCenter
                                        text: card.modelData.name
                                        font.pixelSize: Theme.fontSizeLarge
                                        font.weight: Font.Bold
                                        color: Theme.surfaceText
                                    }
                                }

                                Row {
                                    id: actions
                                    anchors.right: parent.right
                                    anchors.verticalCenter: parent.verticalCenter
                                    spacing: Theme.spacingS

                                    StyledRect {
                                        visible: !!card.modelData.identity?.plan
                                        anchors.verticalCenter: parent.verticalCenter
                                        width: plan.implicitWidth + Theme.spacingM
                                        height: plan.implicitHeight + Theme.spacingXS * 2
                                        radius: height / 2
                                        color: Theme.surfaceContainerHighest
                                        border.color: Theme.outline
                                        border.width: 1

                                        StyledText {
                                            id: plan
                                            anchors.centerIn: parent
                                            text: card.modelData.identity?.plan || ""
                                            font.pixelSize: Theme.fontSizeSmall
                                            color: Theme.surfaceVariantText
                                        }
                                    }

                                    DButton {
                                        visible: card.modelData.available && !!card.modelData.usage_url
                                        anchors.verticalCenter: parent.verticalCenter
                                        text: "Usage"
                                        variant: "text"
                                        iconName: "open_in_new"
                                        onClicked: {
                                            Qt.openUrlExternally(card.modelData.usage_url);
                                            popout.closePopout();
                                        }
                                    }
                                }
                            }

                            Repeater {
                                model: card.modelData.windows || []

                                delegate: Column {
                                    id: quotaWindow

                                    required property var modelData
                                    readonly property string resetText: modelData.expired ? "Window lapsed · refresh pending" : modelData.reset_description ? "Resets " + modelData.reset_description : modelData.reset_text || ""

                                    width: parent.width
                                    spacing: Theme.spacingXS

                                    Item {
                                        width: parent.width
                                        height: windowTitle.implicitHeight

                                        StyledText {
                                            id: windowTitle
                                            text: quotaWindow.modelData.title
                                            color: Theme.surfaceText
                                        }

                                        StyledText {
                                            anchors.right: parent.right
                                            text: quotaWindow.modelData.expired ? "unknown" : Math.round(quotaWindow.modelData.used_percent) + "%"
                                            font.weight: Font.Bold
                                            font.italic: quotaWindow.modelData.expired
                                            color: quotaWindow.modelData.expired ? Theme.surfaceVariantText : root.severityColor(quotaWindow.modelData.severity)
                                        }
                                    }

                                    StyledRect {
                                        width: parent.width
                                        height: 6
                                        radius: 3
                                        color: Theme.withAlpha(Theme.surfaceText, 0.1)

                                        StyledRect {
                                            visible: !quotaWindow.modelData.expired
                                            width: parent.width * Math.max(0, Math.min(1, quotaWindow.modelData.used_percent / 100))
                                            height: parent.height
                                            radius: parent.radius
                                            color: root.severityColor(quotaWindow.modelData.severity)
                                        }

                                        // Where the window would be at an even pace.
                                        StyledRect {
                                            visible: quotaWindow.modelData.expected_used_percent !== null && quotaWindow.modelData.expected_used_percent !== undefined && !quotaWindow.modelData.expired
                                            x: parent.width * Math.max(0, Math.min(1, (quotaWindow.modelData.expected_used_percent || 0) / 100)) - width / 2
                                            y: -2
                                            width: 2
                                            height: parent.height + 4
                                            radius: 1
                                            color: Theme.surfaceText
                                        }
                                    }

                                    StyledText {
                                        visible: quotaWindow.resetText !== ""
                                        text: quotaWindow.resetText
                                        font.pixelSize: Theme.fontSizeSmall
                                        color: Theme.surfaceVariantText
                                    }

                                    StyledText {
                                        visible: !!quotaWindow.modelData.pace_text
                                        width: parent.width
                                        text: quotaWindow.modelData.pace_text || ""
                                        font.pixelSize: Theme.fontSizeSmall
                                        wrapMode: Text.Wrap
                                        color: text.includes("in deficit") ? Theme.warning : text.includes("in reserve") ? Theme.info : Theme.surfaceVariantText
                                    }
                                }
                            }

                            StyledRect {
                                visible: !!card.modelData.cost
                                width: parent.width
                                height: costText.implicitHeight + Theme.spacingS * 2
                                radius: Theme.cornerRadiusS
                                color: Theme.surfaceContainer

                                StyledText {
                                    id: costText
                                    anchors.verticalCenter: parent.verticalCenter
                                    x: Theme.spacingS
                                    text: {
                                        const cost = card.modelData.cost;
                                        return cost ? "$" + cost.used.toFixed(2) + " / $" + cost.limit.toFixed(2) + (cost.period ? " " + cost.period : "") : "";
                                    }
                                    color: Theme.surfaceText
                                }
                            }

                            StyledRect {
                                visible: card.credits.length > 0
                                width: parent.width
                                height: creditContent.implicitHeight + Theme.spacingS * 2
                                radius: Theme.cornerRadiusS
                                color: Theme.surfaceContainer

                                Column {
                                    id: creditContent
                                    x: Theme.spacingS
                                    y: Theme.spacingS
                                    width: parent.width - Theme.spacingS * 2
                                    spacing: Theme.spacingXS

                                    Item {
                                        width: parent.width
                                        height: creditTitle.implicitHeight

                                        StyledText {
                                            id: creditTitle
                                            text: "Limit reset credits"
                                            font.weight: Font.Bold
                                            color: Theme.surfaceText
                                        }

                                        StyledText {
                                            anchors.right: parent.right
                                            text: card.credits.length + " available"
                                            color: Theme.surfaceVariantText
                                        }
                                    }

                                    StyledText {
                                        width: parent.width
                                        text: "Expire in " + card.credits.slice(0, 4).map(credit => root.creditExpiry(credit.expires_at || "")).join(" · ") + (card.credits.length > 4 ? " · +" + (card.credits.length - 4) : "")
                                        font.pixelSize: Theme.fontSizeSmall
                                        wrapMode: Text.Wrap
                                        color: Theme.surfaceVariantText
                                    }
                                }
                            }

                            StyledText {
                                visible: card.problem !== ""
                                width: parent.width
                                text: card.problem
                                font.pixelSize: Theme.fontSizeSmall
                                wrapMode: Text.Wrap
                                color: Theme.warning
                            }
                        }
                    }
                }
            }
        }
    }
}
