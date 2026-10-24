# vargo

VaM (Virt-A-Mate) AddonPackages 管理工具，用于扫描、导入、删除和管理 .var 文件，支持依赖追踪和批次关联。

## 安装与运行

```bash
pip install -r requirements.txt
python main.py
```

首次使用请先点击「⚙ 设置」配置 AddonPackages 目录。

## 文件结构

```
vargo/
├── main.py                 # 入口
├── models.py               # 数据模型: VarInfo, ImportRecord, DeletionPlan, VarType 等
├── config.example.json     # 配置文件模板
├── requirements.txt        # 依赖
├── core/
│   ├── database.py         # SQLite 操作 (5 张表 + 迁移)
│   ├── importer.py         # 导入: 分析 + 执行
│   ├── remover.py          # 删除分析 (递归 + 级联保护)
│   ├── scanner.py          # 文件扫描 + 依赖边构建
│   ├── var_parser.py       # .var 文件解析 + 内容分类
│   └── zip_extractor.py    # ZIP 解压 (支持密码)
├── gui/
│   ├── app.py              # 主窗口: 列表、搜索、类型筛选、导入、删除
│   ├── canvas_list.py      # 可滚动 var 列表 (缩略图 + 类型标签)
│   ├── detail_panel.py     # 详情面板 (预览图、依赖、批次信息)
│   ├── config_dialog.py    # 设置对话框
│   ├── delete_dialog.py    # 删除确认 (单 var + 批次级)
│   ├── library_dialog.py   # 资料库跨目录导入
│   └── password_dialog.py  # 加密 ZIP 的密码输入框
└── docs/
    └── vam_error_log_guide.md  # VaM 游戏报错诊断指南
```

## Var 类型

| 类型 | 说明 |
|------|------|
| 场景 (scene) | 包含 saves/scene/，即场景或人物 |
| 服装 (clothing) | 服装配件 |
| 头发 (hair) | 发型配件 |
| 变形 (morph) | 变形数据 |
| 插件 (plugin) | 插件/脚本 |
| 贴图 (texture) | 贴图/皮肤/化妆 |
| 资产 (asset) | 资产/道具/环境 |
| 姿势 (pose) | 姿势预设 |
| 其他 (unknown) | 无法自动分类 |

## 主要功能

### 导入
- 支持文件夹、.var 文件、.zip 压缩包拖拽导入
- 自动分析依赖关系，增量导入已存在的依赖
- 支持加密 ZIP 解压（AES-256 / 传统 ZipCrypto）
- 解压密码可配置多个，按顺序自动尝试；全部不匹配时弹窗询问，并可记住新密码
- 解压显示进度，大文件流式写入（不会整包读入内存）
- 多主 var 项目分组选择
- 资料库跨目录导入

### 压缩包密码
资源站的解压密码会随分享批次更换（新密码一般写在「下载地址」目录下的对应 .txt 里）。
在「⚙ 设置 → 解压密码」中每行填一个密码，导入时会依次尝试；
遇到新密码时按提示输入并勾选「记住此密码」，程序会自动加入列表最前面。

排查单个压缩包可以运行：

```bash
python tests/diagnose_zip.py "D:\path\to\pack.zip" --extract
```

### 删除
- 递归传递依赖分析
- 级联保护：被外部引用的 var 不会被误删
- 依赖者列表可点击跳转查看
- 批次溯源删除：撤销某次导入操作

### 浏览
- 10 种类型筛选 + 关键字搜索
- 缩略图列表，场景封面预览
- 详情面板：依赖、增量依赖、批次信息

## 构建

```bash
python build.py  # 使用 PyInstaller 打包为独立 exe
```
