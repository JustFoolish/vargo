# VaM 游戏错误日志解读指南

vargo 项目辅助文档，用于快速诊断 VaM 游戏内的报错信息。

---

## 1. Missing addon package

```
!> Missing addon package {Creator.Package.Version} that package {Depender} depends on
```

**含义**：某个 var（Depender）声明了依赖另一个 var（`{Creator.Package.Version}`），但 AddonPackages 目录中找不到该文件。

**原因**：
- 资料包本身不完整（打包者漏放了传递依赖）
- 依赖版本号不匹配（声明了 `.5` 但目录里只有 `.4`）
- `.latest` 依赖找不到任何匹配文件

**影响**：低。游戏会跳过缺失的依赖，场景可能缺少某个发型/服装/插件功能，但不会崩溃。

**解决**：使用 vargo 的依赖分析功能查找缺失的依赖，从其他资料库导入。

---

## 2. Cannot find central directory

```
ICSharpCode.SharpZipLib.Zip.ZipException: Cannot find central directory
  at ICSharpCode.SharpZipLib.Zip.ZipFile.ReadEntries()
```

**含义**：`.var` 文件（zip 压缩包）的中央目录区损坏，无法解压读取。

**原因**：
- 文件下载不完整
- 磁盘错误
- 文件被意外截断

**影响**：中。该 var 完全不可用，游戏会跳过它。依赖它的其他 var 也会报告缺失。

**解决**：重新下载该 var 文件。

---

## 3. Unable to find meta file (BrowserAssist 缓存)

```
BA.PC.ProcessMetaFileDependencies: Unable to find meta file:
Saves\PluginData\JayJayWon\BrowserAssist\DependencyCache\VARs\{name}.meta
```

**含义**：BrowserAssist 插件在扫描 var 依赖缓存时，找不到对应的 `.meta` 缓存文件。

**原因**：
- var 文件损坏或缺少 `meta.json`
- BrowserAssist 之前未对该 var 建立缓存
- 缓存被清理过

**影响**：极低。这只是 BrowserAssist 的辅助缓存，不影响游戏功能。下次扫描时会重建。

**解决**：在 BrowserAssist 中触发重新扫描依赖缓存。

---

## 4. Clothing/Hair/Morph item is missing

```
Clothing item {Package}:{path/to/file.vam} is missing
Hair item {Package}:{path/to/file.vam} is missing
```

**含义**：var 包的 `meta.json` 中列出了某个资源文件（服装/头发/变形），但 zip 内实际不存在该文件。

**原因**：var 打包者的疏漏——meta.json 和实际文件内容不一致。

**影响**：低。该特定资源不会加载，但其他资源正常。表现为某个衣物部件不显示。

**解决**：无解，这是源 var 打包问题。不影响使用就别管，影响大就找替代品。

---

## 5. NullReferenceException (插件崩溃)

```
Exception caught: System.NullReferenceException: Object reference not set to an instance of an object
  at {PluginName}.Start()
```

**含义**：某个 C# 插件在初始化时访问了空对象。

**原因**：
- 插件依赖的其他插件或资源不存在
- 插件版本与 VaM 版本不兼容
- 插件的配置/数据文件缺失

**影响**：高（对受影响的插件）。该插件不会工作，但游戏本身不受影响。

**解决**：
- 确认该插件的所有依赖都已安装
- 更新插件到最新版本
- 检查 VaM 版本兼容性

---

## 6. Can't find classid!

```
Error: Can't find classid!
```

**含义**：VaM 尝试加载某个资源类型，但在已加载的程序集中找不到对应的类。

**原因**：
- 需要的 `.dll` 插件文件未加载
- 插件版本过旧，缺少新的资源类型
- var 引用了未安装的插件提供的资源类型

**影响**：中。该资源实例不会被创建，场景可能缺少某些元素。

**解决**：确认场景/var 所需的所有插件 `.dll` 都已正确放置。

---

## 7. JSON 解析失败（vargo 扫描）

```
Invalid JSON in meta.json: Expecting ',' delimiter: line X column Y
meta.json not found in: {path}
```

**含义**：var 包内的 `meta.json` 格式错误或不存在。

**原因**：
- `meta.json` 编写时有语法错误（缺少逗号、引号不配对等）
- var 包不完整，根本没有 `meta.json`

**影响**：对 vargo：该 var 无法解析依赖关系。对游戏：可能仍可加载（游戏容错更高）。

**解决**：如果游戏内能用就别管；需要完整依赖分析的话，重新下载该 var。

---

## 诊断流程速查

| 错误关键词 | 严重度 | 操作 |
|---|---|---|
| `Missing addon package` | 低 | 用 vargo 查找缺失依赖 |
| `Cannot find central directory` | 中 | 重新下载该 var |
| `Unable to find meta file` (BA) | 极低 | 忽略，重建缓存即可 |
| `Clothing item is missing` | 低 | 忽略或替换资源 |
| `NullReferenceException` | 高(插件) | 排查插件依赖链 |
| `Can't find classid!` | 中 | 确认 .dll 完整 |
| `Invalid JSON` / `meta.json not found` | 低 | 忽略或重新下载 |
