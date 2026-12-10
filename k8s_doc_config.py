"""K8S-Doc Configuration Management System

This module handles loading, validating, and providing configuration
for the k8s-doc tool. It supports:
- Configuration files in ~/.k8s-doc/config.ini
- Theme management
- Keybinding preferences
- Display settings
- Performance tuning

Default values are provided for all settings, so users can start
using k8s-doc immediately without any configuration.
"""

import os
import json
import configparser
from pathlib import Path
from typing import Dict, Any, Optional, List, Tuple


# Configuration file location
CONFIG_DIR = Path.home() / ".k8s-doc"
CONFIG_FILE = CONFIG_DIR / "config.ini"
THEMES_DIR = CONFIG_DIR / "themes"
STATE_FILE = CONFIG_DIR / "state.json"

# Default configuration values
DEFAULT_CONFIG = {
    'theme': {
        'name': 'dark',              # dark, light, solarized-dark, monokai, nord
        'auto_theme': 'false',       # Auto-detect from terminal
    },
    'colors': {
        'header': 'cyan bold',
        'command': 'green bold',
        'yaml': 'yellow',
        'usage': 'blue',
        'label': 'magenta',
        'description': 'white',
        'highlight': 'black on yellow',
        'description_text': 'white',  # Ensure all descriptions are white
    },
    'appearance': {
        'width_percent': '100',
        'padding': '2',
        'wrap_text': 'true',
    },
    'keybindings': {
        'mode': 'normal',           # normal, vim, vim_righthand, emacs
        'arrow_keys': 'true',       # Arrow keys always available
    },
    'behavior': {
        'search_case_sensitive': 'false',
        'highlight_on_search': 'true',
        'wrap_search': 'true',
        'show_line_numbers': 'false',
    },
    'performance': {
        'cache_enabled': 'true',
        'cache_ttl_days': '7',
        'max_cache_mb': '64',
        'worker_threads': '8',
    }
}


