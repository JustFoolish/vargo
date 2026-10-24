"""GUI 冒烟测试：密码列表管理、密码输入框、设置对话框（需要桌面环境）。

    python tests/gui_smoke.py
"""
import json
import os
import sys
import tempfile
import tkinter as tk

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from gui.app import VargoApp
from gui.config_dialog import ConfigDialog
from gui.password_dialog import ZipPasswordDialog

root = tk.Tk()
root.withdraw()
root.update_idletasks()

tmp = tempfile.mkdtemp(prefix='vargo_cfg_')
cfg_path = os.path.join(tmp, 'config.json')
with open(cfg_path, 'w', encoding='utf-8') as f:
    json.dump({'addon_packages_dir': tmp, 'zip_password': 'OLD', 'zip_passwords': ['OLD', 'NEW']}, f)

# ---- app 侧密码管理 ----
app = VargoApp.__new__(VargoApp)
app.root = root
app.config_path = cfg_path
app.config = {'addon_packages_dir': tmp, 'zip_password': 'OLD', 'zip_passwords': ['OLD', 'NEW']}
app.colors = {
    'bg_primary': '#1a2634', 'bg_secondary': '#243447', 'bg_card': '#2d3f54',
    'accent_blue': '#4a9eff', 'accent_red': '#e74c3c', 'text_primary': '#ffffff',
    'text_secondary': '#a0b4c8', 'drop_zone': '#1e3a5f',
}
print('candidates:', app._zip_password_candidates())
app._remember_zip_password('NEWEST')
print('after remember:', app._zip_password_candidates())
print('saved config:', json.load(open(cfg_path, encoding='utf-8')))

# ---- 密码对话框 ----
dlg = ZipPasswordDialog(root, 'demo.zip', app.colors, message='密码不正确', initial='OLD')
dlg.dialog.update()
dlg.password_var.set('typed')
dlg._ok()
print('dialog result:', dlg.result)

# ---- 设置对话框（多行密码） ----
cfg_dialog = ConfigDialog(root, cfg_path)
cfg_dialog.dialog.update()
print('config dialog passwords:', cfg_dialog._read_passwords())
print('config dialog required height:', cfg_dialog.dialog.winfo_reqheight())
cfg_dialog.dialog.destroy()

# ==== 删除确认对话框（含深度检查覆盖率提示） ====
from gui.delete_dialog import BatchDeleteConfirmDialog, DeleteConfirmDialog  # noqa: E402
from models import BatchDeletionPlan  # noqa: E402

dlg = DeleteConfirmDialog(
    root, 'Demo.Var.1',
    {'name': 'Demo.Var.1', 'dependencies': [], 'dependents': [], 'creator': 'Demo',
     'package_name': 'Var'},
    [], [], {}, content_coverage=(10, 20))
dlg.dialog.update()
dlg.dialog.destroy()
print('delete dialog OK')

batch_plan = BatchDeletionPlan(batch_id='b1', source_path='x.zip', source_type='zip',
                               imported_at='2026-10-25', main_vars=['Demo.Var.1'],
                               batch_scope=['Demo.Var.1'], deletable_vars=['Demo.Var.1'],
                               content_scanned=5, content_total=20)
bdlg = BatchDeleteConfirmDialog(root, batch_plan)
bdlg.dialog.update()
bdlg.dialog.destroy()
print('batch delete dialog OK')

# ==== 旧版本清理对话框 ====
import time  # noqa: E402

from core.redundancy import CleanupCandidate, CleanupPlan  # noqa: E402
from gui.redundancy_dialog import RedundancyCleanupDialog  # noqa: E402


class _FakeAnalyzer:
    def plan_cleanup(self):
        return CleanupPlan(
            safe=[CleanupCandidate('Old.Pack.4', 'x', 12_345_678, 'Old.Pack', 4, 'Old.Pack.6')],
            referenced=[CleanupCandidate('Keep.Pack.3', 'y', 2_345_678, 'Keep.Pack', 3, 'Keep.Pack.5')],
            referenced_by={'Keep.Pack.3': ['Scene.A.1']},
            content_scanned=100, content_total=120)

    def execute_cleanup(self, progress=None):
        return {'removed': ['Old.Pack.4'], 'failed': [], 'freed': 12_345_678, 'total': 1}


