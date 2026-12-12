# World-space inspection directions: camera local +Z points toward the viewer.
# The viewport center and distance are left untouched.
REFINE_VIEWS = (
    ("Front 3/4", (1, -2, 1), "PERSP"),
    ("Front (-Y)", (0, -1, 0), "ORTHO"),
    ("Right (+X)", (1, 0, 0), "ORTHO"),
    ("Rear (+Y)", (0, 1, 0), "ORTHO"),
    ("Left (-X)", (-1, 0, 0), "ORTHO"),
    ("Top (+Z)", (0, 0, 1), "ORTHO"),
    ("Rear 3/4", (-1, 2, 1), "PERSP"),
)


def viewport_code(direction, projection):
    """Build a deterministic native Blender view-only operation."""
    return (
        "import bpy\n"
        "from mathutils import Vector\n"
        f"rotation = Vector({direction!r}).to_track_quat('Z', 'Y')\n"
        "windows = list(bpy.context.window_manager.windows)\n"
        "active = bpy.context.window\n"
        "if active in windows:\n"
        "    windows.remove(active)\n"
        "    windows.insert(0, active)\n"
        "changed = 0\n"
        "for window in windows:\n"
        "    if window.screen is None:\n"
        "        continue\n"
        "    for area in window.screen.areas:\n"
        "        if area.type != 'VIEW_3D':\n"
        "            continue\n"
        "        region = area.spaces.active.region_3d\n"
        "        if region is None:\n"
        "            continue\n"
        f"        region.view_perspective = {projection!r}\n"
        "        region.view_rotation = rotation\n"
        "        area.tag_redraw()\n"
        "        changed += 1\n"
        "    if changed:\n"
        "        break\n"
        "if not changed:\n"
        "    raise RuntimeError('No VIEW_3D viewport available')\n"
        "print('MCP viewport changed:', changed)\n"
    )

class BlenderRefinement:
    required_tools = {"look", "execute_blender_code"}

    def capture(self, worker, round_number):
        label, direction, projection = REFINE_VIEWS[(round_number - 1) % len(REFINE_VIEWS)]
        worker.refine_view.emit(label)
        schema = next(t["function"]["parameters"] for t in worker.tools
                      if t["function"]["name"] == "execute_blender_code")
        if "code" not in schema.get("properties", {}):
            raise RuntimeError("execute_blender_code has no code argument")
        rotated = worker.call_remote("execute_blender_code", {"code": viewport_code(direction, projection)})
        if rotated.get("isError"):
            raise RuntimeError("Viewport rotation failed: " + worker.describe_result(rotated))
        if worker.stop_requested.wait(0.15):
            raise InterruptedError("Turn stopped")
        result = worker.call_remote("look", {})
        images = worker.mcp_images(result)
        if result.get("isError") or not images:
            raise RuntimeError("Viewport capture failed: " + worker.describe_result(result))
        return label, images


ADAPTERS = {"blender": BlenderRefinement}
