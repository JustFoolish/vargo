import json
import os
import re
import zipfile
from pathlib import Path
from typing import Dict, List, Optional, Set, Tuple

from models import VarInfo, VarType


class VarParseError(Exception):
    pass


class VarParser:

    # --- 基础解析 ---

    @staticmethod
    def is_var_file(file_path: str) -> bool:
        return file_path.endswith('.var') and zipfile.is_zipfile(file_path)

    @staticmethod
    def parse_var(file_path: str) -> VarInfo:
        """解析单个var文件，返回 VarInfo（含分类和依赖）"""
        if not VarParser.is_var_file(file_path):
            raise VarParseError(f"Not a valid var file: {file_path}")

        try:
            with zipfile.ZipFile(file_path, 'r') as zf:
                namelist = zf.namelist()
                meta_content = zf.read('meta.json').decode('utf-8')
                meta = json.loads(meta_content)

                name = VarParser._get_var_name(meta, file_path)
                creator = meta.get('creatorName', 'Unknown')
                package_name = meta.get('packageName', 'Unknown')
                dependencies = VarParser._extract_dependencies(meta)
                var_type = VarParser.classify_var_content(namelist)
                has_image = VarParser._has_image(namelist)
                scene_info = (VarParser._analyze_scene(namelist, zf)
                              if var_type == VarType.SCENE else {})

                return VarInfo(
                    name=name,
                    creator=creator,
                    package_name=package_name,
                    file_path=file_path,
                    dependencies=dependencies,
                    var_type=var_type,
                    has_image=has_image,
                    **scene_info,
                )
        except zipfile.BadZipFile:
            raise VarParseError(f"Invalid zip file: {file_path}")
        except KeyError:
            raise VarParseError(f"meta.json not found in: {file_path}")
        except json.JSONDecodeError as e:
            raise VarParseError(f"Invalid JSON in meta.json: {e}")

    @staticmethod
    def _get_var_name(meta: dict, file_path: str) -> str:
        """包名以文件名为准（VaM 的包 UID 来自文件名，而不是 meta.json）。

        例：文件名 ``Eosin.HandWristArmMorphs.2.var``、meta 里写的是
        ``Hand Wrist Arm Morphs`` —— VaM 依赖/缓存用的都是文件名版本，
        meta 只用于展示。用 meta 名会导致依赖匹配失败、重复导入等问题。
        """
        filename = os.path.basename(file_path)
        if filename.lower().endswith('.var'):
            filename = filename[:-4]
        return filename

    @staticmethod
    def _extract_dependencies(meta: dict) -> List[str]:
        deps = meta.get('dependencies', {})
        if isinstance(deps, dict):
            return list(deps.keys())
        if isinstance(deps, list):
            return deps
        return []

    # --- 内容分类 ---

    @staticmethod
    def _has_image(namelist: List[str]) -> bool:
        for f in namelist:
            if f.lower().endswith(('.jpg', '.jpeg', '.png')):
                return True
        return False

    @staticmethod
    def _has_scene(namelist: List[str]) -> bool:
        for f in namelist:
            fl = f.lower()
            if fl.startswith('saves/scene/') and fl.endswith('.json'):
                return True
        return False

    @staticmethod
    def _analyze_scene(namelist: List[str], zf) -> dict:
        """分析场景内容和复杂度，区分可游玩场景与环境/素材/工具场景。

        只看场景 JSON 里的 atom 组成：
        - Person >= 2，或 1 个 Person + 明显道具/音频/UI → 可游玩
        - 没有 Person，但有 CustomUnityAsset → 环境场景（可加载，但不是剧情入口）
        - 只有 1 个 Person、几乎没有道具 → 角色/服装展示（常作为依赖）
        - 没有 Person 也没有道具 → 工具/插件面板
        """
        scene_files = [n for n in namelist
                       if n.lower().startswith('saves/scene/') and n.lower().endswith('.json')]
        if not scene_files:
            return {'scene_kind': 'invalid', 'scene_persons': 0, 'scene_assets': 0,
                    'scene_atoms': 0, 'scene_bytes': 0}

        try:
            data = zf.read(scene_files[0])
        except Exception:
            return {'scene_kind': 'invalid', 'scene_persons': 0, 'scene_assets': 0,
                    'scene_atoms': 0, 'scene_bytes': 0}

        text = data.decode('utf-8', 'ignore')
        types = re.findall(r'"type"\s*:\s*"([^"]+)"', text)
        persons = types.count('Person')
        assets = types.count('CustomUnityAsset')
        audio = types.count('AudioSource')
        ui = sum(types.count(t) for t in
                 ('UIButton', 'UISlider', 'UIToggle', 'UIText', 'UIInputField'))

        if persons == 0:
            kind = 'environment' if assets > 0 else 'utility'
        elif persons >= 2:
            kind = 'playable'
        elif assets >= 3 or audio >= 1 or ui >= 8 or (assets >= 1 and ui >= 3):
            kind = 'playable'
        else:
            kind = 'look'

        return {'scene_kind': kind, 'scene_persons': persons, 'scene_assets': assets,
                'scene_atoms': len(types), 'scene_bytes': len(data)}

    @staticmethod
    def _has_plugin(namelist: List[str]) -> bool:
        for f in namelist:
            if 'custom/scripts/' in f.lower():
                return True
        return False

    @staticmethod
    def _has_clothing(namelist: List[str]) -> bool:
        for f in namelist:
            if 'custom/clothing/' in f.lower():
                return True
        return False

    @staticmethod
    def _has_hair(namelist: List[str]) -> bool:
        for f in namelist:
            if 'custom/hair/' in f.lower():
                return True
        return False

    @staticmethod
    def _has_morph(namelist: List[str]) -> bool:
        for f in namelist:
            if 'custom/atom/person/morphs/' in f.lower():
                return True
        return False

    @staticmethod
    def _has_texture(namelist: List[str]) -> bool:
        for f in namelist:
            if 'custom/atom/person/textures/' in f.lower():
                return True
        return False

    @staticmethod
    def _has_pose(namelist: List[str]) -> bool:
        for f in namelist:
            if 'custom/atom/person/pose/' in f.lower():
                return True
        return False

    @staticmethod
    def _has_asset(namelist: List[str]) -> bool:
        for f in namelist:
            fl = f.lower()
            if 'custom/atom/' in fl and 'custom/atom/person/' not in fl:
                return True
        return False

    @staticmethod
    def classify_var_content(namelist: List[str]) -> VarType:
        """根据zip内容文件路径判断var类型。
        优先级：SCENE > CLOTHING > HAIR > PLUGIN > MORPH > TEXTURE > POSE > ASSET
        插件优先级高于morph/texture是因为许多插件也包含morph/贴图数据。
        """
        if VarParser._has_scene(namelist):
            return VarType.SCENE
        if VarParser._has_clothing(namelist):
            return VarType.CLOTHING
        if VarParser._has_hair(namelist):
            return VarType.HAIR
        if VarParser._has_plugin(namelist):
            return VarType.PLUGIN
        if VarParser._has_morph(namelist):
            return VarType.MORPH
        if VarParser._has_texture(namelist):
            return VarType.TEXTURE
        if VarParser._has_pose(namelist):
            return VarType.POSE
        if VarParser._has_asset(namelist):
            return VarType.ASSET
        return VarType.UNKNOWN

    @staticmethod
    def has_scene(var_path: str) -> bool:
        """快速判断var文件是否包含场景（无需完整解析meta.json）"""
        try:
            if not VarParser.is_var_file(var_path):
                return False
            with zipfile.ZipFile(var_path, 'r') as zf:
                for name in zf.namelist():
                    nl = name.lower()
                    if nl.startswith('saves/scene/') and nl.endswith('.json'):
                        return True
        except Exception:
            pass
        return False

    # --- 依赖名匹配 ---

    @staticmethod
    def normalize_dep_name(dep_name: str) -> str:
        """
        标准化依赖名：去除 .latest 后缀
        'MacGruber.PostMagic.4' → 'MacGruber.PostMagic.4'
        'VL_13.Accessorie_Ch_v2.latest' → 'VL_13.Accessorie_Ch_v2'
        'Creator.Package.latest' → 'Creator.Package'
        """
        if dep_name.lower().endswith('.latest'):
            return dep_name[:-7]  # 去掉 '.latest'
        return dep_name

    @staticmethod
    def _extract_base_name(filename_no_ext: str) -> str:
        """
        从文件名提取基础名（去除版本号）
        'Creator.Package.1' → 'Creator.Package'
        'Creator.Package' → 'Creator.Package'
        """
        match = re.match(r'^(.+)\.(\d+)$', filename_no_ext)
        if match:
            return match.group(1)
        return filename_no_ext

    @staticmethod
    def _match_var_name(dep_name: str, filename_no_ext: str) -> bool:
        """
        判断依赖名是否被某个文件名（不含 .var 后缀）满足。

        采用 VaM 的实际语义（见 core.versioning）：
        1. 精确匹配（不区分大小写）
        2. ``.latest`` / 无版本号 → 匹配同 base_name 的任意版本
        3. 有具体版本号 N → 匹配 ``>= N`` 的版本（VaM 会加载最高版本）
        """
        from core import versioning

        return versioning.dep_satisfied_by(dep_name, filename_no_ext)

    # --- 文件查找与索引 ---

    @staticmethod
    def _get_var_name_from_filename(filename: str) -> str:
        """从文件名提取var名称（不含.var）"""
        if filename.endswith('.var'):
            return filename[:-4]
        return filename

    @staticmethod
    def _extract_version(filename_no_ext: str) -> int:
        """从文件名提取版本号，无版本号返回0"""
        match = re.search(r'\.(\d+)$', filename_no_ext)
        if match:
            return int(match.group(1))
        return 0

    @staticmethod
    def build_var_index(search_dirs: List[str]) -> Dict[str, str]:
        """
        在搜索目录中预建所有var文件的索引。
        返回: {canonical_name: file_path}
        - canonical_name: 文件名去掉.var后缀 (如 'Creator.Package.1')
        - 对于同一base_name的多个版本，额外存储 base_name → 最新版本路径
        """
        index: Dict[str, str] = {}
        base_versions: Dict[str, Tuple[int, str]] = {}  # base_name → (max_version, path)

        for search_dir in search_dirs:
            if not os.path.exists(search_dir):
                continue
            for root, _, files in os.walk(search_dir):
                for f in files:
                    if not f.endswith('.var'):
                        continue
                    full_path = os.path.join(root, f)
                    if not VarParser.is_var_file(full_path):
                        continue
                    name_no_ext = f[:-4]  # 去掉.var
                    name_lower = name_no_ext.lower()

                    # 精确名索引
                    if name_lower not in index:
                        index[name_lower] = full_path

                    # 基础名 → 最新版本索引
                    base = VarParser._extract_base_name(name_no_ext).lower()
                    version = VarParser._extract_version(name_no_ext)
                    if base not in base_versions or version > base_versions[base][0]:
                        base_versions[base] = (version, full_path)

        # 将base_name映射加入索引（不覆盖已有精确匹配）
        for base, (ver, path) in base_versions.items():
            if base not in index:
                index[base] = path

        return index

    @staticmethod
    def find_var_in_index(dep_name: str, var_index: Dict[str, str]) -> Optional[str]:
        """
        在预建索引中查找匹配的var文件路径。

        匹配顺序：
        1. 标准化后精确匹配索引
        2. 标准化后+版本号后缀匹配
        3. 基础名匹配（自动选最新版本）
        """
        normalized = VarParser.normalize_dep_name(dep_name)
        nl = normalized.lower()

        # 1. 精确匹配
        if nl in var_index:
            return var_index[nl]

        # 2. 尝试dep_name为基础名 → 查索引中的精确版本
        # (索引中已包含 base→最新版本 映射)
        dep_base = VarParser._extract_base_name(normalized).lower()
        if dep_base in var_index:
            return var_index[dep_base]

        # 3. 模糊匹配：遍历索引，使用 _match_var_name
        for name_lower, path in var_index.items():
            if VarParser._match_var_name(dep_name, name_lower):
                return path

        return None

    @staticmethod
    def find_var_file_by_name(var_name: str, search_dir: str) -> Optional[str]:
        """在指定目录中查找匹配的var文件"""
        return VarParser.find_var_in_index(
            var_name,
            VarParser.build_var_index([search_dir])
        )

    @staticmethod
    def find_var_by_name(var_name: str, search_dirs) -> Optional[VarInfo]:
        """按名称查找并解析var"""
        if isinstance(search_dirs, str):
            search_dirs = [search_dirs]
        path = VarParser.find_var_in_index(
            var_name,
            VarParser.build_var_index(search_dirs)
        )
        if path:
            try:
                return VarParser.parse_var(path)
            except VarParseError:
                pass
        return None

    # --- 递归依赖解析 ---

    @staticmethod
    def parse_var_recursive(
        file_path: str,
        var_index: Optional[Dict[str, str]] = None,
        visited: Optional[Set[str]] = None,
    ) -> Tuple[VarInfo, List[VarInfo], List[Tuple[str, str]]]:
        """
        解析var及其所有传递依赖。

        参数:
            file_path: 主var文件路径
            var_index: 预建的var文件索引（可选，不传则自动构建）
            visited: 已访问的var名集合（防止循环依赖）

        返回:
            (主var, 所有依赖列表, 依赖边列表)
        """
        if visited is None:
            visited = set()

        main_var = VarParser.parse_var(file_path)
        visited.add(main_var.name.lower())

        # 如果没有提供索引，从主var所在目录构建
        if var_index is None:
            search_root = os.path.dirname(file_path)
            var_index = VarParser.build_var_index([search_root])

        all_deps, edges = VarParser._resolve_deps(
            main_var, var_index, visited, os.path.dirname(file_path)
        )

        return main_var, all_deps, edges

    @staticmethod
    def _resolve_deps(
        var_info: VarInfo,
        var_index: Dict[str, str],
        visited: Set[str],
        search_dir: str,
    ) -> Tuple[List[VarInfo], List[Tuple[str, str]]]:
        """递归解析依赖"""
        all_deps: List[VarInfo] = []
        edges: List[Tuple[str, str]] = []

        for dep_name in var_info.dependencies:
            dep_key = dep_name.lower()
            if dep_key in visited:
                if VarParser.find_var_in_index(dep_name, var_index):
                    edges.append((var_info.name, dep_name))
                continue
            visited.add(dep_key)

            # 在索引中查找
            dep_path = VarParser.find_var_in_index(dep_name, var_index)
            if not dep_path:
                # 尝试扩展搜索范围
                extended_index = VarParser.build_var_index([search_dir])
                dep_path = VarParser.find_var_in_index(dep_name, extended_index)
                if dep_path:
                    var_index.update(extended_index)

            if dep_path:
                try:
                    dep_var = VarParser.parse_var(dep_path)
                    edges.append((var_info.name, dep_var.name))
                    all_deps.append(dep_var)
                    # 递归解析子依赖
                    sub_deps, sub_edges = VarParser._resolve_deps(
                        dep_var, var_index, visited, search_dir
                    )
                    all_deps.extend(sub_deps)
                    edges.extend(sub_edges)
                except VarParseError:
                    continue

        return all_deps, edges

    # --- 缩略图 ---

    @staticmethod
    def get_cover_image(var_path: str) -> Optional[bytes]:
        try:
            with zipfile.ZipFile(var_path, 'r') as zf:
                for name in zf.namelist():
                    name_lower = name.lower()
                    if 'saves/scene/' in name_lower and name_lower.endswith(('.jpg', '.jpeg')):
                        return zf.read(name)
        except Exception:
            pass
        return None

    # --- 工具 ---

    @staticmethod
    def list_var_files(directory: str) -> List[str]:
        var_files = []
        if not os.path.exists(directory):
            return var_files
        for f in os.listdir(directory):
            if f.endswith('.var'):
                full_path = os.path.join(directory, f)
                if zipfile.is_zipfile(full_path):
                    var_files.append(full_path)
        return sorted(var_files)
