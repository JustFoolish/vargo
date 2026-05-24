import PyInstaller.__main__
import os
import json

spec_file = os.path.join(os.path.dirname(__file__), 'main.spec')
if os.path.exists(spec_file):
    os.remove(spec_file)

default_config = {
    'addon_packages_dir': '',
    'db_path': 'vargo.db',
    'zip_password': ''
}

if __name__ == '__main__':
    with open('config.json', 'w', encoding='utf-8') as f:
        json.dump(default_config, f, indent=4, ensure_ascii=False)

PyInstaller.__main__.run([
    'main.py',
    '--name=vargo',
    '--onefile',
    '--windowed',
    '--icon=NONE',
    '--hidden-import=PIL._tkinter_finder',
    '--hidden-import=tkinterdnd2',
    '--collect-all=PIL',
    '--collect-all=tkinterdnd2',
    '--exclude-module=pytest',
    '--exclude-module=setuptools',
    '--exclude-module=pip',
])
