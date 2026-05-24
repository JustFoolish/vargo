# AGENTS.md - vargo Development Guide

## Project Overview

vargo is a Python tkinter-based desktop application for managing VaM (Virt-A-Mate) addon packages (.var files). It provides a GUI to scan, import, delete, and manage Var files with dependency tracking and batch association using SQLite.

## Build/Lint/Test Commands

### Running the Application

```bash
# Install dependencies
pip install -r requirements.txt

# Run the application
python main.py
```

### Running a Single Test

This project does not currently have a formal test suite. When adding tests:

```bash
pytest tests/ -v
python -m unittest tests/test_database.py
```

### Code Quality Tools

```bash
pip install pytest ruff black mypy
ruff check .
black .
mypy .
```

### Quick Syntax Check

```bash
python -m py_compile core/database.py
python -m py_compile gui/app.py
```

## Code Style Guidelines

### General Principles

- **4-space indentation** (not tabs)
- **Line length**: Try to keep lines under 100 characters
- **Use `utf-8` encoding** for all files
- **Add type hints** to function signatures
- **No comments** unless the WHY is non-obvious

### Import Order

1. Standard library imports (`os`, `sys`, `json`, `sqlite3`, etc.)
2. Third-party imports (`PIL`, `tkinterdnd2`, etc.)
3. Local/application imports (`core.*`, `gui.*`, `models`)

### Naming Conventions

- **Classes**: PascalCase (`VargoApp`, `Database`, `Importer`)
- **Functions/methods**: snake_case (`analyze_import`, `get_var`)
- **Variables**: snake_case (`var_info`, `addon_packages_dir`)
- **Constants**: UPPER_SNAKE_CASE (if any)
- **Private methods**: prefix with underscore (`_init_db`, `_get_connection`)

### Type Hints

Always use type hints for function arguments and return types:

```python
def get_var(self, var_name: str) -> Optional[VarInfo]: ...
def get_vars_by_type(self, var_type: VarType) -> List[VarInfo]: ...
```

### Database Operations

- Use context managers (`with`) for database connections
- Always set `row_factory` for named column access
- Use parameterized queries (never string formatting) to prevent SQL injection
- Store datetime as ISO format string via `.isoformat()`
- For schema changes: use `_migrate_add_column` for backward-compatible additions

### GUI Development (tkinter)

- **Layout**: Use `pack()` for simple layouts, `grid()` for complex layouts. Do NOT mix `pack()` and `grid()` in the same parent frame.
- Separate UI setup from business logic
- Use `threading` with `root.after()` for background tasks
- Handle optional imports gracefully (tkinterdnd2, Pillow)
- Use `dialog.wait_window()` for modal dialogs
- Lambda closures: capture variables by default argument, not by closure, to avoid late-binding bugs

### Dark Theme Colors

```python
self.colors = {
    'bg_primary': '#1a2634',
    'bg_secondary': '#243447',
    'bg_card': '#2d3f54',
    'bg_card_hover': '#374a5e',
    'accent_blue': '#4a9eff',
    'accent_green': '#2ecc71',
    'accent_red': '#e74c3c',
    'accent_orange': '#f39c12',
    'text_primary': '#ffffff',
    'text_secondary': '#a0b4c8',
    'text_muted': '#6b7d8f',
    'border': '#3d5066',
    'selected_hover': '#3a8eef',
}
```

## File Organization

```
vargo/
├── main.py                 # Entry point
├── models.py               # Data classes: VarInfo, ImportRecord, DeletionPlan, VarType, etc.
├── config.json             # Configuration (addon dir, DB path, library dirs)
├── requirements.txt        # Dependencies
├── core/
│   ├── __init__.py
│   ├── database.py         # SQLite operations (5 tables + migrations)
│   ├── importer.py         # Import: folder/var/zip analysis + execution
│   ├── remover.py          # Deletion analysis (recursive, cascade protection)
│   ├── scanner.py          # File scanning with dependency edge building
│   ├── var_parser.py       # .var file parsing, content classification, name matching
│   └── zip_extractor.py    # Zip extraction with password support
├── gui/
│   ├── __init__.py
│   ├── app.py              # Main window: list, search, type filter, import, delete
│   ├── canvas_list.py      # Scrollable var list with thumbnails + type filtering
│   ├── detail_panel.py     # Var details panel with preview image
│   ├── config_dialog.py    # Settings: AddonPackages dir, library dirs, database
│   ├── delete_dialog.py    # Delete confirmation (single + batch-level)
│   └── library_dialog.py   # Import from library directory browser
└── docs/
    └── vam_error_log_guide.md  # VaM in-game error log diagnosis guide
```

