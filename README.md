# Haushalt

Reminds you of maintenance jobs, inspection dates and cancellation deadlines at
home, until you tick them off. The tool itself speaks German.

## Using it

This is for macOS. You do not need to program. Installing uses the app
**Terminal**: open it with the mouse from Finder → Applications → Utilities, or
press ⌘ Space, type `Terminal` and press Return. You type or paste each command
there and press Return.

The tool has not yet been tried on a real Mac with real Apple Reminders. After
installing, check that a test entry due in a few days shows up in the Reminders
app and on your iPhone.

### Before you install

- iCloud is signed in on the Mac and on the iPhone, with **Reminders** and
  **iCloud Drive** switched on (System Settings → your name → iCloud).
- Python 3.14 and Swift are there. With [Homebrew](https://brew.sh):
  `brew install python@3.14`, and for Swift `xcode-select --install`.
- The project folder lies where it is going to stay, for example directly in your
  home folder. Do not put it on the Desktop, in Documents or in Downloads: macOS
  guards those folders from programs that start by themselves. To get the folder,
  either click **Code → Download ZIP** on the project's GitHub page and unpack it,
  or type `git clone` followed by the address of that page.

### Install and start

In Terminal, go into the project folder (type `cd `, drag the folder from Finder
into the window, press Return), then:

    python3 -m haushalt install

macOS asks whether Haushalt may use your reminders: allow it. It may ask a second
time. If the page says that access is missing, switch it on in System Settings →
Privacy & Security → Reminders.

From then on the tool starts by itself whenever you log in. You do not start
anything by hand.

### End it

    python3 -m haushalt uninstall

With the mouse: in Finder choose Go → Go to Folder, enter
`~/Library/LaunchAgents`, move `de.haushalt-tool.daemon.plist` to the Trash and
restart the Mac.

Both keep your data. To start again, run the install command again. If you move
the project folder, or download a newer version, run it again too.

### Day to day

- **Open the planner:** double-click **Haushalt** on the Desktop. In Terminal:
  `open http://127.0.0.1:8737/`.
- **Add something:** "Ersten Eintrag anlegen", later "Neuer Eintrag". Choose
  maintenance, inspection or cancellation. For a contract the page shows the
  computed deadline before you save.
- **Change or delete:** click the entry. Escape closes the panel.
- **Tick off:** "Abhaken" in that panel, or tick the reminder in the list
  "Haushalt" on your iPhone or Mac. The next date follows. For a contract, ticking
  means: decided for this term.
- **Cancelled a contract:** click it, then "Gekündigt". This cannot be done from
  the iPhone.
- **Colours:** red is overdue, yellow is due within 14 days, the rest is quiet.
  "Frist verpasst" stays until you tick it off.
- Once a month a reminder says that the tool runs and what is next. If it stops
  coming, open the planner.
- A message at the top of the page tells you when access to Reminders is missing
  or the copy to iCloud Drive fails.

### Where things lie

| What | Where | On GitHub? |
|---|---|---|
| The program | the project folder | yes |
| Your data | `~/Library/Application Support/Haushalt/data.json` | no |
| Its copy | iCloud Drive, folder `Haushalt`, file `data.json` | no |

`~` is your home folder. In Finder, Go → Go to Folder opens these paths.

If the data on the Mac is lost, end the tool, copy `data.json` from the folder
`Haushalt` in iCloud Drive to `~/Library/Application Support/Haushalt/` (in
Finder, or with `cp`), and install again. The copy holds only the latest state,
so it does not help against a wrong change. A copy the program did not write
itself is never overwritten; it stays beside it as `data-aufbewahrt-….json`.

### Changing the tool

A change begins with `/devloop:start-work` in the project folder.

### What it does not do

- No vaccinations, waste collection or birthdays.
- It reads no contracts and no photos.
- One user only; nothing is entered on the phone; nothing is on the web.
- It keeps no history of what was done.
- It costs nothing.
- Nothing blinks or moves.
- No one-off entries, except a contract without renewal. A tick cannot be undone
  (correct the date instead). There is no "sync now".
- While the Mac is off or asleep, a reminder does not ring again; it stays on the
  iPhone as overdue.
- After you put back an older copy of the data, reminders it does not know are
  left as they are.
- The dates are calendar arithmetic, not legal advice: weekends and holidays are
  not taken into account.
