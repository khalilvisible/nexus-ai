from __future__ import annotations

from pathlib import Path
from typing import Any

from .path_guard import PathGuard, PathGuardError

GAME_ENGINES: dict[str, dict[str, Any]] = {
    "godot": {
        "id": "godot",
        "name": "Godot 4",
        "description": "Generates a complete, runnable 3D project with a player, collectibles, HUD, and camera.",
        "templates": {
            "orb_runner_3d": "3D Orb Runner",
        },
        "requirements": ["Godot 4.3 or newer"],
        "run_command": "godot --path .",
        "mcp_presets": ["godot-editor-mcp", "godot-mcp"],
        "next_steps": [
            "Open the generated folder in Godot 4.3+ and press F5.",
            "Move with WASD or the arrow keys, jump with Space, and collect five orbs.",
            "Connect a Godot MCP server in Settings to let the agent inspect and edit the live editor.",
        ],
    },
    "unity": {
        "id": "unity",
        "name": "Unity",
        "description": "Generates C# gameplay scripts and an Editor builder that creates the 3D scene inside Unity.",
        "templates": {
            "orb_runner_3d": "3D Orb Runner",
        },
        "requirements": ["Unity 2021.3 LTS or newer"],
        "run_command": "Open the folder in Unity Hub",
        "mcp_presets": ["unity-mcp"],
        "next_steps": [
            "Open the generated folder as a Unity project, or copy Assets/ into an existing project.",
            "Run NEXUS > Build 3D Orb Runner in the Unity menu.",
            "Press Play and collect five orbs with WASD, arrow keys, and Space.",
            "Connect Unity MCP in Settings to let the agent drive the editor and scene.",
        ],
    },
    "blender": {
        "id": "blender",
        "name": "Blender",
        "description": "Generates a Blender Python script that builds a lit 3D game scene and exports a GLB asset pack.",
        "templates": {
            "asset_pack_3d": "3D Asset Pack",
        },
        "requirements": ["Blender 3.0 or newer"],
        "run_command": "blender --background --python build_scene.py",
        "mcp_presets": ["blender-mcp"],
        "next_steps": [
            "Run 'blender --background --python build_scene.py' in the project folder.",
            "Import exports/game_assets.glb into Unity or Godot.",
            "Connect Blender MCP in Settings to let the agent build and refine scenes live.",
        ],
    },
}


