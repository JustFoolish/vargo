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

root.destroy()
print('GUI smoke OK')
