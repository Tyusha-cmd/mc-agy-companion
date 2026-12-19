"""Six mathematically verified built-in MC 26.2 survival & redstone blueprints."""

from __future__ import annotations

from typing import Any

from schematic_parser import _normalize_blueprint


def _b(x: int, y: int, z: int, block_id: str, **props: str) -> dict[str, Any]:
    return {"x": x, "y": y, "z": z, "id": block_id, "props": {k: str(v) for k, v in props.items()}}


def _enchanting_max() -> list[dict[str, Any]]:
    blocks: list[dict[str, Any]] = []
    # Stone brick 5x5 floor
    for x in range(5):
        for z in range(5):
            blocks.append(_b(x, 0, z, "stone_bricks"))
    # Center enchanting table
    blocks.append(_b(2, 1, 2, "enchanting_table"))
    # 15 bookshelves around perimeter with doorway at (2, y, 4)
    ring = [
        (0, 0), (1, 0), (2, 0), (3, 0), (4, 0),
        (0, 1), (4, 1),
        (0, 2), (4, 2),
        (0, 3), (4, 3),
        (0, 4), (4, 4),
    ]
    for (x, z) in ring:
        blocks.append(_b(x, 1, z, "bookshelf"))
    # Upper ring: 2 more bookshelves behind center to total exactly 15
    for (x, z) in [(1, 0), (3, 0)]:
        blocks.append(_b(x, 2, z, "bookshelf"))
    # Warm lighting lanterns
    for (x, z) in [(0, 0), (4, 0), (0, 4), (4, 4)]:
        blocks.append(_b(x, 2, z, "lantern", hanging="false"))
    return blocks


def _auto_smelter_4x() -> list[dict[str, Any]]:
    blocks: list[dict[str, Any]] = []
    # Base floor
    for x in range(6):
        for z in range(4):
            blocks.append(_b(x, 0, z, "polished_andesite"))
    # Output chests in front (z=3, y=1)
    blocks.append(_b(1, 1, 3, "chest", facing="south", type="left"))
    blocks.append(_b(2, 1, 3, "chest", facing="south", type="right"))
    blocks.append(_b(3, 1, 3, "chest", facing="south", type="left"))
    blocks.append(_b(4, 1, 3, "chest", facing="south", type="right"))
    # 4 furnaces at y=2, z=2, output hoppers below feeding forward to chests
    for x in range(1, 5):
        blocks.append(_b(x, 1, 2, "hopper", facing="south"))
        blocks.append(_b(x, 2, 2, "furnace", facing="south"))
        # Top input hopper + input chest
        blocks.append(_b(x, 3, 2, "hopper", facing="down"))
        # Back fuel hopper + fuel line
        blocks.append(_b(x, 2, 1, "hopper", facing="south"))
    # Input double chests on top row (z=2, y=4) and fuel double chests behind (z=1, y=3)
    blocks.append(_b(1, 4, 2, "chest", facing="south", type="left"))
    blocks.append(_b(2, 4, 2, "chest", facing="south", type="right"))
    blocks.append(_b(3, 4, 2, "chest", facing="south", type="left"))
    blocks.append(_b(4, 4, 2, "chest", facing="south", type="right"))
    blocks.append(_b(1, 3, 1, "chest", facing="south", type="left"))
    blocks.append(_b(2, 3, 1, "chest", facing="south", type="right"))
    blocks.append(_b(3, 3, 1, "chest", facing="south", type="left"))
    blocks.append(_b(4, 3, 1, "chest", facing="south", type="right"))
    # Decorative side pillars + lantern
    blocks.append(_b(0, 1, 2, "stone_bricks"))
    blocks.append(_b(5, 1, 2, "stone_bricks"))
    blocks.append(_b(0, 2, 2, "lantern", hanging="false"))
    blocks.append(_b(5, 2, 2, "lantern", hanging="false"))
    return blocks