def _godot_project() -> dict[str, str]:
    return {
        "project.godot": """; Engine configuration file.
config_version=5

[application]

config/name="__GAME_NAME__"
run/main_scene="res://scenes/main.tscn"
config/features=PackedStringArray("4.3", "Forward Plus")

[rendering]

renderer/rendering_method="forward_plus"
""",
        "scenes/main.tscn": """[gd_scene load_steps=14 format=3]

[ext_resource type="Script" path="res://scripts/player.gd" id="1_player"]
[ext_resource type="Script" path="res://scripts/collectible.gd" id="2_collectible"]
[ext_resource type="Script" path="res://scripts/game.gd" id="3_game"]

[sub_resource type="Environment" id="Environment_main"]
background_mode = 1
background_color = Color(0.02, 0.04, 0.07, 1)
ambient_light_source = 2
ambient_light_color = Color(0.35, 0.45, 0.65, 1)
ambient_light_energy = 1.4
tonemap_mode = 2

[sub_resource type="BoxShape3D" id="BoxShape3D_ground"]
size = Vector3(24, 0.5, 24)

[sub_resource type="BoxMesh" id="BoxMesh_ground"]
size = Vector3(24, 0.5, 24)

[sub_resource type="StandardMaterial3D" id="Material_ground"]
albedo_color = Color(0.08, 0.12, 0.16, 1)
roughness = 0.85

[sub_resource type="CapsuleShape3D" id="CapsuleShape3D_player"]
radius = 0.45
height = 1.6

[sub_resource type="CapsuleMesh" id="CapsuleMesh_player"]
radius = 0.45
height = 1.6

[sub_resource type="StandardMaterial3D" id="Material_player"]
albedo_color = Color(0.2, 0.8, 0.55, 1)
metallic = 0.2
roughness = 0.35

[sub_resource type="SphereShape3D" id="SphereShape3D_orb"]
radius = 0.38

[sub_resource type="SphereMesh" id="SphereMesh_orb"]
radius = 0.38
height = 0.76
radial_segments = 24
rings = 12

[sub_resource type="StandardMaterial3D" id="Material_orb"]
albedo_color = Color(1, 0.65, 0.15, 1)
emission_enabled = true
emission = Color(1, 0.45, 0.08, 1)
emission_energy_multiplier = 2.5

[node name="Main" type="Node3D"]
script = ExtResource("3_game")

[node name="WorldEnvironment" type="WorldEnvironment" parent="."]
environment = SubResource("Environment_main")

[node name="DirectionalLight" type="DirectionalLight3D" parent="."]
transform = Transform3D(1, 0, 0, 0, 0.906, -0.423, 0, 0.423, 0.906, 0, 10, 8)
light_energy = 1.2
shadow_enabled = true

[node name="Ground" type="StaticBody3D" parent="."]
transform = Transform3D(1, 0, 0, 0, 1, 0, 0, 0, 1, 0, -0.25, 0)

[node name="CollisionShape3D" type="CollisionShape3D" parent="Ground"]
shape = SubResource("BoxShape3D_ground")

[node name="MeshInstance3D" type="MeshInstance3D" parent="Ground"]
mesh = SubResource("BoxMesh_ground")
surface_material_override/0 = SubResource("Material_ground")

[node name="Player" type="CharacterBody3D" parent="."]
transform = Transform3D(1, 0, 0, 0, 1, 0, 0, 0, 1, 0, 1.2, 0)
script = ExtResource("1_player")

[node name="CollisionShape3D" type="CollisionShape3D" parent="Player"]
transform = Transform3D(1, 0, 0, 0, 1, 0, 0, 0, 1, 0, 0.2, 0)
shape = SubResource("CapsuleShape3D_player")

[node name="MeshInstance3D" type="MeshInstance3D" parent="Player"]
transform = Transform3D(1, 0, 0, 0, 1, 0, 0, 0, 1, 0, 0.2, 0)
mesh = SubResource("CapsuleMesh_player")
surface_material_override/0 = SubResource("Material_player")

[node name="Camera3D" type="Camera3D" parent="."]
transform = Transform3D(1, 0, 0, 0, 0.866, -0.5, 0, 0.5, 0.866, 0, 8, 12)
current = true
fov = 60.0

[node name="Collectibles" type="Node3D" parent="."]

[node name="Orb1" type="Area3D" parent="Collectibles"]
transform = Transform3D(1, 0, 0, 0, 1, 0, 0, 0, 1, -4, 0.8, -3)
script = ExtResource("2_collectible")

[node name="CollisionShape3D" type="CollisionShape3D" parent="Collectibles/Orb1"]
shape = SubResource("SphereShape3D_orb")

[node name="MeshInstance3D" type="MeshInstance3D" parent="Collectibles/Orb1"]
mesh = SubResource("SphereMesh_orb")
surface_material_override/0 = SubResource("Material_orb")

[node name="Orb2" type="Area3D" parent="Collectibles"]
transform = Transform3D(1, 0, 0, 0, 1, 0, 0, 0, 1, -2, 0.8, 2)
script = ExtResource("2_collectible")

[node name="CollisionShape3D" type="CollisionShape3D" parent="Collectibles/Orb2"]
shape = SubResource("SphereShape3D_orb")

[node name="MeshInstance3D" type="MeshInstance3D" parent="Collectibles/Orb2"]
mesh = SubResource("SphereMesh_orb")
surface_material_override/0 = SubResource("Material_orb")

[node name="Orb3" type="Area3D" parent="Collectibles"]
transform = Transform3D(1, 0, 0, 0, 1, 0, 0, 0, 1, 0, 0.8, -5)
script = ExtResource("2_collectible")

[node name="CollisionShape3D" type="CollisionShape3D" parent="Collectibles/Orb3"]
shape = SubResource("SphereShape3D_orb")

[node name="MeshInstance3D" type="MeshInstance3D" parent="Collectibles/Orb3"]
mesh = SubResource("SphereMesh_orb")
surface_material_override/0 = SubResource("Material_orb")

[node name="Orb4" type="Area3D" parent="Collectibles"]
transform = Transform3D(1, 0, 0, 0, 1, 0, 0, 0, 1, 2, 0.8, 1)
script = ExtResource("2_collectible")

[node name="CollisionShape3D" type="CollisionShape3D" parent="Collectibles/Orb4"]
shape = SubResource("SphereShape3D_orb")

[node name="MeshInstance3D" type="MeshInstance3D" parent="Collectibles/Orb4"]
mesh = SubResource("SphereMesh_orb")
surface_material_override/0 = SubResource("Material_orb")

[node name="Orb5" type="Area3D" parent="Collectibles"]
transform = Transform3D(1, 0, 0, 0, 1, 0, 0, 0, 1, 4, 0.8, -2)
script = ExtResource("2_collectible")

[node name="CollisionShape3D" type="CollisionShape3D" parent="Collectibles/Orb5"]
shape = SubResource("SphereShape3D_orb")

[node name="MeshInstance3D" type="MeshInstance3D" parent="Collectibles/Orb5"]
mesh = SubResource("SphereMesh_orb")
surface_material_override/0 = SubResource("Material_orb")

[node name="HUD" type="CanvasLayer" parent="."]

[node name="Score" type="Label" parent="HUD"]
offset_left = 24.0
offset_top = 20.0
offset_right = 420.0
offset_bottom = 60.0
text = "Orbs: 0 / 5"
theme_override_font_sizes/font_size = 26

[node name="Hint" type="Label" parent="HUD"]
offset_left = 24.0
offset_top = 64.0
offset_right = 760.0
offset_bottom = 90.0
text = "WASD / arrows to move · Space to jump · Collect all orbs"
theme_override_font_sizes/font_size = 14
""",
        "scripts/player.gd": """extends CharacterBody3D

const SPEED := 5.5
const JUMP_VELOCITY := 7.0
const GRAVITY := 18.0


func _physics_process(delta: float) -> void:
	if not is_on_floor():
		velocity.y -= GRAVITY * delta
	var axis := Vector3(
		Input.get_axis("ui_left", "ui_right"),
		0.0,
		Input.get_axis("ui_up", "ui_down")
	)
	if axis.length() > 0.0:
		axis = axis.normalized() * SPEED
	velocity.x = move_toward(velocity.x, axis.x, SPEED)
	velocity.z = move_toward(velocity.z, axis.z, SPEED)
	if Input.is_action_just_pressed("ui_accept") and is_on_floor():
		velocity.y = JUMP_VELOCITY
	move_and_slide()
""",
        "scripts/collectible.gd": """extends Area3D

@onready var game: Node = get_tree().current_scene


func _ready() -> void:
	body_entered.connect(_on_body_entered)


func _process(delta: float) -> void:
	rotate_y(1.8 * delta)


func _on_body_entered(body: Node3D) -> void:
	if body.name != "Player":
		return
	if game and game.has_method("collect_orb"):
		game.collect_orb()
	queue_free()
""",
        "scripts/game.gd": """extends Node3D

const ORB_COUNT := 5

var score := 0

@onready var score_label: Label = $HUD/Score


func _ready() -> void:
	_update_label()


func collect_orb() -> void:
	score += 1
	_update_label()
	if score >= ORB_COUNT:
		score_label.text = "You win! Press R to restart."


func _update_label() -> void:
	score_label.text = "Orbs: %d / %d" % [score, ORB_COUNT]


func _unhandled_input(event: InputEvent) -> void:
	if event.is_action_pressed("ui_accept") and score >= ORB_COUNT:
		get_tree().reload_current_scene()
""",
        "README.md": """# __GAME_NAME__

A complete 3D collect-a-thon generated by NEXUS AI for Godot 4.

## Run

Open this folder in Godot 4.3+ and press F5.

## Controls

- WASD or arrow keys: move
- Space: jump
- Collect all five orbs, then press Space to restart.

## Agent integration

Connect the **Godot Editor MCP** or **Godot Headless MCP** preset in NEXUS AI Settings.
The agent can then inspect and modify the live project through MCP tools.
""",
    }


