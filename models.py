from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from typing import Dict, List, Optional


class VarType(Enum):
    SCENE = "scene"          # 主var：包含 saves/scene/ (场景/人物)
    CLOTHING = "clothing"    # 配件：服装
    HAIR = "hair"            # 配件：头发
    MORPH = "morph"          # 配件：变形数据
    PLUGIN = "plugin"        # 配件：插件/脚本
    TEXTURE = "texture"      # 配件：贴图/皮肤/化妆
    ASSET = "asset"          # 配件：资产/道具/环境
    POSE = "pose"            # 配件：姿势预设
    UNKNOWN = "unknown"      # 无法分类

    @classmethod
    def label(cls, vt: "VarType") -> str:
        labels = {
            cls.SCENE: "场景/人物",
            cls.CLOTHING: "服装",
            cls.HAIR: "头发",
            cls.MORPH: "变形",
            cls.PLUGIN: "插件",
            cls.TEXTURE: "贴图",
            cls.ASSET: "资产",
            cls.POSE: "姿势",
            cls.UNKNOWN: "其他",
        }
        return labels.get(vt, "其他")

    @classmethod
    def is_main(cls, vt: "VarType") -> bool:
        return vt == cls.SCENE


@dataclass
class VarInfo:
    id: Optional[int] = None
    name: str = ""
    creator: str = ""
    package_name: str = ""
    file_path: str = ""
    dependencies: List[str] = field(default_factory=list)
    installed_at: Optional[datetime] = None
    file_size: int = 0
    modified_at: Optional[datetime] = None
    project_name: str = ""
    var_type: VarType = VarType.UNKNOWN
    has_image: bool = False
    scene_kind: str = ""          # playable / environment / look / utility / invalid
    scene_persons: int = 0
    scene_assets: int = 0
    scene_atoms: int = 0
    scene_bytes: int = 0
    _source_path: Optional[str] = None


@dataclass
class ImportRecord:
    id: Optional[int] = None
    timestamp: Optional[datetime] = None
    main_var_name: str = ""
    import_path: str = ""
    all_dependencies: List[str] = field(default_factory=list)
    incremental_deps: List[str] = field(default_factory=list)
    transitive_deps: List[str] = field(default_factory=list)


@dataclass
class DependencyEdge:
    depender: str
    dependee: str


@dataclass
class DeletionPlan:
    main_var: str
    incremental_deps: List[str]
    deletable_deps: List[str]
    protected_deps: List[str]
    protected_deps_with_dependents: Dict[str, List[str]]
    all_related: List[str]
    # 批次关联：同一资料包的其他 var
    batch_id: Optional[str] = None
    batch_vars: List[str] = field(default_factory=list)  # 同批次的 var 名列表
    # 安全评估：主 var 仍被其他已安装 var 依赖时，禁止删除并给出原因
    blocked_reason: str = ""
    # 数据库有记录但磁盘文件已不存在（幽灵记录），删除只会清理数据库
    missing_file: bool = False
    # 内容级深度检查覆盖率（已扫描 / 总数），未完成时可能漏检 UID 引用
    content_scanned: int = 0
    content_total: int = 0


@dataclass
class BatchDeletionPlan:
    """批次删除计划：撤销某次导入操作"""
    batch_id: str
    source_path: str = ""
    source_type: str = ""            # 'folder' | 'var' | 'zip'
    imported_at: str = ""            # 导入时间 ISO 字符串
    main_vars: List[str] = field(default_factory=list)       # 批次中的主var名
    batch_scope: List[str] = field(default_factory=list)     # 批次中所有仍存在的 var
    deletable_vars: List[str] = field(default_factory=list)  # 可安全删除的 var
    protected_vars: List[str] = field(default_factory=list)  # 受保护的 var（被外部依赖）
    protected_with_dependents: Dict[str, List[str]] = field(default_factory=dict)  # 受保护原因
    # 内容级深度检查覆盖率（已扫描 / 总数）
    content_scanned: int = 0
    content_total: int = 0
