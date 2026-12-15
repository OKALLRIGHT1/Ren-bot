import os
import importlib.util
import re
import asyncio
import json
import inspect
import sys
import types
from typing import Dict, Any, Tuple, List, Optional, Iterable
from pathlib import Path
from modules.plugin_contract import PluginAccessDenied, call_plugin_hook, prepare_plugin_hooks
from modules.plugin_secret_store import PluginSecretStore
from modules.plugin_model_gateway import get_plugin_model_gateway
from modules.plugin_security_audit import (
    build_plugin_security_matrix,
    summarize_plugin_security_matrix,
)
from modules.security_redaction import is_secret_setting
from services.security.actor import ActorChannel, resolve_actor_context

try:
    from modules.config_schema import build_plugin_config_schema
except Exception:
    build_plugin_config_schema = None

try:
    from config import CHAT_DEBUG_PRINTS
except Exception:
    CHAT_DEBUG_PRINTS = False


QQ_REMOTE_SOURCES = {"qq_gateway", "napcat_qq", "qq_private", "qq_group"}
DIRECT_COMMAND_PREFIXES = ("/", "!", "！")
DEFAULT_ACCESS_CONTROL = {
    "allow_local": True,
    "allow_remote_qq": False,
    "allow_qq_owner": False,
    "allow_qq_others": False,
    "allow_group_without_at": False,
}


def coerce_config_bool(value: Any, default: bool = False) -> bool:
    if isinstance(value, bool):
        return value
    if value is None:
        return default
    if isinstance(value, (int, float)):
        return bool(value)
    text = str(value).strip().lower()
    if text in {"1", "true", "yes", "on", "是"}:
        return True
    if text in {"0", "false", "no", "off", "否"}:
        return False
    return default


def plugin_public_description(plugin: Any) -> str:
    """Description shown to people and to the model. Plugins may hide parts."""
    getter = getattr(plugin, "public_description", None)
    if callable(getter):
        try:
            text = str(getter() or "").strip()
        except Exception:
            text = ""
        if text:
            return text
    return str(getattr(plugin, "description", "") or "")

# Plugins that must declare access_control for long-term ops visibility
_ACCESS_CONTROL_WARN_IF_DEFAULT = {
    "打开",
    "open_app",
    "backup_manager",
    "code",
    "workspace_ops",
}


def _uses_builtin_plugin_dir(plugin_dir: str) -> bool:
    norm = os.path.normcase(os.path.normpath(str(plugin_dir or "")))
    return norm in {
        os.path.normcase(os.path.normpath("./plugins")),
        os.path.normcase(os.path.normpath("plugins")),
    }


def _safe_print(message: Any = "") -> None:
    text = str(message)
    stream = getattr(sys, "stdout", None)
    encoding = getattr(stream, "encoding", None) or "utf-8"
    try:
        print(text)
    except UnicodeEncodeError:
        safe = text.encode(encoding, errors="replace").decode(encoding, errors="replace")
        print(safe)