## Data Models (models.py)

### VarType Enum

```python
class VarType(Enum):
    SCENE = "scene"       # 主var：包含 saves/scene/ (场景/人物)
    CLOTHING = "clothing" # 配件：服装
    HAIR = "hair"         # 配件：头发
    MORPH = "morph"       # 配件：变形数据
    PLUGIN = "plugin"     # 配件：插件/脚本
    TEXTURE = "texture"   # 配件：贴图/皮肤/化妆
    ASSET = "asset"       # 配件：资产/道具/环境
    POSE = "pose"         # 配件：姿势预设
    UNKNOWN = "unknown"   # 无法分类
```

- `VarType.is_main(vt)` → True if SCENE type
- `VarType.label(vt)` → Chinese display label

### VarInfo

Key fields: `name`, `creator`, `package_name`, `file_path`, `dependencies`, `var_type`, `has_image`, `_source_path`

### DeletionPlan

Fields: `main_var`, `incremental_deps`, `deletable_deps`, `protected_deps`, `protected_deps_with_dependents`, `all_related`, `batch_id`, `batch_vars`

### BatchDeletionPlan

批次删除计划（溯源资料包删除）。Fields: `batch_id`, `source_path`, `source_type`, `imported_at`, `main_vars`（批次中的主var）, `batch_scope`（批次中所有仍存在的 var）, `deletable_vars`, `protected_vars`, `protected_with_dependents`

### DependencyEdge

Simple edge: `depender` → `dependee`

## Database Schema

### `vars` table
| Column | Type | Notes |
|--------|------|-------|
| name | TEXT | Unique identifier (e.g. "Creator.Package.2") |
| creator | TEXT | Creator name |
| package_name | TEXT | Package name |
| file_path | TEXT | Full path to .var file |
| dependencies | TEXT | JSON list of dependency names |
| installed_at | TIMESTAMP | ISO format |
| file_size | INTEGER | Bytes |
| modified_at | TIMESTAMP | ISO format |
| var_type | TEXT | One of VarType values, default 'unknown' |
| has_image | INTEGER | 0 or 1, default 1 |

### `dependency_graph` table
| Column | Type | Notes |
|--------|------|-------|
| depender | TEXT | Var that declares the dependency |
| dependee | TEXT | Var being depended on |

**Important**: Dependencies are stored as declared in meta.json (may include `.latest` suffix). Use `VarParser._match_var_name()` for fuzzy matching when resolving names.

### `import_batches` table
| Column | Type | Notes |
|--------|------|-------|
| batch_id | TEXT | Unique batch identifier (timestamp_package) |
| source_path | TEXT | Import source directory/file |
| source_type | TEXT | 'folder', 'var', 'zip', or 'library' |
| creator | TEXT | Creator of the main var |
| imported_at | TIMESTAMP | ISO format |

### `batch_vars` table
| Column | Type | Notes |
|--------|------|-------|
| batch_id | TEXT | FK to import_batches |
| var_name | TEXT | Var name |
| role | TEXT | 'main', 'accessory', or 'replaced' |
| creator | TEXT | Creator of this var |

**关联 vs 依赖**: 
- **依赖 (Dependency)**: meta.json 声明的显式关系，存储在 dependency_graph
- **关联 (Association)**: 同一批次导入的隐式关系，存储在 batch_vars。用于提示用户"这些 var 来自同一个资料包"

## Key Design Decisions

### Dependency Name Matching

Var dependencies in meta.json may use `.latest` suffix (e.g. `Creator.Package.latest`) while actual files and DB records use exact version numbers (e.g. `Creator.Package.2`). `VarParser._match_var_name()` handles this:

1. Exact match (case-insensitive)
2. `.latest` → match any version of same base package
3. Base name prefix match with version suffix

### Recursive Deletion with Cascade Protection

`Remover.analyze_deletion()`:
1. Recursively collect all transitive dependencies (using `_resolve_var_name` for fuzzy lookup)
2. For each dependency, check if it has external dependents (outside deletion scope)
3. If protected → cascade-protect all its sub-dependencies too
4. Return deletable vs protected lists

### Batch Association

When importing, all vars (main + dependencies + replaced old versions) are recorded in `batch_vars` with the same `batch_id`. This preserves the knowledge that they came from the same source package. On deletion, the dialog shows same-batch vars to warn about potential orphans.

### `clear_all()` (Reinitialize Database)

Only clears `vars`, `import_records`, and `dependency_graph`. Preserves `import_batches` and `batch_vars` because batch association is import-time metadata that cannot be reconstructed from file scanning.