cleanup_dialog = RedundancyCleanupDialog(root, _FakeAnalyzer(), app.colors)
cleanup_dialog._on_plan(_FakeAnalyzer().plan_cleanup())
root.update()
text = cleanup_dialog.text.get('1.0', 'end')
print('redundancy dialog OK, chars:', len(text), 'has old:', 'Old.Pack.4' in text)
cleanup_dialog.dialog.destroy()

# ==== 主界面布局 / 详情滚动 / 列表虚拟化 ====
from datetime import datetime  # noqa: E402

from gui.canvas_list import VarCanvas  # noqa: E402
from models import VarType  # noqa: E402

layout_app = VargoApp.__new__(VargoApp)
layout_app.root = root
layout_app.config = {}
layout_app.sort_mode = 'scene_time'
layout_app._active_type = ''
layout_app._type_btns = {}
layout_app._content_scan_running = False
layout_app._setup_style()
layout_app._setup_ui()
root.deiconify()
root.geometry('1400x900')
root.update()
layout_app._restore_sash()
root.update()
print('paned width:', layout_app.main_paned.winfo_width(),
      'sash:', layout_app.main_paned.sash_coord(0))

# 导入区折叠
layout_app._toggle_import_panel()
root.update()
collapsed = not layout_app.import_body.winfo_ismapped()
layout_app._toggle_import_panel()
root.update()
print('import collapse works:', collapsed)

# 详情面板：内容超出可视区时必须可滚动
deps = [{'name': f'Dep.Pack.{i}', 'exists': i % 2 == 0,
         'resolved': f'Dep.Pack.{i}' if i % 2 == 0 else ''} for i in range(40)]
layout_app.detail_panel.show(
    {'name': 'Test.Scene.1', 'creator': 'Tester', 'package_name': 'Scene',
     'var_type': VarType.SCENE, 'file_size': 12345678,
     'modified_at': datetime.now(), 'installed_at': datetime.now(),
     'dependencies': deps},
    {'timestamp': '2026-10-25 10:00', 'incremental_deps': ['A.B.1', 'C.D.2']},
    None, None,
    dependency_details=deps,
    dependent_details=[{'name': f'User.Scene.{i}', 'creator': 'X'} for i in range(5)],
    content_refs=[('Ref.Pack.1', 'Saves/scene/a.json')] * 3,
    batch_id='20261025_100000_Test', batch_var_count=12)
root.update()
viewport = layout_app.detail_panel.scroll.canvas.winfo_height()
bbox = layout_app.detail_panel.scroll.canvas.bbox('all')
yview = layout_app.detail_panel.scroll.canvas.yview()
print('detail viewport:', viewport, 'content height:', bbox[3] if bbox else None,
      'yview:', yview)
assert bbox and bbox[3] > viewport, '详情内容应超出视口并可滚动'
assert yview[1] < 1.0, '详情面板必须能向下滚动'

# 列表虚拟化：只绘制可视范围内的卡片
list_win = tk.Toplevel(root)
list_win.geometry('520x420')
list_frame = tk.Frame(list_win)
list_frame.pack(fill='both', expand=True)
vc = VarCanvas(list_frame, item_height=100, thumb_size=70)
for i in range(200):
    vc.add_item(f'Creator.Pack{i}.1', 'Creator', info_text='1.0 MB', var_type='scene')
vc.pack(fill='both', expand=True)
list_win.update()
vc.render()
list_win.update()
drawn = len(vc.canvas.find_all())
print('virtualized canvas items:', drawn, 'for 200 vars')
assert drawn < 200 * 4, '应只绘制可视区域附近的卡片'
list_win.destroy()

root.destroy()
print('GUI smoke OK')
