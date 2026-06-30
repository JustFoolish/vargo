# VaM 错误日志分析

## 概览

日志中包含以下错误类型：

| 类型 | 数量 |
|------|------|
| Missing addon package | 大量 |
| Cannot find central directory (ZIP损坏) | 1 |
| BA Unable to find meta file (缓存缺失) | 2 |

---

## 一、ZIP 文件损坏

```
hazmhox.vamstory.32.var — Cannot find central directory
```
**严重度：中** | 该文件损坏，需重新下载。

---

## 二、BrowserAssist 缓存缺失（可忽略）

```
Dnaddr.Menger_P_23-5-31.2.meta
hazmhox.vamstory.32.meta
```
**严重度：极低** | 重建缓存即可，不影响游戏。

---

## 三、Missing addon package 按缺失包汇总

### 高频缺失包（被 5+ 个包依赖）

| 缺失的包 | 被引用次数 |
|----------|-----------|
| VAMJFD.FullMouthTexturePack.latest | 多次 |
| Hunting-Succubus.Enhanced_Eyes.latest | 多次 |
| Jackaroo.FreeGenNormals.latest | 多次 |
| ascorad.asco_Expressions.latest | 多次 |
| kemenate.Morphs.latest | 多次 |
| VL_13.Scalp_v12.latest | 多次 |
| Spacedog.Import_Reloaded_Lite.latest | 多次 |
| Skynet.Fingernails_HD.latest | 多次 |
| Redeyes.Yet_Another_Cum_Pack.latest | 多次 |
| TenStrip.Morphs.latest | 多次 |
| xxxa.Glasses_Hub.latest | 多次 |
| VL_13.Lashes_3.latest | 多次 |
| YameteOuji.Under_PantyhoseWaistReinforced.latest | 多次 |
| AnalogueBob.Realistic_Eyes.latest | 2+ |
| WeebU.* | 2+ |
| Dnaddr.* | 2+ |

### 完整缺失包清单