def _unity_project() -> dict[str, str]:
    return {
        "Assets/Scripts/PlayerController.cs": """using UnityEngine;

[RequireComponent(typeof(Rigidbody))]
[RequireComponent(typeof(Collider))]
public sealed class PlayerController : MonoBehaviour
{
    public float speed = 6f;
    public float jumpVelocity = 7f;

    private Rigidbody body;
    private bool grounded;

    private void Awake()
    {
        body = GetComponent<Rigidbody>();
        body.constraints = RigidbodyConstraints.FreezeRotation;
    }

    private void Update()
    {
        if (Input.GetButtonDown("Jump") && grounded)
        {
            body.velocity = new Vector3(body.velocity.x, jumpVelocity, body.velocity.z);
            grounded = false;
        }
    }

    private void FixedUpdate()
    {
        var move = new Vector3(Input.GetAxis("Horizontal"), 0f, Input.GetAxis("Vertical"));
        body.velocity = new Vector3(move.x * speed, body.velocity.y, move.z * speed);
        grounded = Physics.Raycast(transform.position + Vector3.up * 0.1f, Vector3.down, 1.1f);
    }
}
""",
        "Assets/Scripts/Collectible.cs": """using UnityEngine;

public sealed class Collectible : MonoBehaviour
{
    public float spinSpeed = 90f;
    public GameController game;

    private void Update()
    {
        transform.Rotate(Vector3.up, spinSpeed * Time.deltaTime, Space.World);
    }

    private void OnTriggerEnter(Collider other)
    {
        if (!other.CompareTag("Player") || game == null)
        {
            return;
        }
        game.Collect();
        Destroy(gameObject);
    }
}
""",
        "Assets/Scripts/GameController.cs": """using UnityEngine;
using UnityEngine.UI;

public sealed class GameController : MonoBehaviour
{
    public int target = 5;
    public Text scoreLabel;

    private int score;

    public void Collect()
    {
        score++;
        if (scoreLabel != null)
        {
            scoreLabel.text = $"Orbs: {score} / {target}";
        }
        if (score >= target && scoreLabel != null)
        {
            scoreLabel.text = "You win! Press R to restart";
        }
    }

    private void Update()
    {
        if (score >= target && Input.GetKeyDown(KeyCode.R))
        {
            UnityEngine.SceneManagement.SceneManager.LoadScene(
                UnityEngine.SceneManagement.SceneManager.GetActiveScene().buildIndex
            );
        }
    }
}
""",
        "Assets/Editor/GameBuilder.cs": """using UnityEditor;
using UnityEditor.SceneManagement;
using UnityEngine;
using UnityEngine.UI;

public static class GameBuilder
{
    [MenuItem("NEXUS/Build 3D Orb Runner")]
    public static void Build()
    {
        var scene = EditorSceneManager.NewScene(NewSceneSetup.DefaultGameObjects, NewSceneMode.Single);

        var ground = GameObject.CreatePrimitive(PrimitiveType.Cube);
        ground.name = "Ground";
        ground.transform.position = new Vector3(0f, -0.25f, 0f);
        ground.transform.localScale = new Vector3(24f, 0.5f, 24f);

        var player = GameObject.CreatePrimitive(PrimitiveType.Capsule);
        player.name = "Player";
        player.tag = "Player";
        player.transform.position = new Vector3(0f, 1.2f, 0f);
        player.AddComponent<Rigidbody>();
        player.AddComponent<PlayerController>();

        var camera = Camera.main;
        if (camera == null)
        {
            var cameraObject = new GameObject("Main Camera", typeof(Camera));
            camera = cameraObject.GetComponent<Camera>();
            camera.tag = "MainCamera";
        }
        camera.transform.position = new Vector3(0f, 9f, 12f);
        camera.transform.LookAt(Vector3.zero);

        var light = Object.FindObjectOfType<Light>();
        if (light == null)
        {
            var lightObject = new GameObject("Directional Light", typeof(Light));
            light = lightObject.GetComponent<Light>();
            light.type = LightType.Directional;
        }
        light.transform.rotation = Quaternion.Euler(50f, -30f, 0f);
        light.intensity = 1.2f;

        var controllerObject = new GameObject("GameController");
        var controller = controllerObject.AddComponent<GameController>();

        var canvasObject = new GameObject("HUD", typeof(Canvas));
        var canvas = canvasObject.GetComponent<Canvas>();
        canvas.renderMode = RenderMode.ScreenSpaceOverlay;

        var textObject = new GameObject("Score", typeof(Text));
        var scoreText = textObject.GetComponent<Text>();
        Font font = null;
        try
        {
            font = Resources.GetBuiltinResource<Font>("LegacyRuntime.ttf");
        }
        catch
        {
            // Unity 2021 uses Arial.ttf instead.
        }
        if (font == null)
        {
            font = Resources.GetBuiltinResource<Font>("Arial.ttf");
        }
        scoreText.font = font;
        scoreText.fontSize = 26;
        scoreText.color = Color.white;
        scoreText.text = "Orbs: 0 / 5";
        var rect = scoreText.rectTransform;
        rect.anchorMin = new Vector2(0f, 1f);
        rect.anchorMax = new Vector2(0f, 1f);
        rect.pivot = new Vector2(0f, 1f);
        rect.anchoredPosition = new Vector2(24f, -20f);
        rect.sizeDelta = new Vector2(420f, 40f);
        textObject.transform.SetParent(canvasObject.transform, false);
        controller.scoreLabel = scoreText;

        for (var index = 0; index < controller.target; index++)
        {
            var orb = GameObject.CreatePrimitive(PrimitiveType.Sphere);
            orb.name = $"Orb {index + 1}";
            orb.transform.position = new Vector3(-4f + index * 2f, 0.8f, index % 2 == 0 ? -3f : 2f);
            orb.transform.localScale = Vector3.one * 0.8f;
            var collider = orb.GetComponent<Collider>();
            collider.isTrigger = true;
            var collectible = orb.AddComponent<Collectible>();
            collectible.game = controller;
            var renderer = orb.GetComponent<Renderer>();
            renderer.material.color = new Color(1f, 0.65f, 0.15f);
        }

        if (!AssetDatabase.IsValidFolder("Assets/Scenes"))
        {
            AssetDatabase.CreateFolder("Assets", "Scenes");
        }
        EditorSceneManager.SaveScene(scene, "Assets/Scenes/Main.unity");
        AssetDatabase.SaveAssets();
        Debug.Log("NEXUS 3D Orb Runner scene created. Press Play.");
    }
}
""",
        "README.md": """# __GAME_NAME__

A 3D collect-a-thon generated by NEXUS AI for Unity.

## Run

1. Open this folder in Unity Hub (or copy `Assets/` into an existing Unity project).
2. Wait for scripts to compile.
3. Run **NEXUS > Build 3D Orb Runner** from the Unity menu.
4. Open `Assets/Scenes/Main.unity` and press Play.

## Controls

- WASD or arrow keys: move
- Space: jump
- R: restart after winning

## Agent integration

Install the **MCP for Unity** package and connect the **Unity MCP** preset in NEXUS AI Settings.
The agent can then drive the Unity Editor through MCP tools.
""",
    }