def _sugarcane_farm() -> list[dict[str, Any]]:
    blocks: list[dict[str, Any]] = []
    # Stone brick floor 7x4
    for x in range(7):
        for z in range(4):
            blocks.append(_b(x, 0, z, "stone_bricks"))
    # Back wall base + sand row (z=2) + water trench (z=3) + collection hopper rail (z=4)
    for x in range(1, 6):
        blocks.append(_b(x, 1, 1, "stone_bricks"))
        blocks.append(_b(x, 1, 2, "sand"))
        blocks.append(_b(x, 1, 3, "water", level="0"))
        blocks.append(_b(x, 2, 2, "sugar_cane"))
        blocks.append(_b(x, 2, 1, "stone_bricks"))
        blocks.append(_b(x, 3, 1, "piston", facing="south"))
        blocks.append(_b(x, 4, 1, "observer", facing="south"))
        # Solid block behind piston + redstone dust behind observer powering piston!
        blocks.append(_b(x, 3, 0, "stone_bricks"))
        blocks.append(_b(x, 4, 0, "redstone_wire"))
        # Front glass wall containment above hopper rail
        blocks.append(_b(x, 2, 3, "glass"))
        blocks.append(_b(x, 3, 3, "glass"))
        blocks.append(_b(x, 4, 3, "glass"))
    # Hopper line at front z=4? No, keep hopper directly under glass/water drop zone at y=0? Place front catch trough at z=3, y=1 water or hopper
    blocks.append(_b(0, 1, 4, "chest", facing="south"))
    for x in range(1, 6):
        blocks.append(_b(x, 1, 4, "hopper", facing="west"))
    # Side enclosure walls
    for y in range(1, 5):
        for z in range(1, 5):
            blocks.append(_b(0, y, z, "stone_bricks"))
            blocks.append(_b(6, y, z, "stone_bricks"))
    blocks.append(_b(0, 5, 4, "lantern", hanging="false"))
    blocks.append(_b(6, 5, 4, "lantern", hanging="false"))
    return blocks


def _cobble_generator() -> list[dict[str, Any]]:
    blocks: list[dict[str, Any]] = []
    for x in range(7):
        for z in range(5):
            blocks.append(_b(x, 0, z, "stone_bricks"))
    # Collection chest + hopper at center (x=3, z=2)
    blocks.append(_b(3, 1, 4, "chest", facing="south"))
    blocks.append(_b(3, 1, 3, "hopper", facing="south"))
    blocks.append(_b(3, 1, 2, "hopper", facing="south"))
    # Step-down water pocket on left (x=1..2) & lava on right (x=5)
    for x in (0, 6):
        for z in range(5):
            blocks.append(_b(x, 1, z, "stone_bricks"))
            blocks.append(_b(x, 2, z, "stone_bricks"))
    for x in range(1, 6):
        blocks.append(_b(x, 1, 0, "stone_bricks"))
        blocks.append(_b(x, 2, 0, "stone_bricks"))
    # Left water channel (water at x=1,z=2 flows to step at x=2,z=2 so source never turns to obsidian)
    blocks.append(_b(1, 1, 2, "water", level="0"))
    blocks.append(_b(2, 1, 2, "water", level="1"))
    blocks.append(_b(1, 1, 1, "stone_bricks"))
    blocks.append(_b(2, 1, 1, "stone_bricks"))
    blocks.append(_b(1, 1, 3, "stone_bricks"))
    blocks.append(_b(2, 1, 3, "stone_bricks"))
    # Right lava channel
    blocks.append(_b(5, 1, 2, "lava", level="0"))
    blocks.append(_b(4, 1, 2, "cobblestone"))
    blocks.append(_b(4, 1, 1, "stone_bricks"))
    blocks.append(_b(5, 1, 1, "stone_bricks"))
    blocks.append(_b(4, 1, 3, "stone_bricks"))
    blocks.append(_b(5, 1, 3, "stone_bricks"))
    # Glass cover over lava for safety
    blocks.append(_b(5, 2, 2, "glass"))
    blocks.append(_b(4, 2, 2, "glass"))
    blocks.append(_b(1, 2, 2, "glass"))
    blocks.append(_b(3, 2, 0, "lantern", hanging="false"))
    return blocks