class ConfigManager:
    """Manages k8s-doc configuration"""
    
    def __init__(self):
        """Initialize configuration manager"""
        self.config = configparser.ConfigParser()
        self.config_loaded = False
        self.config_path = CONFIG_FILE
        self._load_config()
    
    def _ensure_config_dir(self) -> None:
        """Ensure config directory exists"""
        CONFIG_DIR.mkdir(parents=True, exist_ok=True)
        THEMES_DIR.mkdir(parents=True, exist_ok=True)
    
    def _load_config(self) -> None:
        """Load configuration from file or use defaults"""
        self._ensure_config_dir()
        
        if self.config_path.exists():
            try:
                self.config.read(self.config_path)
                self.config_loaded = True
            except Exception as e:
                print(f"Warning: Failed to load config: {e}")
                self._use_defaults()
        else:
            self._use_defaults()
            self._save_default_config()
    
    def _use_defaults(self) -> None:
        """Load default configuration"""
        self.config.read_dict(DEFAULT_CONFIG)
        self.config_loaded = True
    
    def _save_default_config(self) -> None:
        """Save default configuration to file"""
        try:
            with open(self.config_path, 'w') as f:
                self.config.write(f)
        except Exception as e:
            print(f"Warning: Failed to save default config: {e}")
    
    def get(self, section: str, option: str, default: Any = None) -> str:
        """Get configuration value with fallback to default
        
        Args:
            section: Configuration section
            option: Configuration option
            default: Default value if not found
        
        Returns:
            Configuration value as string
        """
        try:
            return self.config.get(section, option)
        except (configparser.NoSectionError, configparser.NoOptionError):
            if default is not None:
                return str(default)
            # Try to get from defaults
            if section in DEFAULT_CONFIG and option in DEFAULT_CONFIG[section]:
                return DEFAULT_CONFIG[section][option]
            return ""
    
    def get_bool(self, section: str, option: str, default: bool = False) -> bool:
        """Get boolean configuration value
        
        Args:
            section: Configuration section
            option: Configuration option
            default: Default value if not found
        
        Returns:
            Configuration value as boolean
        """
        try:
            return self.config.getboolean(section, option)
        except (configparser.NoSectionError, configparser.NoOptionError, ValueError):
            # Try to get from defaults
            if section in DEFAULT_CONFIG and option in DEFAULT_CONFIG[section]:
                val = DEFAULT_CONFIG[section][option].lower()
                return val in ('true', '1', 'yes', 'on')
            return default
    
    def get_int(self, section: str, option: str, default: int = 0) -> int:
        """Get integer configuration value
        
        Args:
            section: Configuration section
            option: Configuration option
            default: Default value if not found
        
        Returns:
            Configuration value as integer
        """
        try:
            return self.config.getint(section, option)
        except (configparser.NoSectionError, configparser.NoOptionError, ValueError):
            # Try to get from defaults
            if section in DEFAULT_CONFIG and option in DEFAULT_CONFIG[section]:
                try:
                    return int(DEFAULT_CONFIG[section][option])
                except ValueError:
                    return default
            return default
    
    def get_theme_name(self) -> str:
        """Get active theme name"""
        return self.get('theme', 'name', 'dark')
    
    def get_theme_color(self, element: str) -> str:
        """Get color for UI element
        
        Args:
            element: UI element name (header, command, yaml, etc.)
        
        Returns:
            Color specification string
        """
        return self.get('colors', element, '')
    
    def is_vim_mode(self) -> bool:
        """Check if vim keybindings are enabled"""
        return self.get_bool('keybindings', 'vim_mode', False)
    
    def is_emacs_mode(self) -> bool:
        """Check if emacs keybindings are enabled"""
        return self.get_bool('keybindings', 'emacs_mode', False)
    
    def should_use_arrow_keys(self) -> bool:
        """Check if arrow keys should be active"""
        return self.get_bool('keybindings', 'arrow_keys', True)
    
    def get_cache_ttl(self) -> int:
        """Get cache time-to-live in seconds"""
        days = self.get_int('performance', 'cache_ttl_days', 7)
        return days * 24 * 60 * 60
    
    def get_max_cache_bytes(self) -> int:
        """Get maximum cache size in bytes"""
        mb = self.get_int('performance', 'max_cache_mb', 64)
        return mb * 1024 * 1024
    
    def get_worker_threads(self) -> int:
        """Get number of worker threads for fetching"""
        return self.get_int('performance', 'worker_threads', 8)
    
    def should_highlight_search(self) -> bool:
        """Check if search terms should be highlighted"""
        return self.get_bool('behavior', 'highlight_on_search', True)
    
    def is_case_sensitive_search(self) -> bool:
        """Check if search is case-sensitive"""
        return self.get_bool('behavior', 'search_case_sensitive', False)
    
    def should_wrap_search(self) -> bool:
        """Check if search should wrap around"""
        return self.get_bool('behavior', 'wrap_search', True)
    
    def get_terminal_width_percent(self) -> int:
        """Get terminal width usage percentage"""
        return self.get_int('appearance', 'width_percent', 100)
    
    def get_padding(self) -> int:
        """Get side padding in characters"""
        return self.get_int('appearance', 'padding', 2)
    
    def should_wrap_text(self) -> bool:
        """Check if text should be wrapped"""
        return self.get_bool('appearance', 'wrap_text', True)
    
    def reload(self) -> None:
        """Reload configuration from file"""
        self.config = configparser.ConfigParser()
        self._load_config()
    
    def to_dict(self) -> Dict[str, Dict[str, str]]:
        """Convert configuration to dictionary
        
        Returns:
            Configuration as nested dictionary
        """
        result = {}
        for section in self.config.sections():
            result[section] = dict(self.config.items(section))
        return result
    
    def print_config(self) -> None:
        """Print current configuration to stdout"""
        print("K8S-Doc Configuration")
        print("=" * 50)
        for section in sorted(self.config.sections()):
            print(f"\n[{section}]")
            for option, value in sorted(self.config.items(section)):
                print(f"  {option} = {value}")
        print(f"\nConfiguration file: {self.config_path}")
        if self.config_path.exists():
            print("Status: Loaded from file")
        else:
            print("Status: Using defaults (create file to customize)")


