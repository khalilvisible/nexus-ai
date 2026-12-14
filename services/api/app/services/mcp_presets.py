from __future__ import annotations

from typing import Any

# Community MCP servers. They require their engine/editor plugin to be installed
# separately; NEXUS only starts the stdio server when the user connects it.
MCP_PRESETS: list[dict[str, Any]] = [
    {
        "id": "unity-mcp",
        "name": "Unity MCP",
        "category": "game-engine",
        "description": "Drive the Unity Editor through MCP for Unity (CoplayDev).",
        "command": "uvx",
        "args": ["--from", "mcpforunityserver", "mcp-for-unity", "--transport", "stdio"],
        "env": {},
        "permissions": ["unity"],
        "requirements": [
            "Unity 2021.3 LTS or newer",
            "MCP for Unity package installed from the Unity Package Manager",
            "Python 3.10+ and uv on PATH",
        ],
        "setup": (
            "In Unity: Window > Package Manager > Add package from git URL > "
            "https://github.com/CoplayDev/unity-mcp.git?path=/MCPForUnity#main, "
            "then open Window > MCP for Unity and start the bridge."
        ),
        "docs": "https://github.com/CoplayDev/unity-mcp",
    },
    {
        "id": "blender-mcp",
        "name": "Blender MCP",
        "category": "game-engine",
        "description": "Create and modify Blender scenes through MCP for Blender.",
        "command": "uvx",
        "args": ["mcp-for-blender"],
        "env": {},
        "permissions": ["blender"],
        "requirements": [
            "Blender 3.0 or newer",
            "MCP for Blender addon installed and enabled",
            "Python 3.10+ and uv on PATH",
        ],
        "setup": (
            "Run 'uvx mcp-for-blender install-addon', enable 'MCP for Blender' in "
            "Edit > Preferences > Add-ons, then open Blender and start the MCP server."
        ),
        "docs": "https://github.com/ahujasid/mcp-for-blender",
    },
    {
        "id": "godot-editor-mcp",
        "name": "Godot Editor MCP",
        "category": "game-engine",
        "description": "Drive a live Godot editor through Godot Editor MCP.",
        "command": "uvx",
        "args": ["godot-editor-mcp"],
        "env": {},
        "permissions": ["godot"],
        "requirements": [
            "Godot 4.4+",
            "Godot Editor MCP addon installed and enabled in the project",
            "Python 3.10+ and uv on PATH",
        ],
        "setup": (
            "Download the addon from https://github.com/hybridindie/godot-mcp/releases, "
            "unzip it into the project, then enable it under Project > Project Settings > Plugins."
        ),
        "docs": "https://github.com/hybridindie/godot-mcp",
    },
    {
        "id": "godot-mcp",
        "name": "Godot Headless MCP",
        "category": "game-engine",
        "description": "Run and inspect Godot projects without an editor UI.",
        "command": "uvx",
        "args": ["godot-mcp"],
        "env": {"GODOT_PATH": ""},
        "permissions": ["godot"],
        "requirements": [
            "Godot 4.x executable on PATH or configured with GODOT_PATH",
            "Python 3.10+ and uv on PATH",
        ],
        "setup": (
            "Set GODOT_PATH to the Godot 4 executable if it is not on PATH, then connect. "
            "The server can launch the project headlessly and inspect debug output."
        ),
        "docs": "https://github.com/ChanceFlow/godot-mcp",
    },
]
