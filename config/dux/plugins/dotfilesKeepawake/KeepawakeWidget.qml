pragma ComponentBehavior: Bound
import QtQuick
import Quickshell
import Quickshell.Io
import qs.Common
import qs.DCommon.Widgets
import qs.Modules.Plugins

// The custom shell's coffee cup (shell/services/Caffeine.qml and
// shell/components/CaffeineDetails.qml): click for sessions and rules,
// right-click to toggle an indefinite manual session.
PluginComponent {
    id: root

    property var snapshot: ({})
    property bool available: false
    property string actionError: ""
    readonly property bool active: snapshot.active === true
    readonly property bool paused: snapshot.paused === true
    readonly property bool awake: active && !paused
    readonly property bool desktop: snapshot.device_type === "desktop"
    readonly property var sessions: snapshot.sessions || []
    readonly property var rules: snapshot.rules || []
    readonly property bool busy: action.running
    readonly property bool canStart: available && !busy && !paused && snapshot.power_allowed === true
    readonly property string configPath: snapshot.config_path || Quickshell.env("HOME") + "/.config/keepawake/config.toml"

    function refresh() {
        Proc.runCommand("dotfilesKeepawake.status", ["keepawake", "status"], (stdout, exitCode) => {
            if (exitCode !== 0) {
                root.available = false;
                return;
            }
            try {
                root.snapshot = JSON.parse(stdout);
                root.available = true;
            } catch (error) {
                root.available = false;
            }
        }, 0);
    }

    function invoke(args) {
        if (!available || busy)
            return;
        actionError = "";
        action.command = ["keepawake", ...args];
        action.running = true;
    }

    function start(kind, value, displayAwake, lidClosed) {
        const args = ["start"];
        if (kind !== "indefinite")
            args.push("--" + kind, value);
        args.push(displayAwake ? "--keep-display-awake" : "--no-keep-display-awake");
        args.push(lidClosed ? "--allow-lid-closed" : "--no-allow-lid-closed");
        invoke(args);
    }

    function statusText() {
        if (!available)
            return "Keep-awake service unavailable";
        if (snapshot.error)
            return snapshot.error;
        if (paused)
            return "Paused";
        return active ? (snapshot.reasons || []).join(", ") : "Normal sleep enabled";
    }

    pillRightClickAction: () => root.invoke(["toggle"])

    Process {
        id: action
        stdout: StdioCollector {}
        stderr: StdioCollector {
            id: actionOutput
            waitForEnd: true
        }
        // qmllint disable signal-handler-parameters
        onExited: (exitCode, exitStatus) => {
            if (exitCode !== 0 || exitStatus !== 0)
                root.actionError = actionOutput.text.trim().replace(/^keepawake: /, "") || "Could not change keep-awake session";
            root.refresh();
        }
    }

    Timer {
        interval: 2000
        running: true
        repeat: true
        triggeredOnStart: true
        onTriggered: root.refresh()
    }

    horizontalBarPill: Component {
        DIcon {
            name: "coffee"
            size: root.iconSize
            color: root.awake ? Theme.primary : Theme.surfaceVariantText
        }
    }

    verticalBarPill: Component {
        DIcon {
            name: "coffee"
            size: root.iconSize
            color: root.awake ? Theme.primary : Theme.surfaceVariantText
        }
    }

    popoutWidth: 380
    popoutHeight: 600

    popoutContent: Component {
        PopoutComponent {
            id: popout

            property string mode: "indefinite"
            property bool displayAwake: false
            property bool lidClosed: false

            function startSession() {
                root.start(mode, valueField.text.trim(), displayAwake, lidClosed);
            }

            headerText: "Keep awake"
            detailsText: root.statusText()

            Column {
                width: parent.width
                spacing: Theme.spacingM

                StyledText {
                    width: parent.width
                    visible: root.actionError !== ""
                    text: root.actionError
                    color: Theme.warning
                    wrapMode: Text.Wrap
                }

                StyledText {
                    width: parent.width
                    visible: !root.desktop
                    text: "Stops at " + (root.snapshot.battery_floor ?? 20) + "% on battery. AC has no battery limit."
                    color: Theme.surfaceVariantText
                    wrapMode: Text.Wrap
                }

                DDropdown {
                    width: parent.width
                    dropdownWidth: parent.width
                    options: ["Indefinitely", "For a duration", "Until a time", "While an app runs", "While a PID runs", "While a file downloads"]
                    optionValues: ["indefinite", "duration", "until", "process", "pid", "file"]
                    currentValue: popout.mode
                    onValueChanged: value => popout.mode = value
                }

                DTextField {
                    id: valueField
                    width: parent.width
                    visible: popout.mode !== "indefinite"
                    placeholderText: popout.mode === "duration" ? "30m or 1h30m" : popout.mode === "until" ? "17:00" : popout.mode === "process" ? "Process name, e.g. obs" : popout.mode === "pid" ? "Process ID" : "Path to existing download file"
                    onAccepted: popout.startSession()
                }

                StyledText {
                    width: parent.width
                    visible: popout.mode === "file"
                    text: "Ends after 60 seconds without file changes, or if the file disappears."
                    color: Theme.surfaceVariantText
                    wrapMode: Text.Wrap
                }

                DToggle {
                    width: parent.width
                    text: "Keep screen awake"
                    checked: popout.displayAwake
                    onToggled: checked => popout.displayAwake = checked
                }

                DToggle {
                    width: parent.width
                    visible: !root.desktop
                    text: "Allow closed-lid operation"
                    checked: popout.lidClosed
                    onToggled: checked => popout.lidClosed = checked
                }

                Flow {
                    width: parent.width
                    spacing: Theme.spacingS

                    DButton {
                        text: "Start session"
                        enabled: root.canStart && (popout.mode === "indefinite" || valueField.text.trim() !== "")
                        onClicked: popout.startSession()
                    }

                    Repeater {
                        model: ["15m", "30m", "1h", "2h"]
                        delegate: DButton {
                            required property string modelData
                            text: modelData
                            variant: "tonal"
                            enabled: root.canStart
                            onClicked: root.start("duration", modelData, popout.displayAwake, popout.lidClosed)
                        }
                    }
                }

                Repeater {
                    model: root.sessions
                    delegate: Row {
                        id: sessionRow
                        required property var modelData
                        width: parent.width
                        spacing: Theme.spacingS

                        StyledText {
                            width: parent.width - endButton.width - parent.spacing
                            anchors.verticalCenter: parent.verticalCenter
                            text: sessionRow.modelData.name + (sessionRow.modelData.remaining_seconds !== null ? " · " + Math.ceil(sessionRow.modelData.remaining_seconds / 60) + "m" : "")
                            color: Theme.surfaceText
                            elide: Text.ElideRight
                        }

                        DButton {
                            id: endButton
                            text: "End"
                            variant: "tonal"
                            enabled: !root.busy
                            onClicked: root.invoke(["stop", "--id", sessionRow.modelData.id])
                        }
                    }
                }

                Repeater {
                    model: root.rules
                    delegate: StyledText {
                        required property var modelData
                        width: parent.width
                        text: (modelData.active ? "Active: " : "Inactive: ") + modelData.name
                        color: modelData.active ? Theme.primary : Theme.surfaceVariantText
                        wrapMode: Text.Wrap
                    }
                }

                Flow {
                    width: parent.width
                    spacing: Theme.spacingS

                    DButton {
                        text: root.paused ? "Resume" : "Pause all"
                        variant: "tonal"
                        enabled: root.available && !root.busy
                        onClicked: root.invoke(["toggle-pause"])
                    }

                    DButton {
                        text: "End manual sessions"
                        variant: "tonal"
                        enabled: root.available && !root.busy && root.sessions.length > 0
                        onClicked: root.invoke(["stop"])
                    }
                }

                DButton {
                    text: "Edit rules"
                    variant: "tonal"
                    enabled: root.available
                    onClicked: {
                        Quickshell.execDetached(["ghostty", "-e", "nvim", root.configPath]);
                        popout.closePopout();
                    }
                }
            }
        }
    }
}