class KeybindingManager:
    """Manages keybindings for k8s-doc with multiple preset modes"""
    
    # Keybinding modes
    MODES = {
        'normal': {
            'name': 'Normal (Arrow Keys)',
            'description': 'Primary use: Arrow keys, also supports j/k',
            'up': [('KEY_UP', 'arrow'), ('j', 'standard')],
            'down': [('KEY_DOWN', 'arrow'), ('k', 'standard')],
            'left': [('KEY_LEFT', 'arrow')],
            'right': [('KEY_RIGHT', 'arrow')],
            'page_up': [('KEY_PPAGE', 'standard')],
            'page_down': [('KEY_NPAGE', 'standard')],
            'home': [('KEY_HOME', 'standard')],
            'end': [('KEY_END', 'standard')],
        },
        'vim': {
            'name': 'Vim Mode',
            'description': 'j=up, k=down, with arrow keys as backup',
            'up': [('j', 'standard'), ('KEY_UP', 'arrow')],
            'down': [('k', 'standard'), ('KEY_DOWN', 'arrow')],
            'left': [('h', 'vim'), ('KEY_LEFT', 'arrow')],
            'right': [('l', 'vim'), ('KEY_RIGHT', 'arrow')],
            'page_up': [('KEY_PPAGE', 'standard'), ('b', 'vim')],
            'page_down': [('KEY_NPAGE', 'standard'), ('f', 'vim')],
            'home': [('KEY_HOME', 'standard'), ('g', 'vim')],
            'end': [('KEY_END', 'standard'), ('G', 'vim')],
        },
        'vim_righthand': {
            'name': 'Vim Right-Hand',
            'description': 'j=up, k=down; l also moves down',
            'up': [('j', 'standard'), ('KEY_UP', 'arrow')],
            'down': [('k', 'standard'), ('l', 'vim-rh'), ('KEY_DOWN', 'arrow')],
            'left': [('KEY_LEFT', 'arrow')],
            'right': [('KEY_RIGHT', 'arrow')],
            'page_up': [('KEY_PPAGE', 'standard'), ('i', 'vim-rh')],
            'page_down': [('KEY_NPAGE', 'standard'), ('o', 'vim-rh')],
            'home': [('KEY_HOME', 'standard')],
            'end': [('KEY_END', 'standard')],
        },
        'emacs': {
            'name': 'Emacs Mode',
            'description': 'Primary use: Ctrl+n/p/f/b for navigation',
            'up': [('j', 'standard'), ('p', 'emacs'), ('KEY_UP', 'arrow')],       # Ctrl-p
            'down': [('k', 'standard'), ('n', 'emacs'), ('KEY_DOWN', 'arrow')],   # Ctrl-n
            'left': [('b', 'emacs'), ('KEY_LEFT', 'arrow')],   # Ctrl-b
            'right': [('f', 'emacs'), ('KEY_RIGHT', 'arrow')], # Ctrl-f
            'page_up': [('KEY_PPAGE', 'standard')],
            'page_down': [('KEY_NPAGE', 'standard'), (' ', 'emacs')],
            'home': [('KEY_HOME', 'standard'), ('a', 'emacs')],  # Ctrl-a
            'end': [('KEY_END', 'standard'), ('e', 'emacs')],    # Ctrl-e
        },
    }
    
    def __init__(self, config: ConfigManager):
        """Initialize keybinding manager
        
        Args:
            config: ConfigManager instance
        """
        self.config = config
        self.mode = self._get_keybinding_mode()
        self.custom_bindings = self._load_custom_bindings()
    
    def _get_keybinding_mode(self) -> str:
        """Get current keybinding mode
        
        Returns:
            Keybinding mode name
        """
        mode = self.config.get('keybindings', 'mode', 'normal').lower()
        if mode not in self.MODES:
            return 'normal'
        return mode
    
    def _load_custom_bindings(self) -> Dict[str, str]:
        """Load custom keybindings from config file
        
        Returns:
            Dictionary of custom keybindings
        """
        custom = {}
        try:
            # Try to get custom bindings from config
            if self.config.config.has_section('keybindings_custom'):
                for key, action in self.config.config.items('keybindings_custom'):
                    custom[key] = action
        except (configparser.NoSectionError, configparser.NoOptionError):
            pass
        return custom
    
    def get_keys_for_action(self, action: str) -> list:
        """Get all keys that trigger an action
        
        Args:
            action: Action name (up, down, left, right, etc.)
        
        Returns:
            List of (key, source) tuples
        """
        if self.mode not in self.MODES:
            self.mode = 'normal'
        
        mode_bindings = self.MODES[self.mode]
        keys = []
        
        if action in mode_bindings:
            keys.extend(mode_bindings[action])
        
        # Add any custom bindings that override this action
        for custom_key, custom_action in self.custom_bindings.items():
            if custom_action == action:
                keys.append((custom_key, 'custom'))
        
        return keys
    
    def is_action_key(self, key, action: str) -> bool:
        """Check if a key triggers an action
        
        Args:
            key: Key to check (curses.KEY_* or string)
            action: Action name
        
        Returns:
            True if key triggers action
        """
        # Convert curses constants to string names
        key_str = self._normalize_key(key)

        if key_str in ('j', 'k'):
            return action == ('up' if key_str == 'j' else 'down')
        
        # Check custom bindings first (highest priority)
        if key_str in self.custom_bindings:
            return self.custom_bindings[key_str] == action
        
        # Check mode bindings
        for bound_key, _source in self.get_keys_for_action(action):
            if self._keys_match(key_str, bound_key):
                return True
        
        return False
    
    def _normalize_key(self, key) -> str:
        """Normalize key representation to string
        
        Args:
            key: Key from curses (int constant or string)
        
        Returns:
            Normalized key string
        """
        import curses
        
        key_map = {
            curses.KEY_UP: 'KEY_UP',
            curses.KEY_DOWN: 'KEY_DOWN',
            curses.KEY_LEFT: 'KEY_LEFT',
            curses.KEY_RIGHT: 'KEY_RIGHT',
            curses.KEY_HOME: 'KEY_HOME',
            curses.KEY_END: 'KEY_END',
            curses.KEY_PPAGE: 'KEY_PPAGE',
            curses.KEY_NPAGE: 'KEY_NPAGE',
            curses.KEY_ENTER: 'KEY_ENTER',
            curses.KEY_BACKSPACE: 'KEY_BACKSPACE',
        }
        
        if isinstance(key, int):
            return key_map.get(key, str(key))
        return str(key)
    
    def _keys_match(self, key1: str, key2: str) -> bool:
        """Check if two keys match
        
        Args:
            key1: First key
            key2: Second key
        
        Returns:
            True if keys match
        """
        return key1 == key2
    
    def list_modes(self) -> List[str]:
        """List all available keybinding modes
        
        Returns:
            List of mode names
        """
        return sorted(self.MODES.keys())
    
    def get_mode_info(self, mode_name: str = None) -> Dict[str, str]:
        """Get info about a keybinding mode
        
        Args:
            mode_name: Mode name (uses current if None)
        
        Returns:
            Dictionary with mode info
        """
        if mode_name is None:
            mode_name = self.mode
        
        if mode_name not in self.MODES:
            return {'name': 'Unknown', 'description': ''}
        
        mode_info = self.MODES[mode_name]
        return {
            'name': mode_info['name'],
            'description': mode_info['description'],
        }
    
    def print_keybindings(self, mode_name: str = None) -> None:
        """Print keybindings for a mode
        
        Args:
            mode_name: Mode name (uses current if None)
        """
        if mode_name is None:
            mode_name = self.mode
        
        if mode_name not in self.MODES:
            print(f"Unknown mode: {mode_name}")
            return
        
        mode = self.MODES[mode_name]
        info = self.get_mode_info(mode_name)
        
        print(f"\n{info['name']}")
        print(f"Description: {info['description']}")
        print("=" * 60)
        
        actions_to_show = ['up', 'down', 'left', 'right', 'page_up', 'page_down', 'home', 'end']
        
        for action in actions_to_show:
            if action in mode:
                keys = mode[action]
                key_str = ', '.join([f"{k}" for k, _source in keys])
                print(f"  {action:12} : {key_str}")