def _blender_project() -> dict[str, str]:
    return {
        "build_scene.py": '''"""Build a small 3D game scene and export a GLB asset pack.

Run with: blender --background --python build_scene.py
"""

from __future__ import annotations

import math
from pathlib import Path

import bpy


def reset_scene() -> None:
    bpy.ops.wm.read_factory_settings(use_empty=True)


def make_material(name: str, color: tuple[float, float, float], emission: float = 0.0):
    material = bpy.data.materials.new(name)
    material.use_nodes = True
    shader = material.node_tree.nodes.get("Principled BSDF")
    shader.inputs["Base Color"].default_value = (*color, 1.0)
    shader.inputs["Roughness"].default_value = 0.35
    if emission > 0.0:
        shader.inputs["Emission Color"].default_value = (*color, 1.0)
        shader.inputs["Emission Strength"].default_value = emission
    return material


def cube(name: str, location, scale, material) -> None:
    bpy.ops.mesh.primitive_cube_add(location=location)
    obj = bpy.context.object
    obj.name = name
    obj.scale = scale
    obj.data.materials.append(material)


def sphere(name: str, location, radius, material) -> None:
    bpy.ops.mesh.primitive_uv_sphere_add(radius=radius, location=location, segments=24, ring_count=12)
    obj = bpy.context.object
    obj.name = name
    obj.data.materials.append(material)


def main() -> None:
    reset_scene()

    ground_material = make_material("GroundMat", (0.03, 0.05, 0.07))
    player_material = make_material("PlayerMat", (0.05, 0.55, 0.35))
    orb_material = make_material("OrbMat", (1.0, 0.45, 0.05), emission=4.0)

    cube("Ground", (0.0, -0.25, 0.0), (12.0, 0.25, 12.0), ground_material)
    cube("Player", (0.0, 0.8, 0.0), (0.6, 1.0, 0.6), player_material)
    for index in range(5):
        sphere(
            f"Orb.{index + 1}",
            (-4.0 + index * 2.0, 0.8, -3.0 if index % 2 == 0 else 2.0),
            0.38,
            orb_material,
        )

    bpy.ops.object.camera_add(location=(8.0, -10.0, 8.0))
    camera = bpy.context.object
    camera.name = "GameCamera"
    camera.rotation_euler = (math.radians(60.0), 0.0, math.radians(35.0))
    bpy.context.scene.camera = camera

    bpy.ops.object.light_add(type="SUN", location=(5.0, -5.0, 10.0))
    sun = bpy.context.object
    sun.name = "KeyLight"
    sun.data.energy = 3.0
    sun.rotation_euler = (math.radians(35.0), math.radians(15.0), math.radians(30.0))

    world = bpy.data.worlds.new("GameWorld")
    world.use_nodes = True
    world.node_tree.nodes["Background"].inputs["Color"].default_value = (
        0.015,
        0.025,
        0.04,
        1.0,
    )
    bpy.context.scene.world = world

    try:
        bpy.context.scene.render.engine = "BLENDER_EEVEE_NEXT"
    except TypeError:
        bpy.context.scene.render.engine = "BLENDER_EEVEE"

    output_dir = Path(__file__).resolve().parent / "exports"
    output_dir.mkdir(parents=True, exist_ok=True)
    bpy.ops.wm.save_as_mainfile(filepath=str(output_dir / "game_scene.blend"))
    bpy.ops.export_scene.gltf(
        filepath=str(output_dir / "game_assets.glb"),
        export_format="GLB",
        use_selection=False,
    )
    print(f"Exported {output_dir / 'game_assets.glb'}")


if __name__ == "__main__":
    main()
''',
        "README.md": """# __GAME_NAME__

A 3D asset pack and scene generator created by NEXUS AI for Blender.

## Run

```bash
blender --background --python build_scene.py
```

Outputs:

- `exports/game_scene.blend` — editable Blender scene
- `exports/game_assets.glb` — glTF binary for Unity, Godot, or the web

## Agent integration

Connect the **Blender MCP** preset in NEXUS AI Settings. The agent can then create
objects, materials, lights, cameras, and exports through MCP tools.
""",
    }