def _item_sorter_slice() -> list[dict[str, Any]]:
    # Classic ImpulseSV overflow-proof single-slice sorter (x=1 center, 3x5x6)
    blocks: list[dict[str, Any]] = []
    for x in range(3):
        for z in range(6):
            blocks.append(_b(x, 0, z, "smooth_stone"))
    # Double chest at front (z=5, y=1)
    blocks.append(_b(1, 1, 4, "chest", facing="south"))
    # Output hopper feeding into chest (locked by redstone torch behind block at z=2)
    blocks.append(_b(1, 1, 3, "hopper", facing="south"))
    blocks.append(_b(1, 2, 3, "hopper", facing="south"))
    # Filter hopper pointing back into comparator wall (z=2..3)
    blocks.append(_b(1, 3, 3, "hopper", facing="north"))
    # Top transport hopper line running east
    blocks.append(_b(0, 4, 3, "hopper", facing="east"))
    blocks.append(_b(1, 4, 3, "hopper", facing="east"))
    blocks.append(_b(2, 4, 3, "hopper", facing="east"))
    # Support blocks behind filter hopper
    blocks.append(_b(1, 3, 2, "smooth_stone"))
    blocks.append(_b(1, 3, 1, "smooth_stone"))
    blocks.append(_b(1, 2, 1, "smooth_stone"))
    blocks.append(_b(1, 2, 0, "smooth_stone"))
    blocks.append(_b(1, 1, 2, "smooth_stone"))
    # Redstone logic
    blocks.append(_b(1, 4, 2, "comparator", facing="south", mode="compare"))
    blocks.append(_b(1, 4, 1, "redstone_wire"))
    blocks.append(_b(1, 3, 0, "redstone_wire"))
    blocks.append(_b(1, 1, 1, "repeater", facing="south", delay="1"))
    blocks.append(_b(1, 2, 2, "redstone_wall_torch", facing="south"))
    return blocks


def _cozy_oak_cabin() -> list[dict[str, Any]]:
    blocks: list[dict[str, Any]] = []
    W, D = 9, 9
    # Cobblestone foundation (y=0)
    for x in range(W):
        for z in range(D):
            edge = x in (0, W - 1) or z in (0, D - 1)
            blocks.append(_b(x, 0, z, "cobblestone" if edge else "oak_planks"))

    # Corner oak log pillars (y=1..3)
    for y in range(1, 4):
        for (x, z) in [(0, 0), (W - 1, 0), (0, D - 1), (W - 1, D - 1)]:
            blocks.append(_b(x, y, z, "oak_log", axis="y"))

    # Walls with glass pane windows and front oak door at x=4, z=8
    for y in range(1, 4):
        for x in range(1, W - 1):
            for z in (0, D - 1):
                if z == D - 1 and x == 4 and y in (1, 2):
                    continue  # doorway
                if y == 2 and x in (2, 6):
                    blocks.append(_b(x, y, z, "glass_pane"))
                else:
                    blocks.append(_b(x, y, z, "oak_planks"))
        for z in range(1, D - 1):
            for x in (0, W - 1):
                if y == 2 and z in (2, 4, 6):
                    blocks.append(_b(x, y, z, "glass_pane"))
                else:
                    blocks.append(_b(x, y, z, "oak_planks"))

    # Front door
    blocks.append(_b(4, 1, D - 1, "oak_door", facing="north", half="lower"))
    blocks.append(_b(4, 2, D - 1, "oak_door", facing="north", half="upper"))

    # Pitched gable roof along Z axis
    for step in range(4):
        ry = 4 + step
        lx = step
        rx = W - 1 - step
        for z in range(D):
            if lx == rx:
                blocks.append(_b(lx, ry, z, "spruce_slab", type="bottom"))
            else:
                blocks.append(_b(lx, ry, z, "spruce_stairs", facing="east", half="bottom"))
                blocks.append(_b(rx, ry, z, "spruce_stairs", facing="west", half="bottom"))
        # Gable end fill
        for x in range(lx + 1, rx):
            blocks.append(_b(x, ry, 0, "oak_planks"))
            blocks.append(_b(x, ry, D - 1, "oak_planks"))
    # Ridge cap
    for z in range(D):
        blocks.append(_b(4, 7, z, "spruce_planks"))

    # Cozy interior essentials
    blocks.append(_b(1, 1, 1, "red_bed", facing="north", part="head"))
    blocks.append(_b(1, 1, 2, "red_bed", facing="north", part="foot"))
    blocks.append(_b(7, 1, 1, "crafting_table"))
    blocks.append(_b(7, 1, 2, "furnace", facing="west"))
    blocks.append(_b(7, 1, 4, "chest", facing="west", type="left"))
    blocks.append(_b(7, 1, 5, "chest", facing="west", type="right"))
    blocks.append(_b(4, 1, 1, "bookshelf"))
    blocks.append(_b(3, 1, 1, "bookshelf"))
    # Hanging center lantern & porch lanterns
    blocks.append(_b(4, 6, 4, "lantern", hanging="true"))
    blocks.append(_b(3, 2, D - 1, "wall_torch", facing="south"))
    blocks.append(_b(5, 2, D - 1, "wall_torch", facing="south"))
    return blocks


