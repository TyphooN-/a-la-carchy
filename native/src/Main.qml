import QtQuick
import QtQuick.Controls
import QtQuick.Controls.Material
import QtQuick.Layouts

ApplicationWindow {
    id: win
    width: 1000
    height: 650
    minimumWidth: 640
    minimumHeight: 460
    visible: true
    title: "A La Carchy Review"
    color: theme.background
    Material.theme: theme.light ? Material.Light : Material.Dark
    Material.accent: theme.accent
    Material.background: theme.background
    Material.foreground: theme.foreground

    readonly property real textScale: theme.textSize / 12
    readonly property bool narrow: width < Math.max(820, 750 * textScale)
    function px(size: int): int { return Math.round(size * textScale) }
    readonly property bool rtl: Qt.locale(translator.language).textDirection === Qt.RightToLeft
    readonly property color subtle: Qt.alpha(theme.foreground, 0.72)
    readonly property color rule: Qt.alpha(theme.foreground, 0.16)
    readonly property var rows: backend.rows
    readonly property var changed: rows.filter(r => r.change === "Changed" || r.change === "New check")
    readonly property var unknown: rows.filter(r => r.value === "Unknown" || r.change === "Unverified")
    readonly property var shown: mode === 1 ? changed : mode === 2 ? unknown : rows
    readonly property var selected: shown[list.currentIndex] || null
    readonly property bool shortcuts: !help.visible && !backend.busy
    property int mode: 0

    // The wire vocabulary stays English so comparison and filtering never
    // depend on the chosen language. Only translate at the point of display.
    function display(source: string): string {
        return source ? qsTranslate("Observations", source) : ""
    }
    function filter(index: int) {
        mode = index
        list.currentIndex = shown.length ? 0 : -1
        list.positionViewAtBeginning()
    }
    function group(direction: int) {
        if (!selected) return
        let i = list.currentIndex + direction
        while (i >= 0 && i < shown.length && shown[i].section === selected.section)
            i += direction
        if (i < 0 || i >= shown.length) return
        while (i > 0 && shown[i - 1].section === shown[i].section) --i
        list.currentIndex = i
    }
    function refresh() {
        if (!backend.busy) backend.refresh()
    }
    Component.onCompleted: refresh()
    onShownChanged: list.currentIndex = shown.length ? 0 : -1

    Shortcut { sequence: "R"; enabled: win.shortcuts; onActivated: win.refresh() }
    Shortcut { sequence: "C"; enabled: win.shortcuts && backend.compared; onActivated: win.filter(1) }
    Shortcut { sequence: "U"; enabled: win.shortcuts; onActivated: win.filter(2) }
    Shortcut { sequence: "Escape"; enabled: win.shortcuts; onActivated: win.filter(0) }
    Shortcut { sequence: "Down"; enabled: win.shortcuts; onActivated: list.incrementCurrentIndex() }
    Shortcut { sequence: "Up"; enabled: win.shortcuts; onActivated: list.decrementCurrentIndex() }
    Shortcut { sequence: "PgDown"; enabled: win.shortcuts; onActivated: detail.page(1) }
    Shortcut { sequence: "PgUp"; enabled: win.shortcuts; onActivated: detail.page(-1) }
    Shortcut { sequence: "Left"; enabled: win.shortcuts; onActivated: win.group(win.rtl ? 1 : -1) }
    Shortcut { sequence: "Right"; enabled: win.shortcuts; onActivated: win.group(win.rtl ? -1 : 1) }
    Shortcut { sequence: "?"; onActivated: help.visible ? help.close() : help.open() }
    Shortcut { sequence: "Q"; enabled: !help.visible; onActivated: Qt.quit() }

    component Caption: Label {
        color: win.subtle
        font.pixelSize: win.px(13)
        textFormat: Text.PlainText
        elide: Text.ElideRight
    }
    component Rule: Rectangle {
        color: win.rule
        implicitHeight: 1
        Layout.fillWidth: true
    }
    component Action: AbstractButton {
        id: action
        implicitWidth: Math.max(38, textItem.implicitWidth + 24)
        implicitHeight: Math.max(36, textItem.implicitHeight + 10)
        hoverEnabled: true
        opacity: enabled ? 1 : 0.55
        contentItem: Label {
            id: textItem
            text: action.text
            font.pixelSize: win.px(14)
            font.weight: action.checked ? Font.DemiBold : Font.Normal
            horizontalAlignment: Text.AlignHCenter
            verticalAlignment: Text.AlignVCenter
            color: action.checked ? theme.accentForeground : theme.foreground
        }
        background: Rectangle {
            radius: Math.min(6, theme.radius)
            border.width: action.visualFocus ? 2 : 1
            border.color: action.visualFocus ? theme.accent : win.rule
            color: action.checked ? theme.accent : Qt.alpha(theme.foreground, action.hovered ? 0.12 : 0.035)
        }
    }

    ColumnLayout {
        anchors.fill: parent
        spacing: 0
        LayoutMirroring.enabled: win.rtl
        LayoutMirroring.childrenInherit: true
        RowLayout {
            Layout.fillWidth: true
            Layout.margins: win.narrow ? 14 : 22
            spacing: 10
            Image { source: "qrc:/a-la-carchy-review.svg"; sourceSize: Qt.size(42, 42) }
            ColumnLayout {
                spacing: 2
                Layout.fillWidth: true
                Label { text: qsTr("Privacy review"); font.pixelSize: win.px(23); font.weight: Font.DemiBold }
                Caption {
                    Layout.fillWidth: true
                    visible: win.width >= win.px(500)
                    text: backend.compared && backend.supplied ? qsTr("Compared with your saved snapshot")
                         : backend.compared ? qsTr("Compared with the opening scan")
                         : qsTr("Local observations only. No changes applied.")
                }
            }
            Action { text: qsTr("Rescan"); enabled: !backend.busy; onClicked: win.refresh() }
            Action { text: "?"; Accessible.name: qsTr("Keyboard shortcuts"); onClicked: help.open() }
        }
        Rule {}
        RowLayout {
            Layout.margins: win.narrow ? 10 : 16
            spacing: 8
            Action { text: qsTr("All  %1").arg(win.rows.length); checked: win.mode === 0; onClicked: win.filter(0) }
            Action {
                text: backend.compared ? qsTr("Changes  %1").arg(win.changed.length) : qsTr("Changes")
                checked: win.mode === 1
                enabled: backend.compared
                onClicked: win.filter(1)
            }
            Action { text: qsTr("Unknown  %1").arg(win.unknown.length); checked: win.mode === 2; onClicked: win.filter(2) }
            Item { Layout.fillWidth: true }
            Caption {
                visible: !win.narrow && !backend.busy && !backend.failed
                text: backend.compared ? qsTr("Read-only comparison") : qsTr("Rescan to compare with this scan")
            }
        }
        Rule {}
        Item {
            Layout.fillWidth: true
            Layout.fillHeight: true
            RowLayout {
                anchors.fill: parent
                spacing: 0
                visible: win.selected !== null
                ListView {
                    id: list
                    objectName: "reviewList"
                    Layout.preferredWidth: Math.round(parent.width * (win.narrow ? 0.5 : 0.46))
                    Layout.fillHeight: true
                    model: win.shown
                    clip: true
                    keyNavigationEnabled: false
                    highlightMoveDuration: 0
                    boundsBehavior: Flickable.StopAtBounds
                    ScrollBar.vertical: ScrollBar {}
                    delegate: ItemDelegate {
                        id: row
                        required property int index
                        required property var modelData
                        width: ListView.view.width
                        readonly property bool start: index === 0 || win.shown[index - 1]?.section !== modelData.section
                        readonly property bool chosen: ListView.isCurrentItem
                        height: (start ? 35 : 0) + Math.max(40, win.px(31))
                        padding: 0
                        hoverEnabled: true
                        Accessible.name: win.display(modelData.label) + ", " + win.display(modelData.value)
                        onClicked: list.currentIndex = index
                        background: Item {}
                        contentItem: ColumnLayout {
                            spacing: 0
                            Caption {
                                visible: row.start
                                Layout.fillWidth: true
                                Layout.leftMargin: 18
                                Layout.rightMargin: 18
                                Layout.minimumHeight: 35
                                Layout.maximumHeight: 35
                                verticalAlignment: Text.AlignVCenter
                                font.weight: Font.DemiBold
                                text: win.display(row.modelData.section).toUpperCase()
                                font.letterSpacing: 1.4
                                font.pixelSize: win.px(11)
                            }
                            Rectangle {
                                Layout.fillWidth: true
                                Layout.fillHeight: true
                                color: row.chosen ? Qt.alpha(theme.accent, 0.15) : Qt.alpha(theme.foreground, row.hovered ? 0.065 : 0)
                                Rectangle { visible: row.chosen; width: 3; height: parent.height; color: theme.accent }
                                RowLayout {
                                    anchors.fill: parent
                                    anchors.leftMargin: 18
                                    anchors.rightMargin: 18
                                    spacing: 8
                                    Label {
                                        Layout.fillWidth: true
                                        elide: Text.ElideRight
                                        font.pixelSize: win.px(14)
                                        font.weight: row.chosen ? Font.DemiBold : Font.Normal
                                        textFormat: Text.PlainText
                                        text: win.display(row.modelData.label)
                                    }
                                    Caption {
                                        text: (row.modelData.change === "Changed" || row.modelData.change === "New check" ? "◆  " : "") + win.display(row.modelData.value)
                                        color: row.chosen ? theme.foreground : win.subtle
                                    }
                                }
                            }
                        }
                    }
                }
                Rectangle { Layout.fillHeight: true; implicitWidth: 1; color: win.rule }
                ScrollView {
                    id: detail
                    Layout.fillWidth: true
                    Layout.fillHeight: true
                    clip: true
                    contentWidth: availableWidth
                    ScrollBar.horizontal.policy: ScrollBar.AlwaysOff
                    function page(direction: int) {
                        const pane = contentItem as Flickable
                        if (!pane) return
                        const step = Math.max(1, pane.height - win.px(32))
                        pane.contentY = Math.max(0, Math.min(pane.contentHeight - pane.height, pane.contentY + direction * step))
                    }
                    ColumnLayout {
                        width: detail.availableWidth
                        spacing: 0
                        ColumnLayout {
                            Layout.fillWidth: true
                            Layout.margins: win.narrow ? 16 : 28
                            spacing: 13
                            Caption { text: win.display(win.selected?.section || ""); font.weight: Font.DemiBold }
                            Label {
                                objectName: "selectedLabel"
                                Layout.fillWidth: true
                                font.pixelSize: win.px(win.narrow ? 21 : 26)
                                font.weight: Font.DemiBold
                                wrapMode: Text.Wrap
                                textFormat: Text.PlainText
                                text: win.display(win.selected?.label || "")
                            }
                            Label {
                                Layout.fillWidth: true
                                font.pixelSize: win.px(16)
                                font.weight: Font.DemiBold
                                wrapMode: Text.Wrap
                                textFormat: Text.PlainText
                                text: win.display(win.selected?.value || "")
                            }
                            Caption {
                                visible: backend.compared
                                Layout.fillWidth: true
                                wrapMode: Text.Wrap
                                elide: Text.ElideNone
                                text: win.display(win.selected?.change || "") + (win.selected?.before ? qsTr("   ·   Was: %1").arg(win.display(win.selected.before)) : "")
                            }
                            Rule {}
                            Label {
                                Layout.fillWidth: true
                                font.pixelSize: win.px(15)
                                lineHeight: 1.3
                                wrapMode: Text.Wrap
                                textFormat: Text.PlainText
                                text: win.display(win.selected?.detail || "")
                            }
                            Label {
                                Layout.fillWidth: true
                                visible: win.selected?.value === "Unknown" || win.selected?.change === "Unverified"
                                font.pixelSize: win.px(14)
                                wrapMode: Text.Wrap
                                color: win.subtle
                                text: qsTr("Evidence is missing or unreadable. This does not mean the feature is off.")
                            }
                        }
                    }
                    Connections {
                        target: list
                        function onCurrentIndexChanged() {
                            const pane = detail.contentItem as Flickable
                            if (pane) pane.contentY = 0
                        }
                    }
                }
            }
            Label {
                objectName: "emptyState"
                anchors.centerIn: parent
                width: Math.min(parent.width - 48, 500)
                wrapMode: Text.Wrap
                horizontalAlignment: Text.AlignHCenter
                font.pixelSize: win.px(16)
                visible: !win.selected
                text: backend.busy ? qsTr("Checking local settings…")
                    : backend.failed ? qsTr("Review failed. Check the matching a-la-carchy executable and any supplied snapshot, then try again.")
                    : win.mode === 1 ? qsTr("No confirmed changes. Check Unknown for gaps in coverage.")
                    : qsTr("No unknown results in the checks shown.")
            }
        }
        Rule {}
        RowLayout {
            Layout.fillWidth: true
            Layout.leftMargin: 16
            Layout.rightMargin: 16
            Layout.preferredHeight: 38
            Caption {
                Layout.fillWidth: true
                text: !backend.catalog ? qsTr("Read only")
                    : backend.compared && backend.catalog !== backend.previousCatalog
                      ? qsTr("Catalog %1 → %2   ·   Retired checks: %3").arg(backend.previousCatalog.slice(0, 9)).arg(backend.catalog.slice(0, 9)).arg(backend.retired)
                      : qsTr("Reference: quattro %1").arg(backend.catalog.slice(0, 9))
            }
            Caption { visible: win.width >= win.px(550); text: qsTr("↑↓  Select     ←→  Group     R  Rescan") }
        }
    }
    Popup {
        id: help
        objectName: "help"
        anchors.centerIn: Overlay.overlay
        modal: true
        focus: true
        padding: 24
        background: Rectangle { color: theme.background; border.color: win.rule; radius: theme.radius }
        ColumnLayout {
            spacing: 10
            LayoutMirroring.enabled: win.rtl
            LayoutMirroring.childrenInherit: true
            Label { text: qsTr("Keyboard shortcuts"); font.bold: true; font.pixelSize: win.px(17) }
            Repeater {
                model: [
                    { key: "↑ ↓", action: qsTr("Select a check") },
                    { key: "← →", action: qsTr("Move between groups") },
                    { key: "Pg↑ ↓", action: qsTr("Scroll the details") },
                    { key: "R", action: qsTr("Rescan") },
                    { key: "C", action: qsTr("Show changes after a rescan") },
                    { key: "U", action: qsTr("Show unknown results") },
                    { key: "Esc", action: qsTr("Close help or show all checks") },
                    { key: "Q", action: qsTr("Quit") }
                ]
                delegate: RowLayout {
                    required property var modelData
                    Label { Layout.preferredWidth: win.px(48); text: modelData.key; font.pixelSize: win.px(13); font.bold: true }
                    Label { text: modelData.action; font.pixelSize: win.px(13) }
                }
            }
        }
    }
}