_BUILDERS = {
    ("godot", "orb_runner_3d"): _godot_project,
    ("unity", "orb_runner_3d"): _unity_project,
    ("blender", "asset_pack_3d"): _blender_project,
}


def scaffold_game(
    root: Path,
    engine: str,
    template: str,
    *,
    name: str = "",
    overwrite: bool = False,
) -> dict[str, Any]:
    root = Path(root)
    engine_key = engine.lower().strip()
    if engine_key not in GAME_ENGINES:
        raise ValueError(f"Unsupported game engine: {engine}")
    template_key = template.strip() or next(iter(GAME_ENGINES[engine_key]["templates"]))
    if template_key not in GAME_ENGINES[engine_key]["templates"]:
        raise ValueError(f"Unsupported {engine_key} template: {template}")
    builder = _BUILDERS[(engine_key, template_key)]
    project_name = name.strip() or f"NEXUS {GAME_ENGINES[engine_key]['templates'][template_key]}"
    files = {
        relative: content.replace("__GAME_NAME__", project_name)
        for relative, content in builder().items()
    }
    existing = [relative for relative in files if (root / relative).exists()]
    if existing and not overwrite:
        raise FileExistsError(
            "Game files already exist: " + ", ".join(sorted(existing)[:8]) + ". Enable overwrite to replace them."
        )

    guard = PathGuard(root)
    written: list[str] = []
    try:
        for relative, content in files.items():
            path = guard.validate(relative, write=True)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content, encoding="utf-8", newline="\n")
            written.append(relative)
    except PathGuardError as exc:
        raise PermissionError(str(exc)) from exc

    return {
        "engine": engine_key,
        "template": template_key,
        "name": project_name,
        "files": written,
        "checks": _validate(engine_key, template_key, root),
        "next_steps": GAME_ENGINES[engine_key]["next_steps"],
        "run_command": GAME_ENGINES[engine_key]["run_command"],
        "mcp_presets": GAME_ENGINES[engine_key]["mcp_presets"],
    }


