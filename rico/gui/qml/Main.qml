import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import QtQuick.Dialogs

// Rico's window. Neutral: only standard controls and the system palette, so it fits whatever rice is active.
ApplicationWindow {
    id: root
    width: 1060
    height: 720
    minimumWidth: 640
    minimumHeight: 480
    visible: true
    title: "Rico"

    readonly property var st: rico.status
    readonly property int gap: 12
    property string pendingDelete: ""
    property string exportId: ""

    Component.onCompleted: {
        const a = rico.startAction
        if (a === "help") helpDialog.open()
        else if (a === "save") saveDialog.openFor()
        else if (a.startsWith("preview:")) rico.previewSwitch(a.slice(8))
        else if (a.startsWith("details:")) { detailsDialog.d = rico.details(a.slice(8)); detailsDialog.open() }
    }

    // ------------------------------------------------------------------------------------------------ backend events
    Connections {
        target: rico
        function onPreviewReady(p) { previewDialog.p = p; previewDialog.open() }
        function onSwitchDone(r) { doneDialog.r = r; doneDialog.open() }
        function onSaved(name) { message.show("Saved", name + " is saved. You can come back to it any time.") }
        function onInfo(text) { message.show("Rico", text) }
        function onError(text) { message.show("Something needs your attention", text) }
        function onImportConflict(url, name) { replaceDialog.url = url; replaceDialog.name = name; replaceDialog.open() }
        function onHideWindow() { root.hide() }
        function onShowWindow() { root.show(); root.raise(); root.requestActivate() }
    }

    // ------------------------------------------------------------------------------------------------ toolbar
    header: ToolBar {
        RowLayout {
            anchors.fill: parent
            anchors.leftMargin: gap
            anchors.rightMargin: gap / 2
            Label {
                text: "Rico"
                font.bold: true
                font.pointSize: Qt.application.font.pointSize * 1.3
            }
            Label {
                text: st.current ? "· using " + st.current : (st.desktop ? "· " + st.desktop : "")
                opacity: 0.7
                elide: Text.ElideRight
                Layout.fillWidth: true
            }
            ToolButton {
                text: "Save current setup"
                icon.name: "document-save"
                display: root.width > 900 ? AbstractButton.TextBesideIcon : AbstractButton.IconOnly
                ToolTip.visible: hovered && display === AbstractButton.IconOnly
                ToolTip.text: text
                onClicked: saveDialog.openFor()
            }
            ToolButton {
                text: "Undo last switch"
                icon.name: "edit-undo"
                enabled: st.canUndo === true
                display: root.width > 900 ? AbstractButton.TextBesideIcon : AbstractButton.IconOnly
                ToolTip.visible: hovered
                ToolTip.text: st.canUndo ? "Go back to how your desktop was before switching to " + st.undoFrom
                                         : "Nothing to undo yet"
                onClicked: rico.previewUndo()
            }
            ToolButton {
                text: "Import…"
                icon.name: "document-import"
                display: root.width > 900 ? AbstractButton.TextBesideIcon : AbstractButton.IconOnly
                ToolTip.visible: hovered && display === AbstractButton.IconOnly
                ToolTip.text: "Add a .rice file someone shared"
                onClicked: importDialog.open()
            }
            ToolButton {
                icon.name: "help-contents"
                text: "Help"
                display: AbstractButton.IconOnly
                ToolTip.visible: hovered
                ToolTip.text: "How Rico works"
                onClicked: helpDialog.open()
            }
        }
    }

    // ------------------------------------------------------------------------------------------------ body
    ColumnLayout {
        anchors.fill: parent
        anchors.margins: gap
        spacing: gap

        Banner {
            visible: st.stage === "staged"
            text: "<b>Switch to " + st.pendingName + " is ready.</b> Log out and back in to finish it."
            buttons: [
                Button { text: "Log out now"; icon.name: "system-log-out"; onClicked: rico.logout() },
                Button { text: "Cancel switch"; onClicked: rico.cancelPending() }
            ]
        }
        Banner {
            visible: st.stage === "failed" || st.stage === "applying"
            warning: true
            text: st.message || "A switch was interrupted. Your previous setup is kept."
        }

        // first start: nothing saved yet
        ColumnLayout {
            visible: !st.saved
            Layout.fillWidth: true
            Layout.fillHeight: true
            Layout.maximumWidth: 640
            Layout.alignment: Qt.AlignHCenter
            spacing: gap * 1.5
            Item { Layout.fillHeight: true }
            Label {
                text: "Welcome to Rico"
                font.pointSize: Qt.application.font.pointSize * 2
                font.bold: true
                Layout.alignment: Qt.AlignHCenter
            }
            Label {
                Layout.fillWidth: true
                wrapMode: Text.WordWrap
                textFormat: Text.StyledText
                text: "Rico keeps whole desktop setups (<i>rices</i>): colours, themes, icons, panels, widgets, " +
                      "and the programs that come with them. Try any look and always come back.<br><br>" +
                      "• <b>Save</b> how your desktop looks now, before trying anything.<br>" +
                      "• <b>Switch</b> between saved setups. Rico shows what changes and asks first.<br>" +
                      "• <b>Undo</b> any switch. Your setup is saved before every switch, so nothing is lost.<br><br>" +
                      "Rico only changes desktop settings in your home folder. Your documents, browsers and games are " +
                      "never touched."
            }
            Button {
                text: "Save my current setup"
                icon.name: "document-save"
                Layout.alignment: Qt.AlignHCenter
                onClicked: saveDialog.openFor()
            }
            Item { Layout.fillHeight: true }
        }

        // the gallery
        GridView {
            id: grid
            visible: st.saved === true
            Layout.fillWidth: true
            Layout.fillHeight: true
            clip: true
            model: rico.rices
            readonly property int columns: Math.max(1, Math.floor(width / 320))
            cellWidth: Math.floor(width / columns)
            cellHeight: cellWidth * 0.5625 + 128
            ScrollBar.vertical: ScrollBar {}
            delegate: Item {
                required property var modelData
                width: grid.cellWidth
                height: grid.cellHeight
                RiceCard {
                    anchors.fill: parent
                    anchors.margins: gap / 2
                    rice: parent.modelData
                }
            }
        }

        RowLayout {
            visible: st.saved === true
            CheckBox {
                text: "Show automatic backups" + (st.autoCount ? " (" + st.autoCount + ")" : "")
                checked: st.showAuto === true
                onToggled: rico.setShowAuto(checked)
                ToolTip.visible: hovered
                ToolTip.text: "Rico saves your setup before every switch. You can switch back to any of these."
            }
            Item { Layout.fillWidth: true }
            Label { text: "Rico " + rico.version; opacity: 0.5 }
        }
    }

    // ------------------------------------------------------------------------------------------------ components
    component Banner: Frame {
        id: banner
        property alias text: bannerText.text
        property bool warning: false
        property list<Item> buttons
        Layout.fillWidth: true
        background: Rectangle {
            radius: 6
            color: Qt.alpha(banner.warning ? "#e0a030" : palette.highlight, 0.18)
            border.color: Qt.alpha(banner.warning ? "#e0a030" : palette.highlight, 0.6)
        }
        RowLayout {
            anchors.fill: parent
            Label {
                id: bannerText
                Layout.fillWidth: true
                wrapMode: Text.WordWrap
                textFormat: Text.StyledText
            }
            Row {
                spacing: gap / 2
                children: banner.buttons
            }
        }
    }

    component RiceCard: Frame {
        id: card
        property var rice
        padding: 0
        background: Rectangle {
            radius: 8
            color: palette.base
            border.color: card.rice.current ? palette.highlight : Qt.alpha(palette.text, 0.15)
            border.width: card.rice.current ? 2 : 1
        }
        ColumnLayout {
            anchors.fill: parent
            spacing: 0
            // picture of the rice, or its initial when it has none
            Rectangle {
                Layout.fillWidth: true
                Layout.preferredHeight: width * 0.5625
                radius: 8
                clip: true
                color: Qt.alpha(palette.highlight, 0.25)
                Label {
                    anchors.centerIn: parent
                    visible: shot.status !== Image.Ready
                    text: card.rice.name.charAt(0).toUpperCase()
                    font.pointSize: Qt.application.font.pointSize * 3.5
                    opacity: 0.5
                }
                Image {
                    id: shot
                    anchors.fill: parent
                    anchors.margins: 1
                    source: card.rice.screenshot
                    fillMode: Image.PreserveAspectCrop
                    asynchronous: true
                    sourceSize.width: 640
                }
                Label {
                    visible: card.rice.current
                    text: " Current "
                    color: palette.highlightedText
                    font.bold: true
                    anchors { top: parent.top; right: parent.right; margins: 8 }
                    background: Rectangle { color: palette.highlight; radius: 4 }
                }
            }
            ColumnLayout {
                Layout.fillWidth: true
                Layout.fillHeight: true
                Layout.margins: gap * 0.75
                spacing: 2
                Label {
                    text: card.rice.name
                    font.bold: true
                    elide: Text.ElideRight
                    Layout.fillWidth: true
                }
                Label {
                    text: card.rice.auto ? "Automatic backup · " + card.rice.created
                                         : (card.rice.description || card.rice.created)
                    opacity: 0.7
                    elide: Text.ElideRight
                    Layout.fillWidth: true
                }
                Item { Layout.fillHeight: true }
                RowLayout {
                    Layout.fillWidth: true
                    Button {
                        text: card.rice.current ? "Re-apply" : "Switch"
                        enabled: st.stage !== "staged" && rico.busy === ""
                        onClicked: rico.previewSwitch(card.rice.id)
                    }
                    Button {
                        text: "Details"
                        onClicked: { detailsDialog.d = rico.details(card.rice.id); detailsDialog.open() }
                    }
                    Item { Layout.fillWidth: true }
                    ToolButton {
                        icon.name: "overflow-menu"
                        text: "More"
                        display: AbstractButton.IconOnly
                        onClicked: more.popup()
                        Menu {
                            id: more
                            MenuItem {
                                text: "Share (export)…"
                                icon.name: "document-export"
                                onTriggered: { root.exportId = card.rice.id; exportDialog.currentFile = "file://" + card.rice.id + ".rice"; exportDialog.open() }
                            }
                            MenuItem {
                                text: "Delete"
                                icon.name: "edit-delete"
                                onTriggered: { root.pendingDelete = card.rice.id; deleteDialog.name = card.rice.name; deleteDialog.current = card.rice.current; deleteDialog.open() }
                            }
                        }
                    }
                }
            }
        }
    }

    component ListBlock: ColumnLayout {
        id: lb
        property string title
        property var items: []
        property int limit: 8
        property bool bad: false
        visible: items && items.length > 0
        Layout.fillWidth: true
        spacing: 2
        Label {
            text: lb.title
            font.bold: true
            color: lb.bad ? "#d05030" : palette.text
            wrapMode: Text.WordWrap
            Layout.fillWidth: true
        }
        Repeater {
            model: lb.items ? lb.items.slice(0, lb.limit) : []
            Label {
                required property var modelData
                text: "   " + modelData
                opacity: 0.85
                elide: Text.ElideMiddle
                Layout.fillWidth: true
            }
        }
        Label {
            visible: lb.items && lb.items.length > lb.limit
            text: "   … and " + (lb.items ? lb.items.length - lb.limit : 0) + " more"
            opacity: 0.6
        }
    }

    // ------------------------------------------------------------------------------------------------ dialogs
    Dialog {
        id: previewDialog
        property var p: ({})
        title: p.kind === "undo" ? "Undo the last switch?" : (p.same ? "Re-apply " + p.name + "?" : "Switch to " + p.name + "?")
        modal: true
        anchors.centerIn: Overlay.overlay
        width: Math.min(root.width - 80, 640)
        height: Math.min(root.height - 80, 620)
        onRejected: rico.dropPreview()
        footer: DialogButtonBox {
            Button {
                text: previewDialog.p.kind === "undo" ? "Undo" : (previewDialog.p.same ? "Re-apply" : "Switch")
                DialogButtonBox.buttonRole: DialogButtonBox.AcceptRole
            }
            Button { text: "Cancel"; DialogButtonBox.buttonRole: DialogButtonBox.RejectRole }
        }
        onAccepted: rico.confirmSwitch()
        ScrollView {
            anchors.fill: parent
            contentWidth: availableWidth
            ColumnLayout {
                width: parent.width
                spacing: gap
                Label {
                    Layout.fillWidth: true
                    wrapMode: Text.WordWrap
                    text: previewDialog.p.kind === "undo"
                          ? "This brings back your desktop as it was before the last switch."
                          : previewDialog.p.same ? "This puts back anything that changed since you saved " + previewDialog.p.name + "."
                          : (previewDialog.p.from ? "From " + previewDialog.p.from + " to " + previewDialog.p.name + "." : "")
                    visible: text !== ""
                }
                Label {
                    visible: previewDialog.p.nothing === true
                    text: "It matches your current setup already: nothing would change."
                }
                ListBlock { title: "Settings and themes that change"; items: previewDialog.p.changed }
                ListBlock { title: "Added"; items: previewDialog.p.added }
                ListBlock { title: "Put aside (they come back when you switch back or undo)"; items: previewDialog.p.aside }
                ListBlock { title: "Programs that will no longer start at login"; items: previewDialog.p.startupOff; bad: true }
                ListBlock { title: "Programs that will start at login"; items: previewDialog.p.startupOn }
                ListBlock { title: "Background services turned off"; items: previewDialog.p.servicesOff }
                ListBlock { title: "Background services turned on"; items: previewDialog.p.servicesOn }
                ListBlock { title: "Software it needs (Rico installs it; asks for your password)"; items: previewDialog.p.packages; limit: 20 }
                ListBlock { title: "Software your system doesn't have (parts may look different)"; items: previewDialog.p.unavailable; bad: true; limit: 20 }
                ListBlock { title: "Missing system files (parts may not work)"; items: previewDialog.p.systemMissing; bad: true; limit: 20 }
                Label {
                    visible: (previewDialog.p.systemMissing || []).length > 0 && previewDialog.p.systemNote !== ""
                    text: previewDialog.p.systemNote || ""
                    wrapMode: Text.WordWrap
                    Layout.fillWidth: true
                }
                Repeater {
                    model: previewDialog.p.hooks || []
                    ColumnLayout {
                        required property var modelData
                        Layout.fillWidth: true
                        Label {
                            text: modelData.who + " runs a script (" + modelData.which + "). Only continue if you trust it:"
                            font.bold: true
                            color: "#d05030"
                            wrapMode: Text.WordWrap
                            Layout.fillWidth: true
                        }
                        TextArea {
                            text: modelData.text
                            readOnly: true
                            font.family: "monospace"
                            wrapMode: TextEdit.Wrap
                            Layout.fillWidth: true
                        }
                    }
                }
                MenuSeparator { Layout.fillWidth: true }
                Label {
                    Layout.fillWidth: true
                    wrapMode: Text.WordWrap
                    opacity: 0.8
                    text: "Before anything changes, Rico saves your current setup" +
                          (previewDialog.p.snapshot ? " and takes a system snapshot." : ".") +
                          (previewDialog.p.relogin ? " Your desktop is running, so the switch finishes when you log out and back in." : "")
                }
            }
        }
    }

    Dialog {
        id: doneDialog
        property var r: ({})
        title: r.ok ? (r.relogin ? "Ready to switch" : "Switched") : "The switch didn't happen"
        modal: true
        anchors.centerIn: Overlay.overlay
        width: Math.min(root.width - 80, 480)
        Label {
            width: parent.width
            wrapMode: Text.WordWrap
            text: !doneDialog.r.ok ? "Your previous setup was kept. Nothing was lost."
                  : doneDialog.r.relogin
                    ? "Log out and back in to switch to " + doneDialog.r.name + ".\n\nChanged your mind? Use \"Cancel switch\" before you log out."
                    : doneDialog.r.name + " is applied. Log in to see it."
        }
        footer: DialogButtonBox {
            Button {
                visible: doneDialog.r.ok === true && doneDialog.r.relogin === true
                text: "Log out now"
                icon.name: "system-log-out"
                onClicked: { doneDialog.close(); rico.logout() }
            }
            Button { text: doneDialog.r.relogin ? "Later" : "OK"; DialogButtonBox.buttonRole: DialogButtonBox.RejectRole }
        }
    }

    Dialog {
        id: saveDialog
        title: "Save your current setup"
        modal: true
        anchors.centerIn: Overlay.overlay
        width: Math.min(root.width - 80, 560)
        property bool update: false
        property var extras: []
        function openFor() {
            update = st.currentId !== "" && st.saved
            nameField.text = ""
            descField.text = ""
            extras = []
            open()
        }
        footer: DialogButtonBox {
            Button {
                text: saveDialog.update ? "Update " + st.current : "Save"
                enabled: saveDialog.update || nameField.text.trim() !== ""
                DialogButtonBox.buttonRole: DialogButtonBox.AcceptRole
            }
            Button { text: "Cancel"; DialogButtonBox.buttonRole: DialogButtonBox.RejectRole }
        }
        onAccepted: rico.save(nameField.text, descField.text, extras, update)
        ColumnLayout {
            anchors.fill: parent
            spacing: gap
            RadioButton {
                visible: st.currentId !== "" && st.saved
                checked: saveDialog.update
                text: "Update \"" + st.current + "\" with how things look now"
                onClicked: saveDialog.update = true
            }
            RadioButton {
                visible: st.currentId !== "" && st.saved
                checked: !saveDialog.update
                text: "Save as a new rice"
                onClicked: saveDialog.update = false
            }
            GridLayout {
                columns: 2
                enabled: !saveDialog.update
                opacity: enabled ? 1 : 0.5
                Layout.fillWidth: true
                Label { text: "Name" }
                TextField {
                    id: nameField
                    placeholderText: "e.g. Dark glass"
                    Layout.fillWidth: true
                }
                Label { text: "Description" }
                TextField {
                    id: descField
                    placeholderText: "optional"
                    Layout.fillWidth: true
                }
                Label {
                    Layout.columnSpan: 2
                    visible: rico.nameTaken(nameField.text) && !saveDialog.update
                    text: "A rice with this name exists: it will be replaced."
                    color: "#d05030"
                }
            }
            Label {
                Layout.fillWidth: true
                wrapMode: Text.WordWrap
                opacity: 0.8
                text: "Rico keeps your desktop settings, the themes and icons in use, your wallpaper and startup " +
                      "programs. If your setup comes with its own program (a custom bar, a dock, a widget engine), " +
                      "add its settings folder so it comes and goes with this rice:"
            }
            Repeater {
                model: saveDialog.extras
                RowLayout {
                    required property var modelData
                    required property int index
                    Layout.fillWidth: true
                    Label { text: decodeURIComponent(String(modelData).replace("file://", "")); elide: Text.ElideMiddle; Layout.fillWidth: true }
                    ToolButton {
                        icon.name: "list-remove"
                        onClicked: { const e = saveDialog.extras.slice(); e.splice(index, 1); saveDialog.extras = e }
                    }
                }
            }
            Button {
                text: "Add a folder…"
                icon.name: "folder-new"
                onClicked: folderDialog.open()
            }
        }
    }

    FolderDialog {
        id: folderDialog
        title: "A folder that belongs to this setup"
        onAccepted: saveDialog.extras = saveDialog.extras.concat([selectedFolder.toString()])
    }

    Dialog {
        id: detailsDialog
        property var d: ({})
        title: d.name || ""
        modal: true
        anchors.centerIn: Overlay.overlay
        width: Math.min(root.width - 80, 600)
        height: Math.min(root.height - 80, 600)
        standardButtons: Dialog.Close
        ScrollView {
            anchors.fill: parent
            contentWidth: availableWidth
            ColumnLayout {
                width: parent.width
                spacing: gap
                Label {
                    Layout.fillWidth: true
                    wrapMode: Text.WordWrap
                    text: [detailsDialog.d.description, detailsDialog.d.author ? "By " + detailsDialog.d.author : "",
                           "Saved " + detailsDialog.d.created, detailsDialog.d.madeWith, detailsDialog.d.size]
                          .filter(x => x).join("\n")
                }
                ListBlock { title: "Settings it decides"; items: detailsDialog.d.settings; limit: 40 }
                ListBlock { title: "Themes and assets it brings"; items: detailsDialog.d.assets; limit: 40 }
                ListBlock { title: "Background services"; items: detailsDialog.d.services }
                ListBlock { title: "Software it needs"; items: detailsDialog.d.packages }
                ListBlock { title: "System files it relies on"; items: detailsDialog.d.system }
                Label {
                    visible: (detailsDialog.d.hooks || []).length > 0
                    text: "Runs a script when you switch " + ((detailsDialog.d.hooks || []).map(h => h === "enter" ? "to it" : "away from it").join(" and ")) + ". You see it before it runs."
                    wrapMode: Text.WordWrap
                    Layout.fillWidth: true
                }
            }
        }
    }

    Dialog {
        id: deleteDialog
        property string name
        property bool current: false
        title: "Delete " + name + "?"
        modal: true
        anchors.centerIn: Overlay.overlay
        width: Math.min(root.width - 80, 460)
        standardButtons: Dialog.Yes | Dialog.Cancel
        Label {
            width: parent.width
            wrapMode: Text.WordWrap
            text: (deleteDialog.current ? "This is the setup you are using: your desktop stays as it is, but you can't switch back to it later. "
                                        : "") + "This can't be undone."
        }
        onAccepted: rico.deleteRice(root.pendingDelete)
    }

    Dialog {
        id: replaceDialog
        property string url
        property string name
        title: "Replace " + name + "?"
        modal: true
        anchors.centerIn: Overlay.overlay
        width: Math.min(root.width - 80, 460)
        standardButtons: Dialog.Yes | Dialog.Cancel
        Label {
            width: parent.width
            wrapMode: Text.WordWrap
            text: "You already have a rice called " + replaceDialog.name + ". Replace yours with the one from this file? " +
                  "If it's the one you're using, your desktop stays as it is until you switch."
        }
        onAccepted: rico.importRice(url, true)
    }

    Dialog {
        id: message
        modal: true
        anchors.centerIn: Overlay.overlay
        width: Math.min(root.width - 80, 480)
        standardButtons: Dialog.Ok
        property alias text: messageText.text
        function show(t, body) { title = t; text = body; open() }
        Label { id: messageText; width: parent.width; wrapMode: Text.WordWrap }
    }

    Dialog {
        id: helpDialog
        title: "How Rico works"
        modal: true
        anchors.centerIn: Overlay.overlay
        width: Math.min(root.width - 80, 620)
        height: Math.min(root.height - 80, 600)
        standardButtons: Dialog.Close
        ScrollView {
            anchors.fill: parent
            contentWidth: availableWidth
            Label {
                width: parent.width
                wrapMode: Text.WordWrap
                textFormat: Text.StyledText
                text: "<b>A rice</b> is a whole desktop setup: colours, themes, icons, panels, widgets, wallpaper, " +
                      "and the programs that come with it.<br><br>" +
                      "<b>Save current setup</b> keeps how your desktop looks now. After changing things, save again " +
                      "to update it.<br><br>" +
                      "<b>Switch</b> shows exactly what will change and asks first. Then Rico saves your current " +
                      "setup (and takes a system snapshot when it can). KDE Plasma saves its settings when it closes, " +
                      "so the switch finishes when you log out and back in.<br><br>" +
                      "<b>Undo last switch</b> brings back how things were before the last switch. Older states are " +
                      "under <i>Show automatic backups</i>.<br><br>" +
                      "<b>Share</b>: a rice is a single .rice file. Others add it with <i>Import</i>. Rico checks " +
                      "every file inside and never writes outside your home folder.<br><br>" +
                      "<b>Nothing is ever deleted</b>: what a switch replaces is put aside and comes back when you " +
                      "switch back.<br><br>" +
                      "<b>If you can't reach your desktop:</b> press Ctrl+Alt+F3, log in, type <tt>rico undo</tt>, " +
                      "then reboot."
            }
        }
    }

    FileDialog {
        id: importDialog
        title: "Add a rice file"
        nameFilters: ["Rice files (*.rice)"]
        onAccepted: rico.importRice(selectedFile.toString(), false)
    }

    FileDialog {
        id: exportDialog
        title: "Save the rice as a file to share"
        fileMode: FileDialog.SaveFile
        nameFilters: ["Rice files (*.rice)"]
        defaultSuffix: "rice"
        onAccepted: rico.exportRice(root.exportId, selectedFile.toString())
    }

    // ------------------------------------------------------------------------------------------------ busy
    Popup {
        id: busy
        modal: true
        closePolicy: Popup.NoAutoClose
        visible: rico.busy !== ""
        anchors.centerIn: Overlay.overlay
        width: Math.min(root.width - 80, 460)
        ColumnLayout {
            anchors.fill: parent
            spacing: gap
            BusyIndicator { running: busy.visible; Layout.alignment: Qt.AlignHCenter }
            Label {
                text: rico.busy
                wrapMode: Text.WordWrap
                horizontalAlignment: Text.AlignHCenter
                Layout.fillWidth: true
            }
        }
    }
}