class ThemeManager:
    """Manages color themes for k8s-doc"""
    
    # Built-in theme definitions
    BUILTIN_THEMES = {
        'dark': {
            'name': 'Dark (default)',
            'description': 'Classic dark terminal theme',
            'header': (6, 'bold'),          # Cyan bold
            'command': (2, 'bold'),         # Green bold
            'yaml': (3, ''),                # Yellow
            'usage': (4, ''),               # Blue
            'label': (5, ''),               # Magenta
            'description': (7, ''),         # White
            'highlight': (0, 'reverse'),    # Inverse
        },
        'light': {
            'name': 'Light',
            'description': 'Light terminal theme',
            'header': (4, 'bold'),          # Blue bold
            'command': (2, 'bold'),         # Green bold
            'yaml': (3, ''),                # Yellow
            'usage': (5, ''),               # Magenta
            'label': (1, 'bold'),           # Red bold
            'description': (7, ''),         # White (changed from Black)
            'highlight': (3, 'reverse'),    # Yellow reverse
        },
        'solarized-dark': {
            'name': 'Solarized Dark',
            'description': 'Precision colors for machines and people',
            'header': (6, 'bold'),          # Base1 (cyan)
            'command': (2, 'bold'),         # Green
            'yaml': (3, ''),                # Yellow
            'usage': (4, ''),               # Blue
            'label': (1, ''),               # Red
            'description': (7, ''),         # White
            'highlight': (3, 'reverse'),    # Yellow reverse
        },
        'monokai': {
            'name': 'Monokai',
            'description': 'Popular dark theme with vibrant colors',
            'header': (6, 'bold'),          # Cyan
            'command': (2, 'bold'),         # Green
            'yaml': (3, 'bold'),            # Yellow bold
            'usage': (4, 'bold'),           # Blue bold
            'label': (5, 'bold'),           # Magenta bold
            'description': (7, ''),         # White
            'highlight': (1, 'reverse'),    # Red reverse
        },
        'nord': {
            'name': 'Nord',
            'description': 'Arctic, north-bluish color palette',
            'header': (6, 'bold'),          # Frost 3 (cyan)
            'command': (2, 'bold'),         # Aurora 2 (green)
            'yaml': (3, 'bold'),            # Aurora 3 (yellow)
            'usage': (4, ''),               # Frost 2 (blue)
            'label': (5, ''),               # Frost 4 (magenta)
            'description': (7, ''),         # White
            'highlight': (1, 'reverse'),    # Aurora 1 (red)
        },
    }
    
    def __init__(self, config: ConfigManager):
        """Initialize theme manager
        
        Args:
            config: ConfigManager instance
        """
        self.config = config
        self.current_theme = self._load_theme()
    
    def _load_theme(self) -> Dict[str, Tuple[int, str]]:
        """Load current theme
        
        Returns:
            Theme dictionary
        """
        theme_name = self.config.get_theme_name()
        
        # Try to load custom theme first
        if THEMES_DIR.exists():
            custom_theme = self._load_custom_theme(theme_name)
            if custom_theme:
                return custom_theme
        
        # Fall back to built-in theme
        if theme_name in self.BUILTIN_THEMES:
            return self.BUILTIN_THEMES[theme_name]
        
        # Fall back to dark if theme not found
        return self.BUILTIN_THEMES['dark']
    
    def _load_custom_theme(self, theme_name: str) -> Optional[Dict[str, Tuple[int, str]]]:
        """Load custom theme from JSON file
        
        Args:
            theme_name: Name of theme to load
        
        Returns:
            Theme dictionary or None if not found
        """
        theme_path = THEMES_DIR / f"{theme_name}.json"
        if theme_path.exists():
            try:
                with open(theme_path, 'r') as f:
                    return json.load(f)
            except Exception as e:
                print(f"Warning: Failed to load custom theme {theme_name}: {e}")
        return None
    
    def get_color(self, element: str) -> Tuple[int, str]:
        """Get color and attributes for UI element
        
        Args:
            element: Element name (header, command, yaml, etc.)
        
        Returns:
            Tuple of (color_code, attributes_string)
        """
        return self.current_theme.get(element, (7, ''))
    
    def list_themes(self) -> List[str]:
        """List all available themes
        
        Returns:
            List of theme names
        """
        themes = list(self.BUILTIN_THEMES.keys())
        
        # Add custom themes
        if THEMES_DIR.exists():
            for theme_file in THEMES_DIR.glob('*.json'):
                theme_name = theme_file.stem
                if theme_name not in themes:
                    themes.append(theme_name)
        
        return sorted(themes)
    
    def get_theme_info(self, theme_name: str) -> Dict[str, str]:
        """Get info about a theme
        
        Args:
            theme_name: Name of theme
        
        Returns:
            Dictionary with theme info
        """
        if theme_name in self.BUILTIN_THEMES:
            theme = self.BUILTIN_THEMES[theme_name]
            return {
                'name': theme.get('name', theme_name),
                'description': theme.get('description', ''),
                'type': 'built-in',
            }
        return {
            'name': theme_name,
            'description': 'Custom theme',
            'type': 'custom',
        }
    
    def reload(self) -> None:
        """Reload current theme"""
        self.current_theme = self._load_theme()


