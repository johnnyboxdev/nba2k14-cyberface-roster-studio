# NBA 2K14 Cyberface & Roster Studio (PC)

Upload a **Front** and **Side** face photo, set your player bio, height, skills, and team, and click **Import to NBA 2K14** to generate your custom `pngXXXX.iff` cyberface and update your `.ROS` custom roster automatically (with automatic `.ROS` backup and CRC32 recalculation).

## Quick Start on Windows
1. Extract this folder anywhere on your PC (e.g., `C:\Tools\nba2k14-studio`).
2. Double-click **`Launch_2K14_Studio.bat`**.
   - On the first launch it installs **Pillow** automatically (~3 seconds) and opens the Studio in your browser (`http://127.0.0.1:8714`).
3. Verify your paths at the top (pre-filled for `C:\Games\NBA 2K14\NBA2K14` and `%APPDATA%\2K Sports\NBA 2K14\Saves\Roster1.ROS`) and click **Scan Game & Roster**.
4. **Step 1 — Face Studio**:
   - Pick a bald/chiseled base 3D headshape (e.g., **`png0839.iff` Tony Parker** or **`png0195.iff` Kobe Bryant**).
   - Upload your **Front Face** photo (and optional **Side Profile** photo).
   - Drag & scroll on the alignment canvas so your eyes sit inside the cyan rings, nose on the green crosshair, and mouth on the gold bar.
   - Keep **Bald Scalp Mode** and **Remove Base Arm Tattoos** checked, then click **Generate Cyberface Preview**.
5. **Step 2 — Player Bio & Attributes**:
   - Set your Name, Jersey #, Position, Height/Weight, Body Type, and pick a Quick Archetype or fine-tune all 42 NBA 2K14 ratings.
6. **Step 3 — Team & Import**:
   - Choose **Custom Team** (repurposes a Euroleague/Classic/2K Sports team and optionally renames it so all 30 NBA teams stay playable), **Join an NBA Team**, or **Free Agents**.
   - Click **IMPORT PLAYER & CYBERFACE TO NBA 2K14**.
7. Open **NBA 2K14** → **Options → Load / Save → Load → Roster → `Roster1`** and play!

## Safety & Backups
- Every `.ROS` edit automatically saves a timestamped `Roster1_backup_YYYYMMDD_HHMMSS.ROS` copy in your `Saves` folder first.
- Every new cyberface uses an unused CF ID (`9001+`, e.g., `png9001.iff`) and an unused blank player slot (`PID 966+`) so zero existing NBA players or faces are overwritten.
