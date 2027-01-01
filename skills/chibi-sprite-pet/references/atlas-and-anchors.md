# 图集几何、32 姿势映射、锚点与特效挂点规范

## 1. 8 个动作包 → 32 个固定槽位（ATLAS_POSES）

打包顺序**严格等于下表 index 0→31 顺序**（对应行优先：index = row*4 + col）：

| Pack（源表文件名 <id>_<pack>.png） | 格 0（左上） | 格 1（右上） | 格 2（左下） | 格 3（右下） | 锚点族 |
|---|---|---|---|---|---|
| `walk` | walk-0 (0) | walk-1 (1) | walk-2 (2) | walk-3 (3) | 地面 {160,286} |
| `emotes` | idle (4) | sit (5) | cheer (6) | surprise (7) | 地面 {160,286} |
| `actions` | dance-a (8) | dance-b (9) | wave (10) | sleep (11) | 地面 {160,286} |
| `wall` | wall-hang (12) | wall-climb-a (13) | wall-climb-b (14) | wall-climb-pull (15) | 墙 {ox:64, oy:286}（手尖在 X=64） |
| `ceiling` | ceil-hang (16) | ceil-climb-a (17) | ceil-climb-b (18) | ceil-swing (19) | 顶 {160,14} |
| `action-a` | henshin (20) | rider-kick (21) | tumble (22) | drag-held (23) | henshin 地面 {160,286}；后 3 个空中中心 (≈160,≈168) |
| `action-b` | land-splat (24) | land-daze (25) | pet-blush (26) | highfive (27) | 地面 {160,286} |
| `signature` | sig-0 (28) | sig-1 (29) | sig-2 (30) | sig-3 (31) | 地面 {160,286} |

- 图集文件规格：**1024×2048 RGBA WebP**，4 列 × 8 行，单格 256×256，`quality=92, method=6`。旧版单帧 webp 不再使用。
- 逻辑归一化常量：`CANVAS=320, GROUND_Y=286, CEIL_TOP=14, TARGET_STAND_H=232`（体型较壮的角色如怪兽可用 --target-h 242 微调）。
- 关键：**`ox, oy` 存的是 320 逻辑坐标**，不是 256 图像素坐标！256 与 320 差 1.25 倍，但因为引擎只用比值 `ox/320, oy/320`，比例完全自洽。改代码时千万别把 ox 当 256 坐标的像素写。

## 2. 引擎如何把锚点画到屏幕（与 PersonalSite rider-pet-engine.js 完全一致）

引擎中 box（即 dims.box）是角色在屏幕上的显示边长（正方形 DOM 盒）：
- 精灵 DOM 盒大小为 `box × box`，CSS：
  - `backgroundSize = (4*box)px (8*box)px`
  - `backgroundPosition = -(col*box)px -(row*box)px`
- 设当前姿势锚点为 (ox, oy)，朝向镜像系数 flipSign（+1 默认，-1 水平翻转）：
  - `oxEff = flipSign < 0 ? (320 - ox) : ox`
  - 外层 root 屏幕左上角：`left = p.x - (oxEff/320)*box`，`top = p.y - (oy/320)*box`
  - 变换原点 transformOrigin：`(oxEff/320*100)% (oy/320*100)%`（旋转/缩放围绕锚点发生！）
  - 地面脚底线判定：`feetScreenY = p.y + ((286 - oy)/320)*box`（用于地面阴影渐隐）。
- 所以：
  - 地面姿势 oy=286 时，当 p.y = floorY，脚底正好落在 floorY。
  - 爬墙姿势 ox=64 时，左手尖（320 画布 X=64）正好落在 p.x 上，引擎把 p.x 放在墙面接触线上即可贴墙。右墙 flipSign=-1 → oxEff=256 → 手尖镜像到盒子右侧。
  - 天花板 oy=14 时，拳头接触点落在 p.y（挂在顶线）。

## 3. 特殊特效挂点 SPECIAL_POINTS 与 _fxPoint 公式

