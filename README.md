# Bang Stick Vault

A Tkinter desktop application for managing a personal weapon inventory with image support and a SQLite backend.

## Requirements

- Python 3.8+
- Pillow (for image handling)

## Setup

```powershell
pip install -r requirements.txt
```

## Run

```powershell
python Bang_Stick_Vault.py
```

## Features

- **Add, Edit, Delete** weapon records via a modal entry dialog
- **Search** inventory across make, model, caliber, serial number, type, action, condition, and notes
- **Photo support** — stores JPEG thumbnails as BLOBs in the database with a zoomable preview viewer
- **CSV export** — export the full inventory to a comma-separated file
- **Database backup** — safe online backup using SQLite's built-in backup API (WAL-safe)
- **Duplicate last entry** — quickly clone the most recent record with serial number cleared
- **Show/Hide Columns** — toggle individual table columns on or off
- **Sortable columns** — click any column heading to sort ascending/descending
- **Alternating row colours** for readability
- **Native menu bar** with File, Edit, View, and Help menus

## Menu Bar

| Menu | Items |
|------|-------|
| **File** | Add Weapon, Duplicate Last Entry, Export to CSV…, Backup Database…, Exit |
| **Edit** | Edit Selected, Delete Selected, Search… |
| **View** | Refresh, Show/Hide Columns…, Show Selected Photo |
| **Help** | About… |

## Keyboard Shortcuts

| Shortcut | Action |
|----------|--------|
| `Ctrl+N` | Add Weapon |
| `Ctrl+E` | Edit Selected |
| `Del` | Delete Selected |
| `Ctrl+F` | Search |
| `Ctrl+R` | Refresh |
| `Ctrl+Shift+D` | Duplicate Last Entry |

## Notes

- Database file is `weapon_inventory.db`, created in the working directory on first launch.
- Photos are stored as BLOBs in the database (thumbnailed to 800×800 on import). Consider migrating to a `photos/` folder if you store many large images.
- Log file: `inventory_error.log` (rotating, 1 MB × 3 backups).

## Future Improvements

- Move images to disk and store paths in DB
- Add unit tests and CI
- Break app into modules (`ui/`, `db/`, `utils/`)
- Add import and a migration tool for images