# Global configuration manager instance
_config_manager = None
_keybinding_manager = None
_theme_manager = None


def get_config() -> ConfigManager:
    """Get global configuration manager instance
    
    Returns:
        ConfigManager instance
    """
    global _config_manager
    if _config_manager is None:
        _config_manager = ConfigManager()
    return _config_manager


def get_keybinding_manager() -> KeybindingManager:
    """Get global keybinding manager instance
    
    Returns:
        KeybindingManager instance
    """
    global _keybinding_manager
    if _keybinding_manager is None:
        _keybinding_manager = KeybindingManager(get_config())
    return _keybinding_manager


def get_theme_manager() -> ThemeManager:
    """Get global theme manager instance
    
    Returns:
        ThemeManager instance
    """
    global _theme_manager
    if _theme_manager is None:
        _theme_manager = ThemeManager(get_config())
    return _theme_manager


if __name__ == '__main__':
    # Test the configuration system
    config = get_config()
    config.print_config()
    
    print("\n" + "=" * 50)
    print("Keybinding Manager Test")
    print("=" * 50)
    
    kb_manager = get_keybinding_manager()
    print(f"\nCurrent mode: {kb_manager.mode}")
    print("Available modes:")
    for mode_name in kb_manager.list_modes():
        info = kb_manager.get_mode_info(mode_name)
        print(f"  {info['name']:30} - {info['description']}")
    
    # Print keybindings for each mode
    for mode_name in kb_manager.list_modes():
        kb_manager.print_keybindings(mode_name)
    
    print("\n" + "=" * 50)
    print("Theme Manager Test")
    print("=" * 50)
    
    theme_manager = get_theme_manager()
    print("\nAvailable themes:")
    for theme_name in theme_manager.list_themes():
        info = theme_manager.get_theme_info(theme_name)
        print(f"  {theme_name:20} - {info['description']}")
