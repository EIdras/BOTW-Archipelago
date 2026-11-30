# The Triforce Piece's icon

The Triforce Piece (the triforce goal's and the sanctum's item) has an icon of its own: one triangle of the Triforce in worn gold,
a flat face and a wide chamfer, modelled and rendered by Blender. The game's own Triforce (`Layout/Common.sblarc > timg/Triforce_00^s`) is a white
mask of 36 px, too small for an icon.

| File | Content |
|---|---|
| `build_triforce_piece.py` | the source: the triangle, its gold, the lights, the render |
| `game/triforce_piece_icon.png` | its render, 512 px, transparent |
| `assets/wiiu/Obj_APTriforcePiece.sbitemico` | the icon file, named after its actor: the game reads `UI/StockItem/<actor>.sbitemico` |

The PopTracker pack draws the same icon (`PROJECT_ICONS`, `tools/build_poptracker.py`).

## Rebuilding

```
blender --background --factory-startup --python assets\models\triforce_piece\build_triforce_piece.py -- assets\models\triforce_piece\game
venv\Scripts\python tools\bitemico.py --replace assets\wiiu\Item_AP.sbitemico assets\models\triforce_piece\game\triforce_piece_icon.png assets\wiiu\Obj_APTriforcePiece.sbitemico --pitch 512
```