def _validate(engine: str, template: str, root: Path) -> list[str]:
    checks: list[str] = []
    if engine == "godot":
        project = (root / "project.godot").read_text(encoding="utf-8")
        scene = (root / "scenes/main.tscn").read_text(encoding="utf-8")
        checks.append(
            "project.godot points to scenes/main.tscn"
            if 'run/main_scene="res://scenes/main.tscn"' in project
            else "WARNING: main scene reference is missing"
        )
        checks.append(
            "scene declares a Node3D root and HUD"
            if '[node name="Main" type="Node3D"]' in scene and '[node name="HUD" type="CanvasLayer"' in scene
            else "WARNING: scene structure is incomplete"
        )
    elif engine == "unity":
        builder = (root / "Assets/Editor/GameBuilder.cs").read_text(encoding="utf-8")
        checks.append(
            "editor menu item NEXUS/Build 3D Orb Runner is present"
            if 'MenuItem("NEXUS/Build 3D Orb Runner")' in builder
            else "WARNING: editor menu item is missing"
        )
        checks.append(
            "player, collectible, and controller scripts are present"
            if all(
                (root / f"Assets/Scripts/{name}.cs").exists()
                for name in ("PlayerController", "Collectible", "GameController")
            )
            else "WARNING: gameplay scripts are incomplete"
        )
    elif engine == "blender":
        script = (root / "build_scene.py").read_text(encoding="utf-8")
        checks.append(
            "scene script exports exports/game_assets.glb"
            if "export_scene.gltf" in script and "game_assets.glb" in script
            else "WARNING: GLB export is missing"
        )
    return checks
