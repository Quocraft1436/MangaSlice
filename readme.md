# MangaSlice (Webtoon Cropper)

> [!WARNING]
> **Vibecoding Disclaimer:** This project was developed entirely using **Vibecoding** (leveraging AI assistants such as Gemini, Claude, and ChatGPT to generate source code, refactor code, and develop features).

<p align="center">
  <img src="exmaples/preview.png" alt="MangaSlice Application Preview" width="100%">
</p>

**MangaSlice** is a desktop application for webtoon, manhwa, and manga content creators and translators. It simplifies manually selecting multiple crop areas across long webtoon strips, organizing those crops into custom groups, and batch-exporting them into structured folders.

---

## ✨ Features

- **Multi-Page & Folder Support:** Load individual images or import entire directories recursively, including thousands of pages.
- **Page Reordering:** Drag and drop or swap pages to keep the correct story flow.
- **Group-Based Cropping:** Create custom groups (e.g., *Character A*, *Dialogue*, *Backgrounds*) and assign drawn crop regions to specific groups.
- **Custom Hotkeys & Round-Robin:** Assign keyboard shortcuts to instantly switch or cycle through crop groups.
- **Double-Click Auto-Detect:** Automatically detect and fit crop boundaries around graphics or speech bubbles by double-clicking the canvas.
- **Batch Export:** Crop and export all organized regions into individual group folders in one click.
- **Project Persistence (`.wtcp`):** Save and resume your work at any time without losing pages, zoom levels, or drawn crop regions.
- **Multi-Language & Custom Themes:** Built-in support for Vietnamese and English, with dark, light, and colorful UI themes.

---

## 🚀 Quick Start & Installation

### Prerequisites

- Python 3.9 or higher
- PySide6 (`PySide6>=6.0.0`)

### Installation

1. **Clone the repository:**

   ```bash
   git clone https://github.com/your-username/MangaSlice.git
   cd MangaSlice
   ```

2. **Install dependencies:**

   ```bash
   pip install PySide6
   ```

3. **Run the application:**

   ```bash
   python main.py
   ```

---

## 📖 How to Use

### 1. Load Your Pages
- Click **Add images (+ Thêm ảnh)** to pick specific image files, or **Add folder (+ Thêm thư mục)** to import an entire chapter.
- Drag and drop items in the **PAGES** left panel to reorder pages if needed.

### 2. Create Crop Groups
- In the **CROP GROUPS** section of the left sidebar, click **+** to add new groups (e.g., *Panels*, *Speech Bubbles*, *Characters*).
- You can export and import group templates as `.json` files for future projects.

### 3. Draw & Manage Regions
- **Create Region:** Left-click and drag on the main canvas to select an area.
- **Auto-Detect:** Double-click any element or panel to auto-fill the crop box.
- **Change Group / Delete:** Right-click a drawn region to change its group or delete it.
- **Quick Pick:** Right-click a region and choose **Quick Pick** to activate its group instantly.

### 4. Use Shortcuts
- Click **Shortcuts (⌨ Gán phím nhóm)** on the top toolbar to map key combinations (e.g., `Ctrl+1`, `A`, `S`) to groups.
- Press your configured hotkeys while editing to quickly change the group of new or selected regions.

### 5. Export Crops
- Click **Crop and export (✂ Cắt và xuất nhóm)** in the top-right corner.
- Select your output directory. MangaSlice crops every region and sorts them into folders named after their groups (e.g., `Output/Character_A/crop_001.png`).

---

## ⌨️ Navigation Shortcuts

| Action                 | Control                          |
| ---------------------- | -------------------------------- |
| Scroll vertically      | Mouse wheel                      |
| Zoom in / out         | `Ctrl` + Mouse wheel             |
| Pan canvas             | Hold middle mouse button         |
| Manage region          | Right-click on the region        |
| Quick group switch     | Custom assigned hotkeys          |

---

## 📄 License

Distributed under the MIT License. See [LICENSE](LICENSE) for more information.
