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
- **缺失依赖推荐**：导入分析时会检查包内 var 能否补齐库内"依赖缺失"，
  能补齐时在导入区横幅、主 Var 列表和依赖列表标记 ★，提示推荐导入
- 勾选「仅补齐依赖」后，导入完成自动删除该场景，只保留仍被其他场景需要的依赖
  （只被该场景使用的新依赖会一起清理）
- 多主 Var 的包里，即使补齐项来自另一个主 Var，「仅补齐依赖」也可用；
  导入只复制所选场景的依赖 + 补齐项，不会把其他主 Var 的无关依赖一起拷进来
- 已存在的场景如果仍缺依赖：预览会显示「已存在·缺 N 依赖」，重新导入同一个包
  只会补依赖、不会覆盖场景；按钮会变成「补齐依赖」
- **更新检测**：导入同包更高版本时，预览会用 🔄 标出「已有 X.1 → 本次 X.5」，
  并默认勾选「导入后删除旧版本」；旧版本按安全规则删除，仍被新版本使用的依赖保留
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

### 依赖与删除安全
VaM 的依赖规则是"最低版本"：场景声明 `Creator.Package.4` 时，安装了 `.5`、`.6`
也算满足。vargo 现在按这个规则判断依赖者与删除保护，并且除了 meta.json 的
`dependencies`，还会扫描场景/预设 JSON 里的 UID 引用
（`Creator.Package.3:/Custom/...`），这些引用不一定写在 meta 里。

**包名以文件名为准**：VaM 的包 UID 来自 `.var` 文件名，meta.json 里的
creator/package 只用于展示（例如 `Eosin.HandWristArmMorphs.3.var` 的 meta 写的是
`Hand Wrist Arm Morphs`）。vargo 现在按文件名命名；启动对账会把历史数据库里按
meta 名保存的记录自动改名，并同步依赖边、批次、缩略图，避免"已安装却显示缺失"。

内容级扫描是增量缓存的：第一次约 2 分钟（只读 .var），之后启动只校验文件大小/
修改时间；新导入的 var 会在后台自动补扫。扫描未完成时，删除对话框会提示覆盖率。

手动触发或刷新深度检查缓存：

```bash
python tests/scan_content.py          # 增量扫描 vargo.db
python tests/scan_content.py --reset  # 清空缓存后全量重扫
```

整库体检（只读：数据库复制到临时目录后分析）：

```bash
python tests/analyze_safety.py --sample 0 --scan-content
```

体检内容：数据库/磁盘一致性（幽灵记录、未扫描文件）、删除计划是否会破坏
其他已安装 var、场景 JSON 里的 UID 引用是否超出 meta 声明。

### 冗余与清理
- 删除时只有"文件确实删掉"才移除数据库记录；被占用/无权限的文件会保留记录并报错，
  不会出现"删了又复活"（下次启动被当成新文件重新导入）
- 启动对账会顺带清理：孤儿缩略图、依赖者已不存在的失效依赖边
- 「🧹 清理旧版本」默认**安全模式**：只删除没有任何保留 var 精确引用的旧版本；
  如果 A 依赖新版、B 依赖旧版，旧版本会被保留——VaM 会优先匹配被点名的版本，
  不能假设新版本能完全替代旧版本（文件/参数可能不同）
- 可选**深度清理**（默认关闭）：额外删除没有任何已安装场景/预设可达的非场景包。
  VaM 允许在游戏里手动使用服装/头发/插件，所以这些包"没被场景引用"不等于"没用"，
  删除后只能重新下载；只在"只玩下载场景、不手动换装"时建议勾选

冗余体检（只读，数据库复制到临时目录后分析）：

```bash
python tests/analyze_redundancy.py --scan-content --hash
```

体检三类问题：同一包的多余旧版本（VaM 只加载最高版本）、
没有任何场景可达的孤儿包、内容完全相同的文件。

旧版本清理也可以在命令行先预览 / 再执行：

```bash
python tests/cleanup_old_versions.py --scan-content      # 只读预览
python tests/cleanup_old_versions.py --apply --yes       # 真正删除安全集合
python tests/cleanup_old_versions.py --apply --yes --include-orphans  # 深度清理
```

### 删除
- 递归传递依赖分析
- 级联保护：被外部引用的 var 不会被误删
- 版本感知：依赖声明 `X.N` 由任意 `>= N` 的已安装版本满足（与 VaM 实际行为一致），
  删除前会"先删除再检查"，把仍被其他 var 需要的版本救回删除范围之外
- 以磁盘真实文件为准：数据库里的幽灵记录不参与保护，未扫描的 var 也会补进依赖图
- 启动时自动对齐数据库与磁盘（清理幽灵记录、补录新 var），避免基于过期依赖图做删除
- 依赖者列表可点击跳转查看
- 批次溯源删除：撤销某次导入操作

### 浏览
- 左右分栏可拖动，窗口大小/分隔位置会记住；导入区可折叠，详情区可占满右列
- 详情面板整体纵向滚动，分区块显示：概要 / 依赖（含解析结果与缺失标记）/ 被依赖 / 内容级引用 / 批次
- 依赖、被依赖都可以点击跳转到对应 Var；支持复制包名/路径、打开文件位置
- 列表按类型着色，显示大小、导入日期、依赖数、缺失依赖警告；支持按场景/名称/大小/时间/类型排序
- 10 种类型筛选 + 关键字搜索，状态栏显示总数与筛选结果
- 快捷键：↑/↓ 切换 Var，Delete 删除，Ctrl+F 搜索

## 构建

```bash
python build.py  # 使用 PyInstaller 打包为独立 exe
```
