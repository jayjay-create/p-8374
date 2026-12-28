// Reaches Apple Reminders for Haushalt: one JSON request on stdin, one JSON answer on stdout.
// Which reminder is written is chosen by the caller; list and marker are checked again here.
// It removes no list and has no operation on several reminders.

import EventKit
import Foundation

struct Failure: Error {
    let code: String
    let message: String
    init(_ code: String, _ message: String = "") {
        self.code = code
        self.message = message
    }
}

let markerPrefix = "haushalt-tool://r/"

struct ItemFields {
    let title: String?
    let notes: String?
    let due: DateComponents?
    let completed: Bool?
}

enum Request {
    case requestAccess
    case ensureList(id: String?, title: String)
    case fetch(listID: String)
    case save(listID: String, itemID: String?, marker: String, item: ItemFields)
    case remove(listID: String, itemID: String, marker: String)
}

func parseDue(_ text: String) throws -> DateComponents {
    let formatter = DateFormatter()
    formatter.locale = Locale(identifier: "en_US_POSIX")
    formatter.dateFormat = "yyyy-MM-dd'T'HH:mm"
    guard let date = formatter.date(from: text) else { throw Failure("failed", "bad date") }
    let calendar = Calendar(identifier: .gregorian)
    var parts = calendar.dateComponents([.year, .month, .day, .hour, .minute], from: date)
    parts.calendar = calendar
    return parts
}

// The whole request is checked before Reminders is touched.
func parse(_ data: Data) throws -> Request {
    guard let root = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
        let op = root["op"] as? String
    else { throw Failure("failed", "bad request") }

    func text(_ key: String) throws -> String {
        guard let value = root[key] as? String, !value.isEmpty else {
            throw Failure("failed", "missing \(key)")
        }
        return value
    }
    func marker() throws -> String {
        let value = try text("marker")
        guard value.hasPrefix(markerPrefix), value.count > markerPrefix.count,
            !value.contains(where: { $0.isWhitespace })
        else { throw Failure("failed", "bad marker") }
        return value
    }

    switch op {
    case "request_access":
        return .requestAccess
    case "ensure_list":
        guard let list = root["list"] as? [String: Any],
            let title = list["title"] as? String, !title.isEmpty
        else { throw Failure("failed", "missing list") }
        return .ensureList(id: list["id"] as? String, title: title)
    case "fetch":
        return .fetch(listID: try text("list_id"))
    case "remove":
        return .remove(listID: try text("list_id"), itemID: try text("item_id"), marker: try marker())
    case "save":
        guard let item = root["item"] as? [String: Any] else { throw Failure("failed", "missing item") }
        let fields = ItemFields(
            title: item["title"] as? String,
            notes: item["notes"] as? String,
            due: try (item["due"] as? String).map(parseDue),
            completed: item["completed"] as? Bool)
        return .save(
            listID: try text("list_id"), itemID: root["item_id"] as? String,
            marker: try marker(), item: fields)
    default:
        throw Failure("failed", "unknown op")
    }
}

func requestAccess(_ store: EKEventStore) throws {
    let done = DispatchSemaphore(value: 0)
    var granted = false
    store.requestFullAccessToReminders { ok, _ in
        granted = ok
        done.signal()
    }
    done.wait()
    if !granted { throw Failure("denied") }
}

func list(_ store: EKEventStore, _ id: String) -> EKCalendar? {
    store.calendars(for: .reminder).first { $0.calendarIdentifier == id }
}

func ensureList(_ store: EKEventStore, id: String?, title: String) throws -> String {
    if let id = id, list(store, id) != nil { return id }
    // In the iCloud account, so that the list reaches the iPhone. Never adopted by name.
    guard let source = store.sources.first(where: { $0.sourceType == .calDAV && $0.title == "iCloud" })
    else { throw Failure("no_icloud") }
    let created = EKCalendar(for: .reminder, eventStore: store)
    created.title = title
    created.source = source
    try store.saveCalendar(created, commit: true)
    return created.calendarIdentifier
}