引擎调用 `this._fxPoint(p, key)` 取得激光起点、能量宝石、爪击手、发射手等屏幕坐标：
- 从当前姿势画布里取 `SPECIAL_POINTS[p.id][key] = {x, y}`（找不到时回退默认 {x:120或200, y:180}，所以最好显式配好）。
- 计算屏幕坐标（与 _renderPet 完全同源）：
  - `left = p.x - (oxEff/320)*box`，`top = p.y - (oy/320)*box`
  - `nx = flipSign < 0 ? (320 - sp.x) : sp.x`（x 自动镜像，y 不镜像）
  - 屏幕点 = (`left + (nx/320)*box`, `top + (sp.y/320)*box`)。
- 因此 SPECIAL_POINTS 的 x, y 必须在**未镜像的 320 逻辑画布坐标**上量。`build_atlas.py` 在生成 320 画布后直接从 alpha/颜色像素自动量测。

### 内置挂点检测 method（`--special-json` 可用）

| method | 算法（在 320 画布 alpha 上） | 典型用途 |
|---|---|---|
| `right_hand` | 满足每列 ≥3 个实心像素（alpha>110）的最右列 rx；取右侧 5px 条带内实心像素的平均 y | 右伸发射手尖（光线、吐丝、爪击、斩击） |
| `left_hand` | 最左实心列 lx；左侧 5px 条带平均 y | 左手动作挂点 |
| `top_hand` | 每行 ≥14 个实心像素的最顶行 ty；前 12 行实心像素平均 x | 举手/握拳顶端（摆荡支点） |
| `blue_gem` | alpha>150 且 b>175 且 (b-r)>60 且 g>130 的像素均值（>6 个像素才有效，否则用 fallback） | 胸口蓝色能量灯/宝石 |

`--special-json` 文件格式示例：
```json
{
  "beamHand": { "pose": "sig-1", "method": "right_hand" },
  "chargeGem": { "pose": "sig-0", "method": "blue_gem", "fallback": { "x": 160, "y": 190 } },
  "customSpot": { "pose": "sig-2", "point": { "x": 220, "y": 165 } },
  "fixedPoint": { "x": 180, "y": 170 }
}
```
也可以直接用 --special-preset tiga（beamHand / chargeGem / slashHand）或 --special-preset gomora（clawHand）。

## 4. 单姿势外科替换（patch_pose.py）：什么时候用 & 怎么用

生产里常见这种情况：32 帧里 30 帧都很好，某 1 个签名动作或爬墙帧画了横杆、手位不理想，或者像 Tiga 的 L 型光线手那样需要**单独重画一格并手工微调挂点**（线上 tiga 的 beamHand 就曾被单独修到 x=249，而自动重算全表会给 x≈228）。
这时**绝不要整只角色重新跑 build_atlas.py 覆盖生产图**——那会把你已经调好的其他 31 帧和手工修过的挂点冲掉。用 `patch_pose.py` 只换那一格：

- 默认保留该姿势原有锚点 (ox, oy) 不变；尺寸默认按旧格在图集里的高度比例匹配（mode='keep'/'auto'），避免替换帧突然变大变小。
- 支持两种源：单张姿势图（`--single-image`，透明或白底均可）或从一张 2×2 表取某格（`--from-sheet x.png --cell-index 1`）。
- 可只更新指定 special 挂点（如 `--special-json` 传 `{"beamHand": {"method": "right_hand"}}`，会自动绑定到正在替换的 pose 上），其余 special 全部保留。
- 传了 `--meta-js` 和 `--out-meta` 时会自动调用 `merge_pet_meta.mjs` 把锚点与合并后的 special 写回元数据（保留其他所有角色）。

示例（在隔离 worktree 内执行）：
```powershell
$SK = "$HOME/.codex/skills/chibi-sprite-pet/scripts"
python "$SK\patch_pose.py" --atlas <工作区>/public/pets/tiga/atlas.webp --out <工作区>/public/pets/tiga/atlas.webp --in-place --pose sig-1 --single-image <新画的sig1.png> --bg auto --id tiga --meta-js <工作区>/app/_components/pet-engine/pet-atlas-meta.js --special-json <beamHand.json> --out-meta <临时输出>/tiga-sig1-patch.json
```
替换后在浏览器里截图确认该格动作、锚点位置与发射特效起点。