### Batch-Level Deletion (溯源资料包删除)

撤销某次资料包导入操作。入口：选中一个有批次关联的 var → 详情面板显示「溯源删除」按钮。

`Remover.analyze_batch_deletion(batch_id)`:
1. 从 `batch_vars` 获取批次内所有 var 名 → `all_batch_var_names`（含已删除的）
2. JOIN `vars` 表筛选仍存在的 → `batch_scope`
3. 对 `batch_scope` 中每个 var，调用 `_get_dependents_list()` 查找所有依赖者（模糊匹配）
4. 如果某个依赖者 **不在** `all_batch_var_names` 中 → 该 var 被「外部依赖」→ **protect**
5. 对每个受保护的 var，级联保护其传递依赖子树（`protect_chain`，与单 var 删除相同）
6. `deletable = batch_scope - protected`

**关键规则**:
- 批次内部依赖忽略：A 依赖 B，A 和 B 都在批次内 → B 不受 A 保护
- 外部依赖保护：批次外的 var 依赖批次的 var → 保护 + 级联保护其子树

**⚠️ 隐患点 (RISK)**:

1. **`all_batch_var_names` 包含已删除的 var**。如果批次中某个 var 在更早的批次删除中被删了，它仍然存在于 `all_batch_var_names` 中（来自 `batch_vars` 表），因此它**不会**被视为「外部依赖者」来保护批次内的 var。这是正确的行为（批次内部依赖），但如果数据不一致（比如 `batch_vars` 中的记录被手动修改），可能导致错误的删除判断。

2. **一个 var 可能属于多个批次**。如果同一个 var 被多次导入（通过不同资料包），它会在多个 `batch_vars` 中。当删除其中一个批次时：
   - 该 var 会出现在 `deletable_vars` 中（因为它的外部依赖者来自其他批次，但其他批次的 var 名不在当前批次的 `all_batch_var_names` 中... **等等，这取决于其他批次的 var 名是否碰巧也在当前批次的 `all_batch_var_names` 中**）。实际上如果一个 var 在多个批次中，删除任一批次都会导致该 var 被标记为 deletable（除非有其他非批次内的 var 依赖它）。这可能导致**数据被错误删除**。

3. **数据库不一致风险**。`clear_all()` 不会清除 `import_batches` 和 `batch_vars`，所以重新扫描后会保留旧的批次关联。如果文件已被物理删除，批次关联可能指向不存在的 var，导致删除分析结果不完整。

4. **外部依赖判断依赖模糊匹配**。`_get_dependents_list` 使用 `_match_var_name` 做模糊匹配。如果模糊匹配有误（假阳性或假阴性），会影响外部依赖者判断，进而影响保护/删除决策。

### Type Filtering

The var list supports filtering by VarType (10 buttons: 全部/场景/服装/头发/变形/插件/贴图/资产/姿势/其他). Combined with keyword search.

### Delete Protection

A var cannot be deleted if other vars depend on it. The system:
1. Shows a list of dependents with "跳转到" navigation
2. The dependent list dialog stays open so users can compare all dependents
3. In the delete dialog, protected dependencies are clearly marked

## Common Pitfalls

- **Python 3.12+**: `os.path.exists(None)` raises TypeError instead of returning False. Always guard with `and` check.
- **Lambda closures in loops**: Use default arguments (`lambda e, n=name:`) to capture current values, not closure references.
- **`except ... as e`**: Python deletes `e` at end of except block. If you need it in a lambda/closure, save to another variable first.
- **Dependency edges**: Always write ALL edges regardless of whether the dependee exists in DB yet. The scanner previously filtered non-existent vars, causing 83% edge loss.
- **`.latest` in dependency_graph**: When looking up a var by its dependency name, always use `_resolve_var_name` / `_match_var_name` — never assume the stored name matches the declaration name exactly.

## Features Summary

### Import
- Folder/var/zip/library import with dependency analysis
- Multi-main-var detection with project grouping
- Batch recording for association tracking (not recorded for library imports)
- Thumbnail generation from var cover images

### Delete
- Recursive transitive dependency collection
- Cascade protection (external dependents → protect entire subtree)
- Same-batch association warning
- Dependent list with jump-to navigation (dialog stays open)
- **Batch-level deletion (溯源资料包删除)**: Undo an import operation. Batch-internal dependencies are ignored; vars with external dependents are cascade-protected.

### Browse
- Type filter (10 categories) + keyword search
- Thumbnail display in scrollable canvas list
- Detail panel with var info, dependencies, dependents, and preview image
- Library browser for importing from external var collections