func describe(_ reminder: EKReminder) -> [String: Any] {
    let calendar = Calendar(identifier: .gregorian)
    var due: Any = NSNull()
    if let parts = reminder.dueDateComponents, let date = calendar.date(from: parts) {
        let formatter = DateFormatter()
        formatter.locale = Locale(identifier: "en_US_POSIX")
        formatter.dateFormat = "yyyy-MM-dd'T'HH:mm"
        due = formatter.string(from: date)
    }
    var alarm: Any = NSNull()
    if let date = reminder.alarms?.first?.absoluteDate {
        let formatter = DateFormatter()
        formatter.locale = Locale(identifier: "en_US_POSIX")
        formatter.dateFormat = "yyyy-MM-dd'T'HH:mm"
        alarm = formatter.string(from: date)
    }
    var completedOn: Any = NSNull()
    if let date = reminder.completionDate {
        let formatter = DateFormatter()
        formatter.locale = Locale(identifier: "en_US_POSIX")
        formatter.dateFormat = "yyyy-MM-dd"
        completedOn = formatter.string(from: date)
    }
    return [
        "item_id": reminder.calendarItemIdentifier,
        "list_id": reminder.calendar.calendarIdentifier,
        "title": reminder.title ?? "",
        "notes": reminder.notes ?? "",
        "url": reminder.url?.absoluteString ?? NSNull(),
        "due": due,
        "alarm": alarm,
        "completed": reminder.isCompleted,
        "completed_on": completedOn,
    ]
}

func fetch(_ store: EKEventStore, listID: String) throws -> [[String: Any]] {
    guard let calendar = list(store, listID) else { throw Failure("not_found", "list") }
    let done = DispatchSemaphore(value: 0)
    var found: [EKReminder]?
    store.fetchReminders(matching: store.predicateForReminders(in: [calendar])) { reminders in
        found = reminders
        done.signal()
    }
    done.wait()
    // A failed query is never an empty list.
    guard let reminders = found else { throw Failure("failed", "fetch") }
    return reminders.map(describe)
}

// The item, only if it is in the list and carries the marker.
func own(_ store: EKEventStore, listID: String, itemID: String, marker: String) throws -> EKReminder {
    guard let reminder = store.calendarItem(withIdentifier: itemID) as? EKReminder else {
        throw Failure("not_found", "item")
    }
    let lastLine = (reminder.notes ?? "")
        .trimmingCharacters(in: .whitespacesAndNewlines)
        .components(separatedBy: .newlines).last?
        .trimmingCharacters(in: .whitespaces)
    guard reminder.calendar.calendarIdentifier == listID,
        reminder.url?.absoluteString == marker || lastLine == marker
    else { throw Failure("not_own") }
    return reminder
}

func save(
    _ store: EKEventStore, listID: String, itemID: String?, marker: String, item: ItemFields
) throws -> String {
    let reminder: EKReminder
    if let itemID = itemID {
        reminder = try own(store, listID: listID, itemID: itemID, marker: marker)
    } else {
        guard let calendar = list(store, listID) else { throw Failure("not_found", "list") }
        reminder = EKReminder(eventStore: store)
        reminder.calendar = calendar
        reminder.url = URL(string: marker)
    }
    if let title = item.title { reminder.title = title }
    if let notes = item.notes {
        reminder.notes = notes
        reminder.url = URL(string: marker)
    }
    if let due = item.due, let date = due.calendar?.date(from: due) {
        reminder.dueDateComponents = due
        reminder.alarms = [EKAlarm(absoluteDate: date)]
    }
    if let completed = item.completed, completed != reminder.isCompleted {
        reminder.isCompleted = completed
    }
    try store.save(reminder, commit: true)
    return reminder.calendarItemIdentifier
}

func run(_ request: Request) throws -> [String: Any] {
    let store = EKEventStore()
    if case .requestAccess = request {
        try requestAccess(store)
        return [:]
    }
    // Only the explicit request above ever makes macOS ask.
    guard EKEventStore.authorizationStatus(for: .reminder) == .fullAccess else {
        throw Failure("denied")
    }
    switch request {
    case .requestAccess:
        return [:]
    case .ensureList(let id, let title):
        return ["list": ["id": try ensureList(store, id: id, title: title)]]
    case .fetch(let listID):
        return ["items": try fetch(store, listID: listID)]
    case .save(let listID, let itemID, let marker, let item):
        return [
            "item_id": try save(store, listID: listID, itemID: itemID, marker: marker, item: item)
        ]
    case .remove(let listID, let itemID, let marker):
        try store.remove(own(store, listID: listID, itemID: itemID, marker: marker), commit: true)
        return [:]
    }
}

var answer: [String: Any]
do {
    answer = try run(parse(FileHandle.standardInput.readDataToEndOfFile()))
    answer["ok"] = true
} catch let failure as Failure {
    answer = ["ok": false, "error": failure.code, "message": failure.message]
} catch {
    answer = ["ok": false, "error": "failed", "message": error.localizedDescription]
}
FileHandle.standardOutput.write(try! JSONSerialization.data(withJSONObject: answer))