class PluginManager:
    def __init__(self, plugin_dir="./plugins", extra_plugin_dirs=None):
        self.plugin_dir = plugin_dir
        self.plugins: Dict[str, Any] = {}
        self.react_map: Dict[str, Any] = {}
        self.delegate_map: Dict[str, Any] = {}
        self.direct_map: Dict[str, Any] = {}
        self.observe_map: Dict[str, Any] = {}
        self.disabled_plugins = set()  # 禁用的插件 trigger 列表（持久化于 runtime_settings）
        self._load_disabled_plugins()
        self.plugin_configs: Dict[str, dict] = {}  # 存储每个插件的配置
        self.plugin_dirs: Dict[str, str] = {}  # ✅ 新增：存储 trigger -> 文件夹名的映射
        self.plugin_roots: Dict[str, str] = {}
        if extra_plugin_dirs is None:
            extra_plugin_dirs = (
                [os.path.join("data", "installed_plugins")]
                if _uses_builtin_plugin_dir(plugin_dir)
                else []
            )
        self.extra_plugin_dirs = [str(path) for path in extra_plugin_dirs if str(path or "").strip()]
        self.llm_command_map: Dict[
            str, str
        ] = {}  # ✅ 新增：存储 llm_command -> trigger 的映射
        self.secret_store = PluginSecretStore()
        self.model_gateway = get_plugin_model_gateway()
        self.deferred_tool_stats: Dict[str, Dict[str, int]] = {}
        self.load_errors: List[Dict[str, str]] = []

        if not os.path.exists(plugin_dir):
            os.makedirs(plugin_dir)

        self.default_timeout_sec = 30.0
        self.debug_enabled = bool(CHAT_DEBUG_PRINTS)
        # Optional local UI confirm: Callable[[title, summary], bool]
        self.local_confirm_handler: Optional[Any] = None
        # 支持多种分隔符：| 、/ 和空格，非贪婪匹配直到右括号
        self._cmd_pattern = (
            r"\[CMD:\s*([A-Za-z0-9_\-]+)\s*(?:[\|／\/]\s*|\s+)([^\]]*?)\]"
        )

    def _dbg(self, message: str):
        if self.debug_enabled:
            _safe_print(message)

    def _load_plugin_module(self, item_name: str, module_path: str):
        """Load plugin.py with a package context so relative imports work."""
        safe_name = re.sub(r"\W+", "_", str(item_name or "plugin")).strip("_") or "plugin"
        root_name = "_live2d_plugins"
        package_name = f"{root_name}.{safe_name}"
        module_name = f"{package_name}.plugin"

        root_pkg = sys.modules.get(root_name)
        if root_pkg is None:
            root_pkg = types.ModuleType(root_name)
            root_pkg.__path__ = []
            sys.modules[root_name] = root_pkg

        pkg = sys.modules.get(package_name)
        if pkg is None:
            pkg = types.ModuleType(package_name)
            sys.modules[package_name] = pkg
        pkg.__path__ = [os.path.abspath(os.path.dirname(module_path))]
        pkg.__package__ = package_name

        sys.modules.pop(module_name, None)
        spec = importlib.util.spec_from_file_location(module_name, module_path)
        if spec is None or spec.loader is None:
            raise ImportError(f"无法加载插件模块: {module_path}")
        module = importlib.util.module_from_spec(spec)
        sys.modules[module_name] = module
        spec.loader.exec_module(module)
        return module

    def _normalize_access_control(self, raw_access: Optional[dict]) -> Dict[str, bool]:
        normalized = dict(DEFAULT_ACCESS_CONTROL)
        if isinstance(raw_access, dict):
            for key in normalized.keys():
                if key in raw_access:
                    normalized[key] = bool(raw_access.get(key))
        return normalized

    def _get_context_source(self, context: Optional[dict]) -> str:
        if not isinstance(context, dict):
            return ""
        return str(context.get("source") or "").strip().lower()

    def _is_remote_qq_context(self, context: Optional[dict]) -> bool:
        source = self._get_context_source(context)
        if source in QQ_REMOTE_SOURCES:
            return True
        if not isinstance(context, dict):
            return False
        channel_meta = context.get("channel_meta") or {}
        adapter = str(channel_meta.get("adapter") or "").strip().lower()
        return adapter == "napcat_qq" or resolve_actor_context(context).is_remote_qq

    def _is_secret_setting(self, setting_key: str, setting_info: Any) -> bool:
        return is_secret_setting(setting_key, setting_info)

    def _resolve_plugin_type(
        self,
        trigger: str,
        config: dict,
        plugin: Any,
        *,
        source: str,
        plugin_dir: Optional[str] = None,
    ) -> str:
        config_type = ""
        if isinstance(config, dict):
            config_type = str(config.get("type") or "").strip()
        class_type = str(getattr(plugin, "type", "") or "").strip()
        if config_type and class_type and config_type != class_type:
            warning = {
                "plugin": str(trigger),
                "code": "plugin_type_mismatch",
                "source": str(source),
                "config_type": config_type,
                "class_type": class_type,
            }
            if plugin_dir:
                warning["plugin_dir"] = str(plugin_dir)
            self.load_errors.append(warning)
            _safe_print(
                f"WARNING plugin type mismatch for {trigger}: "
                f"config={config_type}, class={class_type}; using config"
            )
        return config_type or class_type or "react"

    def _log_plugin_security_summary(self) -> None:
        try:
            matrix = build_plugin_security_matrix(
                self.plugin_configs,
                self._normalize_access_control,
            )
            summary = summarize_plugin_security_matrix(matrix)
        except Exception as exc:
            _safe_print(f"WARNING plugin security audit failed: {exc}")
            return
        owner_high = summary.get("owner_remote_high_risk_plugins") or []
        other_qq = summary.get("other_qq_plugins") or []
        group_no_at = summary.get("group_without_at_plugins") or []
        _safe_print(
            "[PluginSecurity] "
            f"owner_high_risk={len(owner_high)} {owner_high}; "
            f"other_qq={len(other_qq)} {other_qq}; "
            f"group_without_at={len(group_no_at)} {group_no_at}"
        )
        missing_ac = []
        for trigger, config in (self.plugin_configs or {}).items():
            raw = config.get("access_control") if isinstance(config, dict) else None
            if not isinstance(raw, dict) or not raw:
                missing_ac.append(str(trigger))
        if missing_ac:
            _safe_print(
                f"[PluginSecurity] empty_access_control={len(missing_ac)} {sorted(missing_ac)}"
            )

    def _apply_secret_overrides(self, trigger: str, config: dict) -> dict:
        if not isinstance(config, dict):
            return config
        settings = config.get("settings")
        if not isinstance(settings, dict):
            return config
        config = dict(config)
        settings_copy = dict(settings)
        try:
            secrets = self.secret_store.get_all_for_plugin(trigger)
        except Exception as exc:
            message = f"secret_override_failed: {exc}"
            self.load_errors.append({"plugin": str(trigger), "error": message})
            _safe_print(f"⚠️ 插件 {trigger} 的加密配置读取失败，已使用配置文件默认值: {exc}")
            secrets = {}
        for key, value in list(settings_copy.items()):
            if not self._is_secret_setting(key, value):
                continue
            if key not in secrets:
                continue
            secret_value = secrets.get(key, "")
            if isinstance(value, dict):
                new_value = dict(value)
                new_value["default"] = secret_value
                settings_copy[key] = new_value
            else:
                settings_copy[key] = secret_value
        config["settings"] = settings_copy
        return config

    def _is_owner_context(self, context: Optional[dict]) -> bool:
        if not isinstance(context, dict):
            return False
        channel_meta = context.get("channel_meta") or {}
        return bool(channel_meta.get("is_owner"))

    def _is_group_context(self, context: Optional[dict]) -> bool:
        if not isinstance(context, dict):
            return False
        channel_meta = context.get("channel_meta") or {}
        message_type = str(channel_meta.get("message_type") or "").strip().lower()
        return (
            self._get_context_source(context) == "qq_group"
            or message_type == "group"
            or bool(channel_meta.get("group_id"))
            or resolve_actor_context(context).channel == ActorChannel.GROUP
        )

    def _is_group_mentioned_context(self, context: Optional[dict]) -> bool:
        if not isinstance(context, dict):
            return False
        channel_meta = context.get("channel_meta") or {}
        for key in (
            "mentioned",
            "is_mentioned",
            "is_at",
            "at_me",
            "to_me",
            "targets_self",
        ):
            if bool(channel_meta.get(key)):
                return True
        return False

    def _build_access_summary(self, access_control: Optional[dict]) -> str:
        normalized = self._normalize_access_control(access_control)
        local_summary = "允许" if normalized["allow_local"] else "禁用"
        if not normalized["allow_remote_qq"]:
            qq_summary = "禁用"
        elif normalized["allow_qq_owner"] and normalized["allow_qq_others"]:
            qq_summary = "主人/其他人都可触发"
        elif normalized["allow_qq_owner"]:
            qq_summary = "仅主人可触发"
        elif normalized["allow_qq_others"]:
            qq_summary = "仅其他人可触发"
        else:
            qq_summary = "已接入但无人可触发"
        return f"本地：{local_summary}｜QQ：{qq_summary}"

    def _is_plugin_allowed(
        self,
        plugin,
        context: Optional[dict],
        *,
        invoked_tool: str = "",
        invoked_alias: str = "",
        args: str = "",
    ) -> Tuple[bool, str]:
        access_control = self._normalize_access_control(
            getattr(plugin, "access_control", None)
        )
        resolver = getattr(plugin, "resolve_access_control", None)
        if callable(resolver):
            try:
                resolved = call_plugin_hook(resolver, context, invoked_tool=invoked_tool,
                                            invoked_alias=invoked_alias, args=args)
            except Exception as exc:
                self._dbg(f"插件权限检查失败: {exc}")
                return False, "无法确认当前插件的访问权限"
            if resolved:
                access_control = self._normalize_access_control(resolved)

        if self._is_remote_qq_context(context):
            if not access_control["allow_remote_qq"]:
                return False, "当前插件已关闭 QQ 触发"
            if self._is_owner_context(context):
                if not access_control["allow_qq_owner"]:
                    return False, "当前插件不允许 QQ 主人触发"
            elif not access_control["allow_qq_others"]:
                return False, "当前插件不允许其他 QQ 联系人触发"
            if (
                self._is_group_context(context)
                and not access_control["allow_group_without_at"]
                and not self._is_group_mentioned_context(context)
            ):
                return False, "当前插件在 QQ 群聊中需要 @ 机器人后触发"
            return True, ""

        if not access_control["allow_local"]:
            return False, "当前插件已关闭本地触发"
        return True, ""

    def _get_access_denied_message(
        self, plugin, context: Optional[dict], reason: str
    ) -> str:
        plugin_name = getattr(plugin, "name", getattr(plugin, "plugin_trigger", "工具"))
        if self._is_remote_qq_context(context):
            sender_label = (
                "QQ 主人" if self._is_owner_context(context) else "其他 QQ 联系人"
            )
            return f"⚠️ 插件“{plugin_name}”当前不允许由{sender_label}触发：{reason}"
        return f"⚠️ 插件“{plugin_name}”当前不允许由本地入口触发：{reason}"

    def _strip_direct_command_prefix(self, text: str) -> Tuple[str, bool]:
        raw = str(text or "").strip()
        if not raw:
            return "", False
        for prefix in DIRECT_COMMAND_PREFIXES:
            if raw.startswith(prefix):
                return raw[len(prefix) :].strip(), True
        return raw, False

    def _normalize_alias_list(self, value: Any) -> List[str]:
        if not value:
            return []
        if isinstance(value, str):
            rows = [value]
        else:
            try:
                rows = list(value)
            except TypeError:
                rows = [value]
        return list(dict.fromkeys(str(row).strip() for row in rows if str(row).strip()))

    def _plugin_aliases(self, trigger: str, plugin: Any) -> List[str]:
        aliases = self._normalize_alias_list(getattr(plugin, "aliases", None))
        if not aliases:
            aliases = [trigger]
        if trigger not in aliases:
            aliases.append(trigger)
        return aliases

    def _direct_command_aliases(self, plugin: Any) -> List[str]:
        return self._normalize_alias_list(
            getattr(plugin, "direct_command_aliases", None)
        )

    def _map_plugin(self, trigger: str, plugin: Any) -> None:
        p_type = getattr(plugin, "type", "react")
        aliases = self._plugin_aliases(trigger, plugin)

        if p_type == "direct":
            for alias in aliases:
                self.direct_map[alias] = plugin
        elif p_type == "delegate":
            for alias in aliases:
                self.delegate_map[alias] = plugin
        elif p_type == "observe":
            for alias in aliases:
                self.observe_map[alias] = plugin
        else:
            for alias in aliases:
                self.react_map[alias] = plugin

        for alias in self._direct_command_aliases(plugin):
            self.direct_map[alias] = plugin

        self._register_extra_llm_commands(trigger, plugin)

    def _extra_llm_commands(self, plugin: Any) -> List[str]:
        return self._normalize_alias_list(getattr(plugin, "llm_commands", None))

    def _register_extra_llm_commands(self, trigger: str, plugin: Any) -> None:
        primary = str(getattr(plugin, "llm_command", "") or trigger or "").strip()
        for extra in self._extra_llm_commands(plugin):
            if extra == trigger or extra == primary:
                continue
            self.llm_command_map[extra] = trigger
            if extra not in self.react_map:
                self.react_map[extra] = plugin

    def _unmap_plugin(self, trigger: str, plugin: Any) -> None:
        p_type = getattr(plugin, "type", "react")
        aliases = self._plugin_aliases(trigger, plugin)

        maps = []
        if p_type == "direct":
            maps.append(self.direct_map)
        elif p_type == "delegate":
            maps.append(self.delegate_map)
        elif p_type == "observe":
            maps.append(self.observe_map)
        else:
            maps.append(self.react_map)

        for alias in aliases:
            for target_map in maps:
                if target_map.get(alias) is plugin:
                    target_map.pop(alias, None)

        for alias in self._direct_command_aliases(plugin):
            if self.direct_map.get(alias) is plugin:
                self.direct_map.pop(alias, None)

        primary = str(getattr(plugin, "llm_command", "") or trigger or "").strip()
        for extra in self._extra_llm_commands(plugin):
            if extra == trigger or extra == primary:
                continue
            if self.react_map.get(extra) is plugin:
                self.react_map.pop(extra, None)
            if self.llm_command_map.get(extra) == trigger:
                self.llm_command_map.pop(extra, None)

    # -------------------- Load --------------------
    def load_plugins(self):
        self.plugins = {}
        self.react_map = {}
        self.delegate_map = {}
        self.direct_map = {}
        self.plugin_configs = {}
        self.observe_map = {}  # ✅ 防止残留
        self.plugin_dirs = {}  # ✅ 重置文件夹映射
        self.plugin_roots = {}
        self.llm_command_map = {}  # ✅ 重置LLM命令映射
        self.load_errors = []

        scan_roots = [root for root in self._plugin_scan_roots() if os.path.isdir(root)]
        _safe_print("🔌 [系统] 正在扫描插件目录: " + ", ".join(scan_roots))

        if not scan_roots:
            self._sync_extension_bus()
            return

        # 只扫描子文件夹，不再支持单文件插件。主程序目录优先，同名触发词不再装第二份。
        for scan_root in scan_roots:
            self._load_plugins_from_root(scan_root)

        self._report_load_health()
        self._log_plugin_security_summary()
        self._sync_extension_bus()

    def _sync_extension_bus(self) -> None:
        bus = getattr(self, "extension_bus", None)
        if bus is not None and hasattr(bus, "sync_from_plugin_manager"):
            try:
                bus.sync_from_plugin_manager()
            except Exception:
                pass

    def _plugin_scan_roots(self) -> List[str]:
        roots = []
        if self.plugin_dir:
            roots.append(self.plugin_dir)
        seen = {os.path.normcase(os.path.normpath(path)) for path in roots}
        for extra in self.extra_plugin_dirs:
            key = os.path.normcase(os.path.normpath(extra))
            if key in seen:
                continue
            seen.add(key)
            roots.append(extra)
        return roots

    def _plugin_root_path(self, trigger: str) -> str:
        roots = getattr(self, "plugin_roots", None) or {}
        root = roots.get(trigger)
        if root:
            return root
        dir_name = self.plugin_dirs.get(trigger, trigger)
        return os.path.join(self.plugin_dir, dir_name)

    def _load_plugins_from_root(self, scan_root: str) -> None:
        for item_name in os.listdir(scan_root):
            plugin_path = os.path.join(scan_root, item_name)

            # 跳过文件，只处理文件夹
            if not os.path.isdir(plugin_path):
                continue

            # 跳过隐藏目录和以下划线开头的文件夹
            if item_name.startswith("_") or item_name.startswith("."):
                continue

            try:
                # 加载插件配置
                config_path = os.path.join(plugin_path, "config.json")
                if not os.path.exists(config_path):
                    _safe_print(f"⚠️ 插件文件夹 {item_name} 缺少 config.json，已跳过")
                    continue

                with open(config_path, "r", encoding="utf-8-sig") as f:
                    config = json.load(f)

                if config.get("library") is True:
                    continue

                # 保存配置
                trigger = config.get("trigger")
                if not trigger:
                    _safe_print(f"⚠️ 插件 {item_name} 的配置缺少 trigger，已跳过")
                    continue
                if trigger in self.plugin_configs:
                    _safe_print(f"   ⚠️ 插件触发词已存在，跳过 {item_name}: {trigger}")
                    continue

                if config.get("split_from"):
                    self._inherit_split_state(trigger, config["split_from"])

                config["access_control"] = self._normalize_access_control(
                    config.get("access_control")
                )
                config = self._apply_secret_overrides(trigger, config)
                self.plugin_configs[trigger] = config
                self.plugin_dirs[trigger] = (
                    item_name  # ✅ 关键修复：记录 trigger 对应的真实文件夹名称
                )
                self.plugin_roots[trigger] = os.path.abspath(plugin_path)
                if trigger in self.disabled_plugins:
                    continue

                # 尝试加载插件代码
                module_path = os.path.join(plugin_path, "plugin.py")
                if not os.path.exists(module_path):
                    _safe_print(f"⚠️ 插件 {item_name} 缺少 plugin.py，已跳过")
                    continue

                # 动态导入插件模块
                module = self._load_plugin_module(item_name, module_path)

                if not hasattr(module, "Plugin"):
                    _safe_print(f"⚠️ 插件 {item_name} 缺少 Plugin 类，已跳过")
                    continue

                # 创建插件实例
                inst = module.Plugin()
                prepare_plugin_hooks(inst)

                # 获取LLM命令名称（如果配置中没有，使用trigger）
                llm_command = config.get("llm_command", trigger)
                inst.llm_command = llm_command
                inst.plugin_trigger = trigger
                inst.access_control = self._normalize_access_control(
                    config.get("access_control")
                )
                inst.settings = (
                    config.get("settings", {})
                    if isinstance(config.get("settings", {}), dict)
                    else {}
                )
                inst.tool_examples = config.get("tool_examples", [])
                if not isinstance(inst.tool_examples, list):
                    inst.tool_examples = [str(inst.tool_examples)]
                inst.direct_command_aliases = self._normalize_alias_list(
                    config.get(
                        "direct_command_aliases",
                        getattr(inst, "direct_command_aliases", []),
                    )
                )
                inst.llm_commands = self._normalize_alias_list(
                    config.get("llm_commands", getattr(inst, "llm_commands", []))
                )

                # 从配置中设置显示元数据，name 始终以 config 为准，保证 UI/列表使用中文名
                resolved_type = self._resolve_plugin_type(
                    trigger,
                    config,
                    inst,
                    source="load_plugins",
                    plugin_dir=item_name,
                )
                config["type"] = resolved_type
                self.plugin_configs[trigger] = config

                inst.name = config.get("name", trigger)
                inst.type = resolved_type
                if not hasattr(inst, "description"):
                    inst.description = config.get("description", "")
                if not hasattr(inst, "example_arg"):
                    inst.example_arg = config.get("example_arg", "")
                if not hasattr(inst, "aliases"):
                    inst.aliases = config.get("aliases", [trigger])
                if not hasattr(inst, "timeout_sec"):
                    inst.timeout_sec = (
                        config.get("timeout_sec") or self.default_timeout_sec
                    )
                inst.self_callable = coerce_config_bool(config.get("self_callable", False))

                if hasattr(inst, "reload_config") and callable(inst.reload_config):
                    try:
                        inst.reload_config()
                    except Exception as e:
                        _safe_print(f"⚠️ 插件 {trigger} 初始 reload_config 失败: {e}")

                self.plugins[trigger] = inst
                p_type = getattr(inst, "type", "react")
                _safe_print(
                    f"   ✅ 加载插件 [{p_type}]: {getattr(inst, 'name', trigger)} (v{config.get('version', '1.0.0')})"
                )

                # 构建LLM命令映射
                llm_command = config.get("llm_command", trigger)
                if llm_command:
                    self.llm_command_map[llm_command] = trigger
                    _safe_print(f"   📝 LLM命令映射: {llm_command} -> {trigger}")

                self._map_plugin(trigger, inst)

            except json.JSONDecodeError as e:
                self.load_errors.append({"plugin": item_name, "error": str(e)})
                _safe_print(f"❌ 插件 {item_name} 的 config.json 格式错误: {e}")
            except Exception as e:
                self.load_errors.append({"plugin": item_name, "error": str(e)})
                _safe_print(f"❌ 插件加载失败 {item_name}: {e}")
                import traceback

                traceback.print_exc()

    def _report_load_health(self) -> None:
        # 把本次扫描的插件加载失败聚合成一条健康状态，供健康中心与 GUI 展示。
        try:
            from services.runtime_health import report_runtime_health
        except ImportError:
            return
        failures = [
            item
            for item in (self.load_errors or [])
            if isinstance(item, dict) and item.get("error")
        ]
        try:
            if failures:
                details = {
                    str(item.get("plugin") or "unknown"): str(item.get("error") or "")
                    for item in failures[:20]
                }
                report_runtime_health(
                    "plugin_manager",
                    "degraded",
                    f"{len(failures)} 个插件加载失败，可在设置中心查看详情",
                    details=details,
                )
            else:
                report_runtime_health("plugin_manager", "healthy", "插件全部加载成功")
        except Exception:
            pass

    async def start_all_plugins(self, context: Optional[dict] = None):
        self._plugin_loop = asyncio.get_running_loop()
        self._start_context = context
        for name, plugin in self.plugins.items():
            if name in self.disabled_plugins:
                continue
            await self._start_plugin(name, plugin, context)

    async def _start_plugin(self, name, plugin, context):
        if hasattr(plugin, "start") and asyncio.iscoroutinefunction(plugin.start):
            try:
                if context is not None:
                    try:
                        params = inspect.signature(plugin.start).parameters
                    except Exception:
                        params = {}
                    if len(params) >= 1:
                        await plugin.start(context)
                    else:
                        await plugin.start()
                else:
                    await plugin.start()
            except Exception as e:
                _safe_print(f"❌ 启动插件 {name} 后台任务失败: {e}")

    async def stop_all_plugins(self):
        self._plugin_loop = None
        for name, plugin in self.plugins.items():
            stop = getattr(plugin, "stop", None)
            if not callable(stop):
                continue
            try:
                if asyncio.iscoroutinefunction(stop):
                    await stop()
                else:
                    stop()
            except Exception as e:
                _safe_print(f"⚠️ 停止插件 {name} 后台任务失败: {e}")

    # -------------------- Config Management --------------------
    def get_plugin_config(self, trigger: str) -> Optional[dict]:
        """获取插件配置"""
        return self.plugin_configs.get(trigger)

    def get_group_no_at_keywords(self) -> List[str]:
        keywords: List[str] = []
        for trigger, config in self.plugin_configs.items():
            if trigger in self.disabled_plugins:
                continue
            access = self._normalize_access_control(config.get("access_control"))
            if not access.get("allow_group_without_at"):
                continue
            if not access.get("allow_remote_qq"):
                continue
            aliases: List[str] = []
            if str(config.get("type") or "react") == "direct":
                aliases.extend(self._normalize_alias_list(config.get("aliases") or []))
                if trigger not in aliases:
                    aliases.append(trigger)
            aliases.extend(
                self._normalize_alias_list(config.get("direct_command_aliases") or [])
            )
            for alias in dict.fromkeys(aliases):
                text = str(alias or "").strip()
                if text:
                    keywords.append(text)
        # 去重并按长度降序，避免短词抢占
        unique = list(dict.fromkeys(keywords))
        return sorted(unique, key=len, reverse=True)

    def save_plugin_config(self, trigger: str, config: dict) -> bool:
        """保存插件配置到文件"""
        if trigger not in self.plugin_configs and trigger not in self.plugins:
            return False

        config = dict(config or {})
        provided_secret_values = config.pop("_secret_values", {})
        existing = self.plugin_configs.get(trigger) or {}
        if not config.get("llm_commands") and existing.get("llm_commands"):
            config["llm_commands"] = existing.get("llm_commands")
        if not config.get("direct_command_aliases") and existing.get("direct_command_aliases"):
            config["direct_command_aliases"] = existing.get("direct_command_aliases")
        if "self_callable" not in config:
            config["self_callable"] = coerce_config_bool(existing.get("self_callable", False))
        else:
            config["self_callable"] = coerce_config_bool(config.get("self_callable"))
        config["access_control"] = self._normalize_access_control(
            config.get("access_control")
        )
        secret_settings = {}
        settings = config.get("settings", {})
        if isinstance(settings, dict):
            sanitized_settings = {}
            for key, value in settings.items():
                if self._is_secret_setting(key, value):
                    secret_value = ""
                    if isinstance(value, dict):
                        secret_value = str(
                            provided_secret_values.get(key, value.get("default") or "")
                        )
                        stored_value = dict(value)
                        stored_value["default"] = ""
                        sanitized_settings[key] = stored_value
                    else:
                        secret_value = str(provided_secret_values.get(key, value or ""))
                        sanitized_settings[key] = ""
                    secret_settings[key] = secret_value
                else:
                    sanitized_settings[key] = value
            config["settings"] = sanitized_settings

        # ✅ 关键修复：从 self.plugin_dirs 获取真实的文件夹名称
        # 如果找不到映射（理论上不可能），则回退到使用 trigger
        dir_name = self.plugin_dirs.get(trigger, trigger)
        plugin = self.plugins.get(trigger)
        resolved_type = self._resolve_plugin_type(
            trigger,
            config,
            plugin,
            source="save_plugin_config",
            plugin_dir=dir_name,
        )
        config["type"] = resolved_type

        config_path = os.path.join(self._plugin_root_path(trigger), "config.json")
        try:
            with open(config_path, "w", encoding="utf-8") as f:
                json.dump(config, f, ensure_ascii=False, indent=4)

            for secret_key, secret_value in secret_settings.items():
                self.secret_store.set_secret(trigger, secret_key, secret_value)

            effective_config = self._apply_secret_overrides(trigger, config)

            # 更新内存中的配置
            self.plugin_configs[trigger] = effective_config
            if plugin is None or trigger in self.disabled_plugins:
                return True

            # 更新插件实例的属性
            if hasattr(plugin, "name"):
                plugin.name = config.get("name", trigger)
            if hasattr(plugin, "type"):
                plugin.type = resolved_type
            if hasattr(plugin, "description"):
                plugin.description = config.get("description", "")
            if hasattr(plugin, "example_arg"):
                plugin.example_arg = config.get("example_arg", "")
            if hasattr(plugin, "aliases"):
                plugin.aliases = config.get("aliases", [trigger])
            plugin.direct_command_aliases = self._normalize_alias_list(
                effective_config.get(
                    "direct_command_aliases",
                    getattr(plugin, "direct_command_aliases", []),
                )
            )
            plugin.llm_commands = self._normalize_alias_list(
                effective_config.get(
                    "llm_commands",
                    getattr(plugin, "llm_commands", []),
                )
            )
            if hasattr(plugin, "timeout_sec"):
                plugin.timeout_sec = (
                    effective_config.get("timeout_sec") or self.default_timeout_sec
                )
            plugin.plugin_trigger = trigger
            plugin.access_control = self._normalize_access_control(
                effective_config.get("access_control")
            )
            plugin.settings = (
                effective_config.get("settings", {})
                if isinstance(effective_config.get("settings", {}), dict)
                else {}
            )
            plugin.tool_examples = effective_config.get("tool_examples", [])
            if not isinstance(plugin.tool_examples, list):
                plugin.tool_examples = [str(plugin.tool_examples)]
            plugin.self_callable = coerce_config_bool(
                effective_config.get("self_callable", False)
            )

            # 调用插件的 reload_config 方法（如果存在）
            if hasattr(plugin, "reload_config") and callable(plugin.reload_config):
                try:
                    plugin.reload_config()
                    _safe_print(f"✅ 已调用插件 {trigger} 的 reload_config 方法")
                except Exception as e:
                    _safe_print(f"⚠️ 调用插件 {trigger} 的 reload_config 失败: {e}")

            self._rebuild_plugin_maps()

            return True
        except Exception as e:
            _safe_print(f"❌ 保存插件配置失败 {trigger}: {e}")
            return False

    def get_plugin_icon_path(self, trigger: str) -> Optional[str]:
        """获取插件图标路径"""
        if trigger not in self.plugin_configs:
            return None

        config = self.plugin_configs.get(trigger, {})
        icon_file = config.get("icon", "icon.png")

        # ✅ 优化：使用正确的文件夹名称
        icon_path = os.path.join(self._plugin_root_path(trigger), icon_file)

        if os.path.exists(icon_path):
            return icon_path
        return None

    def get_plugin_readme_path(self, trigger: str) -> Optional[str]:
        """获取插件 README 路径"""
        if trigger not in self.plugin_configs:
            return None

        # ✅ 优化：使用正确的文件夹名称
        readme_path = os.path.join(self._plugin_root_path(trigger), "README.md")
        if os.path.exists(readme_path):
            return readme_path
        return None

    # -------------------- Tool Prompt --------------------
    def _unique_plugins_by_keys(
        self, keys: Iterable[str], *, allowed_types: Optional[set[str]] = None
    ) -> List[Any]:
        seen = set()
        out = []
        for k in keys:
            p = self.react_map.get(k)
            if not p:
                p = self.delegate_map.get(k)
            if not p:
                p = self.plugins.get(k)
            if not p:
                continue
            p_type = getattr(p, "type", "react")
            if allowed_types and p_type not in allowed_types:
                continue
            pid = id(p)
            if pid in seen:
                continue
            seen.add(pid)
            out.append(p)
        return out

    def _unique_react_plugins_by_keys(self, keys: Iterable[str]) -> List[Any]:
        return self._unique_plugins_by_keys(keys, allowed_types={"react"})

    def _unique_delegate_plugins_by_keys(self, keys: Iterable[str]) -> List[Any]:
        return self._unique_plugins_by_keys(keys, allowed_types={"delegate"})

    def _normalize_invocation_mode(self, invocation_mode: str = "") -> str:
        from services.chat_support.tool_invocation import (
            get_tool_invocation_mode,
            normalize_invocation_mode,
        )

        raw = str(invocation_mode or "").strip()
        if raw:
            return normalize_invocation_mode(raw)
        return get_tool_invocation_mode()

    def _tool_call_format_footer(self, *, invocation_mode: str, compact: bool) -> str:
        mode = self._normalize_invocation_mode(invocation_mode)
        if mode == "function":
            return (
                "\n\n【调用方式】\n"
                "通过系统提供的 tools 调用。不要在正文里写 [CMD:。\n"
            )
        if mode == "dual":
            return (
                "\n\n【调用方式】\n"
                "优先使用 function calling。不要在正文夹带 [CMD:。\n"
            )
        if compact:
            return (
                "\n\n【调用格式】\n"
                '只在需要工具时输出"工具调用行"，且必须独占一行：\n'
                "[CMD: 命令 | 参数]\n"
                "注意：必须使用上面列出的命令名称，格式为[CMD: 命令 | 参数]。\n"
                "工具调用行之外，正常回复里不要出现 [CMD: 字样。\n"
            )
        return (
            "\n\n【工具调用规则】\n"
            "1) 只在确实需要工具时使用。\n"
            "2) 工具调用必须单独成行，格式严格为：[CMD: 命令 | 参数]（参数多个用空格分隔）。\n"
            "3) 重要：必须使用上面列出的命令名称（CMD:后面的第一个单词）。\n"
            "4) 正常回复正文里不要出现 [CMD: 字样。\n"
        )

    def get_tool_prompt_for_triggers(
        self,
        triggers: List[str],
        *,
        compact: bool = True,
        max_tools: int = 12,
        invocation_mode: str = "",
    ) -> str:
        plugins = self._unique_react_plugins_by_keys(triggers)
        if not plugins:
            return ""

        if max_tools and len(plugins) > max_tools:
            plugins = plugins[:max_tools]

        if compact:
            lines = []
            for p in plugins:
                # 使用llm_command而不是trigger
                llm_cmd = getattr(p, "llm_command", "") or getattr(p, "trigger", "")
                desc = plugin_public_description(p).strip()
                desc = desc.replace("\n", " ").strip()
                desc = re.sub(r"\[CMD:[^\]]*\]", "", desc)
                desc = re.sub(r"\s+", " ", desc).strip()
                # 添加别名信息到描述中
                aliases = getattr(p, "aliases", [])
                if aliases and len(aliases) > 1:
                    alias_str = ", ".join(
                        [a for a in aliases if a != getattr(p, "trigger", "")]
                    )
                    desc = f"{desc} (别名: {alias_str})"
                if desc:
                    if len(desc) > 50:  # 增加描述长度限制以容纳别名信息
                        desc = desc[:50] + "…"
                    lines.append(f"- {llm_cmd}: {desc}")
                else:
                    lines.append(f"- {llm_cmd}")
            return (
                "\n\n【工具】\n"
                + "\n".join(lines)
                + self._tool_call_format_footer(
                    invocation_mode=invocation_mode, compact=True
                )
            )

        tools = []
        for p in plugins:
            llm_cmd = getattr(p, "llm_command", "") or getattr(p, "trigger", "")
            example_arg = getattr(p, "example_arg", "")
            desc = plugin_public_description(p)
            name = getattr(p, "name", llm_cmd) or llm_cmd
            # 添加别名信息
            aliases = getattr(p, "aliases", [])
            alias_info = ""
            if aliases and len(aliases) > 1:
                alias_str = ", ".join(
                    [a for a in aliases if a != getattr(p, "trigger", "")]
                )
                alias_info = f" (别名: {alias_str})"
            mode = self._normalize_invocation_mode(invocation_mode)
            if mode in {"dual", "function"}:
                tools.append(f"- {name}: function `{llm_cmd}` ({desc}){alias_info}")
            else:
                tools.append(
                    f"- {name}: [CMD: {llm_cmd} | {example_arg}] ({desc}){alias_info}"
                )

        return (
            "\n\n【可用工具能力】\n"
            + "\n".join(tools)
            + self._tool_call_format_footer(
                invocation_mode=invocation_mode, compact=False
            )
        )

    def get_system_prompt_addition(self, invocation_mode: str = "") -> str:
        return self.get_deferred_tool_prompt(invocation_mode=invocation_mode)

    def get_deferred_tool_prompt(
        self,
        max_tools: int = 18,
        invocation_mode: str = "",
        allowed_types: Optional[set] = None,
    ) -> str:
        allowed = {"react"} if allowed_types is None else set(allowed_types)
        rows = []
        seen = set()
        for trigger, plugin in self.plugins.items():
            if trigger in self.disabled_plugins:
                continue
            pid = id(plugin)
            if pid in seen:
                continue
            schemas = self._schemas_executable_in_pass(plugin, allowed)
            if not schemas:
                continue
            seen.add(pid)
            name = str(getattr(plugin, "name", trigger) or trigger).strip()
            desc = plugin_public_description(plugin).replace("\n", " ").strip()
            desc = re.sub(r"\[CMD:[^\]]*\]", "", desc)
            desc = re.sub(r"\s+", " ", desc).strip()
            if len(desc) > 42:
                desc = desc[:42] + "…"
            shown = str(schemas[0].get("name") or trigger)
            rows.append(f"- {shown}: {desc or name}")
            if len(rows) >= max_tools:
                break
        if not rows:
            return ""
        mode = self._normalize_invocation_mode(invocation_mode)
        summary_rule = "上面每一行只是名称和摘要，不是参数，也不是步骤。\n"
        if mode in {"dual", "function"}:
            discover = (
                "当前不直接暴露完整工具参数。若必须用工具，先调用 tool_search。\n"
                + summary_rule
                + "问候、情绪、看法不要调用。\n"
            )
        else:
            discover = (
                "当前不直接暴露完整工具参数。若你判断必须用工具，但本轮没有列出具体命令，先单独输出：\n"
                "[CMD: tool_search | 你需要的能力或关键词]\n"
                "系统会返回匹配工具，再继续执行真实工具。\n"
                + summary_rule
                + "问候、情绪、看法不要调用。\n"
            )
        return (
            "\n\n【可延迟发现的工具】\n"
            + discover
            + "可发现能力摘要：\n"
            + "\n".join(rows)
        )

    def should_use_deferred_tool_flow(self, user_text: str) -> bool:
        """Task-shaped text may discover tools. Casual lines do not.

        Direct chat still stays on the plain-chat pass. This flag no longer
        matches a second keyword list, and it does not by itself leave chat.
        """
        from services.chat_support.text_utils import is_casual_chat_text

        text = str(user_text or "").strip()
        if not text or is_casual_chat_text(text):
            return False
        return True

    def _allowed_type_set(self, allowed_types: Optional[set]) -> set:
        return {
            str(item).strip()
            for item in (allowed_types or set())
            if str(item).strip()
        }

    def _schemas_executable_in_pass(self, plugin: Any, allowed_types: Optional[set]) -> List[Dict[str, Any]]:
        from services.chat_support.tool_schema import (
            iter_plugin_tool_schemas,
            plugin_executable_in_pass,
            plugin_hidden_from_model_discovery,
        )

        if plugin is None or plugin_hidden_from_model_discovery(plugin):
            return []
        allowed = self._allowed_type_set(allowed_types)
        fallback = str(
            getattr(plugin, "llm_command", "")
            or getattr(plugin, "plugin_trigger", "")
            or ""
        ).strip()
        kept: List[Dict[str, Any]] = []
        for schema in iter_plugin_tool_schemas(plugin, fallback):
            name = str(schema.get("name") or fallback).strip()
            if plugin_executable_in_pass(
                plugin,
                allowed_types=allowed,
                invoked_name=name,
            ):
                kept.append(schema)
        return kept

    def _plugin_for_search_row(self, row: Dict[str, Any]) -> Any:
        trigger = str(row.get("trigger") or "").strip()
        command = str(row.get("command") or "").strip()
        for mapping in (self.plugins, self.react_map, self.delegate_map, self.direct_map):
            plugin = mapping.get(trigger) or mapping.get(command)
            if plugin is not None:
                return plugin
        return None

    def classify_tool_search(
        self,
        query: str,
        allowed_types: Optional[set] = None,
        *,
        invocation_mode: str = "cmd",
        context: Optional[dict] = None,
    ) -> Dict[str, Any]:
        """Split a tool_search hit list into callable schemas and prose."""
        from services.chat_support.tool_schema import plugin_hidden_from_model_discovery

        allowed = self._allowed_type_set(allowed_types)
        mode = str(invocation_mode or "cmd").strip().lower()
        tools: List[Dict[str, Any]] = []
        commands: List[str] = []
        callable_lines: List[str] = []
        uncallable_lines: List[str] = []
        seen_schema: set = set()
        for row in self.search_tools(query, context=context):
            p_type = str(row.get("type") or "react")
            if allowed and p_type not in allowed:
                continue
            plugin = self._plugin_for_search_row(row)
            if plugin is None or plugin_hidden_from_model_discovery(plugin):
                continue
            schemas = self._schemas_executable_in_pass(plugin, allowed)
            command = str(row.get("command") or row.get("trigger") or "").strip()
            name = str(row.get("name") or command or row.get("trigger") or "工具")
            desc = str(row.get("description") or "").replace("\n", " ").strip()
            if len(desc) > 80:
                desc = desc[:80] + "…"
            if schemas:
                for schema in schemas:
                    schema_name = str(schema.get("name") or "").strip()
                    if not schema_name or schema_name in seen_schema:
                        continue
                    seen_schema.add(schema_name)
                    tools.append({"type": "function", "function": schema})
                    if schema_name not in commands:
                        commands.append(schema_name)
                shown = str(schemas[0].get("name") or command)
                if mode == "function":
                    callable_lines.append(f"- {name}：function `{shown}`；类型={p_type}；{desc}")
                else:
                    example = row.get("example_arg") or "参数"
                    callable_lines.append(
                        f"- {name}：命令 [CMD: {command} | {example}]；"
                        f"function `{shown}`；类型={p_type}；{desc}"
                    )
                if command and command not in commands:
                    commands.append(command)
                continue
            uncallable_lines.append(f"- {name}：不能作为函数调用。")
            if mode == "cmd" and command and command not in commands:
                commands.append(command)
        return {
            "tools": tools,
            "commands": commands,
            "callable_lines": callable_lines,
            "uncallable_lines": uncallable_lines,
        }

    def tool_search_openai_tools(
        self,
        query: str,
        allowed_types: Optional[set] = None,
        context: Optional[dict] = None,
    ) -> List[Dict[str, Any]]:
        classified = self.classify_tool_search(
            query,
            allowed_types,
            context=context,
        )
        return list(classified.get("tools") or [])

    def search_tools(
        self, query: str, limit: int = 8, context: Optional[dict] = None
    ) -> List[Dict[str, Any]]:
        q = str(query or "").strip().lower()
        terms = [part for part in re.split(r"\s+", q) if part]
        scored = []
        for trigger, plugin in self.plugins.items():
            p_type = str(getattr(plugin, "type", "react") or "react")
            if p_type not in {"react", "delegate", "direct"}:
                continue
            allowed, _reason = self._is_plugin_allowed(plugin, context)
            if not allowed:
                continue
            aliases = getattr(plugin, "aliases", []) or []
            if not isinstance(aliases, list):
                aliases = [str(aliases)]
            llm_cmd = str(getattr(plugin, "llm_command", "") or trigger)
            haystack = " ".join(
                [
                    trigger,
                    llm_cmd,
                    str(getattr(plugin, "name", "") or ""),
                    plugin_public_description(plugin),
                    " ".join(str(a) for a in aliases),
                ]
            ).lower()
            score = 0
            for term in terms or [q]:
                if term and term in haystack:
                    score += 3 if term in {trigger.lower(), llm_cmd.lower()} else 1
            if q and q in haystack:
                score += 2
            usage = self.deferred_tool_stats.get(trigger, {})
            score += min(3, int(usage.get("executed", 0) or 0))
            if score <= 0:
                continue
            scored.append((score, trigger, plugin, llm_cmd))
        scored.sort(key=lambda item: item[0], reverse=True)
        rows = []
        for _score, trigger, plugin, llm_cmd in scored[: max(1, int(limit or 8))]:
            rows.append(
                {
                    "trigger": trigger,
                    "command": llm_cmd,
                    "name": str(getattr(plugin, "name", trigger) or trigger),
                    "type": str(getattr(plugin, "type", "react") or "react"),
                    "description": plugin_public_description(plugin),
                    "example_arg": str(getattr(plugin, "example_arg", "") or ""),
                    "examples": list(getattr(plugin, "tool_examples", []) or []),
                }
            )
        return rows

    def _record_deferred_tool_stat(self, trigger: str, event: str) -> None:
        key = str(trigger or "").strip()
        name = str(event or "").strip()
        if not key or not name:
            return
        row = self.deferred_tool_stats.setdefault(key, {})
        row[name] = int(row.get(name, 0) or 0) + 1

    def get_deferred_tool_stats(self) -> Dict[str, Dict[str, int]]:
        return {key: dict(value) for key, value in self.deferred_tool_stats.items()}

    def get_plugin_config_schema(self, trigger: str) -> Dict[str, Any]:
        key = str(trigger or "").strip()
        config = self.plugin_configs.get(key, {})
        if build_plugin_config_schema is None:
            return {"trigger": key, "fields": []}
        return build_plugin_config_schema(key, config)

    def get_delegate_prompt_for_triggers(
        self,
        triggers: List[str],
        *,
        compact: bool = True,
        max_tools: int = 8,
        invocation_mode: str = "",
    ) -> str:
        plugins = self._unique_delegate_plugins_by_keys(triggers)
        if not plugins:
            return ""

        if max_tools and len(plugins) > max_tools:
            plugins = plugins[:max_tools]

        lines = []
        for p in plugins:
            llm_cmd = getattr(p, "llm_command", "") or getattr(p, "trigger", "")
            desc = plugin_public_description(p).replace("\n", " ").strip()
            if compact and len(desc) > 60:
                desc = desc[:60] + "…"
            lines.append(f"- {llm_cmd}: {desc or '委托副脑处理的复杂任务'}")

        mode = self._normalize_invocation_mode(invocation_mode)
        if mode == "function":
            footer = (
                "\n\n【委托方式】\n"
                "当任务复杂、需要多步或外部工具时，使用提供的 tools。"
                "只输出必要的任务要求，不要把思考过程写进去。不要在正文写 [CMD:。\n"
            )
        elif mode == "dual":
            footer = (
                "\n\n【委托方式】\n"
                "当任务复杂、需要多步或外部工具时，优先使用 function calling。"
                "不要在正文夹带 [CMD:。\n"
            )
        else:
            footer = (
                "\n\n【委托格式】\n"
                "当任务复杂、需要多步执行或需要调用外部工具时，可单独输出一行：\n"
                "[CMD: 命令 | 需求说明]\n"
                "这里的命令会交给副脑处理；只输出必要的任务要求，不要把思考过程写进去。\n"
            )
        return "\n\n【可委托任务】\n" + "\n".join(lines) + footer

    def get_delegate_trigger_set(self) -> set[str]:
        triggers = set(self.delegate_map.keys())
        for trigger, plugin in self.plugins.items():
            if getattr(plugin, "type", "react") == "delegate":
                triggers.add(trigger)
        return triggers

    def is_delegate_trigger(self, trigger: str) -> bool:
        return str(trigger or "").strip() in self.get_delegate_trigger_set()

    # -------------------- Parse / Helpers --------------------
    def _find_cmd_end(self, raw: str, args_start: int) -> int:
        depth = 0
        quote = ""
        escaped = False
        for idx in range(args_start, len(raw)):
            char = raw[idx]
            if quote:
                if escaped:
                    escaped = False
                elif char == "\\":
                    escaped = True
                elif char == quote:
                    quote = ""
                continue
            if char in {'"', "'"}:
                quote = char
                continue
            if char in "[{":
                depth += 1
                continue
            if char in "]}":
                if depth > 0:
                    depth -= 1
                    continue
                if char == "]":
                    return idx
        return -1

    def _iter_command_matches(self, text: str) -> List[Tuple[str, str, int, int]]:
        raw = text or ""
        matches: List[Tuple[str, str, int, int]] = []
        pos = 0
        marker = "[CMD:"
        while True:
            start = raw.find(marker, pos)
            if start < 0:
                break
            cursor = start + len(marker)
            while cursor < len(raw) and raw[cursor].isspace():
                cursor += 1
            trigger_match = re.match(r"[A-Za-z0-9_-]+", raw[cursor:])
            if not trigger_match:
                pos = start + len(marker)
                continue
            trigger = trigger_match.group(0)
            cursor += len(trigger)
            if cursor >= len(raw) or not raw[cursor].isspace():
                if cursor >= len(raw) or raw[cursor] not in {"|", "／", "/"}:
                    pos = start + len(marker)
                    continue
            while cursor < len(raw) and raw[cursor].isspace():
                cursor += 1
            if cursor >= len(raw):
                break
            if raw[cursor] in {"|", "／", "/"}:
                cursor += 1
                while cursor < len(raw) and raw[cursor].isspace():
                    cursor += 1
            end = self._find_cmd_end(raw, cursor)
            if end < 0:
                break
            matches.append((trigger.strip(), raw[cursor:end].strip(), start, end + 1))
            pos = end + 1
        return matches

    def extract_commands(self, text: str) -> List[Tuple[str, str]]:
        out = []
        for trigger, args, _start, _end in self._iter_command_matches(text or ""):
            out.append((trigger.strip(), (args or "").strip()))
        return out

    def contains_cmd(self, text: str) -> bool:
        return bool(self._iter_command_matches(text or ""))

    # -------------------- Execute --------------------
    def _apply_action_gate(self, plugin, args: str, runtime_context: dict, *, gate=None, caller_confirms=False) -> Optional[Any]:
        """Return deny text or confirmation_required dict if gated action cannot run; else None."""
        from services.action_gate import get_action_gate

        gate = gate or get_action_gate()
        action = gate.resolve_plugin_action(plugin, args, runtime_context)
        if not action:
            return None
        runtime_context["gated_action"] = action
        trigger = str(
            getattr(plugin, "plugin_trigger", "")
            or getattr(plugin, "llm_command", "")
            or ""
        )
        runtime_context["plugin_trigger"] = trigger
        decision = gate.evaluate(action, runtime_context)
        runtime_context["action_gate_decision"] = {
            "allowed": decision.allowed,
            "requires_confirmation": decision.requires_confirmation,
            "risk": decision.risk.value,
            "reason": decision.reason,
            "action": decision.action,
        }
        if decision.allowed:
            return None
        plugin_name = getattr(plugin, "name", getattr(plugin, "plugin_trigger", "工具"))
        if decision.requires_confirmation:
            preview = str(args or "").replace("\n", " ").strip()
            if len(preview) > 160:
                preview = preview[:160] + "..."
            summary = (
                f"⚠️ 插件“{plugin_name}”执行 {decision.action} 需要确认。"
                f"{('（' + decision.reason + '）') if decision.reason else ''}"
            )
            if preview:
                summary = f"{summary}\n预览: {preview}"

            payload = {
                "mode": "gate_rerun", "args": args, "gated_action": action,
                "invoked_tool": runtime_context.get("invoked_tool", ""),
                "invoked_alias": runtime_context.get("invoked_alias", ""),
            }
            confirmation = {"__agent_result__": "confirmation_required", "trigger": trigger,
                            "summary": summary, "payload": payload, "expires_in": 300}
            if caller_confirms:
                return confirmation

            # Local UI: modal popup can approve in-place (no chat “确认” needed)
            if self._try_local_popup_confirm(
                title=f"确认：{plugin_name}",
                summary=summary,
                runtime_context=runtime_context,
            ):
                runtime_context["action_confirmed"] = True
                runtime_context["gate_confirmed"] = True
                # Re-evaluate with confirmation flag
                decision2 = gate.evaluate(action, runtime_context)
                runtime_context["action_gate_decision"] = {
                    "allowed": decision2.allowed,
                    "requires_confirmation": decision2.requires_confirmation,
                    "risk": decision2.risk.value,
                    "reason": decision2.reason,
                    "action": decision2.action,
                }
                if decision2.allowed:
                    return None
                return (
                    f"⚠️ 插件“{plugin_name}”无法执行 {decision2.action}："
                    f"{decision2.reason or '权限不足'}"
                )

            # Local popup was offered and user cancelled
            if self._local_confirm_was_cancelled(runtime_context):
                return "已取消这次操作。"

            # Register immediately so react tool-loop path can also reply “确认”
            try:
                from services.security.pending_confirm import (
                    confirm_prompt,
                    get_pending_confirm_store,
                    session_key_from_ctx,
                )

                _action, status = get_pending_confirm_store().try_set(
                    trigger=trigger,
                    summary=summary,
                    payload=payload,
                    expires_in=300,
                    session_key=session_key_from_ctx(runtime_context),
                )
                if status == "busy":
                    return confirm_prompt(_action.summary) + "\n还有一个操作在等确认，这次没有覆盖它。"
            except Exception:
                pass
            return confirmation
        if caller_confirms:
            raise PluginAccessDenied(decision.deny_message())
        return (
            f"⚠️ 插件“{plugin_name}”无法执行 {decision.action}："
            f"{decision.reason or '权限不足'}"
        )

    def _is_local_context(self, runtime_context: Optional[dict]) -> bool:
        try:
            from services.security.actor import ActorKind, resolve_actor_context

            actor = resolve_actor_context(runtime_context)
            return actor.kind == ActorKind.LOCAL
        except Exception:
            from core.message_source import is_local_actor_source

            source = str((runtime_context or {}).get("source") or "").strip().lower()
            return is_local_actor_source(source)

    def _try_local_popup_confirm(
        self,
        *,
        title: str,
        summary: str,
        runtime_context: dict,
    ) -> bool:
        """Return True if local UI confirmed the action."""
        runtime_context.pop("_local_confirm_cancelled", None)
        if not self._is_local_context(runtime_context):
            return False
        handler = self.local_confirm_handler
        if not callable(handler):
            return False
        try:
            result = handler(str(title or "确认操作"), str(summary or ""))
        except Exception as exc:
            self._dbg(f"[ActionGate] local confirm handler failed: {exc}")
            return False
        if result is True or str(result or "").strip().lower() in {
            "confirm",
            "yes",
            "ok",
            "true",
            "1",
            "确认",
        }:
            return True
        # Explicit cancel from popup
        if result is False or str(result or "").strip().lower() in {
            "cancel",
            "no",
            "false",
            "0",
            "取消",
        }:
            runtime_context["_local_confirm_cancelled"] = True
        return False

    def _local_confirm_was_cancelled(self, runtime_context: dict) -> bool:
        return bool((runtime_context or {}).get("_local_confirm_cancelled"))

    def _require_plugin_access(self, plugin, args, context):
        allowed, reason = self._is_plugin_allowed(
            plugin, context, invoked_tool=context.get("invoked_tool", ""),
            invoked_alias=context.get("invoked_alias", ""), args=args,
        )
        if not allowed:
            raise PluginAccessDenied(self._get_access_denied_message(plugin, context, reason))

    async def execute_plugin(self, plugin, args, context, *, gate=None, caller_confirms=False):
        """Check the caller, evaluate the action gate and run the plugin with its timeout."""
        self._require_plugin_access(plugin, args, context)
        return await self._run_with_timeout(plugin, args, context, gate=gate, caller_confirms=caller_confirms)

    async def _run_with_timeout(self, plugin, args: str, context: dict, *, gate=None, caller_confirms=False):
        timeout = getattr(plugin, "timeout_sec", None) or self.default_timeout_sec
        if getattr(plugin, "type", "react") == "delegate":
            runtime_context = self._build_delegate_runtime_context(context)
        else:
            runtime_context = self._build_runtime_context(context)
        # Local modal confirm blocks a worker thread; keep the asyncio loop free.
        if callable(self.local_confirm_handler) and self._is_local_context(runtime_context):
            gate_block = await asyncio.to_thread(
                self._apply_action_gate, plugin, args, runtime_context, gate=gate, caller_confirms=caller_confirms
            )
        else:
            gate_block = self._apply_action_gate(plugin, args, runtime_context, gate=gate, caller_confirms=caller_confirms)
        if gate_block:
            _safe_print(f"🔌 [ActionGate] blocked: {gate_block}")
            return gate_block
        task = asyncio.create_task(plugin.run(args, runtime_context))

        try:
            return await asyncio.wait_for(asyncio.shield(task), timeout=timeout)
        except asyncio.TimeoutError:
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass
            return (
                f"⚠️ 工具超时（>{timeout}s），结果未知，不要用相同参数重试。"
            )

    def _resolve_command_trigger(self, llm_cmd: str) -> str:
        name = str(llm_cmd or "").strip()
        if not name:
            return ""
        return str(self.llm_command_map.get(name, name) or name)

    def _format_tool_search_output(
        self,
        query: str,
        context: Optional[dict],
        allowed_types: set,
        *,
        invocation_mode: str = "cmd",
    ) -> str:
        classified = self.classify_tool_search(
            query,
            allowed_types,
            invocation_mode=invocation_mode,
            context=context,
        )
        lines = list(classified.get("callable_lines") or []) + list(
            classified.get("uncallable_lines") or []
        )
        if not lines:
            self._record_deferred_tool_stat("tool_search", "empty")
            return f"【tool_search 结果】没有找到和“{query}”匹配的工具。"
        for command in classified.get("commands") or []:
            self._record_deferred_tool_stat(str(command or ""), "suggested")
        self._record_deferred_tool_stat("tool_search", "matched")
        mode = str(invocation_mode or "cmd").strip().lower()
        if mode in {"dual", "function"}:
            suffix = "有函数的可以下一步直接调用。标成不能作为函数调用的，不要用函数去调。"
        else:
            suffix = "若需要执行，请下一步只输出其中一个真实工具命令。"
        return "【tool_search 结果】匹配到这些工具。" + suffix + "\n" + "\n".join(lines)

    def _plugin_result_text(self, trigger: str, result: Any) -> Any:
        if isinstance(result, dict) and str(result.get("__agent_result__") or "") == "confirmation_required":
            from services.security.pending_confirm import confirm_prompt

            summary = str(result.get("summary") or "需要确认这个操作。").strip()
            return confirm_prompt(summary)
        return result

    async def _run_named_tool(
        self,
        llm_cmd: str,
        args: str,
        context: dict,
        allowed_types: set,
        *,
        invocation_mode: str = "cmd",
    ) -> tuple:
        """Return (outputs, used_triggers, found_plugin)."""
        outputs: List[str] = []
        used: List[str] = []
        name = str(llm_cmd or "").strip()
        if not name:
            return outputs, used, False
        if name == "tool_search":
            outputs.append(
                self._format_tool_search_output(
                    args,
                    context,
                    allowed_types,
                    invocation_mode=invocation_mode,
                )
            )
            used.append("tool_search")
            return outputs, used, True

        trigger = self._resolve_command_trigger(name)
        plugin = (
            self.react_map.get(trigger)
            or self.delegate_map.get(trigger)
            or self.plugins.get(trigger)
            or self.react_map.get(name)
        )
        if not plugin:
            outputs.append(f"【{name} 未执行】未找到该工具（可能未安装或名称写错）。")
            return outputs, used, False

        from services.chat_support.tool_schema import plugin_executable_in_pass

        if not plugin_executable_in_pass(
            plugin,
            allowed_types=set(allowed_types or set()),
            invoked_name=name,
        ):
            outputs.append(f"【{name} 未执行】当前轮次不允许这个工具。")
            return outputs, used, False

        runtime_context = dict(context or {})
        runtime_context["invoked_tool"] = name
        try:
            result = await self.execute_plugin(plugin, args, runtime_context)
            used.append(trigger)
            self._record_deferred_tool_stat(trigger, "executed")
            rendered = self._plugin_result_text(trigger, result)
            if rendered is not None:
                outputs.append(rendered)
        except PluginAccessDenied as exc:
            return [f"【{trigger} 不可用】{exc}"], used, False
        except Exception as e:
            self._dbg(f"🔌 [ReAct] 插件执行异常: {e}")
            import traceback

            traceback.print_exc()
            outputs.append(f"【{trigger} 错误】{e}")
        return outputs, used, True

    async def execute_invocations(
        self,
        calls,
        context: dict,
        allow_tools: bool = True,
        allowed_types: Optional[set] = None,
        *,
        invocation_mode: str = "dual",
    ) -> Tuple[bool, str, List[str], List[str]]:
        from services.chat_support.tool_invocation import (
            calls_from_iterable,
            format_invocation,
            missing_required_arguments,
            missing_required_message,
        )

        if not allow_tools:
            return False, "", [], []
        from services.chat_support.tool_invocation import arguments_invalid

        allowed_types = set(allowed_types or {"react"})
        tool_outputs: List[str] = []
        used_triggers: List[str] = []
        triggered = False
        for call in calls_from_iterable(calls):
            name = str(call.name or "").strip()
            if not name:
                tool_outputs.append("【未执行】缺少工具名。")
                continue
            if arguments_invalid(call):
                tool_outputs.append(f"【{name} 未执行】参数不是合法 JSON。")
                continue
            if name == "tool_search":
                query = str((call.arguments or {}).get("query") or "").strip()
                outputs, used, executed = await self._run_named_tool(
                    "tool_search",
                    query,
                    context,
                    allowed_types,
                    invocation_mode=invocation_mode,
                )
                tool_outputs.append(outputs[0] if outputs else f"【{name} 未执行】没有返回结果。")
                if executed:
                    triggered = True
                    used_triggers.extend(used)
                continue
            trigger = self._resolve_command_trigger(name)
            plugin = (
                self.react_map.get(trigger)
                or self.delegate_map.get(trigger)
                or self.plugins.get(trigger)
                or self.react_map.get(name)
            )
            from services.chat_support.tool_schema import schema_for_tool

            missing = missing_required_arguments(
                plugin,
                call.arguments,
                schema=schema_for_tool(plugin, name),
            )
            if missing:
                tool_outputs.append(missing_required_message(name, missing))
                continue
            args = format_invocation(
                plugin,
                call.arguments,
                call.raw_arguments,
                tool_name=name,
            )
            outputs, used, executed = await self._run_named_tool(
                name,
                args,
                context,
                allowed_types,
                invocation_mode=invocation_mode,
            )
            tool_outputs.append(
                outputs[0] if outputs else f"【{name} 未执行】没有返回结果。"
            )
            if executed:
                triggered = True
                used_triggers.extend(used)
        return triggered, "", tool_outputs, used_triggers

    def _build_runtime_context(self, context: dict) -> dict:
        runtime = dict(context or {})
        runtime.setdefault("model_gateway", self.model_gateway)
        try:
            from services.security.actor import ensure_actor_context

            runtime = ensure_actor_context(runtime)
        except Exception:
            pass
        return runtime

    def _build_delegate_runtime_context(self, context: dict) -> dict:
        runtime = self._build_runtime_context(context)
        runtime["delegate_mode"] = True
        runtime.setdefault("allow_read", True)
        runtime.setdefault("allow_write", False)
        runtime.setdefault("allow_exec", False)
        return runtime

    async def execute_direct_commands(
        self, user_text: str, context: dict, *, dry_run: bool = False
    ) -> Tuple[bool, Optional[str]]:
        """
        Direct 模式：默认只响应 /命令；插件显式允许时才可自然语言触发。
        """
        raw_text = str(user_text or "").strip()
        text, has_command_prefix = self._strip_direct_command_prefix(raw_text)
        if not text:
            return False, None

        raw_low = raw_text.lower()
        low = text.lower()

        # 按照关键词长度倒序排列，优先匹配长词（防止“看屏幕”被“看”先匹配截断）
        # 过滤掉极短的关键词（如1个字符），防止误触
        sorted_keys = sorted(self.direct_map.keys(), key=len, reverse=True)
        denied_message = None

        for key in sorted_keys:
            key_low = key.lower()
            normalized_key, key_has_command_prefix = self._strip_direct_command_prefix(key)
            normalized_key_low = normalized_key.lower()
            matched = key_low in raw_low or (
                bool(normalized_key_low) and normalized_key_low in low
            )
            if matched:
                args = raw_text if has_command_prefix and key_has_command_prefix else text
                plugin = self.direct_map[key]
                plugin_name = getattr(plugin, "name", key)
                allow_natural_language = bool(
                    getattr(plugin, "allow_natural_language_direct", False)
                )
                if not has_command_prefix and not allow_natural_language:
                    continue

                try:
                    should_handle = getattr(plugin, "should_handle_direct", None)
                    if callable(should_handle) and not bool(
                        should_handle(args, context, key)
                    ):
                        continue
                except Exception as e:
                    self._dbg(
                        f"🔌 [Direct] should_handle_direct 检查失败: {plugin_name} -> {e}"
                    )
                    continue

                runtime_context = dict(context or {})
                runtime_context["invoked_alias"] = key
                try:
                    if dry_run:
                        self._require_plugin_access(plugin, args, runtime_context)
                        return True, None
                    res = await self.execute_plugin(plugin, args, runtime_context)
                    _safe_print(f"🔌 [Direct] 执行成功: {plugin_name}")
                    self._dbg("🔌 [Direct] 执行成功")
                    return True, res
                except PluginAccessDenied as exc:
                    denied_message = denied_message or str(exc)
                    continue
                except Exception as e:
                    _safe_print(f"🔌 [Direct] 执行失败: {plugin_name} -> {e}")
                    self._dbg(f"🔌 [Direct] 执行失败: {e}")
                    import traceback

                    traceback.print_exc()
                    return True, f"⚠️ 插件「{plugin_name}」执行异常: {e}"

        if denied_message and has_command_prefix:
            _safe_print(f"🔌 [Direct] 命令被拒绝: {denied_message}")
            return True, denied_message

        return False, None

    # -------------------- Enable/Disable Plugins --------------------

    def _load_disabled_plugins(self) -> None:
        """从 runtime_settings 回读禁用列表，重启后保持 GUI 里的禁用状态。"""
        try:
            from modules.runtime_settings import load_runtime_settings

            settings = load_runtime_settings()
            raw = settings.get("disabled_plugins")
            if isinstance(raw, (list, tuple, set)):
                self.disabled_plugins = {
                    str(item).strip()
                    for item in raw
                    if str(item or "").strip()
                }
        except Exception as exc:
            _safe_print(f"⚠️ 插件禁用状态读取失败，本次按全量启用处理: {exc}")

    def _inherit_split_state(self, trigger, previous):
        from modules.runtime_settings import edit_runtime_settings

        def migrate(settings):
            done = settings.get("migrated_plugin_splits", [])
            if trigger in done:
                return None
            disabled = list(settings.get("disabled_plugins") or [])
            if previous in disabled and trigger not in disabled:
                disabled.append(trigger)
                settings["disabled_plugins"] = disabled
            settings["migrated_plugin_splits"] = [*done, trigger]
            return settings

        settings = edit_runtime_settings(migrate)
        if trigger in (settings.get("disabled_plugins") or []):
            self.disabled_plugins.add(trigger)

    def _persist_disabled_plugins(self) -> None:
        try:
            from modules.runtime_settings import update_runtime_settings

            update_runtime_settings(
                {"disabled_plugins": sorted(self.disabled_plugins)}
            )
        except Exception as exc:
            _safe_print(f"⚠️ 插件禁用状态保存失败: {exc}")

    def enable_plugin(self, trigger: str) -> bool:
        """启用插件"""
        plugin = self.plugins.get(trigger)
        if trigger in self.disabled_plugins:
            self.disabled_plugins.remove(trigger)
            if plugin is None:
                if not self.reload_plugin(trigger):
                    self.disabled_plugins.add(trigger)
                    return False
                plugin = self.plugins[trigger]
                loop = getattr(self, "_plugin_loop", None)
                if loop and loop.is_running():
                    asyncio.run_coroutine_threadsafe(self._start_plugin(trigger, plugin, self._start_context), loop)
            self._persist_disabled_plugins()
        if not plugin:
            return False

        self._map_plugin(trigger, plugin)
        self._sync_extension_bus()

        return True

    def disable_plugin(self, trigger: str) -> bool:
        """禁用插件"""
        if trigger not in self.plugins:
            return False

        if trigger not in self.disabled_plugins:
            self.disabled_plugins.add(trigger)
            self._persist_disabled_plugins()

        plugin = self.plugins.get(trigger)
        if not plugin:
            return False

        self._unmap_plugin(trigger, plugin)
        self._sync_extension_bus()

        return True

    def is_plugin_enabled(self, trigger: str) -> bool:
        """检查插件是否启用"""
        return trigger not in self.disabled_plugins

    def get_all_plugins_info(self) -> List[Dict[str, Any]]:
        """获取所有插件的信息（包括启用/禁用状态）"""
        info = []
        for trigger, config in self.plugin_configs.items():
            plugin = self.plugins.get(trigger)
            access_control = self._normalize_access_control(
                config.get("access_control")
            )
            info.append(
                {
                    "trigger": trigger,
                    "name": config.get("name") or getattr(plugin, "name", trigger),
                    "type": config.get("type") or getattr(plugin, "type", "react"),
                    "description": plugin_public_description(plugin) if plugin else config.get("description", ""),
                    "card_summary": str(config.get("card_summary") or "").strip(),
                    "enabled": self.is_plugin_enabled(trigger),
                    "version": config.get("version", "1.0.0"),
                    "author": config.get("author", ""),
                    "access_control": access_control,
                    "access_summary": self._build_access_summary(access_control),
                    "self_callable": coerce_config_bool(config.get("self_callable", getattr(plugin, "self_callable", False))),
                }
            )
        return info

    @staticmethod
    def _observe_key_matches(key: str, text: str) -> bool:
        needle = str(key or "").strip()
        haystack = str(text or "")
        if not needle or not haystack:
            return False
        if needle.isascii():
            return re.search(r"(?i)\b" + re.escape(needle) + r"\b", haystack) is not None
        return needle.lower() in haystack.lower()

    async def execute_observe_commands(
        self, user_text: str, context: dict
    ) -> Tuple[bool, Any]:
        """
        Observe 模式：匹配关键词 -> 执行插件 -> 返回结果(但不阻断流程)
        """
        text = (user_text or "").strip()
        if not text:
            return False, None

        # 排序防止短词遮蔽长词
        sorted_keys = sorted(self.observe_map.keys(), key=len, reverse=True)

        for key in sorted_keys:
            if self._observe_key_matches(key, text):
                plugin = self.observe_map[key]
                try:
                    res = await self.execute_plugin(plugin, text, context or {})
                    return True, res
                except PluginAccessDenied as exc:
                    self._dbg(f"观察插件无权触发: {exc}")
                    continue
                except Exception as e:
                    self._dbg(f"🔌 [Observe] 执行失败: {e}")
                    return True, f"（数据获取失败: {e}）"

        return False, None

    async def execute_commands(
        self,
        text: str,
        context: dict,
        allow_tools: bool = True,
        allowed_types: Optional[set[str]] = None,
    ) -> Tuple[bool, str, List[str], List[str]]:
        """
        ReAct 工具执行：
        - 从 LLM 输出中解析 [CMD: trigger | args]
        - 返回：triggered, clean_text, tool_outputs, used_triggers
        """
        raw = text or ""

        self._dbg(f"\n{'=' * 60}")
        self._dbg("🔌 [ReAct] ========== 开始执行工具命令 ==========")
        self._dbg(f"🔌 [ReAct] LLM原始输出: {raw}")
        self._dbg(f"🔌 [ReAct] 允许工具: {allow_tools}")
        self._dbg(f"🔌 [ReAct] 上下文: {context}")

        parsed_matches = self._iter_command_matches(raw)
        matches = [(trigger, args) for trigger, args, _start, _end in parsed_matches]

        clean_parts = []
        last = 0
        for _trigger, _args, start, end in parsed_matches:
            clean_parts.append(raw[last:start])
            last = end
        clean_parts.append(raw[last:])
        clean_text = "".join(clean_parts).strip()

        self._dbg(f"🔌 [ReAct] 解析到 {len(matches)} 个命令: {matches}")
        self._dbg(f"🔌 [ReAct] 清理后的文本: {clean_text}")

        tool_outputs: List[str] = []
        used_triggers: List[str] = []
        triggered = False

        if not allow_tools:
            self._dbg("🔌 [ReAct] 工具被禁用，跳过执行")
            self._dbg("🔌 [ReAct] ========== 工具执行结束 ==========\n")
            return False, clean_text, [], []

        allowed_types = set(allowed_types or {"react"})
        self._dbg(
            f"🔌 [ReAct] 当前允许的插件类型: {sorted(allowed_types)} | react={list(self.react_map.keys())} | delegate={list(self.delegate_map.keys())}"
        )

        for idx, (llm_cmd, args) in enumerate(matches, 1):
            llm_cmd = (llm_cmd or "").strip()
            args = (args or "").strip()
            if not llm_cmd:
                self._dbg(f"🔌 [ReAct] 命令#{idx} trigger为空，跳过")
                continue

            self._dbg(f"\n🔌 [ReAct] ----- 处理命令#{idx}: {llm_cmd} | {args} -----")
            outputs, used, executed = await self._run_named_tool(
                llm_cmd,
                args,
                context,
                allowed_types,
                invocation_mode="cmd",
            )
            tool_outputs.append(
                "\n".join(str(item) for item in outputs)
                if outputs
                else f"【{llm_cmd} 未执行】没有返回结果。"
            )
            if executed:
                triggered = True
                used_triggers.extend(used)

        self._dbg("\n🔌 [ReAct] ========== 工具执行总结 ==========")
        self._dbg(f"🔌 [ReAct] 触发状态: {triggered}")
        self._dbg(f"🔌 [ReAct] 使用的插件: {used_triggers}")
        self._dbg(f"🔌 [ReAct] 工具输出数量: {len(tool_outputs)}")
        for i, output in enumerate(tool_outputs, 1):
            self._dbg(
                f"🔌 [ReAct] 输出#{i}: {output[:100]}..."
                if len(output) > 100
                else f"🔌 [ReAct] 输出#{i}: {output}"
            )
        self._dbg("🔌 [ReAct] ========== 工具执行结束 ==========\n")

        return triggered, clean_text, tool_outputs, used_triggers

    # 在 PluginManager 类中添加以下方法

    def reload_plugin(self, trigger: str) -> bool:
        """
        热重载单个插件

        Args:
            trigger: 插件触发词

        Returns:
            是否重载成功
        """
        if trigger not in self.plugin_configs:
            _safe_print(f"❌ 插件 {trigger} 不存在")
            return False
        if trigger in self.disabled_plugins:
            return True

        try:
            # 1. 停止旧插件
            old_plugin = self.plugins.get(trigger)
            if hasattr(old_plugin, "stop") and callable(old_plugin.stop):
                try:
                    import asyncio

                    if asyncio.iscoroutinefunction(old_plugin.stop):
                        asyncio.run(old_plugin.stop())
                    else:
                        old_plugin.stop()
                except Exception as e:
                    _safe_print(f"⚠️ 停止旧插件失败: {e}")

            # 2. 获取插件目录
            dir_name = self.plugin_dirs.get(trigger, trigger)
            plugin_path = self._plugin_root_path(trigger)

            # 3. 重新加载配置
            config_path = os.path.join(plugin_path, "config.json")
            with open(config_path, "r", encoding="utf-8-sig") as f:
                config = json.load(f)
            config["access_control"] = self._normalize_access_control(
                config.get("access_control")
            )
            config = self._apply_secret_overrides(trigger, config)

            # 4. 重新加载代码
            module_path = os.path.join(plugin_path, "plugin.py")
            module = self._load_plugin_module(dir_name, module_path)

            # 5. 创建新实例
            inst = module.Plugin()
            prepare_plugin_hooks(inst)

            # 6. 设置元数据
            llm_command = config.get("llm_command", trigger)
            inst.llm_command = llm_command
            inst.plugin_trigger = trigger
            inst.access_control = self._normalize_access_control(
                config.get("access_control")
            )
            inst.settings = (
                config.get("settings", {})
                if isinstance(config.get("settings", {}), dict)
                else {}
            )
            inst.tool_examples = config.get("tool_examples", [])
            if not isinstance(inst.tool_examples, list):
                inst.tool_examples = [str(inst.tool_examples)]
            inst.direct_command_aliases = self._normalize_alias_list(
                config.get(
                    "direct_command_aliases",
                    getattr(inst, "direct_command_aliases", []),
                )
            )
            inst.llm_commands = self._normalize_alias_list(
                config.get("llm_commands", getattr(inst, "llm_commands", []))
            )

            resolved_type = self._resolve_plugin_type(
                trigger,
                config,
                inst,
                source="reload_plugin",
                plugin_dir=dir_name,
            )
            config["type"] = resolved_type

            inst.name = config.get("name", trigger)
            inst.type = resolved_type
            if not hasattr(inst, "description"):
                inst.description = config.get("description", "")
            if not hasattr(inst, "example_arg"):
                inst.example_arg = config.get("example_arg", "")
            if not hasattr(inst, "aliases"):
                inst.aliases = config.get("aliases", [trigger])
            if not hasattr(inst, "timeout_sec"):
                inst.timeout_sec = config.get("timeout_sec") or self.default_timeout_sec
            inst.self_callable = coerce_config_bool(config.get("self_callable", False))

            if hasattr(inst, "reload_config") and callable(inst.reload_config):
                try:
                    inst.reload_config()
                except Exception as e:
                    _safe_print(f"⚠️ 插件 {trigger} 热重载 reload_config 失败: {e}")

            # 7. 更新插件
            self.plugins[trigger] = inst
            self.plugin_configs[trigger] = config

            # 8. 重建映射
            self._rebuild_plugin_maps()

            _safe_print(f"✅ 插件 [{trigger}] 已热重载")
            return True

        except Exception as e:
            _safe_print(f"❌ 热重载插件 {trigger} 失败: {e}")
            import traceback

            traceback.print_exc()
            return False

    def _rebuild_plugin_maps(self):
        """重建所有插件映射"""
        self.react_map.clear()
        self.delegate_map.clear()
        self.direct_map.clear()
        self.observe_map.clear()
        self.llm_command_map.clear()

        for trigger, inst in self.plugins.items():
            # 跳过禁用的插件
            if trigger in self.disabled_plugins:
                continue

            # 构建 LLM 命令映射
            llm_command = getattr(inst, "llm_command", trigger)
            if llm_command:
                self.llm_command_map[llm_command] = trigger

            self._map_plugin(trigger, inst)

        self._sync_extension_bus()
        _safe_print(
            f"✅ 插件映射已重建: react={len(self.react_map)}, delegate={len(self.delegate_map)}, direct={len(self.direct_map)}, observe={len(self.observe_map)}"
        )