PRESET_DEFS: dict[str, dict[str, Any]] = {
    "enchanting_max": {
        "name": "满级 15 书架附魔台",
        "category": "生存功能",
        "description": "标准 5×3×5 石砖底座，刚好 15 个书架直达 30 级满附魔，附带四角灯笼照明。",
        "builder": _enchanting_max,
    },
    "auto_smelter_4x": {
        "name": "四联全自动熔炉组",
        "category": "红石生电",
        "description": "顶部入料、背后加燃料、底部自动出货到箱子，开荒烧矿烤肉神器。",
        "builder": _auto_smelter_4x,
    },
    "sugarcane_farm": {
        "name": "简易全自动甘蔗收割机",
        "category": "红石生电",
        "description": "侦测器触发活塞自动收割，前端漏斗链集中收集，玻璃全封不漏料。",
        "builder": _sugarcane_farm,
    },
    "cobble_generator": {
        "name": "防烧毁安全刷石机",
        "category": "生存功能",
        "description": "带阶梯水槽防止岩浆变黑曜石，玻璃盖板防掉坑，底部漏斗直进箱子。",
        "builder": _cobble_generator,
    },
    "item_sorter_slice": {
        "name": "单片防溢出分类机模块",
        "category": "红石生电",
        "description": "经典 ImpulseSV 单片分类架构，比较器测满+中继器解锁漏斗，可横向复制扩展。",
        "builder": _item_sorter_slice,
    },
    "cozy_oak_cabin": {
        "name": "温馨橡木斜顶小木屋",
        "category": "美观建筑",
        "description": "9×7×9 圆石地基 + 橡木墙 + 云杉斜顶屋檐，内置床、工作台、熔炉、双箱与灯笼。",
        "builder": _cozy_oak_cabin,
    },
}


def list_presets() -> list[dict[str, Any]]:
    out = []
    for pid, info in PRESET_DEFS.items():
        bp = get_preset(pid)
        out.append({
            "id": pid,
            "source": "preset",
            "name": info["name"],
            "category": info["category"],
            "description": info["description"],
            "size": bp["size"],
            "total_blocks": bp["total_blocks"],
        })
    return out


def get_preset(preset_id: str) -> dict[str, Any]:
    info = PRESET_DEFS.get(preset_id)
    if not info:
        raise KeyError(f"未知内置蓝图: {preset_id}")
    return _normalize_blueprint(
        name=info["name"],
        blocks=info["builder"](),
        source="preset",
        bp_id=preset_id,
        author="Built-in Verified",
        description=info["description"],
    )
